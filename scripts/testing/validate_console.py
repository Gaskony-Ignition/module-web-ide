#!/usr/bin/env python3
"""Live acceptance for the Script Console's run controls, run history and output tools.

Drives the real Web IDE page against a real gateway. Every check reads what the gateway
produced: the output text the page rendered from the gateway's `output` frames, the frames
on the exec socket, the run record behind GET /api/runs, the file the Export button saved.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from run_suite_common import (toolbar_more,   # noqa: E402
    api, delete_script, finish, first_mutable_project, open_ide, record, sync_playwright, until,
    write_script,
)

PKG = "e2e_run"
FILE_MODULE = f"{PKG}.runfile_probe"
FILE_SOURCE = "print 'RUNFILE-FROM-FILE'"
BUSY = "i = 0\nwhile True:\n    i += 1\n"

page = None
frames = None


def editor():
    return page.locator(".console-editor .cm-content")


def set_buffer(text):
    editor().click()
    page.keyboard.press("Control+a")
    page.keyboard.press("Delete")
    if text:
        page.keyboard.insert_text(text)


def out():
    return page.locator(".console-output").inner_text()


def btn(name):
    return page.locator(".console-toolbar").get_by_role("button", name=name, exact=True)


def finished_count():
    return out().count("— finished") + out().count("— failed") + out().count("— stopped")


def run_and_wait(click, timeout=30):
    """Do `click`, then wait for one more run to end. Returns the console's output."""
    before = finished_count()
    click()
    until(page, lambda: finished_count() > before, timeout)
    return out()


def open_console():
    page.locator('.activity-item[aria-label="Script Console"]').click()
    page.wait_for_selector(".console-editor .cm-content", timeout=15000)


def open_library_script(label):
    header = page.get_by_role("button", name="Project Library")
    if header.get_attribute("aria-expanded") != "true":
        header.click()
    pkg = page.locator(".file-tree-package", has_text=PKG)
    if pkg.get_attribute("aria-expanded") != "true":
        pkg.click()
    page.locator(".file-tree-name", has_text=label).click()
    page.wait_for_selector(".workspace-pane .cm-content", timeout=15000)


def main():
    global page, frames
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, session, frames = open_ide(browser, accept_downloads=True)
        csrf = session["csrfToken"]
        project = first_mutable_project(page)
        print(f"Console checks against project '{project}'")
        delete_script(page, csrf, project, FILE_MODULE)
        write_script(page, csrf, project, FILE_MODULE, FILE_SOURCE)
        page.wait_for_timeout(6000)  # the library rebuild is asynchronous
        try:
            page.reload(wait_until="load")
            page.wait_for_selector(".activity-bar", timeout=20000)
            checks(project, csrf)
        finally:
            delete_script(page, csrf, project, FILE_MODULE)
            browser.close()
    return finish()


def checks(project, csrf):
    # ---- Run file: runs the open script, not the console buffer
    open_library_script("runfile_probe")
    open_console()
    set_buffer("print 'BUFFER-NOT-THE-FILE'")
    text = run_and_wait(lambda: btn("Run file").click())
    sent = [m for m in frames.sent_on("exec", action="run") if m.get("target")]
    record("Run file sends the open script's source with its path as the target",
           len(sent) == 1 and sent[0]["source"] == FILE_SOURCE
           and sent[0]["target"] == f"ignition/script-python/{PKG}/runfile_probe", sent)
    record("Run file prints what the FILE printed on the gateway, not the console buffer",
           "RUNFILE-FROM-FILE" in text and "BUFFER-NOT-THE-FILE" not in text, text)

    # ---- Run selection: only the selected line runs, padded so line numbers match
    set_buffer("print 'LINE-ONE'\nprint 'LINE-TWO'\nprint 'LINE-THREE'")
    editor().locator(".cm-line").nth(1).click()
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    before = len([m for m in frames.sent_on("exec", action="run") if not m.get("target")])
    text = run_and_wait(lambda: page.keyboard.press("Control+Shift+Enter"))
    runs = [m for m in frames.sent_on("exec", action="run") if not m.get("target")]
    record("Ctrl+Shift+Enter sends one run whose source is the selected line, one blank line first",
           len(runs) == before + 1 and runs[-1]["source"] == "\nprint 'LINE-TWO'"
           and runs[-1]["lineOffset"] == 1, runs[-1:])
    record("Run selection prints only the selected line's output on the gateway",
           "LINE-TWO" in text and "LINE-ONE" not in text and "LINE-THREE" not in text, text)
    # the toolbar button does the same thing
    editor().locator(".cm-line").nth(2).click()
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    text = run_and_wait(lambda: btn("Run selection").click())
    record("the Run selection button runs the new selection (line three)", text.count("LINE-THREE") == 1, text)
    editor().locator(".cm-line").nth(0).click()
    page.keyboard.press("Home")
    before_runs = len(frames.sent_on("exec", action="run"))
    btn("Run selection").click()
    page.wait_for_timeout(400)
    record("Run selection with nothing selected says so and sends nothing",
           "Nothing selected." in out() and len(frames.sent_on("exec", action="run")) == before_runs, out()[-200:])

    # ---- Reset: console locals persist between runs until Reset drops them
    set_buffer("zz_e2e_var = 41")
    run_and_wait(lambda: page.locator(".console-toolbar button.primary").click())
    set_buffer("print zz_e2e_var + 1")
    text = run_and_wait(lambda: page.locator(".console-toolbar button.primary").click())
    record("a console run sees a local bound by the previous run (42)", re.search(r"^42$", text, re.M), text[-300:])
    resets_before = len(frames.sent_on("exec", action="reset"))
    toolbar_more(page, "More console actions", "Reset")
    until(page, lambda: "— reset —" in out(), 10)
    record("Reset sends a reset for the picked project and the gateway answers reset",
           len(frames.sent_on("exec", action="reset")) == resets_before + 1
           and frames.sent_on("exec", action="reset")[-1]["project"] == project
           and any(m.get("event") == "reset" and m.get("project") == project for m in frames.received_on("exec")),
           frames.sent_on("exec", action="reset")[-1:])
    text = run_and_wait(lambda: page.locator(".console-toolbar button.primary").click())
    record("after Reset the dropped local is gone on the gateway: NameError", "NameError" in text.split("— reset —")[-1], text[-300:])

    # ---- Stop: a busy loop is interrupted by the gateway
    set_buffer(BUSY)
    page.locator(".console-toolbar button.primary").click()
    until(page, lambda: btn("Stop").is_enabled(), 15)
    stops_before = len(frames.sent_on("exec", action="stop"))
    btn("Stop").click()
    until(page, lambda: "— stopped —" in out(), 30)
    stop_frames = frames.sent_on("exec", action="stop")
    stopping = frames.received_on("exec", event="stopping")
    record("Stop sends a stop for the running execution and the gateway answers stopping",
           len(stop_frames) == stops_before + 1 and stop_frames[-1].get("executionId")
           and stopping and stopping[-1].get("executionId") == stop_frames[-1]["executionId"], (stop_frames[-1:], stopping[-1:]))
    record("the busy loop really ended: the console shows '— stopped —' and the Run button is free again",
           "— stopped —" in out() and btn("Run").is_enabled(), out()[-200:])
    set_buffer("print 'AFTER-STOP'")
    text = run_and_wait(lambda: page.locator(".console-toolbar button.primary").click(), 20)
    record("the gateway runs the next script at once after a Stop (pool slot freed)", "AFTER-STOP" in text, text[-200:])

    # ---- A Stop that lands as a run ends must not poison the pool thread. The Stop is sent a
    # random few ms after `started`, so it falls on the script, on the flush after it, or on
    # nothing; a thread left with the stopped frame answers every later run `cancelled`, no output.
    bad = page.evaluate(
        """async ([project, csrf, rounds]) => {
             const url = (location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/system/scriptide';
             const one = (source, stopAfter) => new Promise((resolve) => {
               const ws = new WebSocket(url); let id = null, out = '';
               const t = setTimeout(() => { try { ws.close(); } catch (e) {} resolve({error: 'timeout'}); }, 45000);
               ws.onopen = () => ws.send(JSON.stringify({ch: 'exec', msg: {action: 'run', project, source, csrfToken: csrf}}));
               ws.onmessage = (ev) => { const f = JSON.parse(ev.data); if (f.ch !== 'exec') return; const m = f.msg;
                 if (m.event === 'started' && stopAfter !== null) { id = m.executionId;
                   setTimeout(() => ws.send(JSON.stringify({ch: 'exec', msg: {action: 'stop', executionId: id, csrfToken: csrf}})), stopAfter); }
                 else if (m.event === 'output' && m.stream === 'stdout') out += m.text;
                 else if (m.event === 'finished') { clearTimeout(t); ws.close(); resolve({out, cancelled: m.cancelled}); }
                 else if (m.error) { clearTimeout(t); ws.close(); resolve({error: m.error}); } };
             });
             // The last shape cannot be stopped at a trace point while it sleeps, so it is still running when the
             // repeated Stops (every 250 ms) arrive and ends by itself right after: a repeat that landed on the
             // thread after that would leave it cancelling every later run.
             const shapes = ["print 'S'", "x = 0\\nfor i in range(300000):\\n    x += i\\nprint 'S'", "import system\\nprint 'S'",
                             "import time\\ntime.sleep(0.9)\\nprint 'S'"];
             const bad = [];
             for (let i = 0; i < rounds; i++) {
               await one(shapes[i % 4], Math.floor(Math.random() * 60));
               // four checks: one per pool thread, whichever the gateway hands them to
               for (let k = 0; k < 4; k++) {
                 const r = await one("print 'CHK'", null);
                 if (!r.out || r.out.indexOf('CHK') < 0) bad.push({round: i, shape: i % 4, result: r});
               }
             }
             return bad;
           }""", [project, csrf, 30])
    record("a Stop sent as a run ends does not leave a pool thread cancelling every later run (30 rounds, 4 plain runs after each)",
           not bad, bad[:3])

    # ---- Times toggle
    stamp = page.locator(".console-stamp")
    before_on = stamp.count()
    def times_label():
        page.get_by_role("button", name="More console actions").click()
        label = page.get_by_role("menuitem", name=re.compile(r"Times$")).inner_text()
        page.keyboard.press("Escape")
        return label
    pressed = "true" if times_label().startswith("✓") else "false"
    toolbar_more(page, "More console actions", re.compile(r"Times$"))
    after_on = stamp.count()
    first = stamp.first.inner_text() if after_on else ""
    toolbar_more(page, "More console actions", re.compile(r"Times$"))
    after_off = stamp.count()
    flipped = "true" if times_label().startswith("✓") else "false"
    record("Times shows a clock time on every block and hides them again",
           before_on == 0 and pressed == "false" and after_on > 3 and re.fullmatch(r"\d\d:\d\d:\d\d(\.\d+)?", first.strip())
           and after_off == 0 and flipped == "false", (before_on, pressed, after_on, first, after_off))

    # ---- Output below / beside
    def geo():
        return page.evaluate("""() => { const e = document.querySelector('.console-editor').getBoundingClientRect();
          const o = document.querySelector('.console-output-panel').getBoundingClientRect();
          return {cls: document.querySelector('section.console').className, eRight: e.right, eBottom: e.bottom,
                  oLeft: o.left, oTop: o.top}; }""")
    page.locator('.console-layout-toggle button[title="Output beside the editor"]').click()
    side = geo()
    page.locator('.console-layout-toggle button[title="Output below the editor"]').click()
    below = geo()
    record("Output beside puts the output panel to the right of the editor",
           "console-columns" in side["cls"] and side["oLeft"] >= side["eRight"] - 1, side)
    record("Output below puts the output panel under the editor",
           "console-rows" in below["cls"] and below["oTop"] >= below["eBottom"] - 1, below)

    # ---- Export output
    set_buffer("print 'EXPORT-MARKER-1'\nprint 'EXPORT-MARKER-2'")
    run_and_wait(lambda: page.locator(".console-toolbar button.primary").click())
    with page.expect_download() as dl:
        toolbar_more(page, "More console actions", "Export")
    download = dl.value
    saved = Path(download.path()).read_text()
    record("Export saves script-console-<project>-<date>-<time>.txt",
           re.fullmatch(rf"script-console-{project}-\d{{8}}-\d{{6}}\.txt", download.suggested_filename), download.suggested_filename)
    record("the exported file holds the project header and the run's real output, no escape codes",
           f"# project: {project}" in saved and "EXPORT-MARKER-1" in saved and "EXPORT-MARKER-2" in saved
           and "\x1b" not in saved, saved[-400:])

    # ---- Run history dialog and GET /api/runs
    set_buffer("raise ValueError('HIST-BOOM')")
    run_and_wait(lambda: page.locator(".console-toolbar button.primary").click())
    set_buffer("print 'HIST-OK-RUN'")
    run_and_wait(lambda: page.locator(".console-toolbar button.primary").click())
    until(page, lambda: any("HIST-OK-RUN" in r["source"] for r in api(page, "GET", "api/runs")["json"]["runs"]), 15)
    set_buffer("print 'REPLACED'")
    with page.expect_response(lambda r: r.url.split("?")[0].endswith("/api/runs")) as resp:
        toolbar_more(page, "More console actions", "History")
    body = resp.value.json()
    page.wait_for_selector(".runhist-dialog", timeout=10000)
    newest = body["runs"][0] if body["runs"] else {}
    record("GET /api/runs lists this user's finished runs newest first with source, output and outcome",
           resp.value.status == 200 and newest.get("source") == "print 'HIST-OK-RUN'" and newest.get("ok") is True
           and "HIST-OK-RUN" in newest.get("output", "") and newest.get("project") == project
           and body["runs"][1].get("ok") is False and "HIST-BOOM" in (body["runs"][1].get("error") or "")
           and newest["at"] >= body["runs"][1]["at"], {k: newest.get(k) for k in ("source", "ok", "output", "project")})
    items = page.locator(".runhist-run")
    record("the dialog lists the runs, newest first, with a tick or cross",
           "HIST-OK-RUN" in items.nth(0).inner_text() and "✓" in items.nth(0).inner_text()
           and "HIST-BOOM" in items.nth(1).inner_text() and "✗" in items.nth(1).inner_text(), items.nth(0).inner_text())
    items.nth(1).click()
    record("selecting a failed run shows its source and the error from the gateway",
           "HIST-BOOM" in page.locator(".runhist-source").inner_text()
           and "ValueError" in page.locator(".runhist-output").inner_text(), page.locator(".runhist-output").inner_text())
    items.nth(0).click()
    record("selecting a run shows its source and output",
           page.locator(".runhist-source").inner_text() == "print 'HIST-OK-RUN'"
           and "HIST-OK-RUN" in page.locator(".runhist-output").inner_text())
    page.locator(".runhist-dialog").get_by_role("button", name="Load into console").click()
    record("Load into console puts the old source in the buffer without running it",
           editor().inner_text().strip() == "print 'HIST-OK-RUN'" and out().count("HIST-OK-RUN") == 1
           and page.locator(".runhist-dialog").count() == 0, editor().inner_text())

    # ---- Clear output
    count_before = page.locator(".console-run, .console-block").count()
    toolbar_more(page, "More console actions", "Clear output")
    record("Clear output empties the output and disables Export",
           count_before > 0 and page.locator(".console-run, .console-block").count() == 0
           and "Nothing yet" in out() and (page.get_by_role("button", name="More console actions").click(), page.get_by_role("menuitem", name="Export").is_disabled(), page.keyboard.press("Escape"))[1], out())
    set_buffer("print 'STILL-RUNS'")
    text = run_and_wait(lambda: page.locator(".console-toolbar button.primary").click())
    record("...and the console still runs afterwards", "STILL-RUNS" in text, text)


if __name__ == "__main__":
    sys.exit(main())
