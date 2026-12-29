#!/usr/bin/env python3
"""Live validation of the Named Queries view: tree, editor, rename and the /api/named-queries routes.

Every check drives the real page with Playwright and then reads where the result landed:
the resource.json and query.sql files on the gateway (`docker exec`), the REST listing, the
rows the query's own test run returns from the real Postgres_Test datasource. A REST route is
covered by the UI action that calls it: the check waits for that exact request and asserts
the response body.

Fixtures: queries under `NQ_V/` in the Template project, and one parent query in Other with
Template inheriting from it (project.json edited on disk, then a project scan). The suite
removes `NQ_V` from both projects first and again at the end, and puts both project.json
files back.

Usage:
    SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright \
      scripts/testing/.venv/bin/python scripts/testing/validate_named_queries.py
Needs DOCKER_HOST pointing at the rig host (docs/TESTING.md, Rig setup).

`SI_BREAK=<id>` skips the user action of one check (ids: query-retry, moved-save, moved-watch).
"""
import json
import os
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from wb_common import (PROJECT, PROJECTS_DIR, call, disk_exists, disk_json, disk_read,  # noqa: E402
                       finish, login, open_ide, record, run_script, session_csrf, sh, GATEWAY_URL)
from playwright.sync_api import sync_playwright  # noqa: E402

ROOT = "NQ_V"
NQ_DIR = f"{PROJECTS_DIR}/{PROJECT}/ignition/named-query"
OTHER_NQ_DIR = f"{PROJECTS_DIR}/Other/ignition/named-query"
PARENT = "Other"
DATASOURCE = "Postgres_Test"
_BREAK = {b for b in os.environ.get("SI_BREAK", "").split(",") if b}

# Answers the first settings write for NQ_V/Retry with a 500 in the page, so the gateway never gets it.
# Every other request, the retry included, goes through untouched.
REFUSE_JS = """() => {
  const nativeFetch = window.fetch.bind(window);
  window.__siRefused = 0;
  window.fetch = async (input, init) => {
    const url = decodeURIComponent(typeof input === 'string' ? input : input.url);
    if (!window.__siRefused && init?.method === 'POST' && url.includes('/api/named-queries/settings/')
        && url.includes('NQ_V/Retry')) {
      window.__siRefused += 1;
      return new Response(JSON.stringify({error: 'refused by the live suite'}),
                          {status: 500, headers: {'Content-Type': 'application/json'}});
    }
    return nativeFetch(input, init);
  };
}"""


def act(name):
    return not ("all" in _BREAK or name in _BREAK)


def enc(path):
    return urllib.parse.quote(path, safe="")


def listing(page, project=PROJECT):
    r = call(page, f"api/named-queries?project={project}")
    return {q["path"]: q for q in r["json"]["queries"]}


def clear_fixtures(page, csrf):
    """Delete NQ_V from both projects through the module's own REST route."""
    for project in (PROJECT, PARENT):
        for _ in range(3):
            entries = [q for q in listing(page, project).values()
                       if q["path"] == ROOT or q["path"].startswith(ROOT + "/")]
            # leaves first, so a folder goes after what is in it
            for q in sorted(entries, key=lambda e: -e["path"].count("/")):
                if q["origin"] == "inherited":
                    continue
                call(page, f"api/named-queries/content/{enc(q['path'])}?project={project}", "DELETE",
                     None, csrf, {"If-Match": q["signature"]})


def set_inheritance(page, csrf, on):
    other = {"title": "Other", "description": "stub for the live suites", "enabled": True,
             "inheritable": on}
    template = {"title": "Template", "description": "stub for the live suites", "enabled": True,
                "inheritable": False}
    if on:
        template["parent"] = PARENT
    for name, body in (("Other", other), ("Template", template)):
        sh(f"cat > {PROJECTS_DIR}/{name}/project.json <<'EOF'\n{json.dumps(body)}\nEOF", check=True)
    run_script(page, csrf, "system.project.requestScan()")
    page.wait_for_timeout(4000)


def pick_project(page, name):
    page.locator("select:has(option[value='Template'])").first.select_option(name)
    page.wait_for_timeout(800)


def open_nq_view(page):
    page.get_by_role("button", name="Named Queries", exact=True).click()
    header = page.locator("nav[aria-label='Named Queries'] .file-tree-header").first
    header.wait_for(timeout=10000)
    if header.get_attribute("aria-expanded") != "true":
        header.click()


def reveal(page, folder):
    """Expand every segment of a folder path in the Named Queries tree."""
    nav = page.locator("nav[aria-label='Named Queries']")
    for segment in [s for s in folder.split("/") if s]:
        row = nav.locator(".file-tree-package", has_text=segment).first
        row.wait_for(timeout=10000)
        if row.get_attribute("aria-expanded") != "true":
            row.click()


def sql_editor(page):
    return page.locator(".cm-content:visible").first


def set_sql(page, text):
    page.get_by_role("tab", name="Authoring").click()
    sql_editor(page).click()
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    page.keyboard.type(text)


def tree_item(page, leaf):
    return page.locator("nav[aria-label='Named Queries'] .file-tree-item", has_text=leaf).first


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1366, "height": 640})
        page = ctx.new_page()
        login(page)
        open_ide(page)
        csrf = session_csrf(page)
        print(f"Validating Named Queries on {GATEWAY_URL}")
        try:
            clear_fixtures(page, csrf)
            set_inheritance(page, csrf, False)
            run(page, csrf)
        finally:
            try:
                clear_fixtures(page, csrf)
                set_inheritance(page, csrf, False)
            finally:
                browser.close()
    return finish("named-queries")


def run(page, csrf):
    open_ide(page)
    pick_project(page, PROJECT)
    open_nq_view(page)

    # ---- New named query dialog --------------------------------------
    page.get_by_role("button", name="New named query").click()
    dialog = page.get_by_role("dialog")
    name_box = dialog.get_by_label("Name")
    name_box.fill("bad name")
    create_btn = dialog.get_by_role("button", name="Create")
    record("New named query: a name with a space is refused, Create stays disabled",
           create_btn.is_disabled() and dialog.get_by_role("alert").count() >= 1,
           dialog.get_by_role("alert").first.inner_text() if dialog.get_by_role("alert").count() else "no alert")
    name_box.fill(f"{ROOT}/Orders/Totals")
    with page.expect_response(lambda r: r.request.method == "POST"
                              and "/api/named-queries/content/" in r.url) as created:
        create_btn.click()
    base = f"{NQ_DIR}/{ROOT}/Orders/Totals"
    page.wait_for_selector(".nq-editor", timeout=15000)
    meta = disk_json(f"{base}/resource.json") or {}
    record("New named query: Create writes an empty query.sql and a resource.json of type Query",
           created.value.status == 200 and disk_read(f"{base}/query.sql") == ""
           and meta.get("attributes", {}).get("type") == "Query" and meta.get("version") == 2,
           f"status {created.value.status}, sql {disk_read(f'{base}/query.sql')!r}, type {meta.get('attributes', {}).get('type')}")
    record("New named query: the new query opens in the editor (Authoring tab selected)",
           page.get_by_role("tab", name="Authoring").get_attribute("aria-selected") == "true"
           and "Created" in page.inner_text("body"))

    # ---- editor: parameters ------------------------------------------
    set_sql(page, "SELECT :min_id + 1 AS n, :label AS label")
    add = page.get_by_role("button", name="Add parameter")
    add.click()
    add.click()
    page.get_by_label("Parameter 1 identifier").fill("label")
    page.get_by_label("Parameter 1 SQL type").select_option("String")
    page.get_by_label("Parameter 2 identifier").fill("min_id")
    page.get_by_label("Parameter 2 SQL type").select_option("Int4")
    add.click()
    page.get_by_label("Parameter 3 identifier").fill("zzz_remove_me")
    record("Parameters: Add parameter appends three rows",
           page.locator(".nq-table tbody tr").count() == 3)
    page.get_by_label("Move parameter 2 up").click()
    first = page.get_by_label("Parameter 1 identifier").input_value()
    second = page.get_by_label("Parameter 2 identifier").input_value()
    record("Parameters: Move up swaps rows 1 and 2 in the table", (first, second) == ("min_id", "label"),
           f"{first}, {second}")
    page.get_by_label("Remove parameter 3").click()
    record("Parameters: Remove drops the third row", page.locator(".nq-table tbody tr").count() == 2)

    # ---- editor: settings tab, security rows -------------------------
    page.get_by_role("tab", name="Settings").click()
    page.get_by_label("Description").fill("validated by the live suite")
    page.get_by_label("Database").select_option(DATASOURCE)
    record("Security rows: a fresh query starts with one blank row",
           page.locator(".nq-security-row").count() == 1)
    page.get_by_role("button", name="Add security row").click()
    page.get_by_label("Security row 1 zone").fill("zone-drop")
    page.get_by_label("Security row 1 role").fill("role-drop")
    page.get_by_label("Security row 2 zone").fill("zone-keep")
    page.get_by_label("Security row 2 role").fill("role-keep")
    record("Security rows: Add security row adds a second row",
           page.locator(".nq-security-row").count() == 2)
    page.get_by_label("Remove security row 1").click()
    record("Security rows: Remove drops the first row, the second moves up",
           page.locator(".nq-security-row").count() == 1
           and page.get_by_label("Security row 1 zone").input_value() == "zone-keep")

    # ---- Save query: the real files --------------------------------------
    save = page.locator("button.workspace-save")
    with page.expect_response(lambda r: r.request.method == "POST"
                              and "/api/named-queries/settings/" in r.url) as saved_settings:
        save.click()
    page.wait_for_function("() => { const b = [...document.querySelectorAll('.workspace-save')][0]; return b && b.disabled; }",
                           timeout=15000)
    meta = disk_json(f"{base}/resource.json")
    attrs = meta["attributes"]
    params = [(q["identifier"], q["sqlType"]) for q in attrs["parameters"]]
    sql_disk = disk_read(f"{base}/query.sql")
    record("Save query: query.sql holds exactly the typed SQL",
           sql_disk == "SELECT :min_id + 1 AS n, :label AS label", repr(sql_disk))
    record("Save query: parameters on disk are in the table's order, with the integer sqlType codes",
           params == [("min_id", 2), ("label", 7)], str(params))
    record("Save query: database, documentation and the one remaining security row are on disk",
           attrs.get("database") == DATASOURCE
           and meta.get("documentation") == "validated by the live suite"
           and [(x.get("zone"), x.get("role")) for x in attrs.get("permissions", [])] == [("zone-keep", "role-keep")],
           f"db {attrs.get('database')}, doc {meta.get('documentation')!r}, perms {attrs.get('permissions')}")
    record("POST /api/named-queries/settings/:path: the save answered 200 with a new signature",
           saved_settings.value.status == 200 and "signature" in (saved_settings.value.json() or {}),
           str(saved_settings.value.status))

    # ---- REST reads fired by opening, checked against disk ------------------
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar")
    pick_project(page, PROJECT)
    open_nq_view(page)
    reveal(page, f"{ROOT}/Orders")
    with page.expect_response(lambda r: r.request.method == "GET" and "/api/named-queries/content/" in r.url) as got_sql, \
            page.expect_response(lambda r: r.request.method == "GET" and "/api/named-queries/settings/" in r.url) as got_settings:
        tree_item(page, "Totals").click()
    page.wait_for_selector(".nq-editor", timeout=15000)
    settings_body = got_settings.value.json()
    record("GET /api/named-queries/content/:path: opening a query returns the SQL that is on disk",
           got_sql.value.status == 200 and got_sql.value.text() == disk_read(f"{base}/query.sql")
           and got_sql.value.text() != "", got_sql.value.text())
    record("GET /api/named-queries/settings/:path: opening returns the parameters and description on disk",
           got_settings.value.status == 200
           and [q["identifier"] for q in settings_body["settings"]["parameters"]] == ["min_id", "label"]
           and settings_body["settings"]["description"] == "validated by the live suite"
           and settings_body["settings"]["database"] == DATASOURCE,
           json.dumps(settings_body["settings"])[:200])
    entries = listing(page)
    record("GET /api/named-queries: the listing carries the new query and its folders, "
           "and the tree shows it under the folders",
           f"{ROOT}/Orders/Totals" in entries and entries[f"{ROOT}/Orders/Totals"]["origin"] == "local"
           and entries[f"{ROOT}/Orders"]["isFolder"] and tree_item(page, "Totals").is_visible())

    # ---- Run with parameter values, against the real datasource ----------
    page.get_by_role("tab", name="Testing").click()
    page.get_by_label("min_id", exact=True).fill("41")
    page.get_by_label("label", exact=True).fill("hello")
    with page.expect_response(lambda r: r.request.method == "POST" and "/api/named-queries/test" in r.url) as ran:
        page.locator("button.nq-run").click()
    page.wait_for_selector(".nq-result table td", timeout=30000)
    cells = [c.inner_text() for c in page.locator(".nq-result table tbody td").all()]
    body = ran.value.json()
    record("Named query editor: Run with parameter values returns the rows the database computes",
           cells == ["42", "hello"] and body.get("ok") is True and body.get("rowCount") == 1,
           f"cells {cells}, response ok {body.get('ok')} rows {body.get('rowCount')}")
    record("POST /api/named-queries/test: the response carries columns n, label and the row [42, 'hello']",
           ran.value.status == 200 and [c["name"].lower() for c in body["columns"]] == ["n", "label"]
           and body["rows"] == [[42, "hello"]], json.dumps(body)[:200])

    # ---- Rename dialog ----------------------------------------------------
    page.get_by_role("tab", name="Authoring").click()
    page.get_by_label("Rename Totals").click()
    dialog = page.get_by_role("dialog")
    box = dialog.get_by_label("Name")
    rename_btn = dialog.get_by_role("button", name="Rename")
    record("Rename dialog: opens on the current path and Rename is disabled until it changes",
           box.input_value() == f"{ROOT}/Orders/Totals" and rename_btn.is_disabled())
    box.fill("not ok!")
    record("Rename dialog: an illegal name is refused", rename_btn.is_disabled()
           and dialog.get_by_role("alert").count() >= 1)
    new_path = f"{ROOT}/Moved/Totals2"
    box.fill(new_path)
    with page.expect_response(lambda r: r.request.method == "POST" and "/api/named-queries/rename" in r.url) as moved:
        rename_btn.click()
    page.wait_for_selector(".nq-editor", timeout=15000)
    page.wait_for_timeout(500)
    new_base = f"{NQ_DIR}/{new_path}"
    record("Rename dialog: Rename moves the files on the gateway (old path gone, SQL and parameters carried)",
           not disk_exists(base) and disk_read(f"{new_base}/query.sql") == "SELECT :min_id + 1 AS n, :label AS label"
           and len(disk_json(f"{new_base}/resource.json")["attributes"]["parameters"]) == 2)
    record("POST /api/named-queries/rename: answered 200 with the moved resource's new signature (it names the destination path)",
           moved.value.status == 200 and f"ignition/named-query/{new_path}," in moved.value.json().get("signature", ""),
           json.dumps(moved.value.json()))
    entries = listing(page)
    record("Rename dialog: the listing has the new path and not the old one",
           new_path in entries and f"{ROOT}/Orders/Totals" not in entries)

    # ---- Tree: open, then delete (cancel, then confirm) ---------------------
    reveal(page, f"{ROOT}/Moved")
    tree_item(page, "Totals2").click()
    page.wait_for_selector(".nq-editor")
    # A setting typed and not saved: the delete must not then ask to save the deleted query.
    page.get_by_role("tab", name="Settings").click()
    page.get_by_label("Description").fill("typed, then the query is deleted")
    page.get_by_label("Delete Totals2").click()
    dialog = page.get_by_role("alertdialog")
    dialog.get_by_role("button", name="Cancel").click()
    record("Tree delete: Cancel leaves the query on the gateway", disk_exists(new_base))
    page.get_by_label("Delete Totals2").click()
    with page.expect_response(lambda r: r.request.method == "DELETE" and "/api/named-queries/content/" in r.url) as deleted:
        page.get_by_role("alertdialog").get_by_role("button", name="Delete", exact=True).click()
    page.wait_for_timeout(1000)
    discard = page.get_by_role("button", name="Discard changes")
    record("Tree delete: a query with unsaved settings is deleted with no question about saving them",
           discard.count() == 0, discard.count())
    if discard.count():     # only when the check above failed
        discard.click()
    record("Tree delete: confirming removes the resource from the gateway and its tab closes",
           not disk_exists(new_base) and page.locator(".nq-editor").count() == 0, f"status {deleted.value.status}")
    record("DELETE /api/named-queries/content/:path: answered 200 and the listing no longer has it",
           deleted.value.status == 200 and new_path not in listing(page))

    # ---- Discard a local override ---------------------------------------------
    r = call(page, f"api/named-queries/content/{enc(ROOT + '/Base')}?project={PARENT}", "POST",
             {"sql": "SELECT 'parent' AS who"}, csrf)
    assert r["status"] == 200, r
    set_inheritance(page, csrf, True)
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar")
    pick_project(page, PROJECT)
    open_nq_view(page)
    reveal(page, ROOT)
    inherited = listing(page).get(f"{ROOT}/Base", {})
    record("Inheritance fixture: Template lists the parent's query as inherited",
           inherited.get("origin") == "inherited" and inherited.get("owner") == PARENT, str(inherited.get("origin")))
    tree_item(page, "Base").click()
    page.wait_for_selector(".nq-editor")
    page.get_by_role("button", name=f"Override in {PROJECT}").click()
    set_sql(page, "SELECT 'child' AS who")
    page.locator("button.workspace-save").click()
    page.wait_for_function("() => { const b = document.querySelector('.workspace-save'); return b && b.disabled; }",
                           timeout=15000)
    local = f"{NQ_DIR}/{ROOT}/Base/query.sql"
    record("Override: saving writes Template's own copy and leaves the parent's alone",
           disk_read(local) == "SELECT 'child' AS who"
           and disk_read(f"{OTHER_NQ_DIR}/{ROOT}/Base/query.sql") == "SELECT 'parent' AS who"
           and listing(page)[f"{ROOT}/Base"]["origin"] == "override")
    page.get_by_label("Discard overrides on Base").click()
    dialog = page.get_by_role("alertdialog")
    record("Discard override: the dialog says it returns to the inherited copy",
           "Discard overrides on Base" in dialog.inner_text() and PARENT in dialog.inner_text(),
           dialog.inner_text().replace("\n", " ")[:160])
    dialog.get_by_role("button", name="Discard overrides").click()
    page.wait_for_timeout(1500)
    after = listing(page)[f"{ROOT}/Base"]
    record("Discard override: Template's copy is gone from disk, the parent's stays, and the query is inherited again",
           not disk_exists(local) and disk_read(f"{OTHER_NQ_DIR}/{ROOT}/Base/query.sql") == "SELECT 'parent' AS who"
           and after["origin"] == "inherited", f"origin {after['origin']}")

    refused_settings_retry(page, csrf)
    settings_moved_on_the_gateway(page, csrf)


def refused_settings_retry(page, csrf):
    """The SQL lands, the settings write is refused, and Save is pressed again."""
    path = f"{ROOT}/Retry"
    content = f"api/named-queries/content/{enc(path)}?project={PROJECT}"
    settings = f"api/named-queries/settings/{enc(path)}?project={PROJECT}"

    def held():
        sql = call(page, content, headers={"Accept": "text/plain"})["text"]
        return sql, call(page, settings)["json"]["settings"]["description"]

    made = call(page, content, "POST", {"sql": "SELECT 1 AS a"}, csrf)
    assert made["status"] == 200, made
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar")
    pick_project(page, PROJECT)
    open_nq_view(page)
    reveal(page, ROOT)
    tree_item(page, "Retry").click()
    page.wait_for_selector(".nq-editor", timeout=15000)
    set_sql(page, "SELECT 2 AS a")
    page.get_by_role("tab", name="Settings").click()
    page.get_by_label("Description").fill("kept after a retry")
    page.evaluate(REFUSE_JS)
    save = page.locator("button.workspace-save")
    notice = page.locator(".workspace-notice")
    save.click()
    for _ in range(60):
        if "Could not save" in " ".join(notice.all_inner_texts()):
            break
        page.wait_for_timeout(250)
    said = " ".join(notice.all_inner_texts())
    sql, description = held()
    refused = page.evaluate("window.__siRefused")
    record("Save query: a settings write refused after the SQL landed says so and leaves only the SQL saved",
           refused == 1 and "Could not save Retry" in said and sql == "SELECT 2 AS a"
           and description != "kept after a retry", [refused, said, sql, description])
    if act("query-retry"):
        save.click()
    for _ in range(60):
        if held()[1] == "kept after a retry" or page.locator(".conflict-dialog").count():
            break
        page.wait_for_timeout(250)
    page.wait_for_timeout(1000)
    sql, description = held()
    conflicts = page.locator(".conflict-dialog").count()
    said = " ".join(notice.all_inner_texts())
    record("Save query: retrying after a refused settings write raises no conflict and the gateway holds the SQL and the settings",  # noqa: E501 - one literal, read by check_inventory.py
           sql == "SELECT 2 AS a" and description == "kept after a retry" and conflicts == 0
           and "Could not save" not in said and save.is_disabled(), [sql, description, conflicts, said])


def settings_moved_on_the_gateway(page, csrf):
    """Somebody else writes the open query's settings while this tab holds unsaved ones. Runs after
    refused_settings_retry, on its query, which is open and saved."""
    path = f"{ROOT}/Retry"
    settings = f"api/named-queries/settings/{enc(path)}?project={PROJECT}"
    field = page.get_by_label("Description")
    dialog = page.locator(".conflict-dialog")

    def held():
        return call(page, settings)["json"]["settings"]["description"]

    def other_writes(description):
        now = call(page, settings)["json"]
        made = call(page, settings, "POST",
                    {"settings": {**now["settings"], "description": description},
                     "baseSignature": now["signature"]}, csrf, {"If-Match": now["signature"]})
        assert made["status"] == 200, made

    page.get_by_role("tab", name="Settings").click()
    field.fill("typed here, not saved")
    other_writes("written by somebody else")
    if act("moved-save"):
        page.locator("button.workspace-save").click()
    for _ in range(60):
        if dialog.count():
            break
        page.wait_for_timeout(250)
    conflicts = dialog.count()
    page.wait_for_timeout(2000)     # a listing refresh after the refusal would have replaced the form by now
    if conflicts:
        page.keyboard.press("Escape")
    record("named query: a save refused because the gateway settings moved keeps the unsaved settings in the form",
           conflicts == 1 and field.input_value() == "typed here, not saved" and held() == "written by somebody else",
           [conflicts, field.input_value(), held()])

    other_writes("written by somebody else again")
    stale = page.locator(".workspace-stale-bar")
    if act("moved-watch"):
        page.evaluate("window.dispatchEvent(new Event('focus'))")   # the watch looks now, not in 20 s
        for _ in range(60):
            if stale.count():
                break
            page.wait_for_timeout(250)
    page.wait_for_timeout(3000)     # the watch re-reads the query before it decides
    record("named query: the watch leaves unsaved settings alone when the gateway settings move and says the query changed",  # noqa: E501 - one literal, read by check_inventory.py
           stale.count() == 1 and field.input_value() == "typed here, not saved"
           and page.locator("button.workspace-save").is_enabled() and held() == "written by somebody else again",
           [stale.count(), field.input_value(), held()])


if __name__ == "__main__":
    sys.exit(main())
