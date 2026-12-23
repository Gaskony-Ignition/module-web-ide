#!/usr/bin/env python3
"""Live validation of the IDE's shell: which gateway, the production question, the message strip,
shortcuts, the status bar, the start page, the unsaved-changes prompt and the shared dialogs.

Every check clicks or types on the real page at 1366x640 and judges what the gateway really did: the
WebSocket frames the page sent, the bytes on disk, and the gateway's own reply.

This suite creates the fixtures it destroys and clears its own first (`shellx/` library scripts, and
the policy keys it sets are removed again whatever happens).

`SI_BREAK=<id>[,<id>]` (ids: ctrl-b, ctrl-j, prod-run-asks, prod-continue, prod-shell, error-stays, dismiss,
escape-dialog, problems-click, beforeunload, theme, maximise, close-panel, export-all, import-open) skips the USER ACTION the named check performs (the click, the
keystroke, the file written), leaving the assertion as it was, so a check that cannot fail shows itself
by still passing. It never edits the expected value.

Usage:
    SI_GATEWAY_CONFIG=$PWD/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright \
      .venv/bin/python validate_shell.py
"""
import os
import sys
import time

from run_suite_common import (CONTAINER, docker, finish, first_mutable_project, gateway_exec, open_ide,
                              open_panel_tab, record, sync_playwright, until, delete_script, api)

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
    opened = frames.received_on("term", event="opened")
    strip = page.locator(".terminal-identity")
    until(page, lambda: strip.count() == 1, 10)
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
    page.wait_for_timeout(300)
    maxed_h = page.locator("section.panel").bounding_box()["height"]
    record("panel: Maximise hides the editor and the panel takes its height",
           editor_area.is_hidden() and maxed_h > normal_h + 100
           and page.get_by_role("button", name="Restore panel size").count() == 1, f"{normal_h} -> {maxed_h}")
    page.get_by_role("button", name="Restore panel size").click() if page.get_by_role("button", name="Restore panel size").count() else None
    page.wait_for_timeout(300)
    record("panel: Restore brings the editor back at the old panel height",
           editor_area.is_visible() and abs(page.locator("section.panel").bounding_box()["height"] - normal_h) < 4)
    if act("close-panel"):
        page.get_by_role("button", name="Close panel").click()
    page.wait_for_timeout(300)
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
    page3.wait_for_timeout(800)
    record("production: a shell asks before opening, and Cancel opens none",
           bool(asked_shell) and shell_opens_before == 0 and not frames3.sent_on("term", action="open")
           and page3.locator(".terminal-host .xterm").count() >= 0
           and "not confirmed" in page3.locator(".terminal-notice.is-error").inner_text(), shell_opens_before)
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
    page.wait_for_timeout(300)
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
    anchor.wait_for_timeout(1500)
    record("beforeunload: a page with nothing unsaved closes without asking",
           typesb == [] and pageb.is_closed(), typesb)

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
