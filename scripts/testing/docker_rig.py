#!/usr/bin/env python3
"""A throwaway Ignition 8.3 gateway in Docker for the live suites. Needs only Docker and Python.

    python docker_rig.py up path/to/WebIDE-x.y.z.unsigned.modl   # gateway + Postgres + config.local.json
    python docker_rig.py down                                    # remove both containers and the network

`up` does what a person would do by hand, headlessly:

  1. starts inductiveautomation/ignition:8.3.10 with -Dignition.allowunsignedmodules=true;
  2. puts the .modl in user-lib/modules, lists it in data/modules.json and restarts, then clicks
     through the commissioning page's Trust Unsigned Module and licence steps with Playwright;
  3. adds the stub projects Template and Other and the module's policy folder;
  4. starts a throwaway Postgres on its own network with the oi_customer table;
  5. runs rig_setup_gateway.py (datasources, the `temp` user source, an Administrator `admin`);
  6. writes scripts/testing/config.local.json, which is gitignored: it holds the generated passwords.

No signing key is involved or wanted: the module is the unsigned build (`./gradlew zipModule`).
Passwords are generated per run, written only to config.local.json and never printed.

Environment: DOCKER_RIG_NAME (default rig-scriptide), DOCKER_RIG_PORT (default 8088),
IGNITION_IMAGE, PG_IMAGE. One gateway at a time.
"""
import json
import os
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
# The suites derive the Postgres container from the gateway container (psql(): rig-X -> qb-postgres-X).
NAME = os.environ.get("DOCKER_RIG_NAME", "rig-scriptide")
PORT = os.environ.get("DOCKER_RIG_PORT", "8088")
IMAGE = os.environ.get("IGNITION_IMAGE", "inductiveautomation/ignition:8.3.10")
PG_IMAGE = os.environ.get("PG_IMAGE", "postgres:18.7-alpine")
HOME = "/usr/local/bin/ignition"
PG = NAME.replace("rig-", "qb-postgres-", 1) if NAME.startswith("rig-") else f"qb-postgres-{NAME}"
NET = f"qbnet-{NAME}"
URL = f"http://localhost:{PORT}"
CONFIG = HERE / "config.local.json"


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


def down():
    sh("docker", "rm", "-f", NAME, PG, check=False)
    sh("docker", "network", "rm", NET, check=False)


def up(modl: Path):
    if not modl.is_file():
        raise SystemExit(f"{modl} not found: build it with ./gradlew zipModule")
    down()
    admin_pw = secrets.token_urlsafe(15)
    pg_pw = secrets.token_urlsafe(18)
    sh("docker", "run", "-d", "--name", NAME, "-p", f"{PORT}:8088", "-m", "3g",
       "-e", "ACCEPT_IGNITION_EULA=Y", "-e", "GATEWAY_ADMIN_USERNAME=admin",
       "-e", f"GATEWAY_ADMIN_PASSWORD={admin_pw}", "-e", "IGNITION_EDITION=standard", "-e", "TZ=UTC",
       IMAGE, "-n", "scriptide-rig", "-m", "2048", "--", "-Dignition.allowunsignedmodules=true")
    until(lambda s: s.get("state") == "RUNNING", "RUNNING after first start")
    tmp = Path(tempfile.mkdtemp(prefix="scriptide-rig-"))
    target = f"{HOME}/user-lib/modules/WebIDE-unsigned.modl"
    sh("docker", "cp", str(modl), f"{NAME}:{target}")
    sh("docker", "cp", f"{NAME}:{HOME}/data/modules.json", str(tmp / "modules.json"))
    mj = json.loads((tmp / "modules.json").read_text())
    mj["com.gaskony.scriptide"] = {"filename": target, "onStartup": "enabled"}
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

    cfg = json.loads((HERE / "config.local.json.template").read_text())
    cfg.update(gateway_url=URL, gateway_url_alt=URL, container_name=NAME, username="admin",
               password=admin_pw, module_folder=str(modl.resolve().parent))
    CONFIG.write_text(json.dumps(cfg, indent=2))
    os.chmod(CONFIG, 0o600)
    env = dict(os.environ, SI_GATEWAY_CONFIG=str(CONFIG), QB_PG_HOST=PG, QB_PG_PASSWORD=pg_pw)
    r = subprocess.run([sys.executable, str(HERE / "rig_setup_gateway.py")], env=env, text=True,
                       capture_output=True, timeout=600)
    print(r.stdout.replace(pg_pw, "***").replace(admin_pw, "***").strip())
    if r.returncode != 0:
        print(r.stderr.replace(pg_pw, "***").replace(admin_pw, "***")[-800:], file=sys.stderr)
        raise SystemExit("rig_setup_gateway.py failed; the rig is left running to inspect")
    print(f"rig ready at {URL}; config written to {CONFIG.name} (remove the rig with: docker_rig.py down)")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "up":
        up(Path(sys.argv[2]))
    elif len(sys.argv) == 2 and sys.argv[1] == "down":
        down()
    else:
        raise SystemExit(__doc__)
