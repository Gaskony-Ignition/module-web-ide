#!/usr/bin/env python3
"""Live validation of the IDE's shell: which gateway, the production question, the message strip,
shortcuts, the status bar, the start page, the unsaved-changes prompt and the shared dialogs.

Every check clicks or types on the real page at 1366x640 and judges what the gateway really did: the
WebSocket frames the page sent, the bytes on disk, and the gateway's own reply.

This suite creates the fixtures it destroys and clears its own first (`shellx/` library scripts, and
the policy keys it sets are removed again whatever happens).

`SI_BREAK=<id>[,<id>]` (ids: ctrl-b, ctrl-j, prod-run-asks, prod-continue, prod-shell, error-stays, dismiss,
escape-dialog, problems-click, beforeunload, settings-dot, settings-leave, theme,maximise, close-panel, export-all, import-open, prod-tests, prod-tests-continue, prod-nq-test, prod-nq-continue, one-save, ctrl-s-strip, ctrl-s-nq, doc-menu, pull, more-menus, prod-query-asks, prod-query-continue, tree-menu, tree-f2, tree-delete, tree-arrows, nq-menu, nq-folder-rename, wd-menu, wd-delete) skips the USER ACTION the named check performs (the click, the
keystroke, the file written), leaving the assertion as it was, so a check that cannot fail shows itself
by still passing. It never edits the expected value.

Usage:
    SI_GATEWAY_CONFIG=$PWD/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright \
      .venv/bin/python validate_shell.py
"""
import os
import sys
import time

from run_suite_common import (GATEWAY_URL, SPA, CONTAINER, docker, finish, first_mutable_project, gateway_exec, open_ide,
                              open_panel_tab, record, sync_playwright, until, delete_script, api, write_script, toolbar_more)

POLICY = "/usr/local/bin/ignition/data/modules/scriptide/policy.properties"
PROJECTS = "/usr/local/bin/ignition/data/projects"
PKG = "shellx"
_BREAK = {b for b in os.environ.get("SI_BREAK", "").split(",") if b}


def act(name):
    """False when SI_BREAK names this check: the caller then skips its user action."""
    return not ("all" in _BREAK or name in _BREAK)


def set_policy(lines):
    text = "".join(line + "\n" for line in lines)
    r = docker("exec", "-u", "0", CONTAINER, "sh", "-c", f"printf %s '{text}' > {POLICY} && chown ignition:ignition {POLICY}")
    assert r.returncode == 0, r.stderr
    time.sleep(2.6)  # PolicySource re-stats the file every 2 s


def clear_policy():
    docker("exec", "-u", "0", CONTAINER, "rm", "-f", POLICY)
    time.sleep(2.6)


def header_gateway(page):
    loc = page.locator(".app-header .app-gateway")
    return loc.inner_text() if loc.count() else ""


def main():
    clear_policy()
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, session, frames = open_ide(browser, viewport=(1366, 640), accept_downloads=True)
        csrf = session["csrfToken"]
        project = first_mutable_project(page)
        delete_script(page, csrf, project, f"{PKG}.alpha")
        # The tree the page already loaded still lists a leftover; read it again.
        page.reload(wait_until="load")
        page.wait_for_selector(".activity-bar", timeout=20000)
        try:
            checks(browser, context, page, session, frames, csrf, project)
        finally:
            # `page` is closed by the beforeunload check; clean up through a fresh tab.
            tidy = context.new_page()
            from run_suite_common import GATEWAY_URL, SPA
            tidy.goto(GATEWAY_URL + SPA, wait_until="load")
            delete_script(tidy, csrf, project, f"{PKG}.alpha")
            clear_policy()
            browser.close()
    return finish()


def checks(browser, context, page, session, frames, csrf, project):
    # ---- the start page and the activity bar ---------------------------------------------------
    record("start page: an empty editor explains Run, the shortcuts and the activity icons",
           page.get_by_role("region", name="Get started").count() == 1
           and "What Run does" in page.get_by_role("region", name="Get started").inner_text()
           and "Ctrl+J" in page.get_by_role("region", name="Get started").inner_text())
    bar = page.get_by_role("navigation", name="Views")
    names = [b.get_attribute("aria-label") for b in bar.get_by_role("button").all()]
    record("activity bar: no Problems, Terminal or Tests icons, and Query's glyph is not Named Queries'",
           not {"Problems", "Terminal", "Tests"} & set(names)
           and bar.get_by_role("button", name="Query").inner_html()
           != bar.get_by_role("button", name="Named Queries").inner_html(), names)

    # ---- which gateway ----------------------------------------------------------------------------
    gw = gateway_exec(page, project, csrf,
                      "print(system.tag.readBlocking(['[System]Gateway/SystemName'])[0].value)").strip()
    reply = api(page, "GET", "api/auth/session")["json"]
    record("header: names the gateway the gateway itself reports, with no label while none is set",
           gw != "" and reply.get("gatewayName") == gw and header_gateway(page) == gw
           and page.locator(".app-gateway.is-production").count() == 0,
           f"gateway says {gw!r}, route says {reply.get('gatewayName')!r}, header shows {header_gateway(page)!r}")
    status = page.get_by_role("group", name="Status")
    record("status bar: gateway, project, user and the language-server state in one full-width bar",
           gw in status.inner_text() and project in status.inner_text()
           and session["username"] in status.inner_text()
           and status.bounding_box()["width"] >= 1300, status.inner_text())
    bar_shape = page.evaluate("""() => { const bar = document.querySelector('.status-bar'); const kids = [...bar.children];
        const mid = kids.map(e => { const b = e.getBoundingClientRect(); return b.top + b.height / 2; });
        return {height: bar.getBoundingClientRect().height, spread: Math.max(...mid) - Math.min(...mid), items: kids.length}; }""")
    record("status bar: one row of at most 28 px, its items on one line",
           bar_shape["height"] <= 28 and bar_shape["spread"] < 6 and bar_shape["items"] >= 5, bar_shape)

    # ---- shortcuts ---------------------------------------------------------------------------------
    rail = page.locator(".workspace-rail")
    if act("ctrl-b"):
        page.locator("body").click(position={"x": 700, "y": 300})
        page.keyboard.press("Control+b")
    hidden = rail.count() == 0
    if act("ctrl-b"):
        page.keyboard.press("Control+b")
    record("shortcut: Ctrl+B hides and shows the side bar",
           hidden and page.locator(".workspace-rail").count() == 1)
    panel_before = page.locator("section.panel").count()
    if act("ctrl-j"):
        page.keyboard.press("Control+j")
    toggled = page.locator("section.panel").count() != panel_before
    if act("ctrl-j"):
        page.keyboard.press("Control+`")
        page.wait_for_selector(".terminal-host .xterm", timeout=20000)
    record("shortcut: Ctrl+J toggles the panel and Ctrl+` opens the terminal tab",
           toggled and page.get_by_role("tab", name="Terminal").get_attribute("aria-selected") == "true")

    # ---- the terminal says who it is ------------------------------------------------------------------
    strip = page.locator(".terminal-identity")
    until(page, lambda: strip.count() == 1, 10)
    opened = frames.received_on("term", event="opened")  # after the wait: the frame is what puts the strip up
    user = opened[-1].get("shellUser") if opened else None
    page.locator(".terminal-host").click()
    page.keyboard.type("whoami")
    page.keyboard.press("Enter")
    until(page, lambda: page.locator(".xterm-rows").inner_text().count(user or "?") >= 2, 10)
    ps_user = docker("exec", CONTAINER, "sh", "-c", "ps -o user= -p 1").stdout.strip()
    record("terminal tab: shows the shell's user and elevation, and the shell really runs as that user",
           bool(user) and user in strip.inner_text() and "not elevated" in strip.inner_text()
           and opened[-1].get("elevation") == "none"
           and page.locator(".xterm-rows").inner_text().count(user) >= 2 and user == ps_user,
           f"frame user={user!r}, strip={strip.inner_text() if strip.count() else ''!r}, pid1={ps_user!r}")

    # ---- the panel's own Maximise, Restore and Close (no suite clicked these before) ------------------------------
    editor_area = page.locator("section.workspace-editor")
    normal_h = page.locator("section.panel").bounding_box()["height"]
    if act("maximise"):
        page.get_by_role("button", name="Maximise panel").click()
    until(page, lambda: editor_area.is_hidden(), 5)
    maxed_h = page.locator("section.panel").bounding_box()["height"]
    record("panel: Maximise hides the editor and the panel takes its height",
           editor_area.is_hidden() and maxed_h > normal_h + 100
           and page.get_by_role("button", name="Restore panel size").count() == 1, f"{normal_h} -> {maxed_h}")
    page.get_by_role("button", name="Restore panel size").click() if page.get_by_role("button", name="Restore panel size").count() else None
    until(page, lambda: editor_area.is_visible(), 5)
    record("panel: Restore brings the editor back at the old panel height",
           editor_area.is_visible() and abs(page.locator("section.panel").bounding_box()["height"] - normal_h) < 4)
    if act("close-panel"):
        page.get_by_role("button", name="Close panel").click()
    until(page, lambda: page.locator("section.panel").count() == 0, 5)
    record("panel: Close removes the panel and un-presses the layout toggle",
           page.locator("section.panel").count() == 0
           and page.get_by_role("button", name="Toggle panel").get_attribute("aria-pressed") == "false")

    # ---- a gateway marked production asks once ------------------------------------------------------
    set_policy(["com.gaskony.scriptide.environment.label=Staging",
                "com.gaskony.scriptide.environment.production=true"])
    context2 = browser.new_context(viewport={"width": 1366, "height": 640}, storage_state=context.storage_state())
    page2 = context2.new_page()
    from run_suite_common import Frames, GATEWAY_URL, SPA
    frames2 = Frames(page2)
    page2.goto(GATEWAY_URL + SPA, wait_until="load")
    page2.wait_for_selector(".app-gateway", timeout=20000)
    record("header: shows the site's environment label, in the production style when marked production",
           header_gateway(page2) == f"{gw} · Staging" and page2.locator(".app-gateway.is-production").count() == 1,
           header_gateway(page2))
    page2.locator('.activity-item[aria-label="Script Console"]').click()
    page2.wait_for_selector(".console-editor .cm-content", timeout=15000)
    run = page2.locator(".console-toolbar").get_by_role("button", name="Run", exact=True)
    record("Run button: its title names the gateway and its label",
           f"{gw} (Staging)" in (run.get_attribute("title") or ""), run.get_attribute("title"))
    page2.locator(".console-editor .cm-content").click()
    page2.keyboard.type("print 6*7")
    if act("prod-run-asks"):
        run.click()
    dialog = page2.get_by_role("alertdialog", name="This is a production gateway")
    asked = until(page2, lambda: dialog.count() == 1, 5)
    record("production: the first run asks which gateway, and nothing is sent while it is open",
           bool(asked) and f"{gw} (Staging)" in dialog.inner_text() and not frames2.sent_on("exec", action="run"),
           frames2.sent_on("exec"))
    if asked:
        page2.keyboard.press("Escape")
    record("production: Escape refuses, the dialog goes and no run is sent",
           dialog.count() == 0 and not frames2.sent_on("exec", action="run"))
    if act("prod-continue"):
        run.click()
        page2.get_by_role("button", name="Continue on production").click()
        until(page2, lambda: "42" in page2.locator(".console-output").inner_text(), 20)
        run.click()
        until(page2, lambda: len(frames2.sent_on("exec", action="run")) >= 2, 20)
    out = page2.locator(".console-output").inner_text()
    record("production: Continue runs it on the gateway (output 42), and the second run is not asked again",
           "42" in out and len(frames2.sent_on("exec", action="run")) == 2 and dialog.count() == 0,
           f"runs={len(frames2.sent_on('exec', action='run'))} output={out[-80:]!r}")
    page2.close()
    # a fresh tab is a fresh session: the shell asks too
    page3 = context2.new_page()
    frames3 = Frames(page3)
    page3.goto(GATEWAY_URL + SPA, wait_until="load")
    page3.wait_for_selector(".app-gateway", timeout=20000)
    if act("prod-shell"):
        page3.keyboard.press("Control+`")
    asked_shell = until(page3, lambda: page3.get_by_role("alertdialog").count() == 1, 8)
    shell_opens_before = len(frames3.sent_on("term", action="open"))
    if asked_shell:
        page3.get_by_role("button", name="Cancel").click()
    until(page3, lambda: page3.locator(".terminal-notice.is-error").count() == 1, 5)
    record("production: a shell asks before opening, and Cancel opens none",
           bool(asked_shell) and shell_opens_before == 0 and not frames3.sent_on("term", action="open")
           and not frames3.received_on("term", event="opened")
           and "not confirmed" in page3.locator(".terminal-notice.is-error").inner_text(), shell_opens_before)
    # the Query Browser asks too (same session as the shell above, which was refused, so still unconfirmed)
    runs = []
    page3.on("request", lambda r: runs.append(r.url) if "/api/db-queries/run" in r.url and r.method == "POST" else None)
    page3.locator('.activity-item[aria-label="Query"]').click()
    page3.wait_for_selector(".qb-toolbar", timeout=15000)
    page3.get_by_label("Datasource").select_option("Postgres_Test")
    page3.locator(".qb-editor .cm-content").click()
    page3.keyboard.type("SELECT 41 + 1 AS answer")
    page3.keyboard.press("Escape")
    qb_run = page3.locator(".qb-toolbar button.primary")
    if act("prod-query-asks"):
        qb_run.click()
    q_dialog = page3.get_by_role("alertdialog", name="This is a production gateway")
    q_asked = until(page3, lambda: q_dialog.count() == 1, 5)
    sent_while_open = len(runs)
    if q_asked:
        page3.keyboard.press("Escape")
    until(page3, lambda: q_dialog.count() == 0, 5)
    record("production: a Query Browser run asks first, and Escape sends no query",
           bool(q_asked) and sent_while_open == 0 and len(runs) == 0, [q_asked, sent_while_open, runs])
    if act("prod-query-continue"):
        qb_run.click()
        page3.get_by_role("button", name="Continue on production").click()
    until(page3, lambda: len(runs) == 1 and "42" in page3.locator(".qb-table").inner_text(), 20)
    record("production: Continue runs the query on the gateway and the result is the database's answer",
           len(runs) == 1 and page3.locator(".qb-table").count() == 1 and "42" in page3.locator(".qb-table").inner_text(),
           [runs, page3.locator(".qb-table").all_inner_texts()])
    context2.close()
    clear_policy()

    # ---- messages: wrap, errors stay, successes time out ---------------------------------------------------
    chooser = page.locator('input[aria-label="Choose a resource zip to import"]')
    if act("error-stays"):
        chooser.set_input_files(files=[{"name": "broken.zip", "mimeType": "application/zip", "buffer": b"this is not a zip"}])
    err = page.locator(".workspace-notice.is-error")
    shown = until(page, lambda: err.count() == 1, 10)
    page.wait_for_timeout(10500)  # longer than the 8 s a success stays up
    still = err.count() == 1
    box = err.bounding_box() if still else None
    record("messages: an import error is shown in full, wraps, and is still there after the success timeout",
           bool(shown) and still and "Could not read broken.zip" in err.inner_text()
           and box is not None and err.evaluate("e => e.scrollWidth <= e.clientWidth + 1"), err.inner_text() if err.count() else "")
    if act("dismiss"):
        page.get_by_role("button", name="Dismiss message").click()
    record("messages: Dismiss clears it", page.locator(".workspace-notice").count() == 0)

    # ---- New library script: dialog focus, Escape, then create; the success message times out ---------------
    new_btn = page.get_by_label("New library script")
    if act("escape-dialog"):
        new_btn.click()
    dlg = page.locator("[role=dialog][aria-labelledby=newscript-title]")
    opened_ok = until(page, lambda: dlg.count() == 1, 5)
    focus_in = page.evaluate("document.activeElement && document.activeElement.id") == "newscript-name"
    if act("escape-dialog"):
        page.keyboard.press("Escape")
    until(page, lambda: dlg.count() == 0, 5)
    record("dialog: Escape closes it and focus returns to the button that opened it",
           bool(opened_ok) and focus_in and dlg.count() == 0
           and page.evaluate("document.activeElement && document.activeElement.getAttribute('aria-label')") == "New library script")
    new_btn.click()
    page.fill("#newscript-name", f"{PKG}/alpha")
    page.keyboard.press("Enter")
    ok_note = page.locator(".workspace-notice.is-info")
    until(page, lambda: ok_note.count() == 1 and "Created" in ok_note.inner_text(), 15)
    if os.environ.get("SI_SHOT"):
        page.screenshot(path=os.environ["SI_SHOT"])
    path = f"{PROJECTS}/{project}/ignition/script-python/{PKG}/alpha/code.py"
    on_disk = docker("exec", CONTAINER, "test", "-f", path).returncode == 0
    record("create: New library script writes code.py on the gateway and says Created",
           on_disk and ok_note.count() == 1,
           f"{path} on_disk={on_disk} notice={page.locator('.workspace-notice').all_inner_texts()}")
    gone = until(page, lambda: page.locator(".workspace-notice").count() == 0, 12)
    record("messages: a success message times out by itself", bool(gone))
    record("start page: gone once a script is open", page.get_by_role("region", name="Get started").count() == 0)

    # ---- Import and Export on the side bar header (they were only in the tree's right-click menu) -------------------
    import zipfile
    export_path = None
    if act("export-all"):
        with page.expect_download() as download:
            page.get_by_title("Download every script in this project as a Designer-compatible resource zip").click()
        export_path = download.value.path()
    names = zipfile.ZipFile(export_path).namelist() if export_path else []
    record("export: Export all… on the side bar header downloads a zip holding the new script's code.py",
           any(n.endswith(f"{PKG}/alpha/code.py") for n in names), names[:8])
    if export_path and act("import-open"):
        with page.expect_file_chooser() as chooser:
            page.get_by_role("button", name="Import…").click()
        chooser.value.set_files(export_path)
    import_dialog = page.get_by_role("dialog", name="Import project resources")
    until(page, lambda: import_dialog.count() == 1 and "replaces" in import_dialog.inner_text().lower(), 15)
    record("import: Import… on the side bar header opens the file chooser, and the zip lists alpha as replacing it",
           import_dialog.count() == 1 and "alpha" in import_dialog.inner_text()
           and "replaces" in import_dialog.inner_text().lower(), import_dialog.inner_text() if import_dialog.count() else "")
    record("import: the dialog's list is the 'Resources to import' group",
           import_dialog.get_by_role("group", name="Resources to import").count() == 1)
    if import_dialog.count():
        page.keyboard.press("Escape")

    # ---- status bar: caret and problems --------------------------------------------------------------------------
    page.locator(".workspace-pane .cm-content, .cm-content").first.click()
    page.keyboard.type("abc")
    until(page, lambda: "Ln 1, Col 4" in status.inner_text(), 5)
    record("status bar: the caret shows the editor's line and column", "Ln 1, Col 4" in status.inner_text(), status.inner_text())
    page.keyboard.type("\ndef (:\n")
    prob = status.locator(".status-problems")
    until(page, lambda: prob.count() == 1 and "No problems" not in prob.inner_text(), 20)
    record("status bar: the problem count reflects the language server's answer", "problem" in prob.inner_text()
           and "No problems" not in prob.inner_text(), prob.inner_text() if prob.count() else "")
    if act("problems-click"):
        prob.click()
    record("status bar: the problem count opens Problems",
           until(page, lambda: page.get_by_role("tab", name="Problems").get_attribute("aria-selected") == "true", 5))

    # ---- one Save: Ctrl+S writes the document AND its settings --------------------------------------------------------
    page.keyboard.press("Escape")
    page.locator(".cm-content").first.click()
    page.keyboard.press("Control+a")
    page.keyboard.type("z = 3")
    scope = page.locator(".config-strip select").first
    old_scope = scope.input_value()
    new_scope = next(o for o in scope.locator("option").evaluate_all("e => e.map(x => x.value)") if o != old_scope)
    scope.select_option(new_scope)
    if act("one-save"):
        page.locator(".cm-content").first.click()
        page.keyboard.press("Control+s")
    code_path = f"{PROJECTS}/{project}/ignition/script-python/{PKG}/alpha/code.py"
    res_path = f"{PROJECTS}/{project}/ignition/script-python/{PKG}/alpha/resource.json"
    until(page, lambda: docker("exec", CONTAINER, "cat", code_path).stdout == "z = 3", 15)
    until(page, lambda: f'"hintScope": {new_scope}' in docker("exec", CONTAINER, "cat", res_path).stdout.replace('":', '": ').replace(':  ', ': '), 5)
    code_now = docker("exec", CONTAINER, "cat", code_path).stdout
    res_now = docker("exec", CONTAINER, "cat", res_path).stdout
    import re as _re
    scope_now = _re.search(r'"hintScope"\s*:\s*(\d+)', res_now)
    record("one Save: Ctrl+S writes the script's text and its settings, each on the gateway's disk",
           code_now == "z = 3" and scope_now is not None and scope_now.group(1) == new_scope,
           f"code={code_now!r} hintScope={scope_now.group(1) if scope_now else None} wanted={new_scope}")
    # Ctrl+S with the focus in the settings strip, not in the editor: no editor takes the key, so the window does.
    newer = next(o for o in scope.locator("option").evaluate_all("e => e.map(x => x.value)") if o not in (new_scope,))
    scope.select_option(newer)
    scope.focus()
    if act("ctrl-s-strip"):
        page.keyboard.press("Control+s")
    until(page, lambda: (lambda m: m and m.group(1) == newer)(
        _re.search(r'"hintScope"\s*:\s*(\d+)', docker("exec", CONTAINER, "cat", res_path).stdout)), 15)
    again = _re.search(r'"hintScope"\s*:\s*(\d+)', docker("exec", CONTAINER, "cat", res_path).stdout)
    record("one Save: Ctrl+S with the focus in the script settings strip writes the setting",
           again is not None and again.group(1) == newer, [again.group(1) if again else None, newer])
    record("one Save: the toolbar Save is clean afterwards and the strip has no Save button",
           page.get_by_role("button", name="Save script").is_disabled()
           and page.locator(".config-strip").get_by_role("button", name="Save settings").count() == 0)
    if act("doc-menu"):
        page.get_by_role("button", name="Document actions").click()
    menu_names = [i.inner_text() for i in page.get_by_role("menuitem").all()]
    record("document menu: History, Organise imports, Compare with parent and Rename live behind one …",
           menu_names[:4] == ["History", "Organise imports", "Compare with parent", "Rename"], menu_names)
    page.keyboard.press("Escape")

    # ---- Pull: a change made elsewhere shows as a button, and clicking it brings the new text in -----------------------
    write_script(page, csrf, project, f"{PKG}.alpha", "z = 99")
    pull = page.get_by_title("These open documents changed on the gateway — most likely edited in the Designer.")
    # What went out after the click and what came back, with times: a failure here once had no cause to show.
    trace, clicked = [], []

    def note(event, request, extra=""):
        if "/api/scripts/content" in request.url:
            trace.append((time.time(), f"{event} {request.method} {request.url.split('/api/')[1]} {extra}".strip()))

    listeners = {"request": lambda r: note("sent", r),
                 "response": lambda r: note("answered", r.request, str(r.status)),
                 "requestfinished": lambda r: note("finished", r),
                 "requestfailed": lambda r: note("failed", r, str(r.failure))}
    for event, listener in listeners.items():
        page.on(event, listener)
    if act("pull"):
        until(page, lambda: pull.count() == 1, 60)
        if pull.count():
            clicked.append(time.time())
            pull.click()
            clicked.append(time.time())
    until(page, lambda: "z = 99" in page.locator(".cm-content").first.inner_text() and pull.count() == 0, 10)
    for event, listener in listeners.items():
        page.remove_listener(event, listener)
    start = clicked[0] if clicked else time.time()
    record("pull: a script changed on the gateway offers Pull, and pulling puts the new text in the editor",
           "z = 99" in page.locator(".cm-content").first.inner_text() and pull.count() == 0,
           # Requests first: record() cuts the detail at 600 characters.
           [f"click returned after {clicked[1] - clicked[0]:.2f}s" if len(clicked) == 2 else "Pull not clicked",
            [f"{at - start:+.2f}s {what}" for at, what in trace[-6:]],
            page.locator(".cm-content").first.inner_text()[:60], pull.count(),
            page.locator(".workspace-notice").all_inner_texts()])

    # ---- controls known by a label or a tooltip -------------------------------------------------------------------------
    panel_tabs = page.get_by_role("tablist", name="Panel views")
    if panel_tabs.count() == 0:
        page.keyboard.press("Control+j")
    record("panel: its tab strip is the 'Panel views' list with Problems, Terminal and Tests",
           panel_tabs.count() == 1 and [t.inner_text().title() for t in panel_tabs.get_by_role("tab").all()][:3]
           == ["Problems", "Terminal", "Tests"],
           [t.inner_text() for t in panel_tabs.get_by_role("tab").all()] if panel_tabs.count() else "no tablist")
    page.keyboard.press("Control+j")  # the panel was open when this began? then it is shut now; either way is fine
    record("labels: the tab strip, the status bar and the header say what they are",
           page.get_by_label("Open documents").count() == 1
           and page.get_by_title("Signed in as").inner_text() == session["username"]
           and page.get_by_title("Line and column").count() == 1
           and page.get_by_title("The gateway this tab is on").first.inner_text() == gw)
    # Settings alone, text untouched: unsaved too.
    scope = page.locator(".config-strip select").first
    scope.wait_for(timeout=15000)
    was = scope.input_value()
    wanted = next(o for o in scope.locator("option").evaluate_all("els => els.map(e => e.value)") if o != was)
    if act("settings-dot"):
        scope.select_option(wanted)
    record("labels: a tab whose settings alone are unsaved carries the unsaved-changes marker",
           page.get_by_label("unsaved changes").count() == 1)
    scope.select_option(was)
    page.locator(".cm-content").first.click()
    page.keyboard.press("Control+End")
    page.keyboard.type("\n# unsaved")
    record("labels: an edited script's tab carries the unsaved-changes marker",
           page.get_by_label("unsaved changes").count() == 1)

    # ---- closing the browser tab with unsaved edits asks first ---------------------------------------------------
    types = []
    page.on("dialog", lambda d: types.append(d.type))
    waiter = context.new_page()  # the page under test accepts the prompt and closes: wait on another
    if act("beforeunload"):
        page.close(run_before_unload=True)
        # With run_before_unload the call returns at once and the page's prompt arrives as an event.
        until(waiter, lambda: "beforeunload" in types, 5)
    waiter.close()
    record("beforeunload: closing the tab with an unsaved edit asks first", "beforeunload" in types, types)

    # ---- a clean page does not ask ----------------------------------------------------------------------------------
    anchor = context.new_page()  # stays open to wait on: the page under test closes itself
    pageb = context.new_page()
    typesb = []
    pageb.on("dialog", lambda d: typesb.append(d.type))
    pageb.goto(GATEWAY_URL + SPA, wait_until="load")
    pageb.wait_for_selector(".activity-bar", timeout=20000)
    pageb.close(run_before_unload=True)
    until(anchor, lambda: pageb.is_closed(), 10)  # it closed by itself: nothing held it up with a prompt
    record("beforeunload: a page with nothing unsaved closes without asking",
           typesb == [] and pageb.is_closed(), typesb)

    # ---- settings alone unsaved: closing the browser tab asks too -------------------------------------------------------
    pages = context.new_page()
    typess = []
    pages.on("dialog", lambda d: (typess.append(d.type), d.accept()))
    pages.goto(GATEWAY_URL + SPA, wait_until="load")
    pages.wait_for_selector(".activity-bar", timeout=20000)
    lib = pages.get_by_role("button", name="Project Library")
    if lib.get_attribute("aria-expanded") != "true":
        lib.click()
    pkg_row = pages.locator(f'[data-tree-key="p:{PKG}"]')
    if pkg_row.get_attribute("aria-expanded") != "true":
        pkg_row.click()
    pages.locator(f'[data-tree-key="s:ignition/script-python/{PKG}/alpha"]').click()
    scope = pages.locator(".config-strip select").first
    scope.wait_for(timeout=15000)
    was = scope.input_value()
    wanted = next(o for o in scope.locator("option").evaluate_all("els => els.map(e => e.value)") if o != was)
    if act("settings-leave"):
        scope.select_option(wanted)     # also the user activation a browser wants before it will ask
    else:
        pages.locator(".cm-content").first.click()
    pages.close(run_before_unload=True)
    until(anchor, lambda: "beforeunload" in typess or pages.is_closed(), 10)
    until(anchor, lambda: "beforeunload" in typess, 2)
    record("beforeunload: closing the tab with only a script setting unsaved asks first", "beforeunload" in typess, typess)
    if not pages.is_closed():
        pages.close()

    # ---- the three trees share one keyboard and menu model ------------------------------------------------------------
    import urllib.parse as up
    NQ = "ShellNQ"
    nq_dir = f"{PROJECTS}/{project}/ignition/named-query"

    def clear_nq(pg):
        for _ in range(3):
            listing = api(pg, "GET", f"api/named-queries?project={project}")["json"]["queries"]
            for q in sorted((q for q in listing if q["path"].startswith(NQ)),
                            key=lambda e: -e["path"].count("/")):
                if q["origin"] != "inherited":
                    api(pg, "DELETE", f"api/named-queries/content/{up.quote(q['path'], safe='')}?project={project}",
                        None, csrf, {"If-Match": q["signature"]})

    paget = context.new_page()
    paget.goto(GATEWAY_URL + SPA, wait_until="load")
    paget.wait_for_selector(".activity-bar", timeout=20000)
    clear_nq(paget)
    paget.reload(wait_until="load")
    paget.wait_for_selector(".activity-bar", timeout=20000)

    def menu_items():
        return [i.inner_text() for i in paget.get_by_role("menuitem").all()]

    # scripts
    lib = paget.get_by_role("button", name="Project Library")
    if lib.get_attribute("aria-expanded") != "true":
        lib.click()
    pkg_row = paget.locator('[data-tree-key="p:shellx"]')
    if pkg_row.get_attribute("aria-expanded") != "true":
        pkg_row.click()
    script_row = paget.locator('[data-tree-key="s:ignition/script-python/shellx/alpha"]')
    script_row.wait_for(timeout=10000)
    if act("tree-menu"):
        script_row.click(button="right")
    items = menu_items()
    record("scripts tree: right-click lists New, Rename, Delete, then Export and Import",
           items[:3] == ["New…", "Rename…", "Delete…"] and "Export…" in items and "Import…" in items, items)
    paget.keyboard.press("Escape")
    script_row.focus()
    if act("tree-f2"):
        paget.keyboard.press("F2")
    rename_dlg = paget.get_by_role("dialog", name="Rename alpha")
    record("scripts tree: F2 on a script opens its Rename dialog",
           until(paget, lambda: rename_dlg.count() == 1, 5) is True)
    paget.keyboard.press("Escape")
    script_row.focus()
    if act("tree-delete"):
        paget.keyboard.press("Delete")
    confirm = paget.get_by_role("alertdialog")
    asked = until(paget, lambda: confirm.count() == 1, 5)
    still = docker("exec", CONTAINER, "test", "-f",
                   f"{PROJECTS}/{project}/ignition/script-python/{PKG}/alpha/code.py").returncode == 0
    record("scripts tree: Delete on a script asks first, and nothing is deleted yet",
           bool(asked) and still, f"asked={asked} on_disk={still}")
    if asked:
        paget.keyboard.press("Escape")
    if act("tree-arrows"):
        pkg_row.focus()
        paget.keyboard.press("ArrowDown")
    focused = paget.evaluate("document.activeElement && document.activeElement.getAttribute('data-tree-key')")
    record("scripts tree: ArrowDown moves from the package to its first script",
           focused == "s:ignition/script-python/shellx/alpha", focused)

    # named queries: create, menu, folder rename (the move on disk), delete
    paget.get_by_role("button", name="Named Queries", exact=True).click()
    paget.get_by_role("button", name="New named query").click()
    nqd = paget.get_by_role("dialog")
    nqd.get_by_label("Name").fill(f"{NQ}/Sub/q1")
    nqd.get_by_role("button", name="Create").click()
    paget.wait_for_selector(".nq-editor", timeout=15000)
    q_sql = f"{nq_dir}/{NQ}/Sub/q1/query.sql"
    record("named queries: New named query writes query.sql on the gateway",
           docker("exec", CONTAINER, "test", "-f", q_sql).returncode == 0, q_sql)
    for key in (f"f:{NQ}", f"f:{NQ}/Sub"):
        row = paget.locator(f'[data-tree-key="{key}"]')
        row.wait_for(timeout=10000)
        if row.get_attribute("aria-expanded") != "true":
            row.click()
    paget.get_by_role("tab", name="Settings").click()
    desc = paget.get_by_label("Description")
    desc.fill("typed in the settings tab")
    desc.focus()
    if act("ctrl-s-nq"):
        paget.keyboard.press("Control+s")
    q_res = f"{nq_dir}/{NQ}/Sub/q1/resource.json"
    until(paget, lambda: "typed in the settings tab" in docker("exec", CONTAINER, "cat", q_res).stdout, 15)
    record("one Save: Ctrl+S with the focus in the named query's settings writes them",
           "typed in the settings tab" in docker("exec", CONTAINER, "cat", q_res).stdout)
    qrow = paget.locator(f'[data-tree-key="q:ignition/named-query/{NQ}/Sub/q1"], [data-tree-key="q:{NQ}/Sub/q1"]')
    qrow.first.wait_for(timeout=10000)
    if act("nq-menu"):
        qrow.first.click(button="right")
    items = menu_items()
    record("named queries tree: right-click lists New, Rename, Delete in the same order as scripts",
           items[:3] == ["New…", "Rename…", "Delete…"], items)
    paget.keyboard.press("Escape")
    folder = paget.locator(f'[data-tree-key="f:{NQ}"]')
    folder.focus()
    if act("nq-folder-rename"):
        paget.keyboard.press("F2")
    fdlg = paget.get_by_role("dialog")
    until(paget, lambda: fdlg.count() == 1, 5)
    if fdlg.count():
        fdlg.get_by_label("Name").fill(f"{NQ}2")
        fdlg.get_by_role("button", name="Move folder").click()
    moved_sql = f"{nq_dir}/{NQ}2/Sub/q1/query.sql"
    ok_moved = until(paget, lambda: docker("exec", CONTAINER, "test", "-f", moved_sql).returncode == 0, 15)
    old_gone = docker("exec", CONTAINER, "test", "-e", f"{nq_dir}/{NQ}/Sub/q1").returncode != 0
    record("named queries tree: F2 on a folder renames it, and the query's files move on the gateway",
           bool(ok_moved) and old_gone, f"new={ok_moved} old_gone={old_gone}")
    clear_nq(paget)

    # toolbars: the occasional controls are behind More, and the toolbar stays on one row
    # Items differ in height, so compare their vertical CENTRES: a wrapped row is a whole control-height lower.
    one_row = """(sel) => { const t = document.querySelector(sel); const kids = [...t.children].filter(e => e.offsetParent);
        const mid = kids.map(e => { const b = e.getBoundingClientRect(); return b.top + b.height / 2; });
        return {rows: Math.max(...mid) - Math.min(...mid) < 12 ? 1 : 2, controls: kids.length}; }"""
    paget.locator('.activity-item[aria-label="Script Console"]').click()
    paget.wait_for_selector(".console-toolbar", timeout=15000)
    shape = paget.evaluate(one_row, ".console-toolbar")
    if act("more-menus"):
        paget.get_by_role("button", name="More console actions").click()
    more = menu_items()
    paget.keyboard.press("Escape")
    record("console toolbar: one row at 1366x640 with its occasional controls behind More",
           shape["rows"] == 1 and shape["controls"] <= 9
           and [m.replace("✓ ", "") for m in more] == ["History", "Times", "Export", "Clear output", "Clear script", "Reset"],
           [shape, more])
    record("console: the project picker and the layout toggle are named for what they do",
           paget.get_by_title("Scripts run in this project's scope").count() == 1
           and paget.get_by_role("group", name="Console layout").count() == 1)
    direction = lambda: paget.evaluate("getComputedStyle(document.querySelector('.console-body')).flexDirection")
    paget.get_by_title("Output beside the editor").click()
    beside = direction()
    paget.get_by_title("Output below the editor").click()
    below = direction()
    record("console: Output beside and Output below flip the console's layout", beside == "row" and below == "column", [beside, below])
    paget.locator(".console-editor .cm-content").click()
    paget.keyboard.press("Control+a")
    paget.keyboard.type("print 'about to clear'")
    paget.wait_for_timeout(1200)  # CodeMirror merges edits within a moment into one undo step
    toolbar_more(paget, "More console actions", "Clear script")
    cleared = "about to clear" not in paget.locator(".console-editor .cm-content").inner_text()
    paget.locator(".console-editor .cm-content").click()
    paget.keyboard.press("Control+z")
    undone = "about to clear" in paget.locator(".console-editor .cm-content").inner_text()
    record("console: Clear script empties the buffer and Ctrl+Z brings it back", cleared and undone, [cleared, undone])
    toolbar_more(paget, "More console actions", "History")
    record("console: History opens the run history with its search box",
           paget.get_by_label("Search the run history").count() == 1)
    paget.keyboard.press("Escape")
    paget.locator('.activity-item[aria-label="Query"]').click()
    paget.wait_for_selector(".qb-toolbar", timeout=15000)
    shape = paget.evaluate(one_row, ".qb-toolbar")
    if act("more-menus"):
        paget.get_by_role("button", name="More Query Browser actions").click()
    more = menu_items()
    paget.keyboard.press("Escape")
    record("query browser toolbar: one row at 1366x640 with its occasional controls behind More",
           shape["rows"] == 1 and more == ["Clear SQL", "Save as Named Query…", "History"], [shape, more])

    # Web Dev
    paget.get_by_role("button", name="Web Dev", exact=True).click()
    paget.get_by_label("New Web Dev endpoint").click()
    wd = paget.locator("[role=dialog][aria-labelledby=newscript-title]")
    wd.wait_for(timeout=5000)
    paget.fill("#newscript-name", "shellx_wd")
    paget.keyboard.press("Enter")
    wd_row = paget.locator('[data-tree-key$="/shellx_wd"]')
    wd_row.wait_for(timeout=15000)
    wd_row.focus()
    if act("wd-menu"):
        wd_row.click(button="right")
    items = menu_items()
    renamed_why = paget.get_by_role("menuitem", name="Rename…").get_attribute("title") if items else None
    record("Web Dev tree: right-click lists New, Rename (greyed, with the reason) and Delete",
           items[:3] == ["New…", "Rename…", "Delete…"]
           and paget.get_by_role("menuitem", name="Rename…").is_disabled()
           and "cannot be renamed" in (renamed_why or ""), [items, renamed_why])
    paget.keyboard.press("Escape")
    wd_row.focus()
    if act("wd-delete"):
        paget.keyboard.press("Delete")
    wd_confirm = paget.get_by_role("alertdialog")
    until(paget, lambda: wd_confirm.count() == 1, 5)
    if wd_confirm.count():
        wd_confirm.get_by_role("button", name="Delete").click()
    gone = until(paget, lambda: docker("exec", CONTAINER, "sh", "-c",
                 f"ls {PROJECTS}/{project}/com.inductiveautomation.webdev/resources 2>/dev/null | grep -c shellx_wd").stdout.strip() == "0", 15)
    record("Web Dev tree: Delete on an endpoint asks, and confirming removes it from the gateway", bool(gone))
    paget.close()

    # ---- production: the Tests panel and the named query test ask too ---------------------------------------------------
    set_policy(["com.gaskony.scriptide.environment.label=Staging",
                "com.gaskony.scriptide.environment.production=true"])
    NQ3 = "ShellNQ3"
    pageq = context.new_page()
    pageq.goto(GATEWAY_URL + SPA, wait_until="load")
    pageq.wait_for_selector(".activity-bar", timeout=20000)
    delete_script(pageq, csrf, project, f"{PKG}.test_gate")
    write_script(pageq, csrf, project, f"{PKG}.test_gate",
                 "from scriptide import test, assertEquals\n\n@test\ndef test_gate():\n\tassertEquals(1, 1)\n")
    clear_nq(pageq)
    pageq.reload(wait_until="load")
    pageq.wait_for_selector(".activity-bar", timeout=20000)
    # a named query to test, made through the UI, then looked at from a second tab so the question is still unasked
    pageq.get_by_role("button", name="Named Queries", exact=True).click()
    pageq.get_by_role("button", name="New named query").click()
    qd = pageq.get_by_role("dialog")
    qd.get_by_label("Name").fill(f"{NQ3}/probe")
    qd.get_by_role("button", name="Create").click()
    pageq.wait_for_selector(".nq-editor", timeout=15000)
    # (this tab asked nothing yet: creating is not a run)
    test_posts = []
    pageq.on("request", lambda r: test_posts.append(r.url) if "/api/tests/run" in r.url and r.method == "POST" else None)
    open_panel_tab(pageq, "Tests")
    run_all = pageq.locator(".tests-panel-run")
    until(pageq, lambda: run_all.count() == 1 and run_all.is_enabled(), 20)
    if act("prod-tests"):
        run_all.click()
    t_dialog = pageq.get_by_role("alertdialog", name="This is a production gateway")
    t_asked = until(pageq, lambda: t_dialog.count() == 1, 5)
    focus_on = pageq.evaluate("document.activeElement && document.activeElement.textContent")
    if t_asked:
        pageq.keyboard.press("Escape")
    until(pageq, lambda: t_dialog.count() == 0, 5)
    record("production: Run all in the Tests panel asks first, Cancel has the focus, and Escape sends no run",
           bool(t_asked) and focus_on == "Cancel" and not test_posts, [t_asked, focus_on, test_posts])
    if act("prod-tests-continue"):
        run_all.click()
        pageq.get_by_role("button", name="Continue on production").click()
    until(pageq, lambda: len(test_posts) == 1 and pageq.locator(".tests-panel").inner_text().lower().count("pass") >= 1, 30)
    record("production: Continue runs the tests on the gateway and the test passes",
           len(test_posts) == 1 and "pass" in pageq.locator(".tests-panel").inner_text().lower(), test_posts)
    pageq.close()

    pageq2 = context.new_page()  # a new tab: a new session, so unconfirmed again
    pageq2.goto(GATEWAY_URL + SPA, wait_until="load")
    pageq2.wait_for_selector(".activity-bar", timeout=20000)
    nq_posts = []
    pageq2.on("request", lambda r: nq_posts.append(r.url) if "/api/named-queries/test" in r.url and r.method == "POST" else None)
    pageq2.get_by_role("button", name="Named Queries", exact=True).click()
    for key in (f"f:{NQ3}",):
        row = pageq2.locator(f'[data-tree-key="{key}"]')
        row.wait_for(timeout=10000)
        if row.get_attribute("aria-expanded") != "true":
            row.click()
    pageq2.locator(f'[data-tree-key$="{NQ3}/probe"]').first.click()
    pageq2.wait_for_selector(".nq-editor", timeout=15000)
    pageq2.get_by_role("tab", name="Testing").click()
    nq_run = pageq2.locator("button.nq-run")
    if act("prod-nq-test"):
        nq_run.click()
    n_dialog = pageq2.get_by_role("alertdialog", name="This is a production gateway")
    n_asked = until(pageq2, lambda: n_dialog.count() == 1, 5)
    if n_asked:
        pageq2.keyboard.press("Escape")
    until(pageq2, lambda: n_dialog.count() == 0, 5)
    record("production: a named query's test Run asks first, and Escape sends no query",
           bool(n_asked) and not nq_posts, [n_asked, nq_posts])
    if act("prod-nq-continue"):
        nq_run.click()
        pageq2.get_by_role("button", name="Continue on production").click()
    until(pageq2, lambda: len(nq_posts) == 1, 20)
    record("production: Continue sends the named query test to the gateway", len(nq_posts) == 1, nq_posts)
    pageq2.close()
    cleaner = context.new_page()
    cleaner.goto(GATEWAY_URL + SPA, wait_until="load")
    clear_nq(cleaner)
    delete_script(cleaner, csrf, project, f"{PKG}.test_gate")
    cleaner.close()
    clear_policy()

    # ---- Web Dev and Search wording -----------------------------------------------------------------------------------
    anchor.close()
    pagec = context.new_page()
    pagec.goto(GATEWAY_URL + SPA, wait_until="load")
    pagec.wait_for_selector(".activity-bar", timeout=20000)
    pagec.get_by_role("button", name="Web Dev", exact=True).click()
    pagec.get_by_label("New Web Dev endpoint").click()
    d2 = pagec.locator("[role=dialog][aria-labelledby=newscript-title]")
    d2.wait_for(timeout=5000)
    record("Web Dev: the new-endpoint dialog says endpoint and names the handler it starts with",
           d2.locator("h2").inner_text() == "New web dev endpoint" and "doGet" in d2.inner_text()
           and "/system/webdev/" in d2.inner_text(), d2.inner_text())
    pagec.keyboard.press("Escape")
    pagec.get_by_role("button", name="Search", exact=True).click()
    record("Search: the box names what it searches (scripts, Web Dev, named queries)",
           pagec.get_by_label("Search scripts, Web Dev and named queries").count() == 1)
    # ---- the theme picker really themes the page (it used to be asserted only by a contrast sweep) --------------
    sel = pagec.locator('select[aria-label="Theme"]')
    original = sel.input_value()
    ids = sel.locator("option").evaluate_all("e => e.map(x => x.value)")
    seen, problems, previous_bg = [], [], None
    for tid in ids:
        if act("theme"):
            sel.select_option(tid)
        state = pagec.evaluate("""() => [document.documentElement.getAttribute('data-theme'),
            ['--bg-primary', '--bg-secondary', '--accent-primary', '--text-primary', '--border-light']
              .map((n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim()).join('|'),
            getComputedStyle(document.body).backgroundColor, localStorage.getItem('scriptide.theme')]""")
        seen.append(state)
        if state[0] != tid or state[3] != tid:
            problems.append((tid, "data-theme/stored", state[0], state[3]))
        if previous_bg is not None and state[1] == previous_bg:
            problems.append((tid, "palette did not change from the previous pick", state[1]))
        previous_bg = state[1]
    last = ids[-1]
    pagec.reload(wait_until="load")
    pagec.wait_for_selector(".activity-bar", timeout=20000)
    kept = pagec.evaluate("() => document.documentElement.getAttribute('data-theme')")
    record("theme picker: each theme sets data-theme, changes the palette, is stored, and survives a reload",
           len(ids) == 10 and not problems and kept == last,
           f"{len(ids)} themes, problems={problems[:3]}, after reload={kept!r}")
    pagec.locator('select[aria-label="Theme"]').select_option(original)
    pagec.close()


if __name__ == "__main__":
    sys.exit(main())
