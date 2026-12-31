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
"""
import json
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from wb_common import (PROJECT, PROJECTS_DIR, call, disk_exists, disk_json, disk_read,  # noqa: E402
                       finish, login, open_ide, record, run_script, session_csrf, sh, GATEWAY_URL)
from scroll_audit import at_each_size, in_view  # noqa: E402
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, sync_playwright  # noqa: E402

ROOT = "NQ_V"
NQ_DIR = f"{PROJECTS_DIR}/{PROJECT}/ignition/named-query"
OTHER_NQ_DIR = f"{PROJECTS_DIR}/Other/ignition/named-query"
PARENT = "Other"
DATASOURCE = "Postgres_Test"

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
    record("Tree delete: the query about to be deleted has a setting unsaved",
           page.locator(".tab-strip").get_by_label("unsaved changes").count() == 1)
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

    over_inherited(page, csrf)
    take_inherited_names(page, csrf)
    locked_by_the_parent(page, csrf)
    refused_settings_retry(page, csrf)
    settings_moved_on_the_gateway(page, csrf)
    renames_carry_unsaved(page, csrf)
    big_row_limit(page, csrf)


def over_inherited(page, csrf):
    """Writes over a query Template inherits from Other: what an override keeps of the parent's, one the parent does
    not let be overridden, and a name inherited since the page read its list. Needs the inheritance on."""
    fields = {"Kept": {"documentation": "the parent's notes"}, "Cleared": {"documentation": "the parent's notes"},
              "Locked": {}, "LockedToo": {}}
    settings = {"database": DATASOURCE, "cacheEnabled": True, "cacheAmount": 7, "cacheUnit": "MIN",
                "parameters": [{"type": "Parameter", "identifier": "a", "sqlType": "Int4"}]}

    def parent_query(name):
        made = call(page, f"api/named-queries/content/{enc(f'{ROOT}/{name}')}?project={PARENT}", "POST",
                    {"sql": "SELECT 'parent' AS who", "settings": settings}, csrf)
        assert made["status"] == 200, made

    def signatures():
        return {name: listing(page, PARENT)[f"{ROOT}/{name}"]["signature"] for name in fields}

    for name in fields:
        parent_query(name)
    before = signatures()
    for name, changed in fields.items():
        file = f"{OTHER_NQ_DIR}/{ROOT}/{name}/resource.json"
        if changed:
            sh(f"cat > {file} <<'EOF'\n{json.dumps(dict(disk_json(file), **changed))}\nEOF", check=True)
    run_script(page, csrf, "system.project.requestScan()")
    for _ in range(60):
        if all(signatures()[name] != before[name] for name in ("Kept", "Cleared")):
            break
        page.wait_for_timeout(250)

    def fresh_view():
        page.reload(wait_until="load")
        page.wait_for_selector(".activity-bar")
        pick_project(page, PROJECT)
        open_nq_view(page)

    def override(name):
        fresh_view()
        reveal(page, ROOT)
        page.locator("nav[aria-label='Named Queries'] .file-tree-item").filter(
            has=page.locator(".file-tree-name", has_text=re.compile(f"^{name}$"))).click()
        page.wait_for_selector(".nq-editor")
        page.get_by_role("button", name=f"Override in {PROJECT}").click()

    def save(half):
        with page.expect_response(lambda r: r.request.method == "POST"
                                  and f"/api/named-queries/{half}/" in r.url) as sent:
            page.locator("button.workspace-save").click()
        page.locator(".workspace-notice").first.wait_for()
        return sent.value.status, " ".join(page.locator(".workspace-notice").all_inner_texts())

    override("Kept")
    set_sql(page, "SELECT 'child' AS who")
    save("content")
    held = disk_json(f"{NQ_DIR}/{ROOT}/Kept/resource.json") or {}
    parents = disk_json(f"{OTHER_NQ_DIR}/{ROOT}/Kept/resource.json")
    record("Override: saving the SQL keeps the parent's description and settings in Template's copy",
           held.get("documentation") == "the parent's notes" and held.get("attributes") == parents["attributes"],
           [held.get("documentation"), held.get("attributes") == parents["attributes"]])

    # One Ctrl+S, two writes: the SQL creates the copy with the parent's description, the settings clear it.
    override("Cleared")
    set_sql(page, "SELECT 'child' AS who")
    page.get_by_role("tab", name="Settings").click()
    page.get_by_label("Description").fill("")
    with page.expect_response(lambda r: r.request.method == "POST" and "/api/named-queries/settings/" in r.url) as sent:
        page.keyboard.press("Control+s")
    page.locator(".workspace-notice", has_text="Saved Cleared.").wait_for()
    texts = [(disk_json(f"{base}/{ROOT}/Cleared/resource.json") or {}).get("documentation") or ""
             for base in (NQ_DIR, OTHER_NQ_DIR)]
    record("Override: editing the SQL and clearing the description in one Ctrl+S clears it in Template's copy, not the parent's",  # noqa: E501 - one literal, read by check_inventory.py
           sent.value.status == 200 and disk_read(f"{NQ_DIR}/{ROOT}/Cleared/query.sql") == "SELECT 'child' AS who"
           and texts == ["", "the parent's notes"], [sent.value.status, texts])

    # Locked by the parent once the tab was overriding it: before that, Override is not offered.
    override("Locked")
    lock_in_parent(page, csrf, "Locked")
    set_sql(page, "SELECT 'child' AS who")
    status, said = save("content")
    record("Override: saving the SQL of a query the parent does not let be overridden is refused, says so and writes nothing",  # noqa: E501 - one literal, read by check_inventory.py
           status == 409 and f"does not allow '{ROOT}/Locked' to be overridden" in said
           and not disk_exists(f"{NQ_DIR}/{ROOT}/Locked"), [status, said])
    override("LockedToo")
    lock_in_parent(page, csrf, "LockedToo")
    page.get_by_role("tab", name="Settings").click()
    page.get_by_label("Description").fill("the child's notes")
    status, said = save("settings")
    record("Override: saving the settings of a query the parent does not let be overridden is refused, says so and writes nothing",  # noqa: E501 - one literal, read by check_inventory.py
           status == 409 and f"does not allow '{ROOT}/LockedToo' to be overridden" in said
           and not disk_exists(f"{NQ_DIR}/{ROOT}/LockedToo"), [status, said])

    # A list read before the parent got the names: every read of it is answered with that one.
    made = call(page, f"api/named-queries/content/{enc(f'{ROOT}/Mover')}?project={PROJECT}", "POST",
                {"sql": "SELECT 'mover' AS who"}, csrf)
    assert made["status"] == 200, made
    fresh_view()
    stale = json.loads(call(page, f"api/named-queries?project={PROJECT}")["text"])
    stale["queries"] = [q for q in stale["queries"] if q["path"] != f"{ROOT}/Locked"]
    listing_url = re.compile(rf"/api/named-queries\?project={PROJECT}$")
    page.route(listing_url, lambda route: route.fulfill(status=200, content_type="application/json",
                                                        body=json.dumps(stale)))
    parent_query("Later")
    fresh_view()
    dialog = page.get_by_role("dialog")

    def submit(needle, button, name):
        dialog.get_by_label("Name").fill(name)
        with page.expect_response(lambda r: r.request.method == "POST" and needle in r.url) as sent:
            dialog.get_by_role("button", name=button).click()
        for _ in range(60):
            if not dialog.count() or dialog.get_by_role("alert").count():
                break
            page.wait_for_timeout(250)
        said = " ".join(dialog.get_by_role("alert").all_inner_texts())
        if dialog.count():
            dialog.get_by_role("button", name="Cancel").click()
        return sent.value.status, said

    page.get_by_role("button", name="New named query").click()
    status, said = submit("/api/named-queries/content/", "Create", f"{ROOT}/Later")
    record("New named query: on a stale list, a name inherited since is refused, named, and nothing is written",
           status == 409 and f"'{ROOT}/Later' already exists" in said and "Refresh" in said
           and not disk_exists(f"{NQ_DIR}/{ROOT}/Later"), [status, said])
    reveal(page, ROOT)
    page.get_by_label("Rename Mover").click()
    status, said = submit("/api/named-queries/rename", "Rename", f"{ROOT}/Locked")
    record("Rename dialog: a name the parent does not let be overridden is refused, and the query stays where it was",
           status == 409 and f"does not allow '{ROOT}/Locked' to be overridden" in said
           and disk_exists(f"{NQ_DIR}/{ROOT}/Mover") and not disk_exists(f"{NQ_DIR}/{ROOT}/Locked"), [status, said])
    page.unroute(listing_url)


def parent_copy(page, csrf, name, sql="SELECT 'parent' AS who"):
    made = call(page, f"api/named-queries/content/{enc(f'{ROOT}/{name}')}?project={PARENT}", "POST", {"sql": sql}, csrf)
    assert made["status"] == 200, made


def lock_in_parent(page, csrf, name):
    """The parent says overridable: false in the query's resource.json, scanned in."""
    path = f"{ROOT}/{name}"
    before = listing(page, PARENT)[path]["signature"]
    file = f"{OTHER_NQ_DIR}/{path}/resource.json"
    sh(f"cat > {file} <<'EOF'\n{json.dumps(dict(disk_json(file), overridable=False))}\nEOF", check=True)
    run_script(page, csrf, "system.project.requestScan()")
    for _ in range(60):
        if listing(page, PARENT)[path]["signature"] != before:
            return
        page.wait_for_timeout(250)
    raise AssertionError(f"the gateway never listed the locked {path}")


def view_of(page):
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar")
    pick_project(page, PROJECT)
    open_nq_view(page)
    reveal(page, ROOT)


def query_row(page, name):
    return page.locator("nav[aria-label='Named Queries'] .file-tree-item").filter(
        has=page.locator(".file-tree-name", has_text=re.compile(f"^{re.escape(name)}$")))


def take_inherited_names(page, csrf):
    """A rename or a folder move onto queries the parent has: the route refuses until confirmed, and the page asks."""
    for name in ("Taken", "Dst/One", "Dst/Two"):
        parent_copy(page, csrf, name)
    for name in ("Goer", "Src/One", "Src/Two", "Src/Three"):
        made = call(page, f"api/named-queries/content/{enc(f'{ROOT}/{name}')}?project={PROJECT}", "POST",
                    {"sql": f"SELECT '{name}' AS who"}, csrf)
        assert made["status"] == 200, made
    names = ("Goer", "Taken", "Src/One", "Src/Two", "Src/Three", "Dst/One", "Dst/Two", "Dst/Three")

    def own():
        """What Template holds of its own, by name."""
        return {n: sql for n in names if (sql := disk_read(f"{NQ_DIR}/{ROOT}/{n}/query.sql")) is not None}

    def used(name):
        return call(page, f"api/named-queries/content/{enc(f'{ROOT}/{name}')}?project={PROJECT}")["text"]

    before = own()
    url = f"api/named-queries/rename?project={PROJECT}"
    signature = listing(page)[f"{ROOT}/Goer"]["signature"]
    one = call(page, url, "POST", {"path": f"{ROOT}/Goer", "newPath": f"{ROOT}/Taken"}, csrf, {"If-Match": signature})
    half = call(page, url, "POST", {"path": f"{ROOT}/Src", "newPath": f"{ROOT}/Dst", "override": [f"{ROOT}/Dst/One"]}, csrf)
    record("Rename route: a query, or a folder with one in it, onto an inherited name nobody confirmed is a 409 naming it, and nothing moves",  # noqa: E501 - one literal, read by check_inventory.py
           one["status"] == 409 and one["json"].get("overrides") == [{"path": f"{ROOT}/Taken", "owner": PARENT}]
           and half["status"] == 409 and half["json"].get("overrides") == [{"path": f"{ROOT}/Dst/Two", "owner": PARENT}]
           and own() == before, [one["text"], half["text"], own()])
    if own() != before:   # only when the check above failed: the ones below are of the page
        for source, target, status in (("Goer", "Taken", one["status"]), ("Src", "Dst", half["status"])):
            if status == 200:
                moved = listing(page).get(f"{ROOT}/{target}", {}).get("signature")
                call(page, url, "POST", {"path": f"{ROOT}/{target}", "newPath": f"{ROOT}/{source}"}, csrf,
                     {"If-Match": moved} if source == "Goer" else None)

    view_of(page)
    dialog = page.get_by_role("dialog")
    ask = page.get_by_role("alertdialog")

    def submit(to, button):
        dialog.get_by_label("Name").fill(to)
        with page.expect_response(lambda r: r.request.method == "POST" and "/api/named-queries/rename" in r.url):
            dialog.get_by_role("button", name=button).click()
        for _ in range(40):
            if ask.count() or not dialog.count() or dialog.get_by_role("alert").count():
                break
            page.wait_for_timeout(250)
        return " ".join(ask.inner_text().split()) if ask.count() else ""

    def cancelled():
        if ask.count():
            ask.get_by_role("button", name="Cancel").click()
        page.wait_for_timeout(700)
        return [ask.count(), dialog.count(), own() == before]

    def confirmed(button):
        with page.expect_response(lambda r: r.request.method == "POST" and "/api/named-queries/rename" in r.url):
            dialog.get_by_role("button", name=button).click()
        ask.get_by_role("button", name=f"Override in {PROJECT}").click()
        dialog.wait_for(state="detached", timeout=15000)

    page.get_by_label("Rename Goer").click()
    said = submit(f"{ROOT}/Taken", "Rename")
    record("Rename dialog: a name the parent has is asked about first, naming the query, this project and the parent, and Cancel moves nothing",  # noqa: E501 - one literal, read by check_inventory.py
           f"Override {ROOT}/Taken in {PROJECT}?" in said and f"inherited from {PARENT}" in said
           and (left := cancelled()) == [0, 1, True], [said, left if said else "never asked"])
    confirmed("Rename")
    record("Rename dialog: Override in <project> moves the query there, and leaves the parent's copy alone",
           own().get("Taken") == "SELECT 'Goer' AS who" and "Goer" not in own() and used("Taken") == "SELECT 'Goer' AS who"
           and disk_read(f"{OTHER_NQ_DIR}/{ROOT}/Taken/query.sql") == "SELECT 'parent' AS who", own())

    before = own()
    page.locator("nav[aria-label='Named Queries'] .file-tree-package", has_text="Src").first.focus()
    page.keyboard.press("F2")
    said = submit(f"{ROOT}/Dst", "Move folder")
    seen = at_each_size(page, lambda: [in_view(ask)] + [
        in_view(ask.get_by_role("button", name=name, exact=True)) for name in ("Cancel", f"Override in {PROJECT}")])
    record("Rename folder: the override question with its list fits at 1366x640 and 1920x1080 with no page scroll or stray scroll bar",  # noqa: E501 - one literal, read by check_inventory.py
           all(not faults and all(shown) for faults, shown in seen.values()), seen)
    record("Rename folder: every query it would override is listed first, and only those, and Cancel moves nothing",
           "Override 2 inherited resources" in said and f"{ROOT}/Dst/One" in said and f"{ROOT}/Dst/Two" in said
           and "Three" not in said and cancelled() == [0, 1, True], said)
    confirmed("Move folder")
    record("Rename folder: Override in <project> moves the whole folder, and leaves the parent's copies alone",
           {n: s for n, s in own().items() if n != "Taken"} == {f"Dst/{n}": f"SELECT 'Src/{n}' AS who" for n in ("One", "Two", "Three")}
           and disk_read(f"{OTHER_NQ_DIR}/{ROOT}/Dst/One/query.sql") == "SELECT 'parent' AS who", own())


def locked_by_the_parent(page, csrf):
    """overridable: false in the parent: Override is not offered, and a tab on Template's own copy cannot save."""
    for name in ("Shut", "Mine"):
        parent_copy(page, csrf, name)
    lock_in_parent(page, csrf, "Shut")
    mine = f"{ROOT}/Mine"
    held = call(page, f"api/named-queries/content/{enc(mine)}?project={PROJECT}")
    made = call(page, f"api/named-queries/content/{enc(mine)}?project={PROJECT}", "POST", {"sql": "SELECT 'child' AS who"},
                csrf, {"If-Match": held["etag"]})
    assert made["status"] == 200, made
    view_of(page)
    query_row(page, "Shut").click()
    note = page.locator(".inherited-note")
    note.wait_for(timeout=15000)
    query_row(page, "Shut").click(button="right")
    rename = page.get_by_role("menuitem", name="Rename…")
    why = rename.get_attribute("title")
    page.keyboard.press("Escape")
    record("Locked query: Override is not offered, and the tab and the tree's menu say why",
           page.get_by_role("button", name=f"Override in {PROJECT}").count() == 0
           and note.inner_text() == f"Read-only \u2014 inherited from {PARENT}, which does not allow it to be overridden"
           and why == f"Inherited from a parent project: {PARENT} does not allow it to be overridden",
           [note.inner_text(), why])

    query_row(page, "Mine").click()
    page.locator(".tab.is-active", has_text="Mine").wait_for(timeout=15000)
    page.get_by_role("tab", name="Settings").click()
    signature = listing(page)[mine]["signature"]
    lock_in_parent(page, csrf, "Mine")

    def on_gateway():
        return [disk_read(f"{NQ_DIR}/{mine}/query.sql"),
                (disk_json(f"{NQ_DIR}/{mine}/resource.json") or {}).get("documentation") or "",
                call(page, f"api/named-queries/content/{enc(mine)}?project={PROJECT}")["text"]]

    untouched = ["SELECT 'child' AS who", "", "SELECT 'parent' AS who"]
    reason = (f"The parent project does not allow '{mine}' to be overridden, so nothing was written. "
              f"The gateway uses the parent's copy, not the one in {PROJECT}")

    def save(half):
        with page.expect_response(lambda r: r.request.method == "POST" and f"/api/named-queries/{half}/" in r.url) as sent:
            page.locator("button.workspace-save").click()
        for _ in range(60):
            if page.locator(".workspace-notice").count() or page.get_by_role("dialog").count():
                break
            page.wait_for_timeout(250)
        return [sent.value.status, " ".join(page.locator(".workspace-notice").all_inner_texts()),
                page.get_by_role("dialog").count()]

    description = page.get_by_label("Description")
    description.fill("typed here")
    said = save("settings")
    typed = description.input_value()
    page.get_by_role("tab", name="Authoring").click()
    text = sql_editor(page).inner_text()   # the parent's, had the page merged its copy in
    record("Locked query: saving the settings of Template's own copy, locked by the parent since, is refused, says the gateway uses the parent's copy, and keeps them and the tab's own SQL",  # noqa: E501 - one literal, read by check_inventory.py
           said == [409, f"Could not save the settings of Mine: {reason}", 0]
           and typed == "typed here" and text == "SELECT 'child' AS who" and on_gateway() == untouched,
           [said, typed, text, on_gateway()])
    page.get_by_label("Dismiss message").click()
    set_sql(page, "SELECT 'typed' AS who")
    said = save("content")
    text = sql_editor(page).inner_text()
    record("Locked query: saving its SQL is refused in the same way, and the typed SQL stays in the tab",
           said[0] == 409 and reason in said[1] and said[2] == 0 and text == "SELECT 'typed' AS who"
           and on_gateway() == untouched, [said, text, on_gateway()])
    seen = at_each_size(page, lambda: [in_view(note.locator(".inherited-note-text")),
                                       in_view(page.locator(".workspace-notice").first)])
    record("Locked query: the refusal, and the note that it cannot be saved, are shown whole at 1366x640 and 1920x1080 with no stray scroll bar",  # noqa: E501 - one literal, read by check_inventory.py
           note.inner_text().startswith("Cannot be saved") and PARENT in note.inner_text()
           and all(not faults and all(shown) for faults, shown in seen.values()), [note.inner_text(), seen])
    wrote = [call(page, f"api/named-queries/{half}/{enc(mine)}?project={PROJECT}", "POST", body, csrf,
                  {"If-Match": signature}) for half, body in (("content", {"sql": "SELECT 9"}), ("settings", {"settings": {"enabled": False}}))]
    record("Locked query: the content and settings routes refuse it with the project's own signature too, and write nothing",
           [w["status"] for w in wrote] == [409, 409] and all(w["json"].get("error") == reason for w in wrote)
           and on_gateway() == untouched, [w["text"] for w in wrote])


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
           refused == 1 and sql == "SELECT 2 AS a"
           and "The SQL of Retry was saved. Could not save the settings of Retry: refused by the live suite" in said
           and description != "kept after a retry", [refused, said, sql, description])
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

    # Somebody else: a second page, so its reads are not taken for this tab's.
    other = page.context.new_page()
    other.goto(page.url, wait_until="load")
    other.wait_for_selector(".activity-bar")

    def held():
        return call(other, settings)["json"]["settings"]["description"]

    def other_writes(description):
        now = call(other, settings)["json"]
        made = call(other, settings, "POST",
                    {"settings": {**now["settings"], "description": description},
                     "baseSignature": now["signature"]}, csrf, {"If-Match": now["signature"]})
        assert made["status"] == 200, made

    def reads(half):
        def matches(r):
            url = urllib.parse.unquote(r.url)
            return r.request.method == "GET" and f"/api/named-queries/{half}/" in url and "/Retry" in url
        return matches

    save = page.locator("button.workspace-save")
    stale = page.locator(".workspace-stale-bar")
    page.get_by_role("tab", name="Settings").click()
    field.fill("typed here, not saved")
    # The watch reads the query once, when it first finds it changed: SQL and settings side by side, and it
    # decides when it has both. Waiting for both, from before the write, holds whether the pass the focus event
    # asks for or the 20 s one gets there first.
    with page.expect_response(reads("settings")) as settings_read, page.expect_response(reads("content")) as sql_read:
        other_writes("written by somebody else")
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    settings_read.value.finished()
    sql_read.value.finished()
    page.evaluate("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
    record("named query: the watch leaves unsaved settings alone when the gateway settings move and says the query changed",  # noqa: E501 - one literal, read by check_inventory.py
           stale.count() == 1 and field.input_value() == "typed here, not saved" and save.is_enabled()
           and held() == "written by somebody else", [stale.count(), field.input_value(), held()])

    listed = ""
    if save.is_enabled():
        save.click()
        dialog.wait_for()
        listed = " ".join(dialog.locator("[aria-label='Settings that differ']").all_inner_texts())
    record("named query: the conflict over settings alone names the setting that differs",
           "description" in listed and dialog.get_by_label("Differences").count() == 0, listed)
    unwritten = None
    if dialog.count():
        try:
            with page.expect_response(lambda r: r.request.method == "POST"
                                      and "/api/named-queries/settings/" in r.url) as kept:
                dialog.get_by_role("button", name="Keep mine (overwrite theirs)").click()
            kept.value.finished()
        except PlaywrightTimeoutError as e:
            # Recorded below, so the run goes on to the refused-save checks that follow.
            unwritten = f"Keep mine sent no settings write: {str(e).splitlines()[0]}"
    record("named query: Keep mine on a settings conflict writes the typed settings over the gateway ones",
           unwritten is None and held() == "typed here, not saved", [held(), unwritten] if unwritten else held())

    field.fill("typed again, not saved")
    other_writes("written by somebody else again")
    save.click()
    dialog.wait_for()
    record("named query: a save refused because the gateway settings moved keeps the unsaved settings in the form",
           dialog.count() == 1 and field.input_value() == "typed again, not saved"
           and held() == "written by somebody else again", [dialog.count(), field.input_value(), held()])
    if dialog.count():
        dialog.get_by_role("button", name="Reload theirs (discard mine)").click()
        dialog.wait_for(state="detached")
    record("named query: Reload theirs on a settings conflict shows the gateway settings and leaves nothing unsaved",
           field.input_value() == "written by somebody else again" and save.is_disabled()
           and held() == "written by somebody else again", [field.input_value(), held()])
    other.close()


def renames_carry_unsaved(page, csrf):
    """A query, then its folder, renamed while open with settings unsaved: the tabs follow."""
    folder, moved = f"{ROOT}/Carry", f"{ROOT}/Carried"
    for path in (f"{folder}/CarryOne", f"{folder}/CarryTwo"):
        made = call(page, f"api/named-queries/content/{enc(path)}?project={PROJECT}", "POST",
                    {"sql": "SELECT 1 AS a"}, csrf)
        assert made["status"] == 200, made
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar")
    pick_project(page, PROJECT)
    open_nq_view(page)
    reveal(page, folder)
    field = page.get_by_label("Description")
    save = page.locator("button.workspace-save")
    strip = page.locator(".tab-strip")

    def tab(name):
        strip.locator(".tab-label", has_text=name).click()
        page.get_by_role("tab", name="Settings").click()

    def description(path):
        r = call(page, f"api/named-queries/settings/{enc(path)}?project={PROJECT}")
        return r["json"]["settings"]["description"] if r["status"] == 200 else r["status"]

    for name in ("CarryOne", "CarryTwo"):
        tree_item(page, name).click()
        page.wait_for_selector(".nq-editor", timeout=15000)
        page.get_by_role("tab", name="Settings").click()
        field.fill(f"typed in {name}")

    def rename(to, button="Rename"):
        dialog = page.get_by_role("dialog")
        dialog.get_by_label("Name").fill(to)
        with page.expect_response(lambda r: r.request.method == "POST" and "/api/named-queries/rename" in r.url):
            dialog.get_by_role("button", name=button).click()
        dialog.wait_for(state="detached")

    page.get_by_label("Rename CarryOne").click()
    rename(f"{folder}/MovedOne")
    asked = page.get_by_role("button", name="Discard changes").count()
    tab("MovedOne")
    kept = field.input_value()
    save.click()
    page.wait_for_function("() => !document.querySelector('.tab.is-active .tab-dirty')")
    record("Rename dialog: a query renamed with settings unsaved keeps them in its tab and saves them to the new path",
           asked == 0 and kept == "typed in CarryOne" and description(f"{folder}/MovedOne") == "typed in CarryOne"
           and not disk_exists(f"{NQ_DIR}/{folder}/CarryOne"), [asked, kept, description(f"{folder}/MovedOne")])

    tab("MovedOne")
    field.fill("typed in MovedOne")
    page.locator("nav[aria-label='Named Queries'] .file-tree-package", has_text="Carry").first.focus()
    page.keyboard.press("F2")
    rename(moved, "Move folder")
    asked = page.get_by_role("button", name="Discard changes").count()
    seen = []
    for name, typed in (("MovedOne", "typed in MovedOne"), ("CarryTwo", "typed in CarryTwo")):
        tab(name)
        seen.append(field.input_value())
        save.click()
        page.wait_for_function("() => !document.querySelector('.tab.is-active .tab-dirty')")
        seen.append(description(f"{moved}/{name}"))
    record("Rename folder: every open query in it moves with its unsaved settings, and none is recreated at the old path",
           asked == 0 and seen == ["typed in MovedOne"] * 2 + ["typed in CarryTwo"] * 2
           and not disk_exists(f"{NQ_DIR}/{folder}/MovedOne") and not disk_exists(f"{NQ_DIR}/{folder}/CarryTwo"),
           [asked, seen])


def big_row_limit(page, csrf):
    """Whole numbers JavaScript rounds: in a test run's result, and a maximum return size read back while another
    setting is edited."""
    path = f"{ROOT}/Big"
    made = call(page, f"api/named-queries/content/{enc(path)}?project={PROJECT}", "POST",
                {"sql": "SELECT 9007199254740993 AS n", "settings": {"database": DATASOURCE}}, csrf)
    assert made["status"] == 200, made
    cells = []

    def on_disk():
        # From the file: the page's own JSON.parse would round what this is about.
        held = disk_json(f"{NQ_DIR}/{path}/resource.json")
        return held["attributes"].get("maxReturnSize"), held.get("documentation")

    def edit(change):
        page.reload(wait_until="load")
        page.wait_for_selector(".activity-bar")
        pick_project(page, PROJECT)
        open_nq_view(page)
        reveal(page, ROOT)
        tree_item(page, "Big").click()
        page.wait_for_selector(".nq-editor", timeout=15000)
        page.get_by_role("tab", name="Settings").click()
        change()
        page.locator("button.workspace-save").click()
        page.wait_for_function("() => !document.querySelector('.tab.is-active .tab-dirty')")
        return on_disk()

    def limit():
        page.get_by_role("tab", name="Testing").click()
        page.locator("button.nq-run").click()
        page.wait_for_selector(".nq-result table td", timeout=30000)
        cells.extend(page.locator(".nq-result table tbody td").all_inner_texts())
        page.get_by_role("tab", name="Settings").click()
        page.get_by_label("Limit the number of rows returned").check()
        page.get_by_label("Rows", exact=True).fill("9007199254740993")

    typed = edit(limit)
    record("Named query editor: Run shows a whole number beyond 2^53 digit for digit", cells == ["9007199254740993"], cells)
    kept = edit(lambda: page.get_by_label("Description").fill("beside it"))
    record("Save query: a row limit beyond 2^53 is written digit for digit, and stays so when only the description is edited",
           typed[0] == 9007199254740993 and kept == (9007199254740993, "beside it"), [typed, kept])
    cleared = edit(lambda: page.get_by_label("Description").fill(""))
    record("Save query: clearing the description of the project's own query clears it on the gateway",
           kept[1] == "beside it" and not cleared[1], [kept[1], cleared[1]])


if __name__ == "__main__":
    sys.exit(main())
