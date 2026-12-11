#!/usr/bin/env python3
"""Live validation of the Web Dev view: endpoints, methods, settings and the served text file.

Each check drives the real page and then looks where the result lands: the endpoint's files
under the project on the gateway (`docker exec`), and what the gateway's own Web Dev module
serves at /system/webdev/<project>/<endpoint> to a plain unauthenticated HTTP client. A
REST route is covered by the UI action that calls it, with the response body asserted.

Fixtures: endpoints `wd_validate` (made through the UI) and `wd_text` (a text resource
written to disk and scanned in, because the IDE has no action that creates one). Both are
removed first and at the end.

Usage:
    SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright \
      scripts/testing/.venv/bin/python scripts/testing/validate_web_dev.py
Needs DOCKER_HOST pointing at the rig host (docs/TESTING.md, Rig setup).
"""
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from wb_common import (PROJECT, PROJECTS_DIR, call, disk_exists, disk_json, disk_read,  # noqa: E402
                       finish, login, open_ide, record, run_script, session_csrf, sh, GATEWAY_URL)
from playwright.sync_api import sync_playwright  # noqa: E402

WD_DIR = f"{PROJECTS_DIR}/{PROJECT}/com.inductiveautomation.webdev/resources"
MODULE = "com.inductiveautomation.webdev/resources"
EP = "wd_validate"
TEXT_EP = "wd_text"
GET_BODY = "def doGet(request, session):\n\treturn {'json': {'who': 'web-dev-validate'}}"
POST_BODY = "def doPost(request, session):\n\treturn {'json': {'verb': 'post-validate'}}"


def enc(path):
    return urllib.parse.quote(path, safe="")


def served(endpoint, method="GET", data=None):
    """What the gateway's Web Dev module answers right now: (status, content-type, body)."""
    req = urllib.request.Request(f"{GATEWAY_URL}/system/webdev/{PROJECT}/{endpoint}", method=method,
                                 data=data)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.headers.get("Content-Type", ""), r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", ""), e.read().decode()[:200]


def tree(page):
    return {s["path"]: s for s in call(page, f"api/scripts?project={PROJECT}")["json"]["scripts"]}


def clear_fixtures(page, csrf):
    for name in (EP, TEXT_EP):
        entry = tree(page).get(f"{MODULE}/{name}")
        if entry:
            call(page, f"api/scripts/content/{enc(entry['path'])}?project={PROJECT}", "DELETE", None, csrf,
                 {"If-Match": entry["signature"]})


def pick_project(page):
    page.locator("select:has(option[value='Template'])").first.select_option(PROJECT)
    page.wait_for_timeout(800)


def open_web_dev(page):
    page.get_by_role("button", name="Web Dev", exact=True).click()
    page.locator("nav[aria-label='Web Dev']").wait_for(timeout=10000)


def endpoint_row(page, name):
    return page.locator("nav[aria-label='Web Dev'] .file-tree-package", has_text=name).first


def expand(page, name):
    row = endpoint_row(page, name)
    row.wait_for(timeout=10000)
    if row.get_attribute("aria-expanded") != "true":
        row.click()


def type_script(page, text):
    editor = page.locator(".cm-content:visible").first
    editor.click()
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    page.keyboard.type(text)


def save_script(page):
    btn = page.get_by_role("button", name="Save script", exact=True)
    btn.click()
    page.wait_for_function(
        "() => { const b = [...document.querySelectorAll('button')].find(x => x.textContent.trim() === 'Save script');"
        " return b && b.disabled; }", timeout=15000)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context(viewport={"width": 1600, "height": 1000}).new_page()
        login(page)
        open_ide(page)
        csrf = session_csrf(page)
        print(f"Validating Web Dev on {GATEWAY_URL}")
        try:
            clear_fixtures(page, csrf)
            run(page, csrf)
        finally:
            try:
                clear_fixtures(page, csrf)
            finally:
                browser.close()
    return finish("web-dev")


def run(page, csrf):
    open_ide(page)
    pick_project(page)
    open_web_dev(page)

    # ---- New Web Dev endpoint ---------------------------------------------
    page.get_by_role("button", name="New Web Dev endpoint").click()
    dialog = page.get_by_role("dialog")
    dialog.locator("input").first.fill(EP)
    with page.expect_response(lambda r: r.request.method == "POST" and "/api/scripts/content/" in r.url) as made:
        dialog.get_by_role("button", name="Create").click()
    page.wait_for_selector(".cm-content", timeout=15000)
    base = f"{WD_DIR}/{EP}"
    meta = disk_json(f"{base}/resource.json") or {}
    record("Web Dev tree: New endpoint creates the resource on the gateway with a doGet.py stub",
           made.value.status == 200 and meta.get("files") == ["doGet.py"]
           and "def doGet(request, session)" in (disk_read(f"{base}/doGet.py") or ""),
           f"status {made.value.status}, files {meta.get('files')}")
    record("Web Dev tree: the new endpoint is listed and its doGet opens in the editor",
           endpoint_row(page, EP).is_visible() and page.locator(".tab-strip, [role=tablist]").count() >= 1)

    # ---- edit the method's script -----------------------------------------
    type_script(page, GET_BODY)
    save_script(page)
    on_disk = disk_read(f"{base}/doGet.py") or ""
    record("Web Dev tree: editing doGet and saving puts the new body on the gateway",
           "web-dev-validate" in on_disk and "def doGet(request, session):" in on_disk, repr(on_disk))

    # ---- add a method ---------------------------------------------------------
    expand(page, EP)
    page.get_by_title(f"Add doPost to {EP}").click()
    page.wait_for_timeout(1500)
    record("Web Dev tree: Add doPost writes doPost.py with the handler stub and lists it in the endpoint",
           disk_exists(f"{base}/doPost.py")
           and "def doPost(request, session)" in (disk_read(f"{base}/doPost.py") or "")
           and "doPost.py" in (disk_json(f"{base}/resource.json") or {}).get("files", []))
    type_script(page, POST_BODY)
    save_script(page)
    record("Web Dev tree: the added method's script can be edited and saved",
           "post-validate" in (disk_read(f"{base}/doPost.py") or ""))

    # ---- endpoint settings dialog; the served response is the proof ---------------
    before = served(EP)
    page.get_by_label(f"Settings for {EP}").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_text("Loading").wait_for(state="detached", timeout=10000)
    enabled = dialog.get_by_label("Enabled")
    auth = dialog.get_by_label("Require authentication")
    record("Endpoint settings: a method that was never configured shows the Designer defaults (off)",
           not enabled.is_checked() and not auth.is_checked())
    enabled.check()
    auth.uncheck()
    with page.expect_response(lambda r: r.request.method == "POST" and "/api/webdev/config/" in r.url) as posted:
        dialog.get_by_role("button", name="Save doGet").click()
    dialog.get_by_text("Saved doGet.").wait_for(timeout=10000)
    cfg = disk_json(f"{base}/config.json") or {}
    record("POST /api/webdev/config/:path: Save doGet writes config.json with enabled true and auth off",
           posted.value.status == 200 and cfg.get("doGet", {}).get("enabled") is True
           and cfg.get("doGet", {}).get("require-auth") is False, json.dumps(cfg)[:240])
    # Same dialog, other verb: POST needs its own settings.
    dialog.get_by_label("HTTP method").select_option("doPost")
    dialog.get_by_text("Loading").wait_for(state="detached", timeout=10000)
    dialog.get_by_label("Enabled").check()
    dialog.get_by_label("Require authentication").uncheck()
    dialog.get_by_role("button", name="Save doPost").click()
    dialog.get_by_text("Saved doPost.").wait_for(timeout=10000)
    dialog.get_by_role("button", name="Close").click()
    after = served(EP)
    after_post = served(EP, "POST", b"{}")
    record("Endpoint settings: before saving, the gateway cannot serve the endpoint (no config)",
           before[0] != 200, f"status {before[0]}")
    record("Endpoint settings: after saving, GET returns what the edited doGet script returns",
           after[0] == 200 and json.loads(after[2]) == {"who": "web-dev-validate"}, f"{after[0]} {after[2][:100]}")
    record("Endpoint settings: after saving doPost, POST returns what the edited doPost script returns",
           after_post[0] == 200 and json.loads(after_post[2]) == {"verb": "post-validate"},
           f"{after_post[0]} {after_post[2][:100]}")

    # GET of the config route, fired by reopening the dialog
    page.get_by_label(f"Settings for {EP}").click()
    with page.expect_response(lambda r: r.request.method == "GET" and "/api/webdev/config/" in r.url) as got:
        page.get_by_role("dialog").get_by_label("HTTP method").select_option("doPost")
    cfg_resp = got.value.json()
    page.get_by_role("dialog").get_by_role("button", name="Close").click()
    record("GET /api/webdev/config/:path: returns the saved per-method settings and a signature",
           got.value.status == 200 and cfg_resp["config"]["doGet"]["enabled"] is True
           and cfg_resp["config"]["doPost"]["require-auth"] is False and cfg_resp.get("signature"),
           json.dumps(cfg_resp)[:200])

    # ---- delete an endpoint ------------------------------------------------------
    page.get_by_label(f"Delete {EP}").click()
    dialog = page.get_by_role("alertdialog")
    dialog.get_by_role("button", name="Cancel").click()
    record("Web Dev tree: Cancel on the delete dialog leaves the endpoint in place",
           disk_exists(base) and served(EP)[0] == 200)
    page.get_by_label(f"Delete {EP}").click()
    page.get_by_role("alertdialog").get_by_role("button", name="Delete", exact=True).click()
    page.wait_for_timeout(1500)
    record("Web Dev tree: confirming the delete removes the endpoint from the gateway and stops it being served",
           not disk_exists(base) and served(EP)[0] != 200 and endpoint_row(page, EP).count() == 0,
           f"served {served(EP)[0]}")

    # ---- the served text file --------------------------------------------------------
    text_base = f"{WD_DIR}/{TEXT_EP}"
    cfg_text = {"resource-type": "text-resource", "content-type": "text/html",
                "text": "<p>old text</p>",
                "doGet": {"enabled": True, "require-auth": False, "require-https": False,
                          "required-roles": "", "user-source": "", "max-retry-attempts": 3}}
    sh(f"mkdir -p {text_base} && cat > {text_base}/resource.json <<'EOF'\n"
       + json.dumps({"scope": "A", "version": 1, "restricted": False, "overridable": True,
                     "files": ["config.json"], "attributes": {}}) + "\nEOF\n"
       + f"cat > {text_base}/config.json <<'EOF'\n{json.dumps(cfg_text)}\nEOF", check=True)
    run_script(page, csrf, "system.project.requestScan()")
    page.wait_for_timeout(4000)
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar")
    pick_project(page)
    open_web_dev(page)
    expand(page, TEXT_EP)
    page.locator("nav[aria-label='Web Dev'] .file-tree-item", has_text=f"{TEXT_EP}.html").click()
    page.wait_for_selector(".cm-content", timeout=15000)
    opened = page.locator(".cm-content:visible").first.inner_text()
    record("Web Dev tree: a text endpoint lists the file it serves, and it opens with the stored text",
           "old text" in opened, opened[:60])
    type_script(page, "edited by the suite")
    save_script(page)
    cfg_after = disk_json(f"{text_base}/config.json") or {}
    record("Web Dev tree: saving the served text file rewrites config.json's text and keeps the content type",
           cfg_after.get("text") == "edited by the suite" and cfg_after.get("content-type") == "text/html"
           and cfg_after.get("resource-type") == "text-resource", json.dumps(cfg_after)[:200])
    status, ctype, body = served(TEXT_EP)
    record("Web Dev tree: the gateway serves the edited text with its MIME type",
           status == 200 and body == "edited by the suite" and ctype.startswith("text/html"),
           f"{status} {ctype} {body[:60]}")


if __name__ == "__main__":
    sys.exit(main())
