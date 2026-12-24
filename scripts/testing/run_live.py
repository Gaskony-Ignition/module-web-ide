#!/usr/bin/env python3
"""The one command for the live suites: a throwaway gateway from Docker, every suite, then clean up.

    python scripts/testing/run_live.py [--modl path/to/WebIDE-x.y.z.unsigned.modl] [--keep] [suite ...]

Needs Docker and Python (Node only for the unit suites and the build). With no `--modl` it uses the one
module in build/ for IGNITION_IMAGE's version (the 8.3 file by default, the -ignition2027 file for a 2027
image), and builds it with `./gradlew zipModule` (`-Ptarget2027` for 2027) if there is none. With no suite names it runs
them all. It creates `scripts/testing/.venv` with Playwright and Chromium on first use, brings up the
rig with docker_rig.py, requires deploy_gate.py to print PASS before anything else runs, runs the suites
in order, runs check_inventory.py, then removes the containers (unless `--keep`).
Suite names are short (`shell`, `flows`, `tag_editor`) or full file names; `deploy_gate` always runs first, and a
name that matches no suite stops the run before anything starts.

A release run takes the signed file instead, named by `SI_SIGNED_MODL` (see docker_rig.py): it refuses an
unsigned or empty file, starts the gateway without -Dignition.allowunsignedmodules and as a non-root user, and
installs the module through data/modules.json with its certFingerprint, not the commissioning page:

    SI_SIGNED_MODL="$(echo build/WebIDE-*[0-9].modl)" python scripts/testing/run_live.py

The exit status is 0 only if every suite and the inventory check passed. A suite that did not pass is
named in the summary; nothing is retried and nothing is skipped quietly.
"""
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VENV = HERE / ".venv"
PY = VENV / "bin" / "python"

# In the order the inventory lists them: the gate first, the long ones last.
SUITES = [
    "deploy_gate.py", "validate_shell.py", "validate_flows.py", "validate_p1_p2.py", "validate_lsp.py", "validate_console.py",
    "validate_terminal.py", "validate_tests_panel.py", "validate_workbench.py", "validate_web_dev.py",
    "validate_named_queries.py", "validate_tag_editor.py", "validate_editor_library.py",
    "validate_editor_buffer.py", "validate_query_browser.py", "validate_query_browser_mysql.py",
]


def run(*args, env=None, check=True):
    return subprocess.run([str(a) for a in args], env=env, check=check)


def ensure_venv():
    if PY.exists():
        return
    run(sys.executable, "-m", "venv", VENV)
    run(PY, "-m", "pip", "-q", "install", "-r", HERE / "requirements.txt")
    run(PY, "-m", "playwright", "install", "chromium")


def find_modl(given):
    """The unsigned file for IGNITION_IMAGE's version, by exact name: WebIDE-x.y.z.unsigned.modl for 8.3,
    WebIDE-x.y.z-ignition2027.unsigned.modl for a 2027 image. A glob of WebIDE-*.unsigned.modl alone would
    also match the 2027 file."""
    if given:
        return Path(given).resolve()
    for2027 = re.search(r":2027\.", os.environ.get("IGNITION_IMAGE", "")) is not None

    def found():
        return sorted(f for f in (ROOT / "build").glob("WebIDE-*.unsigned.modl")
                      if f.name.endswith("-ignition2027.unsigned.modl") == for2027)
    if not found():
        run(ROOT / "gradlew", "--no-daemon", "zipModule", "-x", "test", *(["-Ptarget2027"] if for2027 else []))
    files = found()
    if len(files) != 1:
        name = "WebIDE-*-ignition2027.unsigned.modl" if for2027 else "WebIDE-*.unsigned.modl (not -ignition2027)"
        raise SystemExit(f"expected one {name} in build/, found {len(files)}: remove stale ones")
    return files[0]


def main(argv):
    modl = None
    keep = False
    wanted = []
    it = iter(argv)
    for a in it:
        if a == "--modl":
            modl = next(it)
        elif a == "--keep":
            keep = True
        else:
            wanted.append(a)
    suites = []
    for name in wanted:
        # `shell` means validate_shell.py; `deploy_gate` and a full file name are taken as they are.
        base = name[:-3] if name.endswith(".py") else name
        found = next((f for f in SUITES if f in (f"{base}.py", f"validate_{base}.py")), None)
        if found is None:
            raise SystemExit(f"no such suite: {name!r}. Suites: {', '.join(f[:-3].removeprefix('validate_') for f in SUITES)}")
        if found not in suites:
            suites.append(found)
    # The gate is never optional: its socket check is what proves the module is the code now running.
    if suites and "deploy_gate.py" not in suites:
        suites.insert(0, "deploy_gate.py")
    release = "SI_SIGNED_MODL" in os.environ
    if release and modl:
        raise SystemExit("SI_SIGNED_MODL names the module of a release run: give no --modl as well")
    ensure_venv()
    env = dict(os.environ, SI_GATEWAY_CONFIG=str(HERE / "config.local.json"))
    env.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path.home() / ".cache" / "ms-playwright"))
    results = []
    if release:
        # Resolved here so the rig gets an absolute path whatever directory it runs from.
        if env["SI_SIGNED_MODL"]:
            env["SI_SIGNED_MODL"] = str(Path(env["SI_SIGNED_MODL"]).resolve())
        rig_up = [PY, HERE / "docker_rig.py", "up"]
    else:
        rig_up = [PY, HERE / "docker_rig.py", "up", find_modl(modl)]
    try:
        if run(*rig_up, env=env, check=False).returncode != 0:
            raise SystemExit("docker_rig.py up failed (above): nothing was run")
        for suite in suites or SUITES:
            print(f"\n===== {suite} =====", flush=True)
            r = run(PY, HERE / suite, env=env, check=False)
            results.append((suite, r.returncode))
            if suite == "deploy_gate.py" and r.returncode != 0:
                print("deploy_gate.py did not print PASS: nothing else is trustworthy, stopping.")
                break
        inv = run(sys.executable, HERE / "check_inventory.py", check=False)
        results.append(("check_inventory.py", inv.returncode))
    finally:
        if not keep:
            run(PY, HERE / "docker_rig.py", "down", env=env, check=False)
    print("\n===== summary =====")
    for name, code in results:
        print(f"  {'PASS' if code == 0 else 'FAIL'}  {name}")
    return 0 if results and all(code == 0 for _, code in results) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
