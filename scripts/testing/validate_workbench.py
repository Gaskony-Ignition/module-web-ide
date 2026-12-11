#!/usr/bin/env python3
"""Live validation of the workbench shell: layout, activity bar, Problems, Query Browser runs,
import and export of resource zips, and the Gateway Home tile behind a real pop-up blocker.

Every check drives the real page. What a click did is read where it landed: the element's size
or visibility in the layout, the rows the database returned, the query history on the gateway,
the files inside the downloaded zip, the script files on the gateway (`docker exec`).

Fixtures: library scripts `wbx/alpha`, `wbx/beta` and `wbx/bad` in the Template project, created
over the module's REST route and removed first and at the end.

Usage:
    SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright \
      scripts/testing/.venv/bin/python scripts/testing/validate_workbench.py
Needs DOCKER_HOST pointing at the rig host (docs/TESTING.md, Rig setup).
"""
import io
import json
import sys
import time
import urllib.parse
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from wb_common import (PROJECT, PROJECTS_DIR, call, disk_exists, disk_read, finish, login,  # noqa: E402
                       open_ide, record, run_script, session_csrf, sh, GATEWAY_URL, SPA_PATH)
from playwright.sync_api import sync_playwright  # noqa: E402

SCRIPTS = f"{PROJECTS_DIR}/{PROJECT}/ignition/script-python"
PKG = "wbx"
ALPHA = "def alpha():\n\treturn 'A'"
BETA = "def beta():\n\treturn 'B'"
BAD = "import system\n\ndef broken(:\n\tpass"
DATASOURCE = "Postgres_Test"
COPY_HOOK = """() => {
  window.__copied = null;
  const real = document.execCommand.bind(document);
  document.execCommand = (cmd, ...rest) => {
    if (cmd === 'copy' && document.activeElement && 'value' in document.activeElement) {
      window.__copied = document.activeElement.value;
    }
    return real(cmd, ...rest);
  };
}"""


def enc(path):
    return urllib.parse.quote(path, safe="")


def tree(page):
    return {s["path"]: s for s in call(page, f"api/scripts?project={PROJECT}")["json"]["scripts"]}


def script_path(name):
    return f"ignition/script-python/{PKG}/{name}"


def clear_fixtures(page, csrf):
    for _ in range(2):
        for path, entry in tree(page).items():
            if path.startswith(f"ignition/script-python/{PKG}"):
                call(page, f"api/scripts/content/{enc(path)}?project={PROJECT}", "DELETE", None, csrf,
                     {"If-Match": entry["signature"]})


def make_script(page, csrf, name, source):
    r = call(page, f"api/scripts/content/{enc(script_path(name))}?project={PROJECT}", "POST",
             {"source": source}, csrf)
    assert r["status"] == 200, r


def pick_project(page):
    page.locator("select:has(option[value='Template'])").first.select_option(PROJECT)
    page.wait_for_timeout(800)


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000}, accept_downloads=True)
        page = ctx.new_page()
        login(page)
        open_ide(page)
        csrf = session_csrf(page)
        print(f"Validating the workbench on {GATEWAY_URL}")
        try:
            clear_fixtures(page, csrf)
            layout_and_activity_bar(page)
            query_browser(page, csrf)
            transfer(page, csrf)
            problems(page, csrf)
        finally:
            try:
                clear_fixtures(page, csrf)
            finally:
                browser.close()
        home_tile_real_blocker(p)
    return finish("workbench")


# ==================== layout and activity bar ====================

def box_of(page, selector):
    return page.locator(selector).first.bounding_box()


def layout_and_activity_bar(page):
    open_ide(page)
    page.evaluate("() => localStorage.clear()")
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar")
    pick_project(page)

    # ---- primary side bar toggle -----------------------------------------
    toggle = page.get_by_role("button", name="Toggle primary side bar")
    shown = page.locator(".workspace-rail").count() == 1 and toggle.get_attribute("aria-pressed") == "true"
    toggle.click()
    page.wait_for_timeout(200)
    hidden = page.locator(".workspace-rail").count() == 0 and toggle.get_attribute("aria-pressed") == "false"
    toggle.click()
    page.wait_for_timeout(200)
    back = page.locator(".workspace-rail").count() == 1 and toggle.get_attribute("aria-pressed") == "true"
    record("Layout: the primary side bar toggle removes the side bar from the page and restores it",
           shown and hidden and back, f"shown {shown}, hidden {hidden}, back {back}")

    # ---- customise layout menu --------------------------------------------
    page.get_by_role("button", name="Customise layout").click()
    menu = page.get_by_role("menu")
    items = {i.inner_text().strip(): i for i in menu.get_by_role("menuitemcheckbox").all()}
    checked = {k.split(" (")[0]: i.get_attribute("aria-checked") for k, i in items.items()}
    record("Layout: the customise menu lists the three areas; side bar ticked, panel not yet",
           list(checked) == ["Primary side bar", "Panel", "Secondary side bar"]
           and checked["Primary side bar"] == "true" and checked["Panel"] == "false"
           and page.locator("section.panel").count() == 0, str(checked))
    menu.get_by_role("menuitemcheckbox", name="Panel").click()
    page.wait_for_selector("section.panel", timeout=5000)
    panel_up = menu.get_by_role("menuitemcheckbox", name="Panel").get_attribute("aria-checked") == "true"
    menu.get_by_role("menuitemcheckbox", name="Primary side bar").click()
    page.wait_for_timeout(200)
    rail_gone = page.locator(".workspace-rail").count() == 0
    record("Layout: ticking Panel opens the panel and unticking Primary side bar removes the side bar",
           panel_up and rail_gone
           and menu.get_by_role("menuitemcheckbox", name="Primary side bar").get_attribute("aria-checked") == "false",
           f"panel shown {panel_up}, rail gone {rail_gone}")
    menu.get_by_role("menuitem", name="Reset layout").click()
    page.wait_for_timeout(300)
    record("Layout: Reset layout brings the side bar back and closes the menu",
           page.locator(".workspace-rail").count() == 1 and page.get_by_role("menu").count() == 0)

    # ---- activity bar --------------------------------------------------------
    nq = page.get_by_role("button", name="Named Queries", exact=True)
    nq.click()
    page.wait_for_selector("nav[aria-label='Named Queries']", timeout=10000)
    rail_title = page.locator(".rail-title").inner_text()
    record("Activity bar: Named Queries shows the Named Queries tree in the side bar",
           nq.get_attribute("aria-pressed") == "true" and rail_title.strip().lower().startswith("named quer"),
           rail_title)
    web = page.get_by_role("button", name="Web Dev", exact=True)
    web.click()
    page.wait_for_selector("nav[aria-label='Web Dev']", timeout=10000)
    record("Activity bar: Web Dev shows the Web Dev tree and un-presses Named Queries",
           web.get_attribute("aria-pressed") == "true" and nq.get_attribute("aria-pressed") == "false"
           and page.locator("nav[aria-label='Named Queries']").count() == 0,
           page.locator(".rail-title").inner_text())
    page.get_by_role("button", name="Problems", exact=True).click()
    page.wait_for_selector("section.panel .problems", timeout=10000)
    probs = page.get_by_role("button", name="Problems", exact=True)
    record("Activity bar: Problems opens the Problems panel at the bottom",
           probs.get_attribute("aria-pressed") == "true"
           and page.get_by_role("tab", name="Problems").get_attribute("aria-selected") == "true")

    # ---- resize by dragging ----------------------------------------------------
    def drag(label, dx, dy):
        sep = page.get_by_role("separator", name=label)
        sep.wait_for(timeout=5000)
        before = int(sep.get_attribute("aria-valuenow"))
        bb = sep.bounding_box()
        x, y = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + dx / 2, y + dy / 2, steps=4)
        page.mouse.move(x + dx, y + dy, steps=4)
        page.mouse.up()
        page.wait_for_timeout(200)
        return before, int(sep.get_attribute("aria-valuenow"))

    rail_before = box_of(page, ".workspace-rail")["width"]
    b, a = drag("Resize the side bar", 80, 0)
    rail_after = box_of(page, ".workspace-rail")["width"]
    record("Resize: dragging the side bar divider right widens the side bar by the drag distance",
           a - b == 80 and abs((rail_after - rail_before) - 80) <= 2,
           f"aria {b}->{a}, rail {rail_before}->{rail_after}")

    panel_before = box_of(page, "section.panel")["height"]
    b, a = drag("Resize the panel", 0, -90)
    panel_after = box_of(page, "section.panel")["height"]
    record("Resize: dragging the panel divider up makes the panel taller by the drag distance",
           a - b == 90 and abs((panel_after - panel_before) - 90) <= 2,
           f"aria {b}->{a}, panel {panel_before}->{panel_after}")

    # the editors and outline dividers only exist with a split and a script open
    page.get_by_role("button", name="Script Console", exact=True).click()
    page.wait_for_selector(".console-editor .cm-content", timeout=10000)
    page.get_by_role("button", name="Query", exact=True).click()
    page.wait_for_selector(".qb-editor .cm-content", timeout=10000)
    page.locator(".workspace-pane .tab-strip-action").first.click()
    page.wait_for_function("() => document.querySelectorAll('.workspace-pane').length === 2", timeout=6000)
    left_before = box_of(page, ".workspace-pane")["width"]
    b, a = drag("Resize the editors", 100, 0)
    left_after = box_of(page, ".workspace-pane")["width"]
    record("Resize: dragging the editors divider right widens the left editor pane by the drag distance",
           a - b == 100 and abs((left_after - left_before) - 100) <= 2,
           f"aria {b}->{a}, pane {left_before}->{left_after}")

    make_open = page  # the outline needs a script tab; one is opened by the transfer section
    return make_open


# ==================== Query Browser: whole-buffer Run, Stop, history ====================

def qb_text(page, text):
    page.click(".qb-editor .cm-content")
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    if text:
        page.keyboard.type(text)


def query_browser(page, csrf):
    page.goto(GATEWAY_URL + SPA_PATH + "?view=query&project=Template", wait_until="load", timeout=30000)
    page.get_by_label("Datasource").select_option(DATASOURCE)
    page.wait_for_selector(".qb-editor .cm-content", timeout=15000)
    marker = f"wb{int(time.time())}"
    whole = f"SELECT 1 AS {marker}_a;\nSELECT 2 AS {marker}_b"

    # ---- Run, whole buffer --------------------------------------------------
    qb_text(page, whole)
    with page.expect_response(lambda r: r.request.method == "POST" and "/api/db-queries/run" in r.url) as ran:
        page.locator(".qb-toolbar button.primary").click()
    page.wait_for_selector(".qb-toolbar button.primary:not([disabled])", timeout=20000)
    body = ran.value.request.post_data_json
    results = ran.value.json()
    record("Query Browser: the Run button sends the whole buffer, both statements",
           body["sql"] == whole, repr(body["sql"]))
    cols = [c["name"].lower() for r in results["results"] for c in r.get("columns", [])]
    record("Query Browser: Run returns one result per statement from the real database",
           cols == [f"{marker}_a", f"{marker}_b"], str(cols))

    # ---- history dialog: open, search, reuse -----------------------------------
    qb_text(page, "")
    page.get_by_role("button", name="History").click()
    dlg = page.get_by_role("dialog", name="Query history")
    dlg.wait_for(timeout=10000)
    page.wait_for_selector(".qhist-run", timeout=10000)
    record("History dialog: opens and lists this suite's run",
           dlg.locator(".qhist-run", has_text=f"{marker}_a").count() >= 1)
    other = f"SELECT 3 AS {marker}_c"
    # a second, different run so the search has something to exclude
    dlg.get_by_role("button", name="Close", exact=True).first.click()
    qb_text(page, other)
    page.locator(".qb-toolbar button.primary").click()
    page.wait_for_selector(".qb-toolbar button.primary:not([disabled])", timeout=20000)
    page.get_by_role("button", name="History").click()
    dlg = page.get_by_role("dialog", name="Query history")
    page.wait_for_selector(".qhist-run", timeout=10000)
    dlg.get_by_label("Search the query history").fill(f"{marker}_a")
    page.wait_for_timeout(400)
    shown = dlg.locator(".qhist-run").all_inner_texts()
    record("History dialog: the search box narrows the list to matching SQL",
           len(shown) == 1 and f"{marker}_a" in shown[0], str(shown))
    dlg.locator(".qhist-run").first.click()
    detail = dlg.locator(".qhist-sql").inner_text()
    dlg.get_by_role("button", name="Load into editor").click()
    page.wait_for_timeout(300)
    record("History dialog: Load into editor puts the chosen run's SQL in the editor and closes the dialog",
           detail == whole and page.locator(".qb-editor .cm-content").inner_text().replace(" ", " ") .strip() ==
           whole and page.get_by_role("dialog", name="Query history").count() == 0,
           repr(page.locator(".qb-editor .cm-content").inner_text()[:80]))

    # ---- Stop: a query that is still running when Stop is clicked ----------------
    qb_text(page, "SELECT pg_sleep(30)")
    start = time.time()
    page.locator(".qb-toolbar button.primary").click()
    stop = page.get_by_role("button", name="Stop", exact=True)
    page.wait_for_function("() => [...document.querySelectorAll('.qb-toolbar button')].some("
                           "b => b.textContent.trim() === 'Stop' && !b.disabled)", timeout=10000)
    with page.expect_response(lambda r: "/api/db-queries/cancel" in r.url) as cancelled:
        stop.click()
    page.wait_for_selector(".qb-toolbar button.primary:not([disabled])", timeout=20000)
    took = time.time() - start
    active = call(page, "api/db-queries/history")
    err = page.locator(".qb-error").inner_text() if page.locator(".qb-error").count() else ""
    record("Query Browser: Stop cancels a 30 second query within a few seconds and the Run button is free again",
           took < 15 and cancelled.value.status == 200, f"{took:.1f}s, cancel {cancelled.value.status}")
    record("Query Browser: the stopped run shows 'stopped' and is recorded as failed in the history",
           "stop" in err.lower() and any(h.get("sql") == "SELECT pg_sleep(30)" and h.get("ok") is False
                                          for h in (active["json"] or {}).get("runs", [])),
           err[:100])


# ==================== Import / Export ====================

def open_library(page):
    """Show the Scripting view with the Project Library group open."""
    scripting = page.get_by_role("button", name="Scripting", exact=True)
    if scripting.get_attribute("aria-pressed") != "true":  # pressing the open view would collapse it
        scripting.click()
    head = page.locator(".file-tree-header", has_text="Project Library").first
    head.wait_for(timeout=10000)
    if head.get_attribute("aria-expanded") != "true":
        head.click()
    page.locator(".file-tree-package", has_text=PKG).first.wait_for(timeout=10000)


def package_menu(page, label, item):
    """Right-click a package or script row in the Scripting tree and choose a menu item."""
    open_library(page)
    row = page.locator(".file-tree-package", has_text=label).first
    row.click(button="right")
    page.get_by_role("menuitem", name=item).click()


def transfer(page, csrf):
    for name, src in (("alpha", ALPHA), ("beta", BETA)):
        make_script(page, csrf, name, src)
    open_ide(page)
    pick_project(page)

    # ---- Export ---------------------------------------------------------------
    with page.expect_download() as dl, \
            page.expect_response(lambda r: "/api/scripts/export" in r.url) as exp:
        package_menu(page, PKG, "Export 2 scripts…")
    download = dl.value
    path = download.path()
    data = Path(path).read_bytes()
    zf = zipfile.ZipFile(io.BytesIO(data))
    names = set(zf.namelist())
    wanted = {f"ignition/script-python/{PKG}/{n}/{f}" for n in ("alpha", "beta") for f in ("resource.json", "code.py")}
    record("Export: the downloaded zip holds project.json and both scripts' resource.json and code.py",
           "project.json" in names and wanted <= names, str(sorted(names))[:240])
    record("Export: each code.py in the zip is byte-identical to the file on the gateway",
           zf.read(f"ignition/script-python/{PKG}/alpha/code.py").decode() == disk_read(f"{SCRIPTS}/{PKG}/alpha/code.py")
           == ALPHA and zf.read(f"ignition/script-python/{PKG}/beta/code.py").decode() == BETA)
    record("GET /api/scripts/export: 200, a zip, named after the project",
           exp.value.status == 200 and "zip" in exp.value.headers.get("content-type", "")
           and download.suggested_filename.startswith(PROJECT) and download.suggested_filename.endswith(".zip"),
           f"{exp.value.status} {exp.value.headers.get('content-type')} {download.suggested_filename}")

    # ---- Import: inspect, choose, write, report ------------------------------------
    export_copy = Path(path).with_suffix(".zip.copy")
    export_copy.write_bytes(data)
    mixed = io.BytesIO()
    with zipfile.ZipFile(mixed, "w") as z:
        z.writestr("project.json", json.dumps({"title": "Imported", "enabled": True}))
        z.writestr(f"ignition/script-python/{PKG}/alpha/resource.json", zf.read(f"ignition/script-python/{PKG}/alpha/resource.json"))
        z.writestr(f"ignition/script-python/{PKG}/alpha/code.py", "def alpha():\n\treturn 'A-from-zip'")
        z.writestr("com.inductiveautomation.perspective/views/WbxView/resource.json",
                   json.dumps({"scope": "G", "version": 1, "files": ["view.json"], "attributes": {}}))
        z.writestr("com.inductiveautomation.perspective/views/WbxView/view.json", "{}")
    zpath = Path(path).parent / "wbx-mixed.zip"
    zpath.write_bytes(mixed.getvalue())

    # alpha exists on the gateway (so the dialog must say it replaces); beta is removed
    # first so a second archive can bring it back as new.
    open_library(page)
    with page.expect_response(lambda r: "/api/scripts/import/inspect" in r.url) as insp:
        page.locator(".file-tree-package", has_text=PKG).first.click(button="right")
        page.get_by_role("menuitem", name="Import…").click()
        page.set_input_files("input[aria-label='Choose a resource zip to import']", str(zpath))
    dlg = page.get_by_role("dialog", name="Import project resources")
    dlg.wait_for(timeout=10000)
    record("POST /api/scripts/import/inspect: answered 200 and the dialog it fills lists alpha as existing "
           "and importable, the view as not importable",
           insp.value.status == 200
           and dlg.locator(".import-row").count() == 1
           and dlg.locator(".import-row", has_text="wbx.alpha").locator(".is-replaces").count() == 1
           and "WbxView" in (dlg.locator("details").text_content() or ""))
    record("Import dialog: alpha is ticked and marked 'replaces', and the view sits under 'will not be imported'",
           dlg.locator(".import-row input").first.is_checked()
           and "will not be imported" in dlg.locator("details summary").inner_text())
    with page.expect_response(lambda r: r.request.method == "POST" and "/api/scripts/import?" in r.url) as imp:
        dlg.get_by_role("button", name="Import 1").click()
    dlg.locator(".import-report").wait_for(timeout=15000)
    record("Import: the report says alpha was replaced and the file on the gateway is the archive's version",
           disk_read(f"{SCRIPTS}/{PKG}/alpha/code.py") == "def alpha():\n\treturn 'A-from-zip'"
           and "1 written" in dlg.inner_text() and dlg.locator(".import-result.is-replaced").count() == 1,
           dlg.inner_text().replace("\n", " ")[:160])
    record("POST /api/scripts/import: 200 and the Perspective view was not written to the project",
           imp.value.status == 200
           and not disk_exists(f"{PROJECTS_DIR}/{PROJECT}/com.inductiveautomation.perspective/views/WbxView"))
    dlg.get_by_role("button", name="Close").click()

    # Import the earlier export after deleting beta: it comes back as a new resource.
    beta = tree(page)[script_path("beta")]
    call(page, f"api/scripts/content/{enc(script_path('beta'))}?project={PROJECT}", "DELETE", None, csrf,
         {"If-Match": beta["signature"]})
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar")
    pick_project(page)
    open_library(page)
    page.locator(".file-tree-package", has_text=PKG).first.click(button="right")
    page.get_by_role("menuitem", name="Import…").click()
    page.set_input_files("input[aria-label='Choose a resource zip to import']", str(export_copy))
    dlg = page.get_by_role("dialog", name="Import project resources")
    dlg.wait_for(timeout=10000)
    new_rows = dlg.locator(".import-row", has_text="wbx.beta").locator(".is-new").count()
    dlg.get_by_label("wbx.alpha").uncheck()
    dlg.get_by_role("button", name="Import 1").click()
    dlg.locator(".import-report").wait_for(timeout=15000)
    record("Import: a script missing from the project is marked new and comes back byte-identical; an unticked one is left alone",
           new_rows == 1 and disk_read(f"{SCRIPTS}/{PKG}/beta/code.py") == BETA
           and disk_read(f"{SCRIPTS}/{PKG}/alpha/code.py") == "def alpha():\n\treturn 'A-from-zip'")
    dlg.get_by_role("button", name="Close").click()


# ==================== Problems panel ====================

def problems(page, csrf):
    make_script(page, csrf, "bad", BAD)
    open_ide(page)
    pick_project(page)
    page.evaluate(COPY_HOOK)
    open_library(page)
    page.locator(".file-tree-package", has_text=PKG).first.click()
    page.locator(".file-tree-item", has_text="bad").first.click()
    page.wait_for_selector(".cm-content", timeout=15000)
    page.get_by_role("button", name="Problems", exact=True).click()
    page.wait_for_selector(".problems-row", timeout=20000)
    row = page.locator(".problems-row").first
    message = row.locator(".problems-message").inner_text()
    where = row.locator(".problems-where").inner_text()
    # open the problem: the caret moves to the reported line in the editor
    page.locator(".cm-content:visible").first.click()
    page.keyboard.press("Control+End")
    row.click()
    page.wait_for_timeout(500)
    line = int(where.split("·")[-1].strip().split(":")[0])
    record("Problems: the row names the file and the line of the syntax error in the open script",
           "bad" in where and line == 3, f"{message} | {where}")
    cursor_line = page.evaluate("""() => {
        const sel = window.getSelection();
        const line = sel && sel.anchorNode && (sel.anchorNode.nodeType === 1 ? sel.anchorNode : sel.anchorNode.parentElement).closest('.cm-line');
        if (!line) return null;
        return [...line.parentElement.children].indexOf(line) + 1; }""")
    record("Problems: opening a problem puts the editor caret on the reported line",
           cursor_line == line, f"caret line {cursor_line}, expected {line}")
    page.locator(".problems-copy").first.click()
    page.wait_for_timeout(300)
    copied = page.evaluate("() => window.__copied")
    record("Problems: Copy this message copies 'file:line:col message' for that problem",
           copied is not None and message in copied and copied.startswith("bad:") or
           (copied is not None and message in copied and where.split("·")[0].strip() in copied),
           str(copied))

    # ---- the outline divider, now that a script is open ----------------------------
    sep = page.get_by_role("separator", name="Resize the outline")
    if sep.count() == 0:
        page.get_by_role("button", name="Toggle secondary side bar").click()
        sep.wait_for(timeout=5000)
    before = int(sep.get_attribute("aria-valuenow"))
    outline_before = sep.evaluate("el => el.nextElementSibling.getBoundingClientRect().width")
    bb = sep.bounding_box()
    x, y = bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x - 30, y, steps=4)
    page.mouse.move(x - 60, y, steps=4)
    page.mouse.up()
    page.wait_for_timeout(200)
    after = int(sep.get_attribute("aria-valuenow"))
    outline_after = sep.evaluate("el => el.nextElementSibling.getBoundingClientRect().width")
    record("Resize: dragging the outline divider left widens the outline by the drag distance",
           after - before == 60 and abs((outline_after - outline_before) - 60) <= 2,
           f"aria {before}->{after}, outline {outline_before}->{outline_after}")

    # ---- Refresh runtime errors: a real warning in the gateway log ---------------------
    token = f"wbx-runtime-{int(time.time())}"
    run_script(page, csrf, f"system.util.getLogger('wbx.validate').warn('{token} in project {PROJECT}')")
    # the gateway log store takes a moment to index the line: wait until the route reports it
    for _ in range(30):
        got = call(page, f"api/runtime/errors?project={PROJECT}")["json"]["errors"]
        if any(token in e["message"] for e in got):
            break
        page.wait_for_timeout(500)
    with page.expect_response(lambda r: "/api/runtime/errors" in r.url) as errs:
        page.get_by_role("button", name="Refresh").click()
    body = errs.value.json()
    page.wait_for_selector(".problems-runtime-row", timeout=10000)
    shown = page.locator(".problems-runtime-row").all_inner_texts()
    record("Problems: Refresh reads the gateway log and shows the warning that was just logged",
           any(token in t for t in shown), str(shown)[:200])
    record("GET /api/runtime/errors: 200 with the warning grouped, level WARN, project in the message",
           errs.value.status == 200 and any(token in e["message"] and e["level"] == "WARN" for e in body["errors"]),
           json.dumps(body)[:240])
    page.evaluate("() => { window.__copied = null; }")
    page.locator(".problems-runtime-row", has_text=token).locator("xpath=following-sibling::button").click()
    page.wait_for_timeout(300)
    record("Problems: Copy on a gateway row copies the logger and message",
           (page.evaluate("() => window.__copied") or "").endswith(f"{token} in project {PROJECT}"),
           str(page.evaluate("() => window.__copied")))


# ==================== Gateway Home tile, real pop-up blocker ====================

def home_tile_real_blocker(p):
    """Chrome started WITHOUT Playwright's --disable-popup-blocking, so the browser's own
    blocker refuses a window.open that has no user gesture behind it. The launcher calls it
    at render time on /app/script-ide, so the blocker applies."""
    # channel="chromium" is Chrome's own headless mode, which has the pop-up blocker; the
    # headless shell Playwright uses by default has none, whatever flags it gets.
    browser = p.chromium.launch(channel="chromium", ignore_default_args=["--disable-popup-blocking"])
    try:
        ctx = browser.new_context(viewport={"width": 1600, "height": 1000})
        opened = []
        ctx.on("page", lambda pg: opened.append(pg))
        page = ctx.new_page()
        login(page)
        page.goto(GATEWAY_URL + "/app/script-ide", wait_until="load", timeout=30000)
        page.wait_for_timeout(3000)
        link = page.get_by_role("link", name="Open Web IDE")
        record("Home tile, real pop-up blocker: the browser blocks the tab, the Gateway tab stays and offers the link",
               len(opened) == 1 and "/app/script-ide" in page.url and link.count() == 1
               and link.get_attribute("href") == SPA_PATH,
               f"pages {len(ctx.pages)}, url {page.url}, links {link.count()}")
        # the same link, clicked by the user, is a gesture the blocker allows
        with ctx.expect_page() as new_page:
            link.click()
        new_page.value.wait_for_load_state("load")
        record("Home tile, real pop-up blocker: clicking the offered link opens the Web IDE",
               new_page.value.url.rstrip("/").endswith(SPA_PATH.rstrip("/")), new_page.value.url)
    finally:
        browser.close()


if __name__ == "__main__":
    sys.exit(main())
