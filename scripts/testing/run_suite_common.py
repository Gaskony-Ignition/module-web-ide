"""Shared plumbing for the console, Tests panel and terminal live suites.

Each suite drives the real Web IDE page in headless Chromium on a rig gateway
and judges what the gateway really produced. WebSocket frames are captured
through Playwright's own socket events so a check can say what the page sent
and what the gateway sent back, not just what is drawn.
"""
import base64
import json
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gateway_session import CONFIG, GATEWAY_URL, login, assert_authenticated  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

SPA = CONFIG.get("spa_path", "/data/scriptide/")
CONTAINER = CONFIG.get("container_name", "")
LIBRARY = "ignition/script-python/"

results = []


def record(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  -- {str(detail)[:600]}"))


def finish():
    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    for name in failed:
        print("  FAILED:", name)
    return 1 if failed else 0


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


def until(page, cond, timeout=15.0, step=0.15):
    """Poll `cond` until truthy and return it. Waits through Playwright so page events are delivered."""
    end = time.time() + timeout
    val = None
    while time.time() < end:
        try:
            val = cond()
        except Exception:  # noqa: BLE001 - a flaky read is just "not yet"
            val = None
        if val:
            return val
        page.wait_for_timeout(step * 1000)
    return val


class Frames:
    """Every WebSocket frame the page sends and receives, decoded to {ch, msg}."""

    def __init__(self, page):
        self.sent = []
        self.received = []
        page.on("websocket", self._attach)

    def _attach(self, ws):
        ws.on("framesent", lambda p: self._keep(self.sent, p))
        ws.on("framereceived", lambda p: self._keep(self.received, p))

    @staticmethod
    def _keep(bucket, payload):
        try:
            bucket.append(json.loads(payload if isinstance(payload, str) else payload.decode()))
        except Exception:  # noqa: BLE001 - a non-JSON frame is not ours
            pass

    def sent_on(self, ch, **match):
        return [f["msg"] for f in self.sent if f.get("ch") == ch
                and all(f["msg"].get(k) == v for k, v in match.items())]

    def received_on(self, ch, **match):
        return [f["msg"] for f in self.received if f.get("ch") == ch
                and all(f["msg"].get(k) == v for k, v in match.items())]


def open_ide(browser, viewport=(1366, 640), accept_downloads=False):
    context = browser.new_context(viewport={"width": viewport[0], "height": viewport[1]},
                                  accept_downloads=accept_downloads)
    page = context.new_page()
    page.on("dialog", lambda d: d.accept())
    login(page)
    session = assert_authenticated(page)
    frames = Frames(page)
    page.goto(GATEWAY_URL + SPA, wait_until="load", timeout=30000)
    page.wait_for_selector(".activity-bar", timeout=20000)
    return context, page, session, frames


def api(page, method, path, body=None, csrf=None, headers=None):
    """A same-origin call from the page. Returns {status, text, json, etag}."""
    return page.evaluate(
        """async ([url, method, body, csrf, extra]) => {
             const h = Object.assign({'Accept': 'application/json'}, extra || {});
             if (body !== null) h['Content-Type'] = 'application/json';
             if (csrf) h['X-CSRF-Token'] = csrf;
             const r = await fetch(url, {method, credentials: 'include', headers: h,
                                         body: body === null ? undefined : JSON.stringify(body)});
             const text = await r.text();
             let json = null; try { json = JSON.parse(text); } catch (e) {}
             return {status: r.status, text, json, etag: r.headers.get('ETag')};
           }""", [SPA + path.lstrip("/"), method, body, csrf, headers])


def first_mutable_project(page):
    projects = api(page, "GET", "api/projects")["json"]["projects"]
    return next(p["name"] for p in projects if p["mutable"])


def write_script(page, csrf, project, module, source):
    """Create or replace a project-library module (`a.b` -> a/b/code.py)."""
    enc = urllib.parse.quote(LIBRARY + module.replace(".", "/"), safe="")
    url = f"api/scripts/content/{enc}?project={urllib.parse.quote(project)}"
    existing = api(page, "GET", url)
    hdrs = {"If-Match": existing["etag"]} if existing["status"] == 200 and existing["etag"] else None
    out = api(page, "POST", url, {"source": source}, csrf, hdrs)
    if out["status"] != 200:
        raise RuntimeError(f"writing {module}: HTTP {out['status']} {out['text'][:200]}")


def delete_script(page, csrf, project, module):
    """Delete a library module if it exists (a delete needs the current ETag as If-Match)."""
    enc = urllib.parse.quote(LIBRARY + module.replace(".", "/"), safe="")
    url = f"api/scripts/content/{enc}?project={urllib.parse.quote(project)}"
    existing = api(page, "GET", url)
    if existing["status"] == 200 and existing["etag"]:
        out = api(page, "DELETE", url, None, csrf, {"If-Match": existing["etag"]})
        if out["status"] != 200:
            raise RuntimeError(f"deleting {module}: HTTP {out['status']} {out['text'][:200]}")


def docker(*args, timeout=60):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def b64(text):
    return base64.b64encode(text.encode()).decode()


def gateway_exec(page, project, csrf, source, timeout_ms=30000):
    """Run `source` on the gateway over the exec socket, outside the page's own client. Returns stdout."""
    return page.evaluate(
        """async ([project, csrf, source, ms]) => {
             const url = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/system/scriptide';
             return await new Promise((resolve) => {
               const ws = new WebSocket(url); let out = '';
               const t = setTimeout(() => { try { ws.close(); } catch (e) {} resolve(out + '[timeout]'); }, ms);
               ws.onopen = () => ws.send(JSON.stringify({ch: 'exec', msg: {action: 'run', project, source, csrfToken: csrf}}));
               ws.onmessage = (ev) => { const m = JSON.parse(ev.data); if (m.ch !== 'exec') return;
                 if (m.msg.event === 'output') out += m.msg.text;
                 if (m.msg.event === 'finished' || m.msg.error) { clearTimeout(t); ws.close();
                   resolve(out + (m.msg.error ? '[error ' + m.msg.error + ']' : '')); } };
             });
           }""", [project, csrf, source, timeout_ms])


def psql(sql):
    """Run SQL on the rig's throwaway Postgres (named from the gateway container). Returns stdout."""
    pg = CONTAINER.replace("rig-", "qb-postgres-", 1)
    r = docker("exec", pg, "psql", "-U", "qb", "-d", "qbtest", "-At", "-c", sql)
    if r.returncode != 0:
        raise RuntimeError(r.stderr)
    return r.stdout.strip()
