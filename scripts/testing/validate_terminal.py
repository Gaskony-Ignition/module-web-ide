#!/usr/bin/env python3
"""Live acceptance for the Gateway terminal: the Terminal panel, and the term socket channel.

Drives the real Web IDE page. The shell is a real process on the gateway container: what is
typed is judged by what the shell printed back on the term channel (decoded off the socket
frames) and by what the container's process table says afterwards.
"""
import base64
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from run_suite_common import open_panel_tab, docker, CONTAINER, finish, open_ide, record, sync_playwright, until  # noqa: E402

page = None
frames = None


def received_text(term_id):
    out = b""
    for m in frames.received_on("term", event="data", id=term_id):
        out += base64.b64decode(m["data"])
    return out.decode("utf-8", "replace")


def line(pattern, text):
    """A whole output line (the pty ends lines with CR LF and the escape codes sit before the CR)."""
    return re.search(r"(?:^|[\r\n])" + pattern + r"(?=[\r\n]|$)", text)


def typed(term_id):
    out = b""
    for m in frames.sent_on("term", action="input", id=term_id):
        out += base64.b64decode(m["data"])
    return out.decode("utf-8", "replace")


def current_id():
    opened = frames.received_on("term", event="opened")
    return opened[-1]["id"] if opened else None


def type_command(command):
    page.locator(".terminal-host .xterm-helper-textarea").focus()
    page.keyboard.type(command)
    page.keyboard.press("Enter")


def screen():
    return page.locator(".terminal-host .xterm-rows").inner_text()


def main():
    global page, frames
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, session, frames = open_ide(browser, viewport=(1366, 640))
        try:
            checks()
        finally:
            browser.close()
    return finish()


def checks():
    record("before opening, no term frame has been sent and the activity bar has no Terminal icon",
           page.locator('.activity-item[aria-label="Terminal"]').count() == 0 and not frames.sent_on("term"))

    # ---- Panel: the Terminal tab, and New terminal opens a shell
    open_panel_tab(page, "Terminal")
    page.wait_for_selector(".terminal-host .xterm", timeout=20000)
    first = until(page, current_id, 20)
    opens = frames.sent_on("term", action="open")
    opened = frames.received_on("term", event="opened")
    record("Panel: the Terminal tab is the active one once opened",
           page.locator(".panel-tab.is-active", has_text="Terminal").count() == 1)
    record("term channel open: the page sends open with its size and the gateway answers opened with an id and a pty",
           len(opens) == 1 and opens[0]["cols"] > 20 and opens[0]["rows"] >= 3 and len(opened) == 1
           and opened[0]["id"] == first and opened[0]["pty"] is True, (opens, opened))
    until(page, lambda: received_text(first).strip(), 15)
    until(page, lambda: "ignition@" in screen(), 15)  # the page draws a moment after the bytes arrive
    record("the shell is a real prompt on the gateway container (ignition user, in the data directory)",
           re.search(r"ignition@\S+:/usr/local/bin/ignition/data", received_text(first)) and "ignition@" in screen(),
           received_text(first)[:200])

    # ---- Typing: input frames reach the shell and its answer comes back
    type_command("echo E2E_$((6*7))")
    until(page, lambda: line(r"E2E_42", received_text(first)), 15)
    record("term channel input: the typed command went out as input frames and the shell computed E2E_42",
           "echo E2E_$((6*7))" in typed(first) and line(r"E2E_42", received_text(first))
           and "E2E_42" in screen(), (typed(first)[-60:], received_text(first)[-200:]))
    type_command("echo CWD=$(pwd) WHO=$(id -un)")
    until(page, lambda: "WHO=ignition" in received_text(first), 15)
    record("...a second command runs in the same shell session (state is kept)",
           "CWD=/usr/local/bin/ignition/data WHO=ignition" in received_text(first), received_text(first)[-200:])
    type_command("export E2E_KEEP=kept")
    type_command("echo $E2E_KEEP-here")
    until(page, lambda: line(r"kept-here", received_text(first)), 15)
    record("...an exported variable survives to the next command", line(r"kept-here", received_text(first)),
           received_text(first)[-200:])

    # ---- Resize: a smaller window refits the terminal and the shell is told the new size
    page.set_viewport_size({"width": 900, "height": 700})
    until(page, lambda: len(frames.sent_on("term", action="resize", id=first)) >= 2, 10)
    page.wait_for_timeout(1200)
    last = frames.sent_on("term", action="resize", id=first)[-1]
    type_command("stty size")
    until(page, lambda: line(r"\d+ \d+", received_text(first)), 15)
    size = re.findall(r"(?:^|[\r\n])(\d+) (\d+)(?=[\r\n]|$)", received_text(first))
    record("term channel resize: the shell's own `stty size` equals the rows and cols in the last resize frame",
           size and (int(size[-1][0]), int(size[-1][1])) == (last["rows"], last["cols"]) and last["cols"] < opens_cols(), (size, last))

    # ---- Close: New terminal closes the old shell and opens another
    type_command("echo PID=$$")
    until(page, lambda: line(r"PID=\d+", received_text(first)), 15)
    pid = line(r"PID=(\d+)", received_text(first)).group(1)
    alive_before = docker("exec", CONTAINER, "sh", "-c", f"kill -0 {pid}").returncode == 0
    page.get_by_role("button", name="New terminal").click()
    until(page, lambda: len(frames.received_on("term", event="opened")) == 2, 20)
    second = current_id()
    closes = frames.sent_on("term", action="close")
    gone = until(page, lambda: docker("exec", CONTAINER, "sh", "-c", f"kill -0 {pid}").returncode != 0, 20)
    record("term channel close: New terminal sends close for the old shell, whose process is really gone from the container",
           alive_before and closes and closes[-1]["id"] == first and gone, (pid, alive_before, closes[-1:], bool(gone)))
    record("...and the second terminal is a new shell with its own id and its own prompt",
           second != first and len(frames.sent_on("term", action="open")) == 2
           and until(page, lambda: "ignition@" in received_text(second), 15), (first, second))
    type_command("echo SECOND-SHELL-$E2E_KEEP-")
    until(page, lambda: line(r"SECOND-SHELL--", received_text(second)), 15)
    record("...it is a fresh process: the first shell's exported variable is not set in it",
           line(r"SECOND-SHELL--", received_text(second)), received_text(second)[-200:])


def opens_cols():
    return frames.sent_on("term", action="open")[0]["cols"]


if __name__ == "__main__":
    sys.exit(main())
