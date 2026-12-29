#!/usr/bin/env python3
"""Live acceptance for the code editor: saving and indenting, the language features as the
browser uses them (completion, hover, signature help, go to definition, diagnostics),
the outline, quick open, search and replace, split panes and tabs, drafts, conflicts,
presence and the language-server frames they put on the wire.

The page's own WebSocket frames are recorded and asserted on, so the LSP and presence rows are
covered by what the UI really sends and gets back. Files are checked on the gateway's disk.
"""
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from editor_common import *  # noqa: E402,F401,F403
from playwright.sync_api import sync_playwright  # noqa: E402

PKG = "edbuf"
PW = None
TREE = "nav[aria-label='Scripting']"
UTIL = ("def compute_total(values, factor=2):\n\t'''Adds the values and scales them.'''\n"
        "\treturn sum(values) * factor\n\ndef never_called():\n\treturn 0\n\nclass Widget:\n\tpass")
MAIN = "from edbuf.util import compute_total\n\ndef run():\n\treturn compute_total([1, 2])"


def uri(name, project=PROJECT):
    return f"ignition://{project}/{LIB}{PKG}/{name}"


def cleanup(page):
    for project in (PROJECT, CHILD, PARENT, "Other"):
        sh(f"rm -rf {PROJECTS_DIR}/{project}/{LIB}{PKG} {PROJECTS_DIR}/{project}/.git")
    run_jython(page, "system.project.requestScan()\n")
    page.wait_for_timeout(1500)


def put_fixtures(page, extra=None):
    write_script(page, PROJECT, f"{LIB}{PKG}/util", UTIL)
    write_script(page, PROJECT, f"{LIB}{PKG}/main", MAIN)
    for name, text in (extra or {}).items():
        write_script(page, PROJECT, f"{LIB}{PKG}/{name}", text)


def wait_indexed(page, name="compute_total"):
    """The project index rebuilds asynchronously after a write; wait until it has the fixture."""
    def ready():
        out = lsp_session(page, [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 2, "method": "workspace/symbol", "params": {"query": name}}])
        return any(h["name"] == name for h in (out["replies"].get("2", {}).get("result") or []))
    wait_for(ready, f"the project index to hold {name}", timeout=40, step=1.0)


def expand_package(page):
    lib = page.locator(f"{TREE} button.file-tree-header", has_text="Project Library")
    if lib.get_attribute("aria-expanded") != "true":
        lib.click()
    pkg = page.locator(f"{TREE} button.file-tree-package", has_text=PKG)
    if pkg.get_attribute("aria-expanded") != "true":
        pkg.click()


def open_script(page, name):
    """Open edbuf/<name> from the tree (expanding what is needed)."""
    expand_package(page)
    page.locator(f"{TREE} .file-tree-item").filter(
        has=page.locator(".file-tree-name", has_text=re.compile(f"^{re.escape(name)}$"))).click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/{name}']")


def editor(page):
    """The visible editor: a tab left open elsewhere keeps its (hidden) editor mounted."""
    return page.locator(".cm-content >> visible=true").first


def set_buffer(page, text):
    editor(page).click()
    page.keyboard.press("Control+a")
    page.keyboard.insert_text(text)


def word_point(page, word, nth=0):
    """Viewport centre of the nth occurrence of `word` in the visible editor's text."""
    return page.evaluate("""([word, nth]) => {
      const root = [...document.querySelectorAll('.cm-content')].find((e) => e.offsetParent !== null);
      const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
      let seen = 0;
      while (walker.nextNode()) {
        const i = walker.currentNode.nodeValue.indexOf(word);
        if (i >= 0 && seen++ === nth) {
          const r = document.createRange(); r.setStart(walker.currentNode, i); r.setEnd(walker.currentNode, i + word.length);
          const b = r.getBoundingClientRect(); return {x: b.x + b.width / 2, y: b.y + b.height / 2};
        }
      }
      return null; }""", [word, nth])


def active_line_text(page):
    return page.locator(".cm-activeLine >> visible=true").first.inner_text()


def notice(page):
    return page.locator(".workspace-notice").first.inner_text()


def wait_saved(page):
    page.wait_for_function("() => !document.querySelector('.tab-dirty')")


def t_editor(page, wire):
    """Ctrl+S, Tab and Shift+Tab, completion, hover, signature help, diagnostics, definition."""
    put_fixtures(page, {"scratch": "if True:\n\tx = 1\ny = 2"})
    wait_indexed(page)
    start = wire.mark()
    open_ide(page)
    open_script(page, "scratch")
    wait_for(lambda: wire.sent(start, "lsp", "initialized"), "the initialized notification")
    expect("lsp: the client sends initialized after initialize",
           [m["msg"]["method"] for m in wire.sent(start, "lsp") if m["msg"].get("method") in ("initialize", "initialized")][:2],
           ["initialize", "initialized"])
    init_reply = [f for f in wire.received(start, "lsp")
                  if isinstance(f["msg"].get("result"), dict) and f["msg"]["result"].get("serverInfo")]
    expect("lsp: the server answers initialize with its capabilities", bool(init_reply), True)

    # ---- Tab / Shift+Tab, Ctrl+S ----
    editor(page).click()
    page.keyboard.press("Control+End")
    page.keyboard.press("Home")
    page.keyboard.press("Tab")
    expect("editor: Tab inserts a literal tab character", editor(page).inner_text(), "if True:\n\tx = 1\n\ty = 2")
    mark = wire.mark()
    page.keyboard.press("Control+s")
    wait_saved(page)
    expect("editor: Ctrl+S saves: the tab character is in the file on the gateway",
           read_disk(PROJECT, f"{PKG}/scratch"), "if True:\n\tx = 1\n\ty = 2")
    saved = wire.sent(mark, "lsp", "textDocument/didSave")
    expect("lsp: saving sends didSave for that document",
           [f["msg"]["params"]["textDocument"]["uri"] for f in saved], [uri("scratch")])
    page.keyboard.press("Shift+Tab")
    expect("editor: Shift+Tab outdents", editor(page).inner_text(), "if True:\n\tx = 1\ny = 2")
    page.keyboard.press("Control+s")
    wait_saved(page)
    expect("editor: Ctrl+S saves the outdented text", read_disk(PROJECT, f"{PKG}/scratch"), "if True:\n\tx = 1\ny = 2")

    # ---- completion, resolve, signature help ----
    set_buffer(page, "result = system.tag.readBl")
    mark = wire.mark()
    page.keyboard.press("Control+Space")   # one explicit request, rather than one per typed character
    popup = page.locator(".cm-tooltip-autocomplete")
    popup.wait_for(timeout=15000)
    labels = popup.locator("li").all_inner_texts()
    expect("completion: the popup offers readBlocking from the running gateway",
           any("readBlocking" in l for l in labels), True)
    req, rep = wire.lsp_reply(mark, "textDocument/completion")
    expect("lsp: completion request names the document and the reply lists readBlocking",
           [req["msg"]["params"]["textDocument"]["uri"], any(i["label"] == "readBlocking" for i in rep["result"]["items"])],
           [uri("scratch"), True])
    res_req, res_rep = wire.lsp_reply(mark, "completionItem/resolve")
    expect("lsp: showing the highlighted item sends completionItem/resolve and gets documentation back",
           [res_req["msg"]["params"]["label"], bool(res_rep["result"].get("documentation"))], ["readBlocking", True])
    page.wait_for_function("""() => {
      const sel = document.querySelector('.cm-tooltip-autocomplete li[aria-selected=true]');
      return sel && sel.innerText.startsWith('readBlocking') && document.querySelector('.cm-completionInfo');
    }""", timeout=15000)
    # CodeMirror ignores Enter for 75 ms after the popup last changed (its interactionDelay), so a
    # keypress straight after the resolve lands as a newline; a real user is slower than that.
    page.wait_for_timeout(250)
    page.keyboard.press("Enter")
    expect("completion: Enter accepts the highlighted item into the buffer",
           editor(page).inner_text(), "result = system.tag.readBlocking")
    mark = wire.mark()
    page.keyboard.type("(")
    sig = page.locator(".cm-tooltip", has_text="readBlocking(")
    sig.first.wait_for(timeout=15000)
    _, sig_rep = wire.lsp_reply(mark, "textDocument/signatureHelp")
    expect("signature help: typing ( shows the call's signature, from the gateway",
           [sig_rep["result"]["signatures"][0]["label"].startswith("readBlocking("), sig.count() >= 1], [True, True])
    page.keyboard.press("Escape")

    # ---- hover ----
    pt = word_point(page, "readBlocking")
    mark = wire.mark()
    page.mouse.move(pt["x"] - 30, pt["y"])
    page.mouse.move(pt["x"], pt["y"], steps=4)
    page.locator(".cm-tooltip-hover").wait_for(timeout=15000)
    h_req, h_rep = wire.lsp_reply(mark, "textDocument/hover")
    text = page.locator(".cm-tooltip-hover").inner_text()
    expect("hover: documentation appears for the word under the pointer and matches the gateway's reply",
           [h_req["msg"]["params"]["textDocument"]["uri"], "readBlocking" in text, bool(h_rep["result"])],
           [uri("scratch"), True, True])
    page.mouse.move(5, 5)

    # ---- diagnostics and the problem ruler ----
    mark = wire.mark()
    set_buffer(page, "a = 1\nb = 2\nc = = 3")
    ruler = page.locator(".problem-ruler-mark")
    ruler.first.wait_for(timeout=15000)
    diag = wait_for(lambda: [f for f in wire.received(mark, "lsp") if f["msg"].get("method") == "textDocument/publishDiagnostics"
                             and f["msg"]["params"]["diagnostics"]], "the gateway's diagnostics for the typo")
    expect("diagnostics: the gateway publishes one error on line 3 for the typo",
           [(d["range"]["start"]["line"]) for d in diag[-1]["msg"]["params"]["diagnostics"]], [2])
    expect("ruler: the problem ruler marks line 3 as an error",
           ruler.first.get_attribute("aria-label").startswith("error on line 3:"), True)
    set_buffer(page, "print 'valid python 2'\n")
    page.wait_for_function("() => document.querySelectorAll('.problem-ruler-mark').length === 0")
    expect("ruler: valid Python 2 clears the marks", page.locator(".problem-ruler-mark").count(), 0)

    # ---- go to definition ----
    open_script(page, "main")
    editor(page).click()
    page.keyboard.press("Control+End")
    for _ in range(12):
        page.keyboard.press("ArrowLeft")
    mark = wire.mark()
    page.keyboard.press("F12")
    d_req, d_rep = wire.lsp_reply(mark, "textDocument/definition")
    expect("definition: F12 asks the gateway where the name is defined",
           d_rep["result"]["uri"], uri("util"))
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/util']")
    expect("definition: F12 opens the defining script", page.locator(".tab-label[aria-current=true] .tab-name").inner_text().endswith("util"), True)
    expect("definition: and puts the caret on the definition", active_line_text(page).startswith("def compute_total"), True)
    open_script(page, "main")
    pt = word_point(page, "compute_total", 1)
    mark = wire.mark()
    page.keyboard.down("Control")
    page.mouse.click(pt["x"], pt["y"])
    page.keyboard.up("Control")
    wire.lsp_reply(mark, "textDocument/definition")
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/util']")
    expect("definition: Ctrl+click goes there too", active_line_text(page).startswith("def compute_total"), True)

    # ---- closing a tab sends didClose, and the server forgets the document ----
    mark = wire.mark()
    page.locator("button[aria-label^='Close'][aria-label$='util']").click()
    closed = wait_for(lambda: wire.sent(mark, "lsp", "textDocument/didClose"), "didClose")
    expect("lsp: closing a tab sends didClose for its document",
           closed[0]["msg"]["params"]["textDocument"]["uri"], uri("util"))
    expect("tabs: the close x removes the tab",
           page.locator(".tab-label[title$='edbuf/util']").count(), 0)


def t_navigation(page, wire):
    """Outline, quick open, search / replace / unused / references, split panes, tab close."""
    put_fixtures(page, {"repl": "OLDNAME = 1\nprint OLDNAME"})
    wait_indexed(page)
    open_ide(page)
    open_script(page, "util")

    # ---- outline ----
    outline = page.locator("aside.outline")
    wait_for(lambda: outline.locator(".outline-name").count() >= 3, "the outline to load")
    expect("outline: lists the functions and the class of the open script",
           sorted(outline.locator(".outline-name").all_inner_texts()), ["Widget", "compute_total", "never_called"])
    outline.get_by_label("Filter outline").fill("never")
    expect("outline: the filter narrows the list",
           outline.locator(".outline-name").all_inner_texts(), ["never_called"])
    outline.locator(".outline-item", has_text="never_called").click()
    expect("outline: clicking a symbol puts the caret on its line", active_line_text(page), "def never_called():")
    outline.get_by_label("Filter outline").fill("zzz")
    expect("outline: a filter with no match says so", outline.locator(".outline-empty").inner_text(), "Nothing matches.")
    page.get_by_label("Hide the outline").click()
    expect("outline: Hide the outline removes the panel", page.locator("aside.outline").count(), 0)
    page.get_by_role("button", name=re.compile("secondary side bar", re.I)).click()
    expect("outline: the layout toggle brings it back", page.locator("aside.outline").count(), 1)

    # ---- quick open ----
    editor(page).click()
    page.keyboard.press("Control+p")
    qo = page.get_by_role("dialog", name="Go to script")
    expect("quick open: Ctrl+P opens the script palette", qo.count(), 1)
    qo.get_by_label("Script path").fill("edbuf/mai")
    rows = qo.locator(".quick-open-row")
    expect("quick open: typing narrows to the matching script", rows.first.locator(".quick-open-detail").inner_text(), f"{LIB}{PKG}/main")
    page.keyboard.press("Enter")
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/main']")
    expect("quick open: Enter opens the chosen script", page.locator("[role=dialog][aria-label='Go to script']").count(), 0)
    page.keyboard.press("Control+p")
    page.get_by_role("dialog", name="Go to script").get_by_label("Script path").fill("#compute_t")
    sym = page.get_by_role("dialog", name="Go to symbol")
    sym.locator(".quick-open-row").first.wait_for()
    expect("quick open: a # prefix switches to symbols and finds the function",
           [sym.locator(".quick-open-name").first.inner_text(), sym.locator(".quick-open-kind").first.inner_text()],
           ["compute_total", "function"])
    page.keyboard.press("Enter")
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/util']")
    expect("quick open: choosing a symbol opens its script at the definition",
           active_line_text(page).startswith("def compute_total"), True)
    page.keyboard.press("Control+t")
    sym = page.get_by_role("dialog", name="Go to symbol")
    expect("quick open: Ctrl+T opens the symbol palette directly", [sym.count(), sym.get_by_label("Symbol name").input_value()], [1, "#"])
    page.keyboard.press("Escape")
    expect("quick open: Escape closes it", page.locator(".quick-open").count(), 0)

    # ---- search, references, unused ----
    mark = wire.mark()
    editor(page).click()
    page.keyboard.press("Control+Shift+F")
    sp = page.locator(".search-panel")
    expect("search: Ctrl+Shift+F opens the search rail", [sp.count(), page.locator(".rail-title").inner_text().lower()], [1, "search"])
    sp.get_by_label("Search scripts, Web Dev and named queries").fill("compute_total")
    page.keyboard.press("Enter")
    sp.locator(".search-panel-hit").first.wait_for()
    files = sp.locator(".search-panel-file").all_inner_texts()
    expect("search: both scripts holding the name are listed",
           sorted(f.split()[0].lower() for f in files), [f"{PKG}.main", f"{PKG}.util"])
    sp.locator(".search-panel-group", has_text=f"{PKG}.main").locator(".search-panel-hit").first.click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/main']")
    expect("search: clicking a hit opens the file on that line", "compute_total" in active_line_text(page), True)

    # references (Shift+F12) over the wire
    mark = wire.mark()
    editor(page).click()
    page.keyboard.press("Control+End")
    for _ in range(12):
        page.keyboard.press("ArrowLeft")
    page.keyboard.press("Shift+F12")
    r_req, r_rep = wire.lsp_reply(mark, "scriptide/references")
    expect("references: Shift+F12 asks the gateway for the name's references",
           [r_req["msg"]["params"], sorted({h["module"] for h in r_rep["result"]})],
           [{"name": "compute_total"}, [f"{PKG}.main", f"{PKG}.util"]])
    page.wait_for_function("() => document.querySelector('.search-panel-status')?.innerText.includes('where')")
    expect("references: the search rail lists the places in references mode",
           sp.locator(".search-panel-status").inner_text().startswith("3 places where \u201ccompute_total\u201d")
           or "places where" in sp.locator(".search-panel-status").inner_text(), True)

    mark = wire.mark()
    expect("search: the Unused button says what it lists",
           sp.get_by_title("Library functions and classes nothing in the project appears to call").count(), 1)
    sp.get_by_role("button", name="Unused").click()
    u_req, u_rep = wire.lsp_reply(mark, "scriptide/unusedSymbols")
    names = sorted({h["text"].strip() for h in u_rep["result"]})
    expect("unused: the gateway reports library functions nothing calls",
           any("never_called" in n for n in names) and not any("compute_total" in n for n in names), True)
    page.wait_for_function("() => document.querySelector('.search-panel-status')?.innerText.includes('top-level')")
    expect("unused: the rail lists never_called",
           sp.locator(".search-panel-text", has_text="never_called").count() >= 1, True)

    # ---- replace all ----
    sp.get_by_label("Search scripts, Web Dev and named queries").fill("OLDNAME")
    page.keyboard.press("Enter")
    sp.locator(".search-panel-hit").first.wait_for()
    sp.get_by_label("Replace with").fill("NEWNAME")
    sp.get_by_role("button", name="Replace all\u2026").click()
    expect("replace: the first press only asks to confirm and writes nothing",
           [sp.locator(".search-panel-confirm").count(), read_disk(PROJECT, f"{PKG}/repl")], [1, "OLDNAME = 1\nprint OLDNAME"])
    sp.get_by_role("button", name=re.compile("^Replace in 1 file")).click()
    wait_for(lambda: read_disk(PROJECT, f"{PKG}/repl") == "NEWNAME = 1\nprint NEWNAME", "the replacement on the gateway")
    expect("replace: Replace all rewrote every occurrence on the gateway",
           read_disk(PROJECT, f"{PKG}/repl"), "NEWNAME = 1\nprint NEWNAME")
    expect("replace: the report says one file changed",
           sp.locator(".search-panel-report-line").inner_text().startswith("Replaced"), True)

    # ---- split panes, tab close ----
    page.get_by_role("button", name="Scripting", exact=True).click()
    open_script(page, "main")
    expect("split: one editor pane before splitting", page.locator(".workspace-panes.is-split").count(), 0)
    editor(page).click()
    page.keyboard.press("Control+\\")
    page.wait_for_selector(".workspace-panes.is-split")
    expect("split: Ctrl+\\ moves the document to a second pane", page.locator(".workspace-pane").count(), 2)
    expect("split: each pane has its own editor and the moved one holds main",
           [page.locator(".workspace-pane .cm-content").count() >= 1,
            page.locator(f".cm-content[aria-label='Code editor: {LIB}{PKG}/main']").count()], [True, 1])
    page.keyboard.press("Control+\\")
    page.wait_for_function("() => !document.querySelector('.workspace-panes.is-split')")
    expect("split: pressing it again brings the document back", page.locator(".workspace-panes.is-split").count(), 0)
    tabs_before = page.locator(".tab-strip .tab-label").count()
    page.locator("button[aria-label^='Close'][aria-label$='main']").click()
    expect("tabs: the x closes the tab and its editor",
           [page.locator(".tab-strip .tab-label").count(), page.locator(f".cm-content[aria-label='Code editor: {LIB}{PKG}/main']").count()],
           [tabs_before - 1, 0])


# Holds the answer to the first body save of edbuf/closing for 4 s, after the gateway has written it, so
# that text can be typed while Save and close is still saving.
HOLD_CLOSING_JS = """() => {
  const nativeFetch = window.fetch.bind(window);
  window.__siHeld = false;
  let answered = false;
  window.fetch = async (input, init) => {
    const res = await nativeFetch(input, init);
    const url = decodeURIComponent(typeof input === 'string' ? input : input.url);
    if (!answered && init?.method === 'POST' && url.includes('/api/scripts/content') && url.includes('edbuf/closing')) {
      answered = true;
      window.__siHeld = true;
      await new Promise((r) => setTimeout(r, 4000));
      window.__siHeld = false;
    }
    return res;
  };
}"""


def t_close(page, wire):
    """Closing a tab with unsaved settings, and Save and close with text typed while it saves."""
    put_fixtures(page, {"closing": "x = 1"})
    open_ide(page)
    open_script(page, "closing")
    route = f"api/scripts/attributes/{enc(LIB + PKG + '/closing')}?project={PROJECT}"

    def scope():
        return str(api(page, "GET", route)["json"]["attributes"].get("hintScope"))

    def settle(cond):
        for _ in range(60):
            if cond():
                return
            page.wait_for_timeout(250)

    code = page.locator(f".cm-content[aria-label='Code editor: {LIB}{PKG}/closing']")
    tab = page.locator(".tab-label[title$='edbuf/closing']")
    close = page.locator("button[aria-label^='Close'][aria-label$='closing']")
    ask = page.get_by_role("alertdialog").filter(has_text="before closing")
    field = page.locator(".config-strip select").first
    field.wait_for(timeout=15000)
    before = scope()
    wanted = next(o for o in field.locator("option").evaluate_all("els => els.map(e => e.value)")
                  if o not in (before, field.input_value()))

    # ---- only the settings are unsaved: the x asks first ----
    field.select_option(wanted)
    close.click()
    page.wait_for_timeout(500)
    expect("tabs: closing a tab whose settings alone are unsaved asks first",
           [ask.count(), tab.count(), scope()], [1, 1, before])
    if ask.count():
        ask.get_by_role("button", name="Cancel").click()
    else:
        open_script(page, "closing")

    # ---- Save and close, typing while the body write is still unanswered ----
    set_buffer(page, "x = 2")
    field.select_option(wanted)
    page.evaluate(HOLD_CLOSING_JS)
    close.click()
    ask.get_by_role("button", name="Save and close").click()
    settle(lambda: page.evaluate("window.__siHeld === true"))
    held = page.evaluate("window.__siHeld === true")
    if tab.count():
        code.click()
        page.keyboard.press("Control+End")
        page.keyboard.insert_text("\ny = 2")
    settle(lambda: page.evaluate("window.__siHeld === false") and scope() == wanted)
    page.wait_for_timeout(2000)     # the close, if it were coming, follows the settings write at once
    typed = code.inner_text() if code.count() else None
    expect("tabs: Save and close keeps the tab open while text typed during the save is unsaved",
           [held, tab.count(), typed, page.locator(".tab-strip .tab-dirty").count()], [True, 1, "x = 2\ny = 2", 1])
    expect("tabs: Save and close writes the settings and the text being saved to the gateway",
           [read_disk(PROJECT, f"{PKG}/closing"), scope()], ["x = 2", wanted])

    # ---- Save and close again, with nothing typed meanwhile: now it closes ----
    if tab.count():
        close.click()
        ask.get_by_role("button", name="Save and close").click()
        settle(lambda: tab.count() == 0)
    expect("tabs: Save and close closes the tab once text and settings are all on the gateway",
           [tab.count(), read_disk(PROJECT, f"{PKG}/closing"), scope()], [0, "x = 2\ny = 2", wanted])


def reload_ide(page):
    """Reload the page keeping localStorage (open_ide clears it), then pick the project again."""
    page.reload(wait_until="load")
    page.wait_for_selector("text=Language server connected", timeout=30000)
    select_project(page, PROJECT)


def t_tab_labels(page, wire):
    """One library script opened three ways (the tree, Restore of a draft, go to definition) gets one tab label."""
    put_fixtures(page)
    wait_indexed(page)
    open_ide(page)
    tab = page.locator(".tab.is-active")
    shown = {}

    def look(how):
        # The tab shows the name; its close button carries the name messages use for the script.
        shown[how] = [tab.locator(".tab-name").inner_text(), tab.locator(".tab-close").get_attribute("aria-label")]

    open_script(page, "util")
    look("tree")
    tab.locator(".tab-close").click()

    open_script(page, "util")
    set_buffer(page, "x = 'labelled'")
    wait_for(lambda: "labelled" in page.evaluate("() => Object.entries(localStorage).filter(([k]) => k.startsWith('scriptide.draft.'))"
                                                 ".map(([, v]) => v).join('')"), "the draft to be kept in the browser")
    reload_ide(page)
    page.locator(".workspace-recover").get_by_role("button", name="Restore").click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/util']")
    look("restore")
    set_buffer(page, UTIL)          # the gateway's text again: nothing unsaved, so the tab closes with no question
    page.wait_for_function("() => !document.querySelector('.tab-dirty')")
    tab.locator(".tab-close").click()

    open_script(page, "main")
    editor(page).click()
    page.keyboard.press("Control+End")
    for _ in range(12):
        page.keyboard.press("ArrowLeft")
    page.keyboard.press("F12")
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/util']")
    look("definition")
    expect("tab labels: a library script opened from the tree, by Restore and by go to definition shows the tree's name "
           "on its tab, and its module path on the close button",
           [shown["tree"], shown["restore"], shown["definition"]], [["util", f"Close {PKG}/util"]] * 3)
    expect("tab labels: and its tooltip gives the project and the full path",
           tab.locator(".tab-label").get_attribute("title"), f"{PROJECT} \u00b7 {LIB}{PKG}/util")


def t_sync(page, wire):
    """Save conflict, pulling changed documents, organise imports, import suggestions, drafts."""
    put_fixtures(page, {"scratch": "x = 1", "other": "y = 1"})
    wait_indexed(page)
    open_ide(page)
    open_script(page, "scratch")
    save = page.get_by_role("button", name="Save script")

    # ---- save conflict: Cancel, Keep mine, Reload theirs ----
    set_buffer(page, "x = 'mine'")
    write_script(page, PROJECT, f"{LIB}{PKG}/scratch", "x = 'theirs'")
    save.click()
    dialog = page.get_by_role("dialog").filter(has=page.locator("#conflict-title"))
    dialog.wait_for()
    expect("conflict: the dialog's two copies are shown as the 'Differences'", dialog.get_by_label("Differences").count(), 1)
    expect("conflict: saving over a changed gateway copy raises the dialog and writes nothing",
           [dialog.locator("#conflict-title").inner_text(), read_disk(PROJECT, f"{PKG}/scratch")],
           [f"{PKG}/scratch changed on the gateway", "x = 'theirs'"])
    sides = dialog.locator(".conflict-row.conflict-changed code, .conflict-row:not(.conflict-same) code").all_inner_texts()
    expect("conflict: the diff shows both sides", [("mine" in " ".join(sides)), ("theirs" in " ".join(sides))], [True, True])
    dialog.get_by_role("button", name="Cancel").click()
    expect("conflict: Cancel closes it, keeps my buffer and leaves the gateway copy alone",
           [page.locator("#conflict-title").count(), editor(page).inner_text(), read_disk(PROJECT, f"{PKG}/scratch"),
            page.locator(".tab-dirty").count()], [0, "x = 'mine'", "x = 'theirs'", 1])
    save.click()
    page.locator("#conflict-title").wait_for()
    page.get_by_role("button", name="Keep mine (overwrite theirs)").click()
    page.wait_for_function("() => !document.querySelector('.tab-dirty') && !document.querySelector('#conflict-title')")
    expect("conflict: Keep mine overwrites the gateway copy with my text",
           read_disk(PROJECT, f"{PKG}/scratch"), "x = 'mine'")
    set_buffer(page, "x = 'mine again'")
    write_script(page, PROJECT, f"{LIB}{PKG}/scratch", "x = 'theirs again'")
    save.click()
    page.locator("#conflict-title").wait_for()
    page.get_by_role("button", name="Reload theirs (discard mine)").click()
    page.wait_for_function("() => !document.querySelector('.tab-dirty') && !document.querySelector('#conflict-title')")
    expect("conflict: Reload theirs puts the gateway's text in the buffer, clean, and writes nothing",
           [editor(page).inner_text(), read_disk(PROJECT, f"{PKG}/scratch")], ["x = 'theirs again'", "x = 'theirs again'"])

    # ---- tabs for a document changed on the gateway: pull one, then pull all ----
    open_script(page, "other")
    write_script(page, PROJECT, f"{LIB}{PKG}/scratch", "x = 'changed in the Designer'")
    write_script(page, PROJECT, f"{LIB}{PKG}/other", "y = 'changed in the Designer'")
    page.evaluate("() => window.dispatchEvent(new Event('focus'))")   # the same look the 20 s watch takes
    stale = page.locator(".tab-stale")
    wait_for(lambda: stale.count() == 2, "both open tabs to be marked changed on the gateway")
    expect("pull: both tabs show the changed-on-the-gateway arrow",
           sorted(stale.evaluate_all("els => els.map(e => e.getAttribute('aria-label'))")),
           [f"{PKG}/other changed on the gateway \u2014 pull", f"{PKG}/scratch changed on the gateway \u2014 pull"])
    expect("pull: the toolbar offers Pull 2 changes",
           page.get_by_role("button", name="Pull 2 changes").count(), 1)
    expect("pull: nothing is pulled until asked", editor(page).inner_text(), "y = 1")
    page.get_by_label("scratch changed on the gateway \u2014 pull").click()
    wait_for(lambda: notice(page) == f"Pulled the gateway copy of {PKG}/scratch.", "the pull notice")
    page.locator(".tab-label[title$='edbuf/scratch']").click()
    expect("pull: the tab arrow pulls that document's current text", editor(page).inner_text(), "x = 'changed in the Designer'")
    expect("pull: and the other tab is still marked", [stale.count(), page.get_by_role("button", name="Pull 1 change").count()], [1, 1])
    page.get_by_role("button", name="Pull 1 change").click()
    wait_for(lambda: notice(page) == "Pulled 1 document(s).", "the Pull all notice")
    page.locator(".tab-label[title$='edbuf/other']").click()
    expect("pull: Pull all brought the remaining document up to date",
           [stale.count(), page.get_by_role("button", name=re.compile("^Pull \\d")).count(), editor(page).inner_text()],
           [0, 0, "y = 'changed in the Designer'"])

    # ---- organise imports and the import suggestions ----
    page.locator(".tab-label[title$='edbuf/scratch']").click()
    messy = "import os\nimport sys\nimport os\n\ndef f():\n\treturn compute_total([1]) + Widget()"
    set_buffer(page, messy)
    with page.expect_response(lambda r: "/api/scripts/organise-imports" in r.url and r.request.method == "POST") as info:
        doc_menu(page, "Organise imports")
    org = info.value
    body = org.json()
    print("    organise reply:", json.dumps({k: body[k] for k in ("source", "removed", "notes")}))
    expect("organise: POST /api/scripts/organise-imports drops the unused and duplicate imports",
           [org.status, body["source"]], [200, "def f():\n\treturn compute_total([1]) + Widget()"])
    expect("organise: the buffer now holds the tidied source", editor(page).inner_text(), body["source"])
    expect("organise: the reply suggests imports for the two unknown names",
           sorted(x["statement"] for x in body["suggestions"]),
           [f"from {PKG}.util import Widget", f"from {PKG}.util import compute_total"])
    bar = page.locator(".import-suggestions-bar")
    expect("suggestions: the bar lists both", bar.locator(".import-suggestion").count(), 2)
    bar.get_by_title(f'Insert "from {PKG}.util import compute_total" at the top of the import block').click()
    expect("suggestions: Insert adds the import to the buffer",
           f"from {PKG}.util import compute_total" in editor(page).inner_text(), True)
    expect("suggestions: and removes that offer from the bar", bar.locator(".import-suggestion").count(), 1)
    bar.get_by_label("Dismiss the suggestion for Widget").click()
    expect("suggestions: dismissing the last offer closes the bar, with no Widget import added",
           [bar.count(), "import Widget" in editor(page).inner_text()], [0, False])
    expect("suggestions: nothing was written to the gateway", read_disk(PROJECT, f"{PKG}/scratch"), "x = 'changed in the Designer'")
    set_buffer(page, messy)
    doc_menu(page, "Organise imports")
    page.locator(".import-suggestions-bar").wait_for()
    page.get_by_label("Dismiss all suggestions").click()
    expect("suggestions: Dismiss all closes the bar", page.locator(".import-suggestions-bar").count(), 0)
    page.get_by_role("button", name="Save script").click()
    page.wait_for_function("() => !document.querySelector('.tab-dirty')")

    # ---- drafts: edit, reload, Restore; edit, reload, Discard ----
    set_buffer(page, "x = 'unsaved draft'")
    # The draft is written a moment after the edit, and an older one for this script may still be
    # there: wait for THIS text, not for any draft, or the reload below races the write.
    wait_for(lambda: page.evaluate("() => Object.keys(localStorage).filter((k) => k.startsWith('scriptide.draft.'))"
                                   ".some((k) => (localStorage.getItem(k) || '').includes('unsaved draft'))"),
             "the unsaved buffer to be kept in the browser")
    on_disk = read_disk(PROJECT, f"{PKG}/scratch")
    reload_ide(page)
    recover = page.locator(".workspace-recover")
    recover.wait_for()
    expect("drafts: after a reload the bar names the script with unsaved work",
           recover.inner_text().startswith(f"Unsaved work in {PKG}/scratch from a previous session."), True)
    recover.get_by_role("button", name="Restore").click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/scratch']")
    expect("drafts: Restore reopens it with the unsaved text, still unsaved",
           [editor(page).inner_text(), page.locator(".tab-dirty").count(), read_disk(PROJECT, f"{PKG}/scratch")],
           ["x = 'unsaved draft'", 1, on_disk])
    set_buffer(page, "x = 'second draft'")
    wait_for(lambda: page.evaluate("() => Object.keys(localStorage).some((k) => k.startsWith('scriptide.draft.'))"), "a second draft")
    wait_for(lambda: "second draft" in page.evaluate("() => Object.entries(localStorage).filter(([k]) => k.startsWith('scriptide.draft.')).map(([, v]) => v).join('')"),
             "the second draft text to be stored")
    reload_ide(page)
    page.locator(".workspace-recover").wait_for()
    page.locator(".workspace-recover").get_by_role("button", name="Discard").click()
    expect("drafts: Discard removes the bar and forgets the draft",
           [page.locator(".workspace-recover").count(),
            page.evaluate("() => Object.keys(localStorage).filter((k) => k.startsWith('scriptide.draft.')).length")], [0, 0])
    expect("drafts: and the gateway copy was never touched", read_disk(PROJECT, f"{PKG}/scratch"), on_disk)

    # ---- drafts: the script opened, saved by somebody else, or deleted before Restore is pressed ----
    def kept():
        return page.evaluate("() => Object.entries(localStorage).filter(([k]) => k.startsWith('scriptide.draft.'))"
                             ".map(([, v]) => JSON.parse(v).text)")

    def leave_draft(text):
        open_script(page, "other")
        set_buffer(page, text)
        wait_for(lambda: text in kept(), f"{text!r} to be kept in the browser")
        reload_ide(page)
        recover.wait_for()

    restore = recover.get_by_role("button", name="Restore")
    leave_draft("y = 'waiting'")
    open_script(page, "other")
    page.wait_for_timeout(2000)     # the page tidies what an open tab keeps 0.8 s after a change
    expect("drafts: opening the script before Restore keeps the draft and the bar",
           [editor(page).inner_text(), recover.count(), kept()], ["y = 'changed in the Designer'", 1, ["y = 'waiting'"]])
    restore.click()
    wait_for(lambda: recover.count() == 0, "the draft to be restored")
    expect("drafts: Restore then puts it in the open tab, unsaved",
           [editor(page).inner_text(), page.locator(".tab-dirty").count()], ["y = 'waiting'", 1])

    leave_draft("y = 'older draft'")
    write_script(page, PROJECT, f"{LIB}{PKG}/other", "y = 'newer'")
    restore.click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/other']")
    wait_for(lambda: editor(page).inner_text() == "y = 'older draft'", "the draft text in the tab")
    page.get_by_role("button", name="Save script").click()
    page.locator("#conflict-title").wait_for()
    expect("drafts: one restored over text saved since is compared with it when saved, and nothing is written",
           read_disk(PROJECT, f"{PKG}/other"), "y = 'newer'")
    page.get_by_role("button", name="Reload theirs (discard mine)").click()
    page.wait_for_function("() => !document.querySelector('.tab-dirty') && !document.querySelector('#conflict-title')")

    leave_draft("y = 'orphan'")
    delete_script(page, PROJECT, f"{LIB}{PKG}/other")
    restore.click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/other']")
    wait_for(lambda: editor(page).inner_text() == "y = 'orphan'", "the draft text in the tab")
    expect("drafts: one whose script is gone opens as a new unsaved script, and nothing is created",
           [f"Not on the gateway: {PKG}/other" in notice(page), page.locator(".tab-dirty").count(),
            disk_exists(PROJECT, f"{PKG}/other")],
           [True, 1, False])
    page.get_by_role("button", name="Save script").click()
    wait_saved(page)
    expect("drafts: and saving it creates the script with that text", read_disk(PROJECT, f"{PKG}/other"), "y = 'orphan'")


def t_two_windows(page, wire):
    """Two pages of one browser on one script: each keeps its own unsaved text, and neither clears the other's."""
    put_fixtures(page, {"shared": "s = 1"})
    open_ide(page)      # clears the store the two pages below share

    def kept(source):
        return sorted(source.evaluate(
            "() => Object.entries(localStorage).filter(([k]) => k.startsWith('scriptide.draft.'))"
            ".map(([, v]) => JSON.parse(v).text)"))

    def another():
        opened = page.context.new_page()
        opened.goto(GATEWAY_URL + SPA, wait_until="load", timeout=30000)
        opened.wait_for_selector("text=Language server connected", timeout=30000)
        select_project(opened, PROJECT)
        open_script(opened, "shared")
        return opened

    first, second = another(), another()
    try:
        set_buffer(first, "s = 'first'")
        wait_for(lambda: kept(first) == ["s = 'first'"], "the first window's draft")
        set_buffer(second, "s = 'second'")
        wait_for(lambda: "s = 'second'" in kept(second), "the second window's draft")
        expect("two windows: each keeps its own unsaved text of one script", kept(second), ["s = 'first'", "s = 'second'"])
        set_buffer(second, "s = 1")
        wait_for(lambda: "s = 'second'" not in kept(second), "the second window's draft to go")
        expect("two windows: undoing the edit in one clears its own draft and not the other's", kept(second), ["s = 'first'"])
        reload_ide(second)
        second.wait_for_timeout(2000)   # the bar, if it were coming, follows 0.3 s after the page opens
        bar = second.locator(".workspace-recover")
        expect("two windows: what an open window is keeping is not offered in another",
               [bar.count(), kept(second)], [0, ["s = 'first'"]])
        first.close()
        reload_ide(second)
        bar.wait_for()
        bar.get_by_role("button", name="Restore").click()
        second.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/shared']")
        wait_for(lambda: editor(second).inner_text() == "s = 'first'", "the closed window's text in the tab")
        expect("two windows: once that window is closed its unsaved text is offered, and Restore opens it",
               [second.locator(".tab-dirty").count(), kept(second), read_disk(PROJECT, f"{PKG}/shared")],
               [1, ["s = 'first'"], "s = 1"])
    finally:
        for opened in (first, second):
            if not opened.is_closed():
                opened.close()


# A browser that refuses the channel to other windows (site data blocked): every `new BroadcastChannel` throws.
REFUSE_CHANNEL_JS = """(() => {
  window.BroadcastChannel = class { constructor() { throw new DOMException('denied', 'SecurityError'); } };
})();"""


def t_refused_channel(page, wire):
    """A window whose browser refuses the channel still loads, offers what a closed window left, and keeps its own."""
    put_fixtures(page, {"shared": "s = 1"})
    open_ide(page)      # clears the store the two pages below share

    def kept():
        return sorted(page.evaluate(
            "() => Object.entries(localStorage).filter(([k]) => k.startsWith('scriptide.draft.'))"
            ".map(([, v]) => JSON.parse(v).text)"))

    first, refused = page.context.new_page(), page.context.new_page()
    refused.add_init_script(REFUSE_CHANNEL_JS)
    try:
        first.goto(GATEWAY_URL + SPA, wait_until="load", timeout=30000)
        first.wait_for_selector("text=Language server connected", timeout=30000)
        select_project(first, PROJECT)
        open_script(first, "shared")
        set_buffer(first, "s = 'left'")
        wait_for(lambda: kept() == ["s = 'left'"], "the first window's draft")
        first.close()

        refused.goto(GATEWAY_URL + SPA, wait_until="load", timeout=30000)
        end = time.time() + 30      # as long as open_ide gives the page to connect
        while time.time() < end and refused.get_by_text("Language server connected").count() == 0:
            refused.wait_for_timeout(200)
        expect("refused channel: the page still loads and connects",
               [refused.evaluate("() => { try { new BroadcastChannel('x'); return 'opened'; } catch (e) { return e.name; } }"),
                refused.locator(".activity-bar").count(), refused.get_by_text("Language server connected").count()],
               ["SecurityError", 1, 1])
        select_project(refused, PROJECT)
        bar = refused.locator(".workspace-recover")
        bar.wait_for()
        bar.get_by_role("button", name="Restore").click()
        refused.wait_for_selector(f".cm-content[aria-label='Code editor: {LIB}{PKG}/shared']")
        wait_for(lambda: editor(refused).inner_text() == "s = 'left'", "the closed window's text in the tab")
        expect("refused channel: what a closed window left is offered, and Restore opens it unsaved",
               [refused.locator(".tab-dirty").count(), read_disk(PROJECT, f"{PKG}/shared")], [1, "s = 1"])
        set_buffer(refused, "s = 'refused'")
        wait_for(lambda: "s = 'refused'" in kept(), "the refused window's own draft")
        expect("refused channel: its own unsaved text is kept in the browser", kept(), ["s = 'refused'"])
    finally:
        for opened in (first, refused):
            if not opened.is_closed():
                opened.close()


# The first window's side of the BroadcastChannel the windows ask each other on, held while __siHold(true):
# nothing it is sent is handled and nothing it sends goes, until __siHold(false) lets both go, in order.
HOLD_CHANNEL_JS = """(() => {
  const Native = window.BroadcastChannel;
  const waiting = [];
  window.__siChannelHeld = false;
  window.__siHold = (on) => {
    window.__siChannelHeld = on;
    if (!on) waiting.splice(0).forEach((run) => run());
  };
  window.BroadcastChannel = class extends Native {
    set onmessage(fn) {
      super.onmessage = fn && ((ev) => (window.__siChannelHeld ? waiting.push(() => fn.call(this, ev)) : fn.call(this, ev)));
    }
    get onmessage() { return super.onmessage; }
    postMessage(message) {
      if (window.__siChannelHeld) waiting.push(() => super.postMessage(message));
      else super.postMessage(message);
    }
  };
})();"""


def t_frozen_window(page, wire):
    """A window the browser has frozen cannot answer when another asks who is open. Here its channel to the
    other windows is held in the page while the other window asks, and let go afterwards.

    Not frozen over CDP: Chromium (159 and 161, headless and headed) takes Page.setWebLifecycleState "frozen"
    for a page it shows and does nothing: no freeze event, timers run on, and the page answers on the channel
    at once. Nor paused in the debugger: a message that arrives during a pause is dropped, where a frozen page
    is expected (by the Page Lifecycle design, not seen here) to be handed it once it runs again. So what reaches
    the page on the channel, and what it sends, waits while it is held and goes in order when it is let go.

    What this proves: the product offers a window's draft in another while that window does not answer,
    withdraws the offer when the late answer comes, and keeps the draft again once the window has the focus.
    What it does not prove: that a real browser freezes a page this way, or that it hands the page the held
    channel messages afterwards (the freeze above did nothing, so neither was seen)."""
    put_fixtures(page, {"shared": "s = 1"})
    open_ide(page)      # clears the store the two pages below share

    def kept():
        return page.evaluate(
            "() => Object.entries(localStorage).filter(([k]) => k.startsWith('scriptide.draft.'))"
            ".map(([, v]) => JSON.parse(v).text)")

    first, second = page.context.new_page(), page.context.new_page()
    first.add_init_script(HOLD_CHANNEL_JS)
    held = []

    def freeze():
        first.evaluate("() => window.__siHold(true)")
        held.append(True)

    def thaw():
        if held:
            held.clear()
            first.evaluate("() => window.__siHold(false)")
    try:
        first.goto(GATEWAY_URL + SPA, wait_until="load", timeout=30000)
        first.wait_for_selector("text=Language server connected", timeout=30000)
        select_project(first, PROJECT)
        open_script(first, "shared")
        set_buffer(first, "s = 'frozen'")
        wait_for(lambda: kept() == ["s = 'frozen'"], "the first window's draft")

        freeze()
        second.goto(GATEWAY_URL + SPA, wait_until="load", timeout=30000)
        second.wait_for_selector("text=Language server connected", timeout=30000)
        select_project(second, PROJECT)
        bar = second.locator(".workspace-recover")
        bar.wait_for()      # it did not answer, so it is taken for closed
        thaw()
        bar.wait_for(state="detached")
        expect("frozen window: its unsaved text is offered in another while it cannot answer, and no longer once it does",
               [bar.count(), kept()], [0, ["s = 'frozen'"]])

        freeze()
        reload_ide(second)
        bar.get_by_role("button", name="Discard").click()
        wait_for(lambda: kept() == [], "the draft to be discarded in the other window")
        thaw()
        # Its process hears of the change to the store separately, and until then takes its draft for kept.
        wait_for(lambda: first.evaluate("() => !Object.keys(localStorage).some((k) => k.startsWith('scriptide.draft.'))"),
                 "the first window to see its draft gone")
        first.bring_to_front()
        # Headless pages count as focused throughout, so the browser sends no event of its own.
        first.evaluate("() => window.dispatchEvent(new Event('focus'))")
        wait_for(lambda: kept() == ["s = 'frozen'"], "the first window's draft to be written again")
        expect("frozen window: a draft another window discarded meanwhile is kept again once it has the focus",
               [editor(first).inner_text(), first.locator(".tab-dirty").count()], ["s = 'frozen'", 1])
    finally:
        thaw()
        for opened in (first, second):
            opened.close()


def t_session_banner(page, wire):
    """The gateway-session-ended banner, on a context of its own so the others keep their login."""
    browser, ctx, bpage = new_page(PW)
    try:
        login(bpage)
        bpage.goto(GATEWAY_URL + SPA, wait_until="load")
        open_ide(bpage)
        expect("banner: no banner while signed in", bpage.get_by_text("Your gateway session has ended.").count(), 0)
        ctx.clear_cookies()
        bpage.evaluate("() => window.dispatchEvent(new Event('focus'))")
        banner = bpage.get_by_text("Your gateway session has ended.")
        wait_for(lambda: banner.count() == 1, "the session-ended banner")
        expect("banner: losing the session raises the banner with the sign-in and retry actions",
               [bpage.get_by_role("button", name="Sign in again").count(), bpage.get_by_role("button", name="Retry the save").count()], [1, 1])
        bpage.get_by_role("button", name="Dismiss", exact=True).click()
        expect("banner: the dismiss button removes it", bpage.get_by_text("Your gateway session has ended.").count(), 0)
    finally:
        browser.close()


def t_presence_and_git(page, wire):
    """Presence over its socket channel and REST route, and git status frames and route."""
    put_fixtures(page, {"scratch": "x = 1"})
    open_ide(page)
    open_script(page, "scratch")
    path = f"{LIB}{PKG}/scratch"
    alone = api(page, "GET", f"api/presence?project={PROJECT}")
    expect("presence: GET /api/presence lists only my own session while I am alone",
           [(p["kind"], p["username"], path in p["resources"]) for p in alone["json"]["peers"]], [("ide", "admin", True)])
    expect("presence: no presence bar when nobody else has the script", page.locator(".presence-bar").count(), 0)

    browser2, ctx2, other = new_page(PW)
    try:
        login(other)
        other.goto(GATEWAY_URL + SPA, wait_until="load")
        open_ide(other)
        open_script(other, "scratch")
        bar = page.locator(".presence-bar")
        wait_for(lambda: bar.count() == 1, "the presence bar for the other session")
        expect("presence: another session opening the script shows the bar naming them",
               "admin in the IDE" in bar.inner_text(), True)
        expect("presence: the tab carries the badge",
               page.locator(".tab-label .presence-badge").count(), 1)
        mine = api(page, "GET", f"api/presence?project={PROJECT}")["json"]["peers"]
        expect("presence: GET /api/presence reports both sessions, each with the script open",
               [(p["kind"], p["username"], path in p["resources"]) for p in mine],
               [("ide", "admin", True), ("ide", "admin", True)])
        got = [f for f in wire.received(0, "presence") if f["msg"].get("peers")]
        expect("presence: the presence channel pushed the peer to my socket",
               bool(got) and got[-1]["msg"]["peers"][0]["kind"], "ide")
    finally:
        browser2.close()
    wait_for(lambda: page.locator(".presence-bar").count() == 0, "the bar to go once the other session closed")
    expect("presence: the bar goes when the other session closes", page.locator(".presence-bar").count(), 0)
    expect("presence: and the route is back to my own session only",
           len(api(page, "GET", f"api/presence?project={PROJECT}")["json"]["peers"]), 1)

    # ---- git ----
    write_script(page, CHILD, f"{LIB}{PKG}/gitprobe", "z = 1")
    commit_project_in_container(CHILD)
    write_script(page, CHILD, f"{LIB}{PKG}/gitprobe", "z = 2")
    write_script(page, CHILD, f"{LIB}{PKG}/gitnew", "n = 1")
    mark = wire.mark()
    select_project(page, CHILD)
    key = f"{LIB}{PKG}/"
    frame = wait_for(lambda: [f for f in wire.received(mark, "git") if f["msg"].get("project") == CHILD
                              and f["msg"].get("marks", {}).get(key + "gitnew")], "a git status frame with marks")
    msg = frame[-1]["msg"]
    expect("git: the channel sends a status frame for the open project",
           [msg["repo"], msg["branch"], bool(msg["head"]), msg["error"]], [True, "main", True, None])
    expect("git: the frame marks the edited script modified and the new one added",
           [msg["marks"].get(key + "gitprobe"), msg["marks"].get(key + "gitnew")], ["modified", "added"])
    rest = api(page, "GET", f"api/git/status?project={CHILD}")["json"]
    expect("git: GET /api/git/status reports the same repository and marks",
           [rest["repo"], rest["branch"], rest["marks"].get(key + "gitprobe"), rest["marks"].get(key + "gitnew")],
           [True, "main", "modified", "added"])
    expand_package(page)
    expect("git: the tree badges the rows M and A",
           [page.locator(f"{TREE} .file-tree-item .git-mark-modified").inner_text(),
            page.locator(f"{TREE} .file-tree-item .git-mark-added").inner_text()], ["M", "A"])
    expect("git: the rail summarises the changes", page.locator(".git-summary").inner_text().startswith("main \u2014 2 changed"), True)
    sh(f"rm -rf {PROJECTS_DIR}/{CHILD}/.git")


def t_lsp_wire(page, wire):
    """Lifecycle and document-state frames sent raw over the socket."""
    put_fixtures(page)
    text = "result = system.tag.readBl"
    doc = uri("rawprobe")

    def complete(extra):
        out = lsp_session(page, [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "textDocument/didOpen", "params": {
                "textDocument": {"uri": doc, "languageId": "python", "version": 1, "text": text}}},
            *extra,
            {"jsonrpc": "2.0", "id": 9, "method": "textDocument/completion", "params": {
                "textDocument": {"uri": doc}, "position": {"line": 0, "character": len(text)}}}])
        return out["replies"]["9"]["result"]["items"]

    expect("lsp wire: an open document gets completions",
           any(i["label"] == "readBlocking" for i in complete([])), True)
    expect("lsp wire: after didClose the server has forgotten the document and offers nothing",
           complete([{"jsonrpc": "2.0", "method": "textDocument/didClose", "params": {"textDocument": {"uri": doc}}}]), [])
    out = lsp_session(page, [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "shutdown", "params": None},
        {"jsonrpc": "2.0", "method": "exit"},
        {"jsonrpc": "2.0", "id": 3, "method": "workspace/symbol", "params": {"query": "compute_total"}}])
    expect("lsp wire: shutdown is answered with a null result and no error",
           ["result" in out["replies"]["2"] and out["replies"]["2"]["result"] is None, "error" in out["replies"]["2"]], [True, False])
    expect("lsp wire: after exit the channel still answers requests",
           isinstance(out["replies"]["3"].get("result"), list), True)


def main():
    global PW
    with sync_playwright() as p:
        PW = p
        browser, ctx, page = new_page(p)
        wire = Wire(page)
        login(page)
        page.goto(GATEWAY_URL + SPA, wait_until="load", timeout=30000)
        ensure_scratch_projects(page)
        cleanup(page)
        try:
            only = os.environ.get("SI_ONLY")
            for fn in [f for f in (t_editor, t_navigation, t_tab_labels, t_sync, t_two_windows, t_refused_channel, t_frozen_window, t_session_banner, t_presence_and_git, t_lsp_wire,
                                   t_close)
                       if not only or f.__name__ in only.split(",")]:
                try:
                    cleanup(page)
                    fn(page, wire)
                except Exception:
                    record(f"{fn.__name__} ran to the end", False, traceback.format_exc()[-1500:] + "\nlast frames:\n" + wire.tail())
                    page.screenshot(path=f"/tmp/editor_buffer_{fn.__name__}.png")
        finally:
            try:
                cleanup(page)
            finally:
                browser.close()
    return finish("EDITOR BUFFER VALIDATION")


if __name__ == "__main__":
    sys.exit(main())
