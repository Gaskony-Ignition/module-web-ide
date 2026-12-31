#!/usr/bin/env python3
"""Live acceptance for the script library: the tree, creating, saving, renaming, deleting,
history, script settings, inherited scripts, and the REST routes behind them.

Every check clicks the real page on a real gateway and reads the result where it lands: the
resource file in the container (`docker exec cat`), or the REST route's own answer. Fixtures
are made by the suite and removed by it (scratch package `edlib`, event scripts on Template,
and a script, a timer and a Web Dev endpoint in EdParent/EdChild, a scratch parent and child project the suite writes into the
gateway's projects folder when they are missing).
"""
import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from editor_common import *  # noqa: E402,F401,F403
from scroll_audit import at_each_size, in_view  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

PKG = f"edlib{int(time.time()) % 100000}"   # fresh per run: save history outlives the files
A = f"{PKG}/alpha"            # created through the New library script dialog
A_PATH = LIB + A
B = f"{PKG}/beta"
SHARED = "edinh/shared"        # lives in EdParent, overridden in EdChild
SHARED_PATH = LIB + SHARED
INH_TIMER = "ignition/timer/EdInhTick"   # a parent timer, overridden in EdChild
WD = "com.inductiveautomation.webdev/resources"
INH_WD = "edinh_guarded"   # a parent Web Dev endpoint (sign-in required, two verbs), overridden in EdChild
INH_PAGE = "edinh_page"    # a parent Web Dev text resource, overridden in EdChild
INH_AGAIN = "edinh_again"  # a Web Dev endpoint deleted from EdChild that EdParent then gains
INH_FIXED = "edinh_fixed"  # a parent Web Dev endpoint that says overridable: false
TREE = "nav[aria-label='Scripting']"


def cleanup(page):
    for project in (PROJECT, CHILD, PARENT, "Other"):
        sh(f"rm -rf {PROJECTS_DIR}/{project}/{LIB}edlib* {PROJECTS_DIR}/{project}/{LIB}edinh "
           f"{PROJECTS_DIR}/{project}/ignition/startup {PROJECTS_DIR}/{project}/ignition/timer "
           f"{PROJECTS_DIR}/{project}/{LIB}edx {PROJECTS_DIR}/{project}/{LIB}edtree {PROJECTS_DIR}/{project}/{LIB}edpick "
           + " ".join(f"{PROJECTS_DIR}/{project}/{WD}/{name}" for name in (INH_WD, INH_PAGE, INH_AGAIN, INH_FIXED)))
    run_jython(page, "system.project.requestScan()\n")
    page.wait_for_timeout(1500)


def group_header(page, name):
    return page.locator(f"{TREE} button.file-tree-header", has_text=name)


def row(page, leaf):
    """A script row; the tree labels a script by its last path segment, under its package."""
    return page.locator(f"{TREE} .file-tree-item").filter(
        has=page.locator(".file-tree-name", has_text=re.compile(f"^{re.escape(leaf)}$")))


def editor(page):
    return page.locator(".cm-content").first


def type_into_editor(page, text, replace=True):
    ed = editor(page)
    ed.click()
    if replace:
        page.keyboard.press("Control+a")
    page.keyboard.insert_text(text)


def toolbar_notice(page):
    return page.locator(".workspace-notice").first.inner_text()


def t_tree(page):
    """Expand and collapse, New library script, open a script, delete, context menu."""
    write_script(page, PROJECT, LIB + B, "def beta():\n\treturn 'b'")
    open_ide(page)

    lib = group_header(page, "Project Library")
    expect("tree: library group starts collapsed", lib.get_attribute("aria-expanded"), "false")
    lib.click()
    expect("tree: clicking the Project Library header expands it", lib.get_attribute("aria-expanded"), "true")
    pkg = page.locator(f"{TREE} button.file-tree-package", has_text=PKG)
    expect("tree: the package row is listed once the library is open", pkg.count(), 1)
    expect("tree: a package starts collapsed", pkg.get_attribute("aria-expanded"), "false")
    expect("tree: collapsed package hides its script", row(page, "beta").count(), 0)
    pkg.click()
    expect("tree: clicking a package expands it", pkg.get_attribute("aria-expanded"), "true")
    expect("tree: the expanded package shows its script", row(page, "beta").count(), 1)
    pkg.click()
    expect("tree: clicking an expanded package collapses it again",
           [pkg.get_attribute("aria-expanded"), row(page, "beta").count()], ["false", 0])
    lib.click()
    expect("tree: clicking an open Project Library header collapses it",
           [lib.get_attribute("aria-expanded"), pkg.count()], ["false", 0])
    lib.click()
    pkg.click()

    # open a script
    opened = clicked_response(page, "/api/scripts/content/", "GET", row(page, "beta").click)
    expect("tree: GET /api/scripts/content/:path returns the script's exact source",
           [opened.status, opened.text()], [200, "def beta():\n\treturn 'b'"])
    page.wait_for_selector(".cm-content")
    expect("tree: clicking a script opens its source in the editor", editor(page).inner_text(),
           "def beta():\n\treturn 'b'".replace("\t", "\t"))
    expect("tree: the opened script is the selected row",
           row(page, "beta").get_attribute("aria-current"), "true")
    expect("tree: the opened script gets a tab",
           page.locator(f".tab-strip .tab-label[title='{PROJECT} · {LIB}{B}']").count(), 1)

    # New library script
    page.get_by_label("New library script").click()
    dialog = page.locator("[role=dialog][aria-labelledby=newscript-title]")
    expect("tree: New library script opens the dialog", dialog.count(), 1)
    page.fill("#newscript-name", A)
    page.get_by_role("button", name="Create", exact=True).click()
    page.wait_for_selector("[aria-labelledby=newscript-title]", state="detached")
    page.wait_for_timeout(500)
    expect("tree: New library script writes code.py on the gateway", disk_exists(PROJECT, A), True)
    expect("tree: New library script opens it in the editor",
           page.locator(f".cm-content[aria-label='Code editor: {A_PATH}']").count(), 1)
    listing = api(page, "GET", f"api/scripts?project={PROJECT}")["json"]["scripts"]
    expect("tree: GET /api/scripts lists the new script as a local library script",
           [(s["path"], s["typeId"], s["origin"]) for s in listing if s["path"] == A_PATH],
           [(A_PATH, "script-python", "local")])

    # context menu on a package
    pkg = page.locator(f"{TREE} button.file-tree-package", has_text=PKG)
    pkg.click(button="right")
    menu = page.locator("[role=menu]")
    expect("tree: right-clicking a package opens a menu", menu.count(), 1)
    items = menu.locator("[role=menuitem]").all_inner_texts()
    expect("tree: the package menu is New, Rename (greyed: a package moves a script at a time), Delete (greyed), Export, Import",
           [i.strip() for i in items],
           ["New…", "Rename…", "Delete…", "Export 2 scripts…", "Import…"])
    with page.expect_download() as dl:
        menu.locator("[role=menuitem]", has_text="Export").click()
    path = dl.value.path()
    import zipfile
    names = zipfile.ZipFile(path).namelist()
    expect("tree: Export from the menu downloads a zip holding the package's scripts",
           sorted(n for n in names if n.endswith("code.py")),
           sorted([f"{LIB}{A}/code.py", f"{LIB}{B}/code.py"]))

    # delete a script
    del_btn = page.get_by_label("Delete alpha")
    del_btn.click()
    confirm = page.locator("[role=alertdialog]")
    expect("tree: the delete button asks first", confirm.count(), 1)
    confirm.get_by_role("button", name="Cancel").click()
    expect("tree: cancelling the delete leaves the file", disk_exists(PROJECT, A), True)
    # A setting changed and not saved: the delete must not then ask to save the deleted script.
    scope = page.locator(".config-strip select").first
    scope.wait_for(timeout=15000)
    was = scope.input_value()
    scope.select_option(next(o for o in scope.locator("option").evaluate_all("els => els.map(e => e.value)")
                             if o != was))
    expect("tree: the script about to be deleted has a setting unsaved",
           page.locator(".tab-strip").get_by_label("unsaved changes").count(), 1)
    page.get_by_label("Delete alpha").click()
    gone = clicked_response(page, "/api/scripts/content/", "DELETE",
                            page.locator("[role=alertdialog]").get_by_role("button", name="Delete", exact=True).click)
    expect("tree: DELETE /api/scripts/content/:path answers ok and names the path",
           [gone.status, gone.json()], [200, {"ok": True, "deleted": A_PATH}])
    page.wait_for_selector("[role=alertdialog]", state="detached")
    page.wait_for_timeout(500)
    expect("tree: confirming the delete removes the file from the gateway", disk_exists(PROJECT, A), False)
    expect("tree: the deleted script leaves the tree", row(page, "alpha").count(), 0)
    discard = page.get_by_role("button", name="Discard changes")
    expect("tree: deleting a script with unsaved settings asks nothing about saving them", discard.count(), 0)
    if discard.count():     # only when the check above failed
        discard.click()
    expect("tree: the deleted script's tab closes",
           page.locator(f".cm-content[aria-label='Code editor: {A_PATH}']").count(), 0)


def clicked_response(page, needle, method, action):
    """Run `action` and return the response of the first request matching method and URL part."""
    with page.expect_response(lambda r: needle in r.url and r.request.method == method) as info:
        action()
    return info.value


def t_edit(page):
    """Save script button, History, Rename, settings strip: each on its own script."""
    path = LIB + f"{PKG}/gamma"
    write_script(page, PROJECT, path, "x = 1")
    open_ide(page)
    group_header(page, "Project Library").click()
    page.locator(f"{TREE} button.file-tree-package", has_text=PKG).click()
    row(page, "gamma").click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {path}']")
    save = page.get_by_role("button", name="Save script")
    expect("save: the button is disabled while the script is clean", save.is_disabled(), True)
    type_into_editor(page, "def gamma():\n\treturn 2")
    expect("save: the button enables once the buffer is edited", save.is_enabled(), True)
    resp = clicked_response(page, "/api/scripts/content/", "POST", save.click)
    expect("save: Save script POSTs the buffer and the gateway accepts it", resp.status, 200)
    page.wait_for_selector(".workspace-notice")
    expect("save: the toolbar says Saved", toolbar_notice(page), f"Saved {PKG}/gamma.")
    expect("save: the bytes on the gateway are exactly the typed text, tab kept, no trailing newline",
           read_disk(PROJECT, f"{PKG}/gamma"), "def gamma():\n\treturn 2")
    expect("save: the button is disabled again once saved", save.is_disabled(), True)
    expect("save: the tab shows no unsaved dot", page.locator(".tab-dirty").count(), 0)

    # second save, so there is something to restore
    type_into_editor(page, "def gamma():\n\treturn 3")
    save.click()
    page.wait_for_function("() => document.querySelector('.workspace-notice')?.innerText.startsWith('Saved') "
                           "&& !document.querySelector('.tab-dirty')")
    expect("save: the second save reached the gateway", read_disk(PROJECT, f"{PKG}/gamma"), "def gamma():\n\treturn 3")

    # ---- History ----
    hist = clicked_response(page, "/api/history?", "GET", lambda: doc_menu(page, "History"))
    versions = hist.json()
    expect("history: GET /api/history lists the versions this IDE saved, newest first",
           [v["size"] for v in versions["versions"]], [len("def gamma():\n\treturn 3"), len("def gamma():\n\treturn 2"), len("x = 1")])
    dialog = page.get_by_role("dialog", name=f"Local history for {PKG}/gamma")
    expect("history: the dialog opens", dialog.count(), 1)
    oldest = dialog.locator(".history-version").nth(2)
    oldest_id = versions["versions"][2]["id"]
    with page.expect_response(lambda r: "/api/history/content?" in r.url and f"id={oldest_id}" in r.url) as pending:
        oldest.click()
    content = pending.value
    expect("history: GET /api/history/content returns the version's exact source",
           content.text(), "x = 1")
    expect("history: the preview shows the selected version", dialog.locator(".history-source").inner_text(), "x = 1")
    dialog.get_by_role("button", name="Load into editor").click()
    expect("history: Load into editor puts the old text in the buffer, unsaved",
           [editor(page).inner_text(), page.locator(".tab-dirty").count()], ["x = 1", 1])
    expect("history: loading writes nothing to the gateway until saved",
           read_disk(PROJECT, f"{PKG}/gamma"), "def gamma():\n\treturn 3")
    save.click()
    page.wait_for_function("() => !document.querySelector('.tab-dirty')")
    expect("history: saving the restored text puts the old version on the gateway",
           read_disk(PROJECT, f"{PKG}/gamma"), "x = 1")

    # ---- Rename ----
    doc_menu(page, "Rename")
    rd = page.get_by_role("dialog", name="Rename gamma")
    expect("rename: the dialog opens named for the script", rd.count(), 1)
    rd.get_by_label("New name").fill("delta")
    resp = clicked_response(page, "/api/scripts/rename", "POST", rd.get_by_role("button", name="Rename", exact=True).click)
    expect("rename: POST /api/scripts/rename moves the script",
           [resp.status, resp.json().get("path")], [200, LIB + f"{PKG}/delta"])
    expect("rename: the file is at the new path on the gateway, with the same source",
           read_disk(PROJECT, f"{PKG}/delta"), "x = 1")
    expect("rename: nothing is left at the old path", disk_exists(PROJECT, f"{PKG}/gamma"), False)
    page.wait_for_selector(".workspace-notice")
    expect("rename: the toolbar says Renamed", toolbar_notice(page), "Renamed to delta.")
    expect("rename: the open tab follows the script to its new path",
           [page.locator(f".cm-content[aria-label='Code editor: {LIB}{PKG}/gamma']").count(),
            page.locator(f".cm-content[aria-label='Code editor: {LIB}{PKG}/delta']").count()], [0, 1])
    expect("rename: the offered call-site search runs for the old module name",
           page.locator(".search-panel-status").inner_text().startswith(f"0 results for \u201c{PKG}.gamma\u201d"), True)
    page.get_by_role("button", name="Scripting", exact=True).click()
    expect("rename: the tree lists the new name and not the old",
           [row(page, "delta").count(), row(page, "gamma").count()], [1, 0])
    row(page, "delta").click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/delta']")
    expect("rename: the renamed script opens with its source", editor(page).inner_text(), "x = 1")

    # ---- settings strip ----
    cur = api(page, "GET", f"api/scripts/attributes/{enc(LIB + f'{PKG}/delta')}?project={PROJECT}")
    expect("settings: GET /api/scripts/attributes reports the editable hintScope",
           [cur["status"], cur["json"]["editable"]], [200, ["hintScope"]])
    strip = page.locator(".config-strip")
    field = strip.locator("select").first
    before = cur["json"]["attributes"]["hintScope"]
    wanted = next(o for o in field.locator("option").evaluate_all("els => els.map(e => e.value)") if o != str(before))
    field.select_option(wanted)
    save = page.get_by_role("button", name="Save script")
    expect("settings: the one Save button enables on a settings edit alone",
           save.is_enabled(), True)
    expect("settings: the strip has no Save button of its own", strip.get_by_role("button", name="Save settings").count(), 0)
    resp = clicked_response(page, "/api/scripts/attributes/", "POST", save.click)
    expect("settings: POST /api/scripts/attributes accepts the change", resp.status, 200)
    after = api(page, "GET", f"api/scripts/attributes/{enc(LIB + f'{PKG}/delta')}?project={PROJECT}")["json"]["attributes"]["hintScope"]
    expect("settings: the gateway now holds the new hint scope", str(after), wanted)
    _, resource = sh(f"cat {PROJECTS_DIR}/{PROJECT}/{LIB}{PKG}/delta/resource.json")
    expect("settings: resource.json on disk carries the new hint scope",
           json.loads(resource)["attributes"]["hintScope"], after)
    expect("settings: Save disables again once the settings are saved", save.is_disabled(), True)

    # ---- Rename with work unsaved: the tab follows, and keeps it ----
    type_into_editor(page, "x = 2  # typed before the rename")
    field.select_option(str(before))
    doc_menu(page, "Rename")
    rd = page.get_by_role("dialog", name="Rename delta")
    rd.get_by_label("New name").fill("epsilon")
    clicked_response(page, "/api/scripts/rename", "POST", rd.get_by_role("button", name="Rename", exact=True).click)
    page.get_by_role("button", name="Scripting", exact=True).click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/epsilon']")
    expect("rename: unsaved text and settings go with the renamed tab, still unsaved",
           [editor(page).inner_text(), field.input_value(),
            page.locator(".tab-strip").get_by_label("unsaved changes").count()],
           ["x = 2  # typed before the rename", str(before), 1])
    clicked_response(page, "/api/scripts/attributes/", "POST", save.click)
    page.wait_for_function("() => !document.querySelector('.tab-dirty')")
    moved = api(page, "GET", f"api/scripts/attributes/{enc(LIB + f'{PKG}/epsilon')}?project={PROJECT}")
    expect("rename: saving the renamed tab writes its text and settings to the new path and recreates nothing",
           [read_disk(PROJECT, f"{PKG}/epsilon"), str(moved["json"]["attributes"]["hintScope"]),
            disk_exists(PROJECT, f"{PKG}/delta")],
           ["x = 2  # typed before the rename", str(before), False])


def set_attributes(page, project, path, attributes):
    """Set a script's resource.json settings through the IDE's own attributes route."""
    cur = api(page, "GET", script_route(path, project))
    r = api(page, "POST", f"api/scripts/attributes/{enc(path)}?project={project}",
            {"attributes": attributes}, {"If-Match": cur["etag"]})
    assert r["status"] == 200, f"attributes {path}: {r['status']} {r['text'][:200]}"


def disk_attributes(project, path):
    """The `attributes` of a resource's resource.json, read off the gateway's disk."""
    _, out = sh(f"cat {PROJECTS_DIR}/{project}/{path}/resource.json")
    return json.loads(out).get("attributes") if out.strip() else None


MODIFICATION_STAMP = ("lastModification", "lastModificationSignature")


def signature_of(page, project, path):
    """The signature the gateway's own listing gives a script, or None when it lists none."""
    listing = api(page, "GET", f"api/scripts?project={project}")["json"]["scripts"]
    return next((s["signature"] for s in listing if s["path"] == path), None)


def stamp_on_disk(page, project, path, **flags):
    """Give a resource the modification stamp a Designer save leaves, and any `flags` (restricted, documentation,
    overridable), written to its resource.json and scanned in: returns once the gateway lists the new version."""
    before = signature_of(page, project, path)
    _, out = sh(f"cat {PROJECTS_DIR}/{project}/{path}/resource.json")
    meta = dict(json.loads(out), **flags)
    meta["attributes"].update({"lastModification": {"actor": "designer-user", "timestamp": "2026-01-02T03:04:05Z"},
                               "lastModificationSignature": "deadbeef" * 8})
    sh(f"cat > {PROJECTS_DIR}/{project}/{path}/resource.json <<'EOF'\n{json.dumps(meta)}\nEOF", check=True)
    run_jython(page, "system.project.requestScan()\n")
    wait_for(lambda: signature_of(page, project, path) not in (None, before), "the gateway to list the stamped version")


def stamp_keys(project, path):
    return sorted(k for k in (disk_attributes(project, path) or {}) if k in MODIFICATION_STAMP)


def t_inherit(page):
    """An inherited script: GET inherited, Override in <project>, Compare with parent, discard."""
    write_script(page, PARENT, SHARED_PATH, "def shared():\n\treturn 'parent'")
    set_attributes(page, PARENT, SHARED_PATH, {"hintScope": 1})   # Gateway: not the default a create gets
    stamp_on_disk(page, PARENT, SHARED_PATH, restricted=True, documentation="the parent's notes")   # as a Designer save
    open_ide(page, CHILD)
    group_header(page, "Project Library").click()
    page.locator(f"{TREE} button.file-tree-package", has_text="edinh").click()
    shared = row(page, "shared")
    expect("inherit: the child lists the parent's script with an inherited badge",
           [shared.count(), shared.locator(".badge-inherited").count()], [1, 1])
    expect("inherit: an inherited script has no delete button",
           page.locator(f"{TREE} .file-tree-delete, {TREE} .file-tree-discard").count(), 0)
    content = clicked_response(page, "/api/scripts/content/", "GET", shared.click)
    expect("inherit: opening an inherited script reads the parent's source through the child's content route",
           [content.status, content.text()], [200, "def shared():\n\treturn 'parent'"])
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {SHARED_PATH}']")
    note = page.locator(".inherited-note")
    expect("inherit: the tab says it is read-only and inherited from the parent",
           note.inner_text().startswith(f"Read-only \u2014 inherited from {PARENT}"), True)
    expect("inherit: Compare with parent is not offered before overriding",
           (page.get_by_role("button", name="Document actions").click(),
            page.get_by_role("menuitem", name="Compare with parent").is_disabled(),
            page.keyboard.press("Escape"))[1], True)
    editor(page).click()
    page.keyboard.insert_text("zzz")
    expect("inherit: typing into an inherited script changes nothing", editor(page).inner_text(),
           "def shared():\n\treturn 'parent'")

    page.get_by_role("button", name=f"Override in {CHILD}").click()
    expect("inherit: Override in <project> unlocks the buffer and says the copy is created on save",
           page.locator(".inherited-note.is-override").inner_text().startswith(f"Overriding {PARENT}"), True)
    expect("inherit: Override alone writes nothing to the child project",
           disk_exists(CHILD, "edinh/shared"), False)
    type_into_editor(page, "def shared():\n\treturn 'child'")
    page.get_by_role("button", name="Save script").click()
    page.wait_for_function("() => document.querySelector('.workspace-notice')?.innerText.startsWith('Saved')")
    expect("inherit: saving creates the child's own copy on the gateway",
           read_disk(CHILD, "edinh/shared"), "def shared():\n\treturn 'child'")
    expect("inherit: the child's copy keeps the parent's hint scope (Gateway), read from the gateway",
           (disk_attributes(CHILD, SHARED_PATH) or {}).get("hintScope"), 1)
    meta = json.loads(sh(f"cat {PROJECTS_DIR}/{CHILD}/{SHARED_PATH}/resource.json", check=True)[1])
    expect("inherit: the child's copy keeps the parent's documentation and is not restricted, as a Designer override is",
           [meta.get("documentation"), meta.get("restricted")], ["the parent's notes", False])
    write_script(page, CHILD, LIB + "edinh/plain", "x = 'a new script'")
    expect("inherit: the child's copy has the modification stamp a new script gets, not the parent's",
           stamp_keys(CHILD, SHARED_PATH), stamp_keys(CHILD, LIB + "edinh/plain"))
    expect("inherit: the parent's copy is untouched",
           read_disk(PARENT, "edinh/shared"), "def shared():\n\treturn 'parent'")
    expect("inherit: the tree now marks it override",
           row(page, "shared").locator(".badge-override").count(), 1)

    inh = clicked_response(page, "/api/scripts/inherited/", "GET",
                           lambda: doc_menu(page, "Compare with parent"))
    expect("compare: GET /api/scripts/inherited returns the parent's source and names the parent",
           [inh.status, inh.text(), inh.headers.get("x-parent-project")],
           [200, "def shared():\n\treturn 'parent'", PARENT])
    dialog = page.get_by_role("dialog", name=f"Compare {SHARED} with the parent project")
    expect("compare: the dialog opens", dialog.count(), 1)
    page.wait_for_selector(".parentdiff-row")
    rows = dialog.locator(".parentdiff-row")
    kinds = rows.evaluate_all("els => els.map(e => [e.className.replace('parentdiff-row is-', ''), e.innerText.replace(/\\n/g, '').trim()])")
    changed = [k[0] for k in kinds if k[0] != "same"]
    expect("compare: exactly one line removed and one added", changed, ["removed", "added"])
    texts = [k[1] for k in kinds if k[0] != "same"]
    expect("compare: the removed line is the parent's and the added line is the override's",
           ["parent" in texts[0], "child" in texts[1]] if len(texts) == 2 else texts, [True, True])
    expect("compare: the status counts the differing lines",
           dialog.locator(".parentdiff-status").inner_text().startswith("2 lines differ from " + PARENT), True)
    dialog.locator(".parentdiff-foot").get_by_role("button", name="Close").click()
    expect("compare: Close dismisses it", page.get_by_role("dialog", name=f"Compare {SHARED} with the parent project").count(), 0)

    # discard the override: the delete route on an override only removes the child's copy
    listed = next(x for x in api(page, "GET", f"api/scripts?project={CHILD}")["json"]["scripts"] if x["path"] == SHARED_PATH)
    expect("inherit: the listing names the parent an override returns to (owner is the open project)",
           [listed["origin"], listed["owner"], listed.get("inheritedFrom")], ["override", CHILD, PARENT])
    expect("inherit: the tree's tooltip for an override names the parent",
           row(page, "shared").locator(".badge-override").get_attribute("title"),
           f"Overrides the copy inherited from {PARENT}. Discarding the override returns to it.")
    page.get_by_label("Discard overrides on shared").click()
    expect("inherit: the discard dialog says the script returns to the parent's version",
           page.locator("[role=alertdialog] strong").nth(1).inner_text(), PARENT)
    page.locator("[role=alertdialog]").get_by_role("button", name="Discard overrides").click()
    page.wait_for_selector("[role=alertdialog]", state="detached")
    page.wait_for_timeout(500)
    expect("inherit: discarding the override removes only the child's copy",
           [disk_exists(CHILD, "edinh/shared"), disk_exists(PARENT, "edinh/shared")], [False, True])
    expect("inherit: the tree shows it inherited again",
           row(page, "shared").locator(".badge-inherited").count(), 1)

    # A timer overridden by saving its text keeps the parent's settings.
    settings = {"delay": 12345, "enabled": False, "fixedDelay": True, "sharedThread": False}
    write_script(page, PARENT, INH_TIMER, "print 'parent tick'")
    set_attributes(page, PARENT, INH_TIMER, settings)
    open_ide(page, CHILD)
    group_header(page, "Gateway Events").click()
    timer_group = page.locator(f"{TREE} button.file-tree-package", has_text=re.compile("^Timer"))
    if timer_group.get_attribute("aria-expanded") != "true":
        timer_group.click()
    row(page, "EdInhTick").click()
    page.wait_for_selector(".cm-content")
    page.get_by_role("button", name=f"Override in {CHILD}").click()
    type_into_editor(page, "print 'child tick'")
    page.get_by_role("button", name="Save script").click()
    page.wait_for_function("() => document.querySelector('.workspace-notice')?.innerText.startsWith('Saved')")
    expect("inherit: the child's timer keeps the parent's delay, enabled and thread settings, read from the gateway",
           disk_attributes(CHILD, INH_TIMER), settings)

    # A script whose parent says overridable: false. The gateway would take the child's copy and go on
    # running the parent's, so every write is refused; t_locked_by_the_parent has the saves.
    write_script(page, PARENT, LIB + "edinh/locked", "x = 'parent'")
    stamp_on_disk(page, PARENT, LIB + "edinh/locked", overridable=False)
    # The two writes that can put a copy over it without opening it. A rename that went through would also delete the script.
    mover, locked = LIB + "edinh/mover", LIB + "edinh/locked"
    write_script(page, CHILD, mover, "x = 'moved'")
    moved = api(page, "POST", f"api/scripts/rename?project={CHILD}", {"path": mover, "newPath": locked},
                {"If-Match": signature_of(page, CHILD, mover)})
    expect("inherit: a rename onto a script the parent does not let be overridden is refused and moves nothing",
           [moved["status"], "does not allow 'edinh/locked' to be overridden" in moved["text"],
            disk_exists(CHILD, "edinh/mover"), disk_exists(CHILD, "edinh/locked")], [409, True, True, False])
    one = f"&path={enc(locked)}"
    row_said = page.evaluate(
        """async ([session, from, to]) => {
          const get = {credentials: 'include'};
          const csrf = (await (await fetch(session, get)).json()).csrfToken;
          const zip = await (await fetch(from, get)).blob();
          const r = await fetch(to, {method: 'POST', credentials: 'include', headers: {'X-CSRF-Token': csrf}, body: zip});
          return (await r.json()).results[0];
        }""", [f"{SPA}api/auth/session", f"{SPA}api/scripts/export?project={PARENT}{one}",
                f"{SPA}api/scripts/import?project={CHILD}{one}"])
    expect("inherit: an import over a script the parent does not let be overridden says failed and why, and writes nothing",
           [row_said["status"], "does not allow 'edinh/locked' to be overridden" in row_said.get("detail", ""),
            disk_exists(CHILD, "edinh/locked")], ["failed", True, False])

    # The New dialog on a listing read before the parent got the name: every read of it is answered with that one.
    listing_url = re.compile(rf"/api/scripts\?project={CHILD}$")
    open_ide(page, CHILD)
    stale = api(page, "GET", f"api/scripts?project={CHILD}")["text"]
    page.route(listing_url, lambda route: route.fulfill(status=200, content_type="application/json", body=stale))
    write_script(page, PARENT, LIB + "edinh/later", "x = 'parent'")
    page.get_by_label("New library script").click()
    page.fill("#newscript-name", "edinh/later")
    created = clicked_response(page, "/api/scripts/content/", "POST",
                               page.get_by_role("button", name="Create", exact=True).click)
    wait_for(lambda: page.locator(".newscript-problem").count() or not page.locator("#newscript-name").count(),
             "the dialog to say how the create went")
    said = " ".join(page.locator(".newscript-problem").all_inner_texts())
    expect("inherit: New library script on a stale listing is refused for an inherited name, names it and writes nothing",
           [created.status, "'edinh/later' already exists" in said and "Refresh" in said,
            disk_exists(CHILD, "edinh/later")], [409, True, False])
    page.unroute(listing_url)

    # The same for Startup, whose first save sends its key: the row still says not defined, and the page asks.
    open_ide(page, CHILD)
    stale = api(page, "GET", f"api/scripts?project={CHILD}")["text"]
    page.route(listing_url, lambda route: route.fulfill(status=200, content_type="application/json", body=stale))
    written = api(page, "POST", script_route("ignition/startup", PARENT),
                  {"source": "print 'parent'", "key": "onStartup.py"})
    assert written["status"] == 200, written
    events = group_header(page, "Gateway Events")
    if events.get_attribute("aria-expanded") != "true":
        events.click()
    page.locator(f"{TREE} .file-tree-item", has_text="Startup").click()
    page.wait_for_selector(".cm-content")
    type_into_editor(page, "print 'child'")
    first = clicked_response(page, "/api/scripts/content/", "POST",
                             page.get_by_role("button", name="Save script").click)
    wait_for(lambda: page.locator(".conflict-dialog").count() or page.locator(".workspace-notice").count(),
             "the page to say how the save went")
    shown = " ".join(page.locator(".conflict-dialog").all_inner_texts())
    expect("inherit: the first save of a Startup script on a stale listing is refused when the parent has one, and asks",
           [first.status, "'startup' already exists" in first.text() and "Refresh" in first.text(),
            "print 'parent'" in shown, sh(f"test -e {PROJECTS_DIR}/{CHILD}/ignition/startup")[0] != 0],
           [409, True, True, True])
    page.unroute(listing_url)


def open_library(page, project=CHILD, package="edinh"):
    open_ide(page, project)
    if group_header(page, "Project Library").get_attribute("aria-expanded") != "true":
        group_header(page, "Project Library").click()
    pkg = page.locator(f"{TREE} button.file-tree-package", has_text=package)
    if pkg.get_attribute("aria-expanded") != "true":
        pkg.click()


def open_script(page, leaf, path):
    row(page, leaf).click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {path}']")


def save_said(page):
    """Whether a save has ended on screen, however it did: a notice other than the parse check's, or a dialog."""
    return page.locator("[role=dialog]").count() or (
        page.locator(".workspace-notice").count() and not toolbar_notice(page).startswith("Checking"))


def lock_in_parent(page, path):
    """The parent says overridable: false, in its resource.json, scanned in."""
    stamp_on_disk(page, PARENT, path, overridable=False)


def child_source(page, path):
    """What the gateway uses in the child project, read through its content route."""
    return api(page, "GET", script_route(path, CHILD))["text"]


def script_zip(page, project, *paths):
    """The module's own export of these scripts, as bytes."""
    query = "".join(f"&path={enc(p)}" for p in paths)
    return bytes(page.evaluate(
        "async (url) => Array.from(new Uint8Array(await (await fetch(url, {credentials: 'include'})).arrayBuffer()))",
        f"{SPA}api/scripts/export?project={project}{query}"))


def import_route(page, project, archive, paths, override=()):
    """POST /api/scripts/import, and the row it answers for each path."""
    query = "".join(f"&path={enc(p)}" for p in paths) + "".join(f"&override={enc(p)}" for p in override)
    answer = page.evaluate(
        """async ([session, url, bytes]) => {
          const csrf = (await (await fetch(session, {credentials: 'include'})).json()).csrfToken;
          const r = await fetch(url, {method: 'POST', credentials: 'include', headers: {'X-CSRF-Token': csrf},
                                      body: new Uint8Array(bytes)});
          return await r.json();
        }""", [f"{SPA}api/auth/session", f"{SPA}api/scripts/import?project={project}{query}", list(archive)])
    return {r["path"]: r for r in answer["results"]}


def fits(page, dialog, buttons, allowed=()):
    """At each size: no scroll fault, and every one of the dialog's buttons whole and on screen."""
    seen = at_each_size(page, lambda: [in_view(dialog)] + [
        in_view(dialog.get_by_role("button", name=name, exact=True)) for name in buttons], allowed)
    return [seen, all(not faults and all(shown) for faults, shown in seen.values())]


def t_take_an_inherited_name(page):
    """A rename or an import onto a name the parent has: the route refuses until it is confirmed, and the page asks."""
    taken, other, mover = LIB + "edinh/taken", LIB + "edinh/other", LIB + "edinh/mover"
    for path in (taken, other):
        write_script(page, PARENT, path, "x = 'parent'")
    write_script(page, CHILD, mover, "x = 'moved'")

    def held():
        """[the mover's file, the child's own copy at the name, the parent's, what the child uses there]"""
        return [read_disk(CHILD, "edinh/mover"), read_disk(CHILD, "edinh/taken"), read_disk(PARENT, "edinh/taken"),
                child_source(page, taken)]

    untouched = ["x = 'moved'", None, "x = 'parent'", "x = 'parent'"]
    refused = api(page, "POST", f"api/scripts/rename?project={CHILD}", {"path": mover, "newPath": taken},
                  {"If-Match": signature_of(page, CHILD, mover)})
    elsewhere = api(page, "POST", f"api/scripts/rename?project={CHILD}",
                    {"path": mover, "newPath": taken, "override": [other]}, {"If-Match": signature_of(page, CHILD, mover)})
    expect("rename route: a script onto an inherited name nobody confirmed is a 409 naming it and its project, and moves nothing",
           [refused["status"], (refused["json"] or {}).get("overrides"), elsewhere["status"], held()],
           [409, [{"path": taken, "owner": PARENT}], 409, untouched])
    if held() != untouched:   # only when the check above failed: the ones below are of the page
        delete_script(page, CHILD, taken)
        write_script(page, CHILD, mover, "x = 'moved'")

    open_library(page)
    open_script(page, "mover", mover)
    doc_menu(page, "Rename")
    rename = page.get_by_role("dialog", name="Rename mover")
    rename.get_by_role("textbox").fill("taken")
    clicked_response(page, "/api/scripts/rename", "POST", rename.get_by_role("button", name="Rename", exact=True).click)
    ask = page.get_by_role("alertdialog")
    wait_for(lambda: ask.count() or page.locator(".workspace-notice").count(), "the page to ask or say how it went")
    said = ask.inner_text() if ask.count() else ""
    expect("rename: a name the parent has is asked about first, naming the script, this project and the parent",
           [f"Override edinh.taken in {CHILD}?" in said, f"inherited from {PARENT}" in said.replace("\n", " "), held()],
           [True, True, untouched])
    seen, ok = fits(page, ask, ["Cancel", f"Override in {CHILD}"])
    expect("rename: the override question fits at 1366x640 and 1920x1080 with no page scroll or stray scroll bar",
           ok, True, "" if ok else str(seen))
    ask.get_by_role("button", name="Cancel").click()
    page.wait_for_timeout(700)
    expect("rename: Cancel on that question changes nothing on the gateway, and the rename dialog is still there",
           [ask.count(), rename.count(), held()], [0, 1, untouched])
    rename.get_by_role("button", name="Rename", exact=True).click()
    ask.get_by_role("button", name=f"Override in {CHILD}").click()
    wait_for(lambda: page.locator(".workspace-notice", has_text="Renamed to taken").count(), "the page to say Renamed")
    expect("rename: Override in <project> moves the script there, and leaves the parent's copy alone",
           held(), [None, "x = 'moved'", "x = 'parent'", "x = 'moved'"])

    # The same for an import. The zip is the module's own export of the parent's three scripts.
    third = LIB + "edinh/nolock"
    write_script(page, PARENT, third, "x = 'parent'")
    lock_in_parent(page, third)
    fresh = LIB + "edinh/fresh"
    write_script(page, "Other", other, "x = 'imported'")
    write_script(page, "Other", third, "x = 'imported'")
    write_script(page, "Other", fresh, "x = 'imported'")
    archive = script_zip(page, "Other", other, third, fresh)
    answer = import_route(page, CHILD, archive, [other])[other]
    expect("import route: a script over an inherited one nobody confirmed says failed, names the parent and writes nothing",
           [answer["status"], f"inherited from {PARENT}" in answer.get("detail", ""), disk_exists(CHILD, "edinh/other"),
            child_source(page, other)], ["failed", True, False, "x = 'parent'"])
    if disk_exists(CHILD, "edinh/other"):   # only when the check above failed
        delete_script(page, CHILD, other)

    open_library(page)
    page.locator("input[aria-label='Choose a resource zip to import']").set_input_files(
        files=[{"name": "inherited.zip", "mimeType": "application/zip", "buffer": archive}])
    dialog = page.get_by_role("dialog", name="Import project resources")
    dialog.wait_for(timeout=15000)

    def listed(name):
        line = dialog.locator(".import-row").filter(has=page.locator(".import-name", has_text=name))
        box = line.get_by_role("checkbox")
        return [" ".join(line.inner_text().lower().split()), box.is_checked(), box.is_enabled()]

    expect("import: the list marks the script that overrides, and one the parent locks cannot be ticked and says why",
           [listed("edinh.other"), listed("edinh.nolock"), listed("edinh.fresh")],
           [["edinh.other overrides", True, True],
            [f"edinh.nolock {PARENT.lower()} does not allow it to be overridden", False, False],
            ["edinh.fresh new", True, True]])
    seen, ok = fits(page, dialog, ["Cancel", "Import 2"])
    expect("import: the list with an override and a locked script fits at 1366x640 and 1920x1080 with no stray scroll bar",
           ok, True, "" if ok else str(seen))
    posts = []
    page.on("request", lambda r: posts.append(r.url) if r.method == "POST" and "/api/scripts/import?" in r.url else None)
    dialog.get_by_role("button", name="Import 2").click()
    wait_for(lambda: ask.count() or posts, "the page to ask or send the import")
    said = ask.inner_text() if ask.count() else ""
    asked = [f"Override edinh.other in {CHILD}?" in said, posts[:]]
    if ask.count():
        ask.get_by_role("button", name="Cancel").click()
        page.wait_for_timeout(700)
    expect("import: a script the parent has is asked about before anything is sent, and Cancel writes nothing",
           [asked, posts, disk_exists(CHILD, "edinh/other"), disk_exists(CHILD, "edinh/fresh")],
           [[True, []], [], False, False])
    dialog.get_by_role("button", name="Import 2").click()
    ask.get_by_role("button", name=f"Override in {CHILD}").click()
    dialog.locator(".import-report").wait_for(timeout=15000)
    expect("import: Override in <project> writes the ticked scripts, and leaves the parent's copies alone",
           [read_disk(CHILD, "edinh/other"), read_disk(CHILD, "edinh/fresh"), read_disk(PARENT, "edinh/other"),
            disk_exists(CHILD, "edinh/nolock"), child_source(page, other)],
           ["x = 'imported'", "x = 'imported'", "x = 'parent'", False, "x = 'imported'"])


def t_locked_by_the_parent(page):
    """overridable: false in the parent: Override is not offered, and a tab on the project's own copy cannot save."""
    own, locked = LIB + "edinh/own", LIB + "edinh/locked"
    write_script(page, PARENT, own, "x = 'parent'")
    write_script(page, PARENT, locked, "x = 'parent'")
    lock_in_parent(page, locked)
    r = api(page, "GET", script_route(own, CHILD))
    made = api(page, "POST", script_route(own, CHILD), {"source": "x = 'child'"}, {"If-Match": r["etag"]})
    assert made["status"] == 200, made

    open_library(page)
    open_script(page, "locked", locked)
    note = page.locator(".inherited-note")
    expect("locked: Override is not offered on a script the parent locks, and the tab says why",
           [page.get_by_role("button", name=f"Override in {CHILD}").count(), note.inner_text()],
           [0, f"Read-only \u2014 inherited from {PARENT}, which does not allow it to be overridden"])
    seen = at_each_size(page, lambda: in_view(note.locator(".inherited-note-text")))
    ok = all(not faults and shown for faults, shown in seen.values())
    expect("locked: that note is shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar",
           ok, True, "" if ok else str(seen))
    row(page, "locked").click(button="right")
    rename = page.get_by_role("menuitem", name="Rename…")
    expect("locked: the tree's menu greys Rename and gives the same reason, not to override it",
           [rename.is_disabled(), rename.get_attribute("title"), row(page, "locked").locator(".badge-inherited").get_attribute("title")],
           [True, f"Inherited from a parent project: {PARENT} does not allow it to be overridden",
            f"Inherited from {PARENT}. {PARENT} does not allow it to be overridden."])
    page.keyboard.press("Escape")

    # The project's own copy, open while the parent stops allowing one.
    open_script(page, "own", own)
    signature = signature_of(page, CHILD, own)
    lock_in_parent(page, own)
    wait_for(lambda: child_source(page, own) == "x = 'parent'", "the gateway to use the parent's copy in the child")
    code = page.locator(f".cm-content[aria-label='Code editor: {own}']")   # the first tab's is hidden behind it
    code.click()
    page.keyboard.press("Control+a")
    page.keyboard.insert_text("x = 'typed'")
    first = clicked_response(page, "/api/scripts/content/", "POST", page.get_by_role("button", name="Save script").click)
    wait_for(lambda: save_said(page), "the page to say how the save went")
    why = f"The parent project does not allow 'edinh/own' to be overridden, so nothing was written. The gateway uses the parent's copy, not the one in {CHILD}"  # noqa: E501
    expect("locked: saving a tab on the project's own copy, locked by the parent since, is refused, says the gateway uses "
           "the parent's copy, and keeps the text",
           [first.status, " ".join(page.locator(".workspace-notice").all_inner_texts()),
            page.locator("[role=dialog]").count(), code.inner_text(),
            read_disk(CHILD, "edinh/own"), child_source(page, own)],
           [409, f"Could not save edinh/own: {why}", 0, "x = 'typed'", "x = 'child'", "x = 'parent'"])
    listed = signature_of(page, CHILD, own)
    gone = [api(page, "DELETE", script_route(own, CHILD), None, {"If-Match": listed}),
            api(page, "POST", "api/scripts/rename?project=" + CHILD, {"path": own, "newPath": own + "2"}, {"If-Match": listed})]
    expect("locked: a delete and a rename of that copy with the signature the gateway lists give the same reason, not that it changed",
           [[each["status"], each["json"].get("error"), each["json"].get("locked")] for each in gone] + [read_disk(CHILD, "edinh/own")],
           [[409, why, True], [409, why, True], "x = 'child'"])
    note.wait_for(timeout=15000)
    expect("locked: the note above that tab then says it cannot be saved, and why",
           note.inner_text(), f"Cannot be saved \u2014 the gateway uses the copy from {PARENT}, which does not allow it to be overridden")
    seen = at_each_size(page, lambda: [in_view(note.locator(".inherited-note-text")),
                                       in_view(page.locator(".workspace-notice").first)])
    ok = all(not faults and all(shown) for faults, shown in seen.values())
    expect("locked: the refusal and that note are shown whole at 1366x640 and 1920x1080 with no stray scroll bar",
           ok, True, "" if ok else str(seen))
    settings = api(page, "POST", f"api/scripts/attributes/{enc(own)}?project={CHILD}", {"attributes": {"hintScope": 1}},
                   {"If-Match": signature})
    archive = script_zip(page, CHILD, own)
    imported = import_route(page, CHILD, archive, [own])[own]
    expect("locked: the settings and import routes refuse the project's own copy for the same reason, and write nothing",
           [settings["status"], settings["json"].get("error"), imported["status"],
            "does not allow 'edinh/own' to be overridden" in imported.get("detail", ""),
            (disk_attributes(CHILD, own) or {}).get("hintScope")], [409, why, "failed", True, 2])

    # Staged before the parent locked it: the save is what finds out.
    staged = LIB + "edinh/staged"
    write_script(page, PARENT, staged, "x = 'parent'")
    open_library(page)
    open_script(page, "staged", staged)
    page.get_by_role("button", name=f"Override in {CHILD}").click()
    lock_in_parent(page, staged)
    type_into_editor(page, "x = 'child'")
    refused = clicked_response(page, "/api/scripts/content/", "POST",
                               page.get_by_role("button", name="Save script").click)
    wait_for(lambda: save_said(page), "the page to say how the save went")
    expect("inherit: saving over a script the parent does not let be overridden is refused, says so and writes nothing",
           [refused.status, "does not allow 'edinh/staged' to be overridden" in toolbar_notice(page),
            disk_exists(CHILD, "edinh/staged"), editor(page).inner_text()], [409, True, False, "x = 'child'"])


def endpoint_on_disk(page, project, name, files, **flags):
    """A Python Web Dev endpoint written to the project's folder and scanned in, once the gateway lists it."""
    base = f"{PROJECTS_DIR}/{project}/{WD}/{name}"
    config = json.dumps({"resource-type": "python-resource",
                         **{key[:-3]: {"enabled": True, "require-auth": False} for key in files}})
    meta = {"scope": "A", "version": 1, "restricted": False, "overridable": True,
            "files": ["config.json", *files], "attributes": {}, **flags}
    sh(f"mkdir -p {base} && cat > {base}/resource.json <<'EOF'\n{json.dumps(meta)}\nEOF\n"
       f"cat > {base}/config.json <<'EOF'\n{config}\nEOF", check=True)
    for key, source in files.items():
        sh(f"cat > {base}/{key} <<'EOF'\n{source}\nEOF", check=True)
    run_jython(page, "system.project.requestScan()\n")
    wait_for(lambda: signature_of(page, project, f"{WD}/{name}"), f"the gateway to list {name}")


def t_web_dev_again(page):
    """'Create it again' on a method whose endpoint has come back from the parent without it, and a locked endpoint."""
    path = f"{WD}/{INH_AGAIN}"
    get_py = "def doGet(request, session):\n\treturn {'json': {'who': 'parent'}}"
    post_py = "def doPost(request, session):\n\treturn {'json': {'who': 'mine'}}"
    endpoint_on_disk(page, CHILD, INH_AGAIN, {"doPost.py": post_py})
    nav = page.locator("nav[aria-label='Web Dev']")

    def reveal(name):
        if not nav.is_visible():   # the button of the view already open closes it
            page.get_by_role("button", name="Web Dev", exact=True).click()
        endpoint = nav.locator(".file-tree-package", has_text=name).first
        endpoint.wait_for(timeout=10000)
        if endpoint.get_attribute("aria-expanded") != "true":
            endpoint.click()

    open_ide(page, CHILD)
    reveal(INH_AGAIN)
    nav.locator(".file-tree-item", has_text="doPost").first.click()
    page.wait_for_selector(".cm-content", timeout=15000)
    api(page, "DELETE", script_route(path, CHILD), None, {"If-Match": signature_of(page, CHILD, path)})
    typed = post_py.replace("mine", "typed")
    type_into_editor(page, typed)
    page.get_by_role("button", name="Save script").click()
    gone = page.locator(".workspace-savewarn", has_text="no longer on the gateway")
    gone.wait_for(timeout=20000)
    endpoint_on_disk(page, PARENT, INH_AGAIN, {"doGet.py": get_py})
    wait_for(lambda: signature_of(page, CHILD, path), "the child to inherit the endpoint")
    refused = clicked_response(page, "/api/scripts/content/", "POST",
                               gone.get_by_role("button", name="Create it again").click)
    page.locator(".workspace-notice.is-error").wait_for(timeout=15000)
    said = toolbar_notice(page)
    expect("web dev: Create it again, when the parent has gained the endpoint without that method, says to add it from the "
           "tree and then save, and keeps the text",
           [refused.status, f"Press doPost under {INH_AGAIN} in the Web Dev tree to add it, then save this tab." in said,
            f"inherited from {PARENT}" in said, "No such data key" in said, editor(page).inner_text(),
            sh(f"test -e {PROJECTS_DIR}/{CHILD}/{path}")[0] != 0], [409, True, True, False, typed, True])
    seen = at_each_size(page, lambda: in_view(page.locator(".workspace-notice").first))
    ok = all(not faults and shown for faults, shown in seen.values())
    expect("web dev: that message is shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar",
           ok, True, "" if ok else str(seen))
    # Doing what it says.
    reveal(INH_AGAIN)
    clicked_response(page, "/api/scripts/content/", "POST", nav.get_by_title(f"Add doPost to {INH_AGAIN}").click)
    wait_for(lambda: not nav.get_by_title(f"Add doPost to {INH_AGAIN}").count(), "the tree to list doPost")
    kept = editor(page).inner_text()
    page.get_by_role("button", name="Save script").click()
    wait_for(lambda: save_said(page), "the page to say how the save went")
    _, files = endpoint_files(CHILD, INH_AGAIN)
    expect("web dev: adding the method from the tree and saving the kept tab writes its text, beside the parent's doGet",
           [kept, page.locator("[role=dialog]").count(), files.get("doPost.py"), files.get("doGet.py", "").strip()],
           [typed, 0, typed, get_py])

    # An endpoint the parent locks: no method can be added, and its settings cannot be written.
    endpoint_on_disk(page, PARENT, INH_FIXED, {"doGet.py": get_py}, overridable=False)
    wait_for(lambda: signature_of(page, CHILD, f"{WD}/{INH_FIXED}"), "the child to inherit the locked endpoint")
    open_ide(page, CHILD)
    reveal(INH_FIXED)
    add = nav.get_by_title(f"doPost cannot be added to {INH_FIXED}: {PARENT} does not allow it to be overridden")
    expect("web dev: no method can be added to an endpoint the parent locks, and its row says why",
           [add.count(), add.is_disabled() if add.count() else None,
            nav.get_by_title(f"Add doPost to {INH_FIXED}").count()], [1, True, 0])
    endpoint_on_disk(page, CHILD, INH_FIXED, {"doGet.py": get_py})
    before = endpoint_files(CHILD, INH_FIXED)
    config = api(page, "POST", f"api/webdev/config/{enc(f'{WD}/{INH_FIXED}')}?project={CHILD}",
                 {"method": "doGet", "settings": {"enabled": False}, "baseSignature": "any"})
    expect("web dev: the settings route refuses a project's own copy of an endpoint the parent locks, says why and writes nothing",
           [config["status"], f"does not allow '{INH_FIXED}' to be overridden" in config["text"],
            endpoint_files(CHILD, INH_FIXED) == before], [409, True, True])


def served(project, endpoint, method):
    """What the gateway's Web Dev module answers a client that has not signed in: the status."""
    req = urllib.request.Request(f"{GATEWAY_URL}/system/webdev/{project}/{endpoint}", method=method,
                                 data=b"{}" if method == "POST" else None)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def served_text(project, endpoint):
    """What a client that has not signed in gets from a GET: [status, content type, body]."""
    try:
        with urllib.request.urlopen(f"{GATEWAY_URL}/system/webdev/{project}/{endpoint}", timeout=20) as r:
            return [r.status, r.headers.get("Content-Type", "").split(";")[0], r.read().decode()]
    except urllib.error.HTTPError as e:
        return [e.code, "", ""]


def endpoint_files(project, endpoint=INH_WD):
    """Each file of the endpoint as the gateway holds it on disk, resource.json's `files` and the rest by name."""
    base = f"{PROJECTS_DIR}/{project}/{WD}/{endpoint}"
    _, listing = sh(f"ls {base}")
    out = {}
    for name in listing.split():
        if name != "resource.json":
            out[name] = sh(f"cat {base}/{name}")[1]
    _, meta = sh(f"cat {base}/resource.json")
    return [sorted(json.loads(meta)["files"]) if meta.strip() else None, out]


def t_inherit_web_dev(page):
    """An inherited Web Dev endpoint overridden by saving one verb keeps its settings and its other verbs."""
    verb = {"enabled": True, "require-auth": True, "require-https": False, "required-roles": "Administrator",
            "user-source": "", "max-retry-attempts": 3}
    config = json.dumps({"resource-type": "python-resource", "doGet": verb, "doPost": verb})
    get_py = "def doGet(request, session):\n\treturn {'json': {'who': 'parent get'}}"
    post_py = "def doPost(request, session):\n\treturn {'json': {'who': 'parent post'}}"
    base = f"{PROJECTS_DIR}/{PARENT}/{WD}/{INH_WD}"
    meta = {"scope": "A", "version": 1, "restricted": False, "overridable": True,
            "files": ["config.json", "doGet.py", "doPost.py"], "attributes": {}}
    sh(f"mkdir -p {base} && cat > {base}/resource.json <<'EOF'\n{json.dumps(meta)}\nEOF\n"
       f"printf '%s' '{config}' > {base}/config.json && printf '%s' \"{get_py}\" > {base}/doGet.py && "
       f"printf '%s' \"{post_py}\" > {base}/doPost.py", check=True)
    run_jython(page, "system.project.requestScan()\n")
    # The fixture, not a check: the child must serve the parent's endpoint, asking for a sign-in, before the override.
    wait_for(lambda: [served(CHILD, INH_WD, "GET"), served(CHILD, INH_WD, "POST")] == [401, 401],
             "the parent's endpoint to be served in the child, asking for a sign-in", 30)

    open_ide(page, CHILD)
    page.get_by_role("button", name="Web Dev", exact=True).click()
    endpoint = page.locator("nav[aria-label='Web Dev'] .file-tree-package", has_text=INH_WD).first
    endpoint.wait_for(timeout=10000)
    if endpoint.get_attribute("aria-expanded") != "true":
        endpoint.click()
    page.locator("nav[aria-label='Web Dev'] .file-tree-item", has_text="doGet").first.click()
    page.wait_for_selector(".cm-content", timeout=15000)
    page.get_by_role("button", name=f"Override in {CHILD}").click()
    child_get = "def doGet(request, session):\n\treturn {'json': {'who': 'child get'}}"
    type_into_editor(page, child_get)
    page.get_by_role("button", name="Save script").click()
    page.wait_for_function("() => document.querySelector('.workspace-notice')?.innerText.startsWith('Saved')")
    expect("inherit web dev: saving doGet keeps the parent's config.json and doPost in the child's copy, read from the gateway",
           endpoint_files(CHILD),
           [["config.json", "doGet.py", "doPost.py"], {"config.json": config, "doGet.py": child_get, "doPost.py": post_py}])
    expect("inherit web dev: the child's endpoint still refuses GET and POST without sign-in",
           [served(CHILD, INH_WD, "GET"), served(CHILD, INH_WD, "POST")], [401, 401])

    # A text resource, overridden by saving the file it serves. Web Dev 8.3.10 reads only its
    # content type and text, so it asks for no sign-in; the sign-in keys here must still be kept.
    parent_page = {"resource-type": "text-resource", "content-type": "text/css", "doGet": verb,
                   "text": "body { color: red; }"}
    child_text = "body { color: blue; }"
    base = f"{PROJECTS_DIR}/{PARENT}/{WD}/{INH_PAGE}"
    sh(f"mkdir -p {base} && cat > {base}/resource.json <<'EOF'\n{json.dumps(dict(meta, files=['config.json']))}\nEOF\n"
       f"printf '%s' '{json.dumps(parent_page)}' > {base}/config.json", check=True)
    run_jython(page, "system.project.requestScan()\n")
    parent_answer = [200, "text/css", parent_page["text"]]
    wait_for(lambda: served_text(CHILD, INH_PAGE) == parent_answer, "the parent's text to be served in the child", 30)

    open_ide(page, CHILD)
    page.get_by_role("button", name="Web Dev", exact=True).click()
    endpoint = page.locator("nav[aria-label='Web Dev'] .file-tree-package", has_text=INH_PAGE).first
    endpoint.wait_for(timeout=10000)
    if endpoint.get_attribute("aria-expanded") != "true":
        endpoint.click()
    page.locator("nav[aria-label='Web Dev'] .file-tree-item", has_text=f"{INH_PAGE}.css").click()
    page.wait_for_selector(".cm-content", timeout=15000)
    page.get_by_role("button", name=f"Override in {CHILD}").click()
    type_into_editor(page, child_text)
    saved = clicked_response(page, "/api/scripts/content/", "POST",
                             page.get_by_role("button", name="Save script").click)
    expect("inherit web dev: the first save of an overridden text resource is accepted",
           saved.status, 200, f"{saved.status} {saved.text()[:120]}")
    files, held = endpoint_files(CHILD, INH_PAGE)
    expect("inherit web dev: the child's config.json is the parent's with only the text changed, and the parent's "
           "is as it was, read from the gateway",
           [files, {name: json.loads(body) for name, body in held.items()}, endpoint_files(PARENT, INH_PAGE)],
           [["config.json"], {"config.json": dict(parent_page, text=child_text)},
            [["config.json"], {"config.json": json.dumps(parent_page)}]])
    expect("inherit web dev: the child serves the new text with the parent's content type, the parent its own, "
           "neither asking for a sign-in",
           [served_text(CHILD, INH_PAGE), served_text(PARENT, INH_PAGE)],
           [[200, "text/css", child_text], parent_answer])


def t_events(page):
    """Gateway Events tree: create from a singleton row and from the + button, open, delete."""
    open_ide(page)
    ev = group_header(page, "Gateway Events")
    expect("events: the group starts collapsed", ev.get_attribute("aria-expanded"), "false")
    ev.click()
    expect("events: clicking the header expands it", ev.get_attribute("aria-expanded"), "true")
    startup = page.locator(f"{TREE} .file-tree-item", has_text="Startup")
    expect("events: a Startup script the project lacks is shown as not defined",
           startup.locator(".is-undefined").count(), 1)
    startup.click()
    page.wait_for_selector(".cm-content")
    type_into_editor(page, "print 'never saved'")
    wait_for(lambda: page.evaluate("() => Object.entries(localStorage).some(([k, v]) => k.startsWith('scriptide.draft.')"
                                   " && v.includes('never saved'))"), "the draft to be kept in the browser")
    page.reload(wait_until="load")
    page.wait_for_selector("text=Language server connected", timeout=30000)
    select_project(page, PROJECT)
    page.locator(".workspace-recover").get_by_role("button", name="Restore").click()
    page.wait_for_selector(".cm-content")
    expect("events: Restore opens the draft of a Startup script never saved, unsaved, and writes nothing",
           [editor(page).inner_text(), page.locator(".tab-dirty").count(),
            "Not on the gateway: Startup" in page.locator(".workspace-notice").inner_text(),
            sh(f"test -e {PROJECTS_DIR}/{PROJECT}/ignition/startup")[0] != 0],
           ["print 'never saved'", 1, True, True])
    page.get_by_role("button", name=re.compile("^Close Startup")).click()
    page.get_by_role("button", name="Discard changes", exact=True).click()
    if ev.get_attribute("aria-expanded") != "true":
        ev.click()
    startup.click()
    page.wait_for_selector(".cm-content")
    type_into_editor(page, "print 'startup ran'")
    page.get_by_role("button", name="Save script").click()
    page.wait_for_function("() => document.querySelector('.workspace-notice')?.innerText.startsWith('Saved')")
    expect("events: clicking an undefined Startup row and saving writes onStartup.py on the gateway",
           sh(f"cat {PROJECTS_DIR}/{PROJECT}/ignition/startup/onStartup.py")[1], "print 'startup ran'")
    expect("events: the Startup row is now defined", startup.locator(".is-defined").count(), 1)
    # a second click opens it rather than creating again
    page.locator(f"{TREE} .file-tree-item", has_text="Startup").click()
    expect("events: clicking a defined Startup row opens its script",
           editor(page).inner_text(), "print 'startup ran'")

    # + New Timer script
    page.get_by_label("New Timer script").click()   # the + sits on the Timer group row
    dialog = page.locator("[role=dialog][aria-labelledby=newscript-title]")
    expect("events: the + button on Timer opens the New timer script dialog",
           dialog.locator("h2").inner_text(), "New timer script")
    page.fill("#newscript-name", "EdTick")
    page.get_by_role("button", name="Create", exact=True).click()
    page.wait_for_selector("[aria-labelledby=newscript-title]", state="detached")
    page.wait_for_timeout(500)
    _, found = sh(f"find {PROJECTS_DIR}/{PROJECT}/ignition/timer -type f | sort")
    expect("events: creating a timer writes its files on the gateway",
           sorted(Path(f).name for f in found.split()), ["handleTimerEvent.py", "resource.json"])
    timer_group = page.locator(f"{TREE} button.file-tree-package", has_text=re.compile("^Timer"))
    if timer_group.get_attribute("aria-expanded") != "true":
        timer_group.click()
    expect("events: the new timer is listed under its type", row(page, "EdTick").count(), 1)
    row(page, "EdTick").click()
    expect("events: the timer opens in the editor, tab titled by its name",
           page.locator(".tab-strip .tab-label", has_text="EdTick").count(), 1)

    # delete both
    page.get_by_label("Delete the Startup script").click()
    page.locator("[role=alertdialog]").get_by_role("button", name="Delete", exact=True).click()
    page.wait_for_selector("[role=alertdialog]", state="detached")
    page.wait_for_timeout(500)
    expect("events: deleting Startup removes its files from the gateway",
           sh(f"test -e {PROJECTS_DIR}/{PROJECT}/ignition/startup")[0] != 0, True)
    expect("events: the Startup row goes back to not defined",
           page.locator(f"{TREE} .file-tree-item", has_text="Startup").locator(".is-undefined").count(), 1)
    page.get_by_label("Delete EdTick").click()
    page.locator("[role=alertdialog]").get_by_role("button", name="Delete", exact=True).click()
    page.wait_for_selector("[role=alertdialog]", state="detached")
    page.wait_for_timeout(500)
    expect("events: deleting a timer removes it from the gateway",
           sh(f"find {PROJECTS_DIR}/{PROJECT}/ignition/timer -type f")[1].strip(), "")
    ev.click()
    expect("events: clicking the header again collapses the group", ev.get_attribute("aria-expanded"), "false")


def t_project_and_chrome(page):
    """Project picker, activity bar, status footer."""
    write_script(page, "Other", LIB + "edpick/only_here", "y = 2")
    open_ide(page, PROJECT)
    footer = page.locator(".rail-counts")
    expect("footer: an empty project reads No scripts", footer.inner_text(), "No scripts")
    expect("footer: the language server shows connected",
           page.locator(".rail-status").inner_text(), "Language server connected")
    listing = clicked_response(page, "/api/scripts?project=Other", "GET", lambda: select_project(page, "Other"))
    body = listing.json()
    expect("picker: switching project loads that project's listing",
           [listing.status, body["project"], [x["path"] for x in body["scripts"] if not x["isFolder"]]],
           [200, "Other", [LIB + "edpick/only_here"]])
    group_header(page, "Project Library").click()
    page.locator(f"{TREE} button.file-tree-package", has_text="edpick").click()
    expect("picker: the tree shows the other project's script", row(page, "only_here").count(), 1)
    expect("footer: the count follows the project", footer.inner_text(), "1 script")
    row(page, "only_here").click()
    expect("picker: the opened script belongs to the picked project",
           page.locator(".tab-strip .tab-label").first.get_attribute("title"), f"Other \u00b7 {LIB}edpick/only_here")
    select_project(page, PROJECT)
    expect("picker: switching back drops the other project's script from the tree",
           [row(page, "only_here").count(), footer.inner_text()], [0, "No scripts"])

    # activity bar
    bar = page.locator("nav[aria-label=Views]")
    bar.get_by_role("button", name="Search", exact=True).click()
    expect("activity bar: Search shows the search rail",
           [page.locator(".rail-title").inner_text().lower(), page.locator(".search-panel").count()], ["search", 1])
    expect("activity bar: Search is pressed and Scripting is not",
           [bar.get_by_role("button", name="Search", exact=True).get_attribute("aria-pressed"),
            bar.get_by_role("button", name="Scripting", exact=True).get_attribute("aria-pressed")], ["true", "false"])
    bar.get_by_role("button", name="Scripting", exact=True).click()
    expect("activity bar: Scripting shows the script tree again",
           [page.locator(".rail-title").inner_text().lower(), page.locator(TREE).count()], ["scripting", 1])
    bar.get_by_role("button", name="Scripting", exact=True).click()
    expect("activity bar: clicking the active view hides the rail",
           page.locator(".workspace-rail").count(), 0)
    bar.get_by_role("button", name="Scripting", exact=True).click()
    expect("activity bar: and clicking it again brings the rail back", page.locator(TREE).count(), 1)


def main():
    with sync_playwright() as p:
        browser, ctx, page = new_page(p)
        login(page)
        page.goto(GATEWAY_URL + SPA, wait_until="load", timeout=30000)
        ensure_scratch_projects(page)
        cleanup(page)
        try:
            sections = (t_tree, t_edit, t_inherit, t_take_an_inherited_name, t_locked_by_the_parent, t_inherit_web_dev,
                        t_web_dev_again, t_events, t_project_and_chrome)
            only = set(filter(None, os.environ.get("SI_ONLY", "").split(",")))   # SI_ONLY=t_inherit,... for a break
            for fn in [each for each in sections if not only or each.__name__ in only]:
                try:
                    cleanup(page)
                    fn(page)
                except Exception:  # a crashed section is a failed check, not a skipped one
                    record(f"{fn.__name__} ran to the end", False, traceback.format_exc()[-600:])
                    page.screenshot(path=f"/tmp/editor_library_{fn.__name__}.png")
        finally:
            try:
                cleanup(page)
            finally:
                browser.close()
    return finish("EDITOR LIBRARY VALIDATION")


if __name__ == "__main__":
    sys.exit(main())
