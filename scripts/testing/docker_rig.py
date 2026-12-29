#!/usr/bin/env python3
"""A throwaway Ignition 8.3 gateway in Docker for the live suites. Needs only Docker and Python.

    python docker_rig.py up path/to/WebIDE-x.y.z.unsigned.modl   # gateway + Postgres + config.local.json
    python docker_rig.py down                                    # remove the containers, their volumes, the network
    python docker_rig.py refuse path/to/<the other version's file> # the gateway must refuse it

Two files per release: WebIDE-x.y.z.modl for Ignition 8.3 and WebIDE-x.y.z-ignition2027.modl for 2027
(./gradlew build -Ptarget2027). IGNITION_IMAGE picks the gateway (default 8.3.10; a 2027 image is
inductiveautomation/ignition:2027.2.0-beta5). `up` refuses a file whose module.xml requires another major
than the image, before a container starts. `refuse` is the opposite check: it needs the other version's
file, installs it the same way, and passes only if the gateway logs `Module "Web IDE" requires Ignition
... and is not compatible with Ignition ...` and the module's page answers 404; then it removes the
container.

`up` does what a person would do by hand, headlessly:

  1. starts inductiveautomation/ignition:8.3.10 with -Dignition.allowunsignedmodules=true;
  2. puts the .modl in user-lib/modules, lists it in data/modules.json and restarts, then clicks
     through the commissioning page's Trust Unsigned Module and licence steps with Playwright;
  3. adds the stub projects Template and Other and the module's policy folder;
  4. starts a throwaway Postgres on its own network with the oi_customer table, and a throwaway MySQL;
  5. runs rig_setup_gateway.py (datasources, the `temp` user source, an Administrator `admin`);
  6. writes scripts/testing/config.local.json, which is gitignored: it holds the generated passwords.

No signing key is involved or wanted: the module is the unsigned build (`./gradlew zipModule`).
Passwords are generated per run, written only to config.local.json and never printed.

A release run is the same on a signed file:

    SI_SIGNED_MODL=build/WebIDE-x.y.z.modl python docker_rig.py up

It refuses an empty file and one with no signature (certificates.p7b and signatures.properties), starts the
gateway with no -Dignition.allowunsignedmodules and as the image's non-root user (and checks it is not root),
and installs the module without the commissioning page, which on 8.3.10 shows no Trust step for a signed
module: the file goes in data/var/ignition/modl and data/modules.json gets its entry with the SHA-1 of its
first certificate as certFingerprint (and licenseAgreementHash, the CRC32 of the licence file, when
module.xml names one), owned by the gateway user; then a restart, and /system/gwinfo must say
ContextStatus=RUNNING.

Environment: DOCKER_RIG_NAME (default rig-scriptide), DOCKER_RIG_PORT (default 8088),
IGNITION_IMAGE, PG_IMAGE. One gateway at a time.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The suites derive the Postgres container from the gateway container (psql(): rig-X -> qb-postgres-X).
NAME = os.environ.get("DOCKER_RIG_NAME", "rig-scriptide")
PORT = os.environ.get("DOCKER_RIG_PORT", "8088")
IMAGE = os.environ.get("IGNITION_IMAGE", "inductiveautomation/ignition:8.3.10")
PG_IMAGE = os.environ.get("PG_IMAGE", "postgres:18.7-alpine")
HOME = "/usr/local/bin/ignition"
PG = NAME.replace("rig-", "qb-postgres-", 1) if NAME.startswith("rig-") else f"qb-postgres-{NAME}"
MY = PG.replace("qb-postgres-", "qb-mysql-", 1)
MY_IMAGE = os.environ.get("MYSQL_IMAGE", "mysql:8.4")
NET = f"qbnet-{NAME}"
URL = f"http://localhost:{PORT}"
CONFIG = HERE / "config.local.json"


def is_2027(image=IMAGE):
    return re.search(r":2027\.", image) is not None


def required_major(modl: Path) -> str:
    """The major version a .modl requires ("8" or "2027"), from its module.xml."""
    with zipfile.ZipFile(modl) as z:
        root = ET.fromstring(z.read("module.xml"))
    v = (root.findtext("./module/requiredIgnitionVersion") or root.findtext("requiredIgnitionVersion") or "").strip()
    if not v:
        raise SystemExit(f"{modl.name}: module.xml names no requiredIgnitionVersion")
    return v.split(".")[0]


def check_major(modl: Path, wrong: bool = False):
    """SystemExit unless the file is for this image's version (or, for `refuse`, for the other one)."""
    want = "2027" if is_2027() != wrong else "8"
    got = required_major(modl)
    if got != want:
        raise SystemExit(f"{modl.name} requires Ignition {got}.x but this run needs the file for "
                         f"{'2027' if want == '2027' else '8.3'} on {IMAGE}{' (refusal run)' if wrong else ''}")


def sh(*args, check=True, **kw):
    r = subprocess.run(args, capture_output=True, text=True, timeout=600, **kw)
    if check and r.returncode != 0:
        raise SystemExit(f"{' '.join(args[:3])} failed ({r.returncode}): {r.stderr.strip()[-400:]}")
    return r.stdout


def status():
    try:
        return json.load(urllib.request.urlopen(f"{URL}/StatusPing", timeout=5))
    except Exception:  # noqa: BLE001 - not up yet
        return {}


def until(pred, what, seconds=300):
    end = time.time() + seconds
    while time.time() < end:
        s = status()
        if pred(s):
            return s
        time.sleep(2)
    raise SystemExit(f"gateway never reached: {what}")


def commission_signed(thumbprint: str):
    """The commissioning page's "Activate Pending Modules" step for a signed module: Review the certificate,
    check it is the file's (`thumbprint`, its SHA-1), Trust Certificate, then finish the setup. A page that
    offers none of this stops the run; it is never clicked past. The steps are the Web Designer rig's."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            # A headless user agent gets the page's "Browser Not Supported" wall.
            page = b.new_context(user_agent="Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                                            "(KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36").new_page()
            page.goto(f"{URL}/welcome", wait_until="networkidle")
            trusted = False
            for _ in range(40):
                if page.get_by_text("Trust Unsigned Module").count():
                    raise SystemExit("signed file, but the commissioning page asks to trust an UNSIGNED module")
                for kind, label in (("button", "Review"), ("button", "Trust Certificate"),
                                    ("text", "I accept the terms in the License Agreement."),
                                    ("button", "Accept License"), ("button", "Finish Setup"),
                                    ("button", "Start Gateway")):
                    if label == "Finish Setup" and not trusted:
                        continue    # never finish the setup before the certificate is trusted
                    found = (page.get_by_text(label, exact=True) if kind == "text"
                             else page.get_by_role("button", name=label))
                    if not (found.count() and found.first.is_visible() and found.first.is_enabled()):
                        continue
                    if label == "Trust Certificate":
                        shown = re.search(r"Thumbprint\s+([0-9A-Fa-f:]+)", page.inner_text("body"))
                        got = shown.group(1).replace(":", "").lower() if shown else None
                        if got != thumbprint:
                            raise SystemExit(f"the certificate offered for trust has thumbprint {got}, not the "
                                             f"file's {thumbprint}")
                        trusted = True
                    found.first.click()
                    page.wait_for_timeout(500)
                    if label == "Start Gateway":
                        page.wait_for_timeout(1500)
                        return
                page.wait_for_timeout(500)
            raise SystemExit(f"commissioning page {URL}/welcome never reached Start Gateway for the signed module; "
                             f"it shows: {page.inner_text('body')[:600]!r}")
        finally:
            b.close()


def commission():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        try:
            page = b.new_page()
            page.goto(f"{URL}/welcome", wait_until="networkidle")
            page.get_by_text("Trust", exact=True).click()
            page.get_by_role("button", name="Trust Unsigned Module").click()
            # A module with a licence asks for it to be accepted too; Web IDE is a free module and
            # does not, so the step is taken only when the page offers it.
            review = page.get_by_text("Review", exact=True)
            if review.count():
                review.click()
                page.get_by_text("I accept the terms in the License Agreement.").click()
                page.get_by_role("button", name="Accept License").click()
            page.get_by_role("button", name="Finish Setup").click()
            page.get_by_role("button", name="Start Gateway").click()
            page.wait_for_timeout(1500)
        finally:
            b.close()


MODULE_ID = "com.gaskony.scriptide"
SIGNED_DIR = f"{HOME}/data/var/ignition/modl"
PEM_CERT = re.compile(rb"-----BEGIN CERTIFICATE-----\s*(.+?)\s*-----END CERTIFICATE-----", re.S)


def first_certificate_der(p7b: bytes) -> bytes:
    """The DER of the first certificate in a module's certificates.p7b.

    Our signed files carry a plain PEM bundle of BEGIN CERTIFICATE blocks, not PKCS#7, so that form is read
    first. A real PKCS#7 bundle (DER or PEM, as IA's own modules carry) goes through openssl."""
    m = PEM_CERT.search(p7b)
    if m:
        return base64.b64decode(b"".join(m.group(1).split()))
    for form in ("DER", "PEM"):
        r = subprocess.run(["openssl", "pkcs7", "-inform", form, "-print_certs"], input=p7b, capture_output=True)
        m = PEM_CERT.search(r.stdout) if r.returncode == 0 else None
        if m:
            return base64.b64decode(b"".join(m.group(1).split()))
    raise SystemExit("certificates.p7b holds no certificate this can read (PEM blocks or PKCS#7)")


def signed_entry(modl: Path, filename: str) -> dict:
    """The data/modules.json entry for a signed module, or SystemExit if the file is not a signed module."""
    if not modl.is_file() or modl.stat().st_size == 0:
        raise SystemExit(f"{modl}: missing or empty; a release run needs the signed .modl")
    try:
        z = zipfile.ZipFile(modl)
    except zipfile.BadZipFile:
        raise SystemExit(f"{modl}: not a .modl (not a zip)") from None
    with z:
        names = set(z.namelist())
        for part in ("certificates.p7b", "signatures.properties"):
            if part not in names or not z.read(part).strip():
                raise SystemExit(f"{modl}: unsigned ({part} missing or empty); a release run takes only a signed .modl")
        entry = {"filename": filename, "onStartup": "enabled",
                 "certFingerprint": hashlib.sha1(first_certificate_der(z.read("certificates.p7b"))).hexdigest()}
        # Only when module.xml names a licence: the gateway then wants the CRC32 of that file as accepted.
        root = ET.fromstring(z.read("module.xml"))
        licence = (root.findtext("./module/license") or root.findtext("license") or "").strip()
        if licence:
            entry["licenseAgreementHash"] = zlib.crc32(z.read(licence)) & 0xFFFFFFFF
    return entry


def gwinfo():
    try:
        text = urllib.request.urlopen(f"{URL}/system/gwinfo", timeout=5).read().decode()
    except Exception:  # noqa: BLE001 - not up yet
        return {}
    return dict(part.split("=", 1) for part in text.strip().split(";") if "=" in part)


def install_signed(modl: Path, tmp: Path):
    """The file route for a signed module: no commissioning page, no Trust step."""
    target = f"{SIGNED_DIR}/{modl.name}"
    entry = signed_entry(modl, target)
    sh("docker", "exec", "-u", "0", NAME, "mkdir", "-p", SIGNED_DIR)
    sh("docker", "cp", str(modl), f"{NAME}:{target}")
    sh("docker", "cp", f"{NAME}:{HOME}/data/modules.json", str(tmp / "modules.json"))
    mj = json.loads((tmp / "modules.json").read_text())
    mj[MODULE_ID] = entry
    (tmp / "modules.json").write_text(json.dumps(mj, indent=2))
    sh("docker", "cp", str(tmp / "modules.json"), f"{NAME}:{HOME}/data/modules.json")
    sh("docker", "exec", "-u", "0", NAME, "chown", "-R", "ignition:ignition", SIGNED_DIR, f"{HOME}/data/modules.json")
    print(f"signed module {modl.name}: certFingerprint {entry['certFingerprint']}"
          + (f", licenseAgreementHash {entry['licenseAgreementHash']}" if "licenseAgreementHash" in entry else ""))


def gateway_user():
    """The uid the gateway's JVM runs as, read from the process table, not assumed from the image."""
    out = sh("docker", "exec", NAME, "sh", "-c",
             "for p in /proc/[0-9]*; do if grep -q java $p/cmdline 2>/dev/null; then awk '/^Uid:/{print $2; exit}' $p/status; fi; done")
    return sorted(set(out.split()))


def down():
    # -v: the anonymous data volumes the Postgres and MySQL images declare go with their containers; without it
    # each run left both behind. Only these containers' own volumes: a named volume would stay (the rig makes none).
    sh("docker", "rm", "-f", "-v", NAME, PG, MY, check=False)
    sh("docker", "network", "rm", NET, check=False)


def up(modl: Path, signed: bool = False):
    # The scratch folder for modules.json and the stub projects goes with the run, whatever its outcome.
    with tempfile.TemporaryDirectory(prefix="scriptide-rig-") as scratch:
        _up(modl, signed, Path(scratch))


REFUSAL = re.compile(r'Module "Web IDE" requires Ignition .*?is not compatible with Ignition [^\n]*?(?=\s*$)', re.M)


def refused(thumbprint=None):
    """After the restart with the other version's file: the log line that says so, and no module page.
    An unsigned file still holds the gateway at the commissioning page's Trust step first; the version
    check runs when the modules load, after it. `thumbprint` is a signed file's certificate SHA-1, for
    a gateway that asks to trust it there."""
    until(lambda s: s.get("state") == "RUNNING", "RUNNING after the restart")
    time.sleep(5)
    if status().get("details") == "COMMISSIONING":
        if thumbprint:
            commission_signed(thumbprint)
        else:
            commission()
    seen = None
    end = time.time() + 300
    while time.time() < end and seen is None:
        logs = subprocess.run(["docker", "logs", NAME], capture_output=True, text=True, timeout=60)
        seen = REFUSAL.search(logs.stdout + logs.stderr)
        if seen is None:
            time.sleep(3)
    if seen is None:
        raise SystemExit(f"FAIL refusal: {IMAGE} logged no 'Module \"Web IDE\" requires Ignition ... not compatible' in 300 s")
    until(lambda s: s.get("state") == "RUNNING", "RUNNING after the refused install")
    try:
        code = urllib.request.urlopen(f"{URL}/data/scriptide/", timeout=10).status
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception as e:  # noqa: BLE001 - a gateway that does not answer has shown nothing either way
        code = f"no answer ({e})"
    line = seen.group(0)
    # Only a 404 shows the route is not mounted; anything else, or silence, does not.
    if code != 404:
        raise SystemExit(f"FAIL refusal: the gateway logged {line!r} but /data/scriptide/ answers {code}, not 404")
    print(f"PASS refusal on {IMAGE}: {line} (/data/scriptide/ answers {code})")


def refuse(modl: Path, signed: bool = False):
    try:
        with tempfile.TemporaryDirectory(prefix="scriptide-rig-") as scratch:
            _up(modl, signed, Path(scratch), refuse=True)
    finally:
        if not os.environ.get("DOCKER_RIG_KEEP"):
            down()


def _up(modl: Path, signed: bool, tmp: Path, refuse: bool = False):
    if signed:
        signed_entry(modl, "")   # refuse a missing, empty or unsigned file before anything starts
    if not modl.is_file():
        raise SystemExit(f"{modl} not found: build it with ./gradlew zipModule")
    check_major(modl, wrong=refuse)   # the wrong version's file is refused before a container exists
    down()
    admin_pw = secrets.token_urlsafe(15)
    pg_pw = secrets.token_urlsafe(18)
    my_pw = secrets.token_urlsafe(18)
    sh("docker", "run", "-d", "--name", NAME, "-p", f"{PORT}:8088", "-m", "3g",
       "-e", "ACCEPT_IGNITION_EULA=Y", "-e", "GATEWAY_ADMIN_USERNAME=admin",
       "-e", f"GATEWAY_ADMIN_PASSWORD={admin_pw}", "-e", "IGNITION_EDITION=standard", "-e", "TZ=UTC",
       IMAGE, "-n", "scriptide-rig", "-m", "2048",
       *([] if signed else ["--", "-Dignition.allowunsignedmodules=true"]))
    until(lambda s: s.get("state") == "RUNNING", "RUNNING after first start")
    if signed:
        uids = gateway_user()
        if not uids or "0" in uids:
            raise SystemExit(f"the gateway runs as uid {uids or 'unknown'}: a release run is on a non-root gateway")
        print(f"gateway JVM runs as uid {', '.join(uids)}; no -Dignition.allowunsignedmodules")
        install_signed(modl, tmp)
    else:
        target = f"{HOME}/user-lib/modules/WebIDE-unsigned.modl"
        sh("docker", "cp", str(modl), f"{NAME}:{target}")
        sh("docker", "cp", f"{NAME}:{HOME}/data/modules.json", str(tmp / "modules.json"))
        mj = json.loads((tmp / "modules.json").read_text())
        mj[MODULE_ID] = {"filename": target, "onStartup": "enabled"}
        (tmp / "modules.json").write_text(json.dumps(mj, indent=2))
        sh("docker", "cp", str(tmp / "modules.json"), f"{NAME}:{HOME}/data/modules.json")
    for project in ("Template", "Other"):
        d = tmp / project
        d.mkdir()
        (d / "project.json").write_text(json.dumps(
            {"title": project, "description": "stub for the live suites", "enabled": True,
             "inheritable": False}) + "\n")
        sh("docker", "cp", str(d), f"{NAME}:{HOME}/data/projects/{project}")
    sh("docker", "exec", "-u", "0", NAME, "mkdir", "-p", f"{HOME}/data/modules/scriptide")
    sh("docker", "exec", "-u", "0", NAME, "chown", "-R", "ignition:ignition",
       f"{HOME}/user-lib/modules", f"{HOME}/data/modules.json", f"{HOME}/data/projects",
       f"{HOME}/data/modules")
    sh("docker", "restart", NAME)
    if refuse:
        return refused(signed_entry(modl, "")["certFingerprint"] if signed else None)
    if signed:
        # No commissioning page: a certFingerprint in modules.json is the trust. A gateway that stops at
        # commissioning instead did not accept it, and that is a failure, not a step to click through.
        end = time.time() + 300
        while time.time() < end and gwinfo().get("ContextStatus") != "RUNNING":
            if status().get("details") == "COMMISSIONING":
                raise SystemExit("the gateway stopped at commissioning: it did not trust the signed module's certFingerprint")
            time.sleep(2)
        if gwinfo().get("ContextStatus") != "RUNNING":
            raise SystemExit("gateway never reached ContextStatus=RUNNING with the signed module")
        if "0" in gateway_user():
            raise SystemExit("the gateway came back as root after the restart")
    else:
        until(lambda s: s.get("details") == "COMMISSIONING", "commissioning screen")
        commission()
        until(lambda s: s.get("state") == "RUNNING" and not s.get("details"), "RUNNING with the module")

    sh("docker", "network", "create", NET)
    sh("docker", "network", "connect", NET, NAME)
    sh("docker", "run", "-d", "--name", PG, "--network", NET, "--memory", "512m",
       "-e", f"POSTGRES_PASSWORD={pg_pw}", "-e", "POSTGRES_USER=qb", "-e", "POSTGRES_DB=qbtest", PG_IMAGE)
    for _ in range(40):
        # Over TCP, not the socket: the image's entrypoint first runs a temporary server that answers on
        # the socket only, then restarts into the real one. A socket check passes during the temporary
        # server and the gateway's first connection then lands in the restart.
        if subprocess.run(["docker", "exec", PG, "pg_isready", "-h", "127.0.0.1", "-U", "qb", "-d", "qbtest"],
                          capture_output=True).returncode == 0:
            break
        time.sleep(1)
    sh("docker", "exec", PG, "psql", "-q", "-h", "127.0.0.1", "-U", "qb", "-d", "qbtest", "-c",
       "CREATE TABLE oi_customer (customer_code text PRIMARY KEY, customer_name text)")
    # MySQL for the two MySQL-only Query Browser rows (validate_query_browser_mysql.py).
    sh("docker", "run", "-d", "--name", MY, "--network", NET, "--memory", "768m",
       "-e", f"MYSQL_ROOT_PASSWORD={my_pw}", "-e", "MYSQL_DATABASE=qbtest", "-e", "MYSQL_USER=qb",
       "-e", f"MYSQL_PASSWORD={my_pw}", MY_IMAGE)
    for _ in range(90):
        # Over TCP as qb, for the same reason as Postgres: the entrypoint's temporary server answers the socket only.
        if subprocess.run(["docker", "exec", "-e", f"MYSQL_PWD={my_pw}", MY, "mysql", "-h", "127.0.0.1", "-uqb",
                           "qbtest", "-e", "SELECT 1"], capture_output=True).returncode == 0:
            break
        time.sleep(2)
    else:
        raise SystemExit(f"{MY} never answered over TCP")
    # PROCESS lets the MySQL suite read information_schema.innodb_trx: whether a transaction was left open.
    sh("docker", "exec", MY, "sh", "-c", 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot -e "GRANT PROCESS ON *.* TO \'qb\'@\'%\'"')

    cfg = json.loads((HERE / "config.local.json.template").read_text())
    cfg.update(gateway_url=URL, gateway_url_alt=URL, container_name=NAME, username="admin",
               password=admin_pw, module_folder=str(modl.resolve().parent))
    CONFIG.write_text(json.dumps(cfg, indent=2))
    os.chmod(CONFIG, 0o600)
    env = dict(os.environ, SI_GATEWAY_CONFIG=str(CONFIG), QB_PG_HOST=PG, QB_PG_PASSWORD=pg_pw,
               QB_MYSQL_HOST=MY, QB_MYSQL_PASSWORD=my_pw)
    r = subprocess.run([sys.executable, str(HERE / "rig_setup_gateway.py")], env=env, text=True,
                       capture_output=True, timeout=600)
    print(r.stdout.replace(pg_pw, "***").replace(my_pw, "***").replace(admin_pw, "***").strip())
    if r.returncode != 0:
        print(r.stderr.replace(pg_pw, "***").replace(my_pw, "***").replace(admin_pw, "***")[-800:], file=sys.stderr)
        raise SystemExit("rig_setup_gateway.py failed; the rig is left running to inspect")
    print(f"rig ready at {URL}; config written to {CONFIG.name} (remove the rig with: docker_rig.py down)")


if __name__ == "__main__":
    # Set at all, even empty, is a release run: an empty value (a glob that matched nothing) is refused, never
    # quietly turned into an unsigned run.
    if len(sys.argv) == 2 and sys.argv[1] == "up" and "SI_SIGNED_MODL" in os.environ:
        up(Path(os.environ["SI_SIGNED_MODL"] or "SI_SIGNED_MODL is empty"), signed=True)
    elif len(sys.argv) >= 3 and sys.argv[1] == "up" and "SI_SIGNED_MODL" in os.environ:
        raise SystemExit("SI_SIGNED_MODL names the module of a release run: give no file as well")
    elif len(sys.argv) >= 3 and sys.argv[1] == "up":
        up(Path(sys.argv[2]))
    elif len(sys.argv) == 3 and sys.argv[1] == "refuse":
        modl = Path(sys.argv[2])
        refuse(modl, signed=modl.is_file() and "certificates.p7b" in zipfile.ZipFile(modl).namelist())
    elif len(sys.argv) == 2 and sys.argv[1] == "down":
        down()
    else:
        raise SystemExit(__doc__)
