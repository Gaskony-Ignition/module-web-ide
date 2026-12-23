"""Shared helpers for the script-library and editor live suites (validate_editor_*.py).

Everything goes through the real gateway: pages are driven in headless Chromium, the saved
bytes are read off the container's disk with `docker exec`, and the scratch projects the
inheritance checks need are written into the gateway's projects folder and picked up with
`system.project.requestScan()` run in the IDE's own console.
"""
import json
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gateway_session import CONFIG, GATEWAY_URL, login  # noqa: E402

SPA = CONFIG.get("spa_path", "/data/scriptide/")
SOCKET = CONFIG.get("socket_path", "/system/scriptide")
CONTAINER = CONFIG.get("container_name", "ignition-module-testing")
PROJECTS_DIR = "/usr/local/bin/ignition/data/projects"
PROJECT = "Template"
PARENT = "EdParent"
CHILD = "EdChild"
LIB = "ignition/script-python/"

results = []


def record(name, ok, detail=""):
    results.append((name, bool(ok), detail))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {detail}", flush=True)


def finish(label):
    failed = [n for n, ok, _ in results if not ok]
    print()
    if failed:
        print(f"{label}: FAIL ({len(failed)} of {len(results)}: {'; '.join(failed)})")
        return 1
    print(f"{label}: PASS ({len(results)} checks)")
    return 0


def sh(cmd, check=False):
    """Run a shell command inside the gateway container, return (rc, stdout)."""
    r = subprocess.run(["docker", "exec", CONTAINER, "sh", "-c", cmd],
                       capture_output=True, text=True, timeout=60)
    if check and r.returncode != 0:
        raise RuntimeError(f"docker exec failed: {cmd}: {r.stderr}")
    return r.returncode, r.stdout


def disk_path(project, lib_path, name="code.py"):
    return f"{PROJECTS_DIR}/{project}/{LIB}{lib_path}/{name}"


def read_disk(project, lib_path, name="code.py"):
    rc, out = sh(f"cat {disk_path(project, lib_path, name)}")
    return out if rc == 0 else None


def disk_exists(project, lib_path):
    rc, _ = sh(f"test -f {disk_path(project, lib_path)}")
    return rc == 0


def enc(path):
    return urllib.parse.quote(path, safe="")


_FETCH = """async ([method, url, body, headers]) => {
  const s = await (await fetch('%ssession_PLACEHOLDER', {credentials: 'include'})).json();
  const h = Object.assign({'X-CSRF-Token': s.csrfToken}, headers || {});
  if (body !== null) h['Content-Type'] = 'application/json';
  const r = await fetch(url, {method, credentials: 'include', headers: h,
                              body: body === null ? undefined : JSON.stringify(body)});
  const text = await r.text();
  let json = null; try { json = JSON.parse(text); } catch (e) {}
  return {status: r.status, etag: r.headers.get('ETag'), text, json};
}""".replace("%ssession_PLACEHOLDER", SPA + "api/auth/session")


def api(page, method, route, body=None, headers=None):
    """Call a Web IDE REST route from the signed-in page. route is relative to the SPA."""
    return page.evaluate(_FETCH, [method, SPA + route, body, headers])


def script_route(path, project, extra=""):
    return f"api/scripts/content/{enc(path)}?project={project}{extra}"


def write_script(page, project, path, source):
    cur = api(page, "GET", script_route(path, project))
    hdr = {"If-Match": cur["etag"]} if cur["status"] == 200 and cur["etag"] else None
    r = api(page, "POST", script_route(path, project), {"source": source}, hdr)
    assert r["status"] == 200, f"write {path}: {r['status']} {r['text'][:200]}"
    return r


def delete_script(page, project, path):
    cur = api(page, "GET", script_route(path, project))
    if cur["status"] != 200:
        return
    api(page, "DELETE", script_route(path, project), None, {"If-Match": cur["etag"]})


def run_jython(page, source, project=PROJECT, timeout=60000):
    """Run Jython in the gateway through the IDE's exec channel; returns (ok, output)."""
    csrf = api(page, "GET", "api/auth/session")["json"]["csrfToken"]
    out = page.evaluate(
        """async ([src, csrf, project, socket, timeout]) => new Promise(res => {
          const ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + socket);
          let out = ''; const t = setTimeout(() => res({ok: false, why: 'timeout ' + out}), timeout);
          ws.onopen = () => ws.send(JSON.stringify({ch: 'exec', msg: {action: 'run', project, csrfToken: csrf, source: src}}));
          ws.onmessage = e => { const f = JSON.parse(e.data); if (f.ch !== 'exec') return; const m = f.msg || {};
            if (m.error) { clearTimeout(t); res({ok: false, why: JSON.stringify(m.error).slice(-400)}); }
            if (m.event === 'output') out += (m.text || '');
            if (m.event === 'finished') { clearTimeout(t); try { ws.close(); } catch (x) {} res({ok: !!m.ok, why: out}); } };
        })""", [source, csrf, project, SOCKET, timeout])
    return out["ok"], out["why"]


def ensure_scratch_projects(page):
    """EdParent (inheritable) and EdChild (inherits it): the override and compare checks need a parent.

    Written straight into the projects folder, then picked up with a project scan; a rig that
    already has them is left alone.
    """
    names = [p["name"] for p in api(page, "GET", "api/projects")["json"]["projects"]]
    if PARENT in names and CHILD in names:
        return
    sh(f"mkdir -p {PROJECTS_DIR}/{PARENT} {PROJECTS_DIR}/{CHILD}", check=True)
    sh(f"printf '%s' '{json.dumps({'title': PARENT, 'description': 'live suite parent', 'enabled': True, 'inheritable': True})}' > {PROJECTS_DIR}/{PARENT}/project.json", check=True)
    sh(f"printf '%s' '{json.dumps({'title': CHILD, 'description': 'live suite child', 'parent': PARENT, 'enabled': True, 'inheritable': False})}' > {PROJECTS_DIR}/{CHILD}/project.json", check=True)
    ok, why = run_jython(page, "system.project.requestScan()\n")
    assert ok, f"project scan failed: {why}"
    for _ in range(30):
        names = [p["name"] for p in api(page, "GET", "api/projects")["json"]["projects"]]
        if PARENT in names and CHILD in names:
            return
        time.sleep(2)
    raise RuntimeError(f"scratch projects never appeared: {names}")


def open_ide(page, project=PROJECT):
    """Open the IDE page on `project` with a fresh layout and no stored drafts."""
    page.goto(GATEWAY_URL + SPA, wait_until="load", timeout=30000)
    page.evaluate("() => { try { localStorage.clear(); sessionStorage.clear(); } catch (e) {} }")
    page.reload(wait_until="load")
    page.wait_for_selector("text=Language server connected", timeout=30000)
    select_project(page, project)


def select_project(page, project):
    sel = page.locator("select").filter(has=page.locator(f"option[value='{project}']")).first
    sel.select_option(project)
    page.wait_for_timeout(800)


# ---------------------------------------------------------------------------
# Break checks. `SI_BREAK=<name>[,<name>]` (or `all`) corrupts the EXPECTED side of the named
# checks, so a check that does not compare the real result against something real keeps
# passing and gives itself away. Used only to prove each check can fail.
import os  # noqa: E402

_BREAK = {b for b in os.environ.get("SI_BREAK", "").split(",") if b}


def broken(name):
    return "all" in _BREAK or name in _BREAK


def expect(name, actual, expected, detail=""):
    if broken(name):
        expected = ("BROKEN-EXPECTATION", expected)
    ok = actual == expected
    shown = repr(actual)[:140]
    record(name, ok, detail or shown)
    return ok


def expect_in(name, needle, haystack, detail=""):
    if broken(name):
        needle = needle + "\u0000-broken"
    ok = needle in haystack
    record(name, ok, detail or f"{needle!r} in {haystack[:140]!r}")
    return ok


def new_page(p, width=1366, height=640):
    browser = p.chromium.launch()
    ctx = browser.new_context(viewport={"width": width, "height": height}, accept_downloads=True)
    page = ctx.new_page()
    return browser, ctx, page


def wait_for(fn, what, timeout=15.0, step=0.1):
    """Poll until `fn()` is truthy; raises with `what` if it never is. Waits for a real state, never papers over one."""
    end = time.time() + timeout
    while time.time() < end:
        value = fn()
        if value:
            return value
        time.sleep(step)
    raise AssertionError(f"timed out waiting for {what}")


_WIRE_JS = """
(() => {
  if (window.__wire) return;
  window.__wire = [];
  const Native = window.WebSocket;
  window.WebSocket = function (...args) {
    const ws = new Native(...args);
    ws.addEventListener('message', (e) => { if (typeof e.data === 'string') window.__wire.push(['in', e.data]); });
    const send = ws.send.bind(ws);
    ws.send = (data) => { if (typeof data === 'string') window.__wire.push(['out', data]); return send(data); };
    return ws;
  };
  window.WebSocket.prototype = Native.prototype;
  for (const k of ['CONNECTING', 'OPEN', 'CLOSING', 'CLOSED']) window.WebSocket[k] = Native[k];
})();
"""


class Wire:
    """Every frame the page's own WebSockets send and receive, parsed, in order.

    Recorded inside the page by wrapping WebSocket, not through Playwright's frame events:
    those were seen to drop a reply the UI had plainly received.
    """

    def __init__(self, context_or_page):
        self.frames = []
        self.bad = []
        self._pages = []
        context_or_page.add_init_script(_WIRE_JS)
        self._page = context_or_page if hasattr(context_or_page, "evaluate") else None

    def attach(self, page):
        self._page = page

    def _sync(self):
        try:
            batch = self._page.evaluate("() => (window.__wire || []).splice(0)")
        except Exception:  # mid-navigation: the next call picks the frames up
            return
        for direction, data in batch:
            try:
                self.frames.append((direction, json.loads(data)))
            except (TypeError, ValueError) as e:
                self.bad.append((direction, repr(e), str(data)[:300]))

    def mark(self):
        self._sync()
        return len(self.frames)

    def tail(self, n=14):
        """One short line per recent frame, for the log when a check times out."""
        self._sync()
        lines = []
        for direction, f in self.frames[-n:]:
            msg = f.get("msg") or {}
            what = msg.get("method") if isinstance(msg, dict) else None
            if isinstance(msg, dict) and what == "textDocument/publishDiagnostics":
                what += f" n={len(msg['params']['diagnostics'])}"
            lines.append(f"{direction} {f.get('ch')} {what or 'reply ' + str(msg.get('id') if isinstance(msg, dict) else '')}")
        return "\n".join(lines)

    def sent(self, since, ch, method=None):
        self._sync()
        out = []
        for direction, f in self.frames[since:]:
            if direction != "out" or f.get("ch") != ch:
                continue
            msg = f.get("msg") or {}
            if method is None or msg.get("method") == method:
                out.append(f)
        return out

    def received(self, since, ch):
        self._sync()
        return [f for d, f in self.frames[since:] if d == "in" and f.get("ch") == ch]

    def lsp_reply(self, since, method, timeout=10.0):
        """(request, reply) for the first LSP request of `method` sent since `since`."""
        def find():
            reqs = self.sent(since, "lsp", method)
            if not reqs:
                return None
            rid = reqs[0]["msg"].get("id")
            for f in self.received(since, "lsp"):
                if f["msg"].get("id") == rid and "method" not in f["msg"]:
                    return reqs[0], f["msg"]
            return None
        return wait_for(find, f"lsp reply to {method}", timeout)


_LSP_DRIVER = """
async ([path, project, frames]) => {
  const url = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + path;
  return await new Promise((resolve) => {
    const ws = new WebSocket(url);
    const replies = {}; const notifications = []; let next = 0;
    const done = () => { try { ws.close(); } catch (e) {} resolve({replies, notifications}); };
    const timer = setTimeout(done, 40000);
    const pump = () => {
      while (next < frames.length) {
        const frame = frames[next++];
        ws.send(JSON.stringify({ch: 'lsp', project: project, msg: frame}));
        if (frame.id !== undefined) return;
      }
      clearTimeout(timer); setTimeout(done, 1500);
    };
    ws.onopen = pump;
    ws.onmessage = (ev) => {
      const outer = JSON.parse(ev.data);
      if (outer.ch !== 'lsp') return;
      const msg = outer.msg;
      if (msg.id !== undefined) { replies[msg.id] = msg; pump(); }
      else if (msg.method) { notifications.push(msg); }
    };
    ws.onerror = () => { clearTimeout(timer); resolve({error: 'socket error'}); };
  });
}
"""


def lsp_session(page, frames, project=PROJECT):
    """Send LSP frames over a fresh /system/scriptide socket; returns {replies, notifications}."""
    out = page.evaluate(_LSP_DRIVER, [SOCKET, project, frames])
    assert not out.get("error"), out
    return out


def commit_project_in_container(project):
    """Make the project folder on the gateway a git repository with its current files committed.

    The gateway image has no git, so the repository is built here from a copy of the folder and
    its .git streamed back in. The gateway's own JGit then reads it, as it would a real one.
    """
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "repo"
        work.mkdir()
        pull = subprocess.run(["docker", "exec", CONTAINER, "tar", "cf", "-", "-C", f"{PROJECTS_DIR}/{project}", "."],
                              capture_output=True, check=True)
        # --no-same-owner: run as root, tar would keep the gateway user's uid on the files, and git then
        # refuses the repository ("dubious ownership", exit 128) because it is not ours.
        subprocess.run(["tar", "xf", "-", "--no-same-owner", "-C", str(work)], input=pull.stdout, check=True)
        for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                    ["git", "-c", "user.name=live", "-c", "user.email=live@example.invalid",
                     "commit", "-q", "-m", "baseline"]):
            done = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
            if done.returncode != 0:
                raise RuntimeError(f"{' '.join(cmd[:3])} failed ({done.returncode}): {done.stderr.strip()[:300]}")
        push = subprocess.run(["tar", "cf", "-", "-C", str(work), ".git"], capture_output=True, check=True)
        subprocess.run(["docker", "exec", "-i", CONTAINER, "tar", "xf", "-", "-C", f"{PROJECTS_DIR}/{project}"],
                       input=push.stdout, check=True)


def doc_menu(page, item):
    """Open the toolbar's "…" document menu and choose `item` (History, Organise imports,
    Compare with parent, Rename). Those four left the toolbar in 2.1.0."""
    page.get_by_role("button", name="Document actions").click()
    page.get_by_role("menuitem", name=item, exact=True).click()
