"""Shared plumbing for the workbench live suites (named queries, Web Dev, workbench UI).

Same session and same rules as validate_query_browser.py: log in once through
gateway_session, read what landed on the gateway with `docker exec`, and record
named checks. A suite that imports this creates the fixtures it destroys and
clears its own first.
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gateway_session import CONFIG, GATEWAY_URL, login  # noqa: E402,F401

SPA_PATH = CONFIG.get("spa_path", "/data/scriptide/")
CONTAINER = CONFIG.get("container_name")
PROJECT = "Template"
PROJECTS_DIR = "/usr/local/bin/ignition/data/projects"

results = []


def record(name, ok, detail=""):
    results.append((name, ok, detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f": {detail}" if detail else ""), flush=True)


def finish(label):
    print()
    failed = [n for n, ok, _ in results if not ok]
    if failed:
        print(f"{label}: FAIL ({len(failed)} of {len(results)}): " + "; ".join(failed))
        return 1
    print(f"{label}: PASS ({len(results)} checks)")
    return 0


def sh(cmd, check=False):
    """Run a shell command inside the gateway container and return stdout."""
    p = subprocess.run(["docker", "exec", CONTAINER, "sh", "-c", cmd],
                       capture_output=True, text=True, timeout=60)
    if check and p.returncode != 0:
        raise RuntimeError(f"docker exec failed: {cmd}: {p.stderr}")
    return p.stdout


def disk_read(path):
    """Contents of a file on the gateway, or None when it is not there."""
    p = subprocess.run(["docker", "exec", CONTAINER, "sh", "-c", f"test -f '{path}' && cat '{path}'"],
                       capture_output=True, text=True, timeout=60)
    return p.stdout if p.returncode == 0 else None


def disk_exists(path):
    return subprocess.run(["docker", "exec", CONTAINER, "test", "-e", path],
                          capture_output=True, timeout=60).returncode == 0


def disk_json(path):
    text = disk_read(path)
    return None if text is None else json.loads(text)


FETCH_JS = """
async ({ path, method, body, csrf, spa, headers: extra }) => {
  const headers = { Accept: 'application/json', ...(extra || {}) };
  if (csrf) headers['X-CSRF-Token'] = csrf;
  const init = { method, credentials: 'include', headers };
  if (body !== null && body !== undefined) { headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(body); }
  const r = await fetch(spa + path.replace(/^\\//, ''), init);
  const text = await r.text();
  let json = null;
  try { json = JSON.parse(text); } catch (e) { /* not JSON */ }
  return { status: r.status, json, text, etag: r.headers.get('ETag') };
}
"""


def call(page, path, method="GET", body=None, csrf=None, headers=None):
    return page.evaluate(FETCH_JS, {"path": path, "method": method, "body": body,
                                    "csrf": csrf, "spa": SPA_PATH, "headers": headers})


def open_ide(page, view=None):
    """Land on the Web IDE with the Template project, and wait for the tree."""
    page.goto(GATEWAY_URL + SPA_PATH, wait_until="load", timeout=30000)
    page.wait_for_selector(".activity-bar", timeout=20000)
    if view:
        page.get_by_role("button", name=view, exact=True).click()


def session_csrf(page):
    s = page.evaluate(
        "async (spa) => (await (await fetch(spa + 'api/auth/session', {credentials: 'include'})).json())",
        SPA_PATH)
    if not s.get("authenticated"):
        raise SystemExit(f"FAIL: not authenticated: {s}")
    return s["csrfToken"]


def run_script(page, csrf, source, project=PROJECT):
    """Run Jython on the gateway through the Web IDE's own exec socket (fixture setup only)."""
    out = page.evaluate(
        """async ([src, csrf, project]) => new Promise(res => {
          const ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/system/scriptide');
          let out = ''; const t = setTimeout(() => res({ok: false, why: 'timeout ' + out}), 40000);
          ws.onopen = () => ws.send(JSON.stringify({ch: 'exec', msg: {action: 'run', project, csrfToken: csrf, source: src}}));
          ws.onmessage = e => { const f = JSON.parse(e.data); if (f.ch !== 'exec') return; const m = f.msg || {};
            if (m.error) { clearTimeout(t); res({ok: false, why: JSON.stringify(m.error).slice(-400)}); }
            if (m.event === 'output') out += (m.text || '');
            if (m.event === 'finished') { clearTimeout(t); res({ok: !!m.ok, why: out}); } };
        })""",
        [source, csrf, project])
    return out


def open_panel_tab(page, name):
    """Open the bottom panel (when shut) on its `name` tab, by clicking what a person clicks.

    Problems, Terminal and Tests have no activity-bar icon since 2.1.0: they are the panel's own
    tabs, and the panel toggles from the layout controls (Ctrl+J).
    """
    if page.locator("section.panel").count() == 0 or not page.locator("section.panel").first.is_visible():
        page.get_by_role("button", name="Toggle panel").click()
        page.wait_for_selector("section.panel", timeout=10000)
    page.get_by_role("tab", name=name, exact=True).click()


def toolbar_more(page, label, item):
    """Open a toolbar's "More" menu (`label` is its accessible name) and choose `item`. Console and Query
    Browser keep their occasional controls there since 2.1.0."""
    page.get_by_role("button", name=label).click()
    page.get_by_role("menuitem", name=item).click()
