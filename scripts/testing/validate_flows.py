#!/usr/bin/env python3
"""Live validation of flows that no other suite drove: the two "Save anyway" bars and "Show the call
sites", Tests "Re-run N failed", a traceback frame, a result column resize, "Open in editor" after Save as
Named Query, and the "Disabled" badges. Each clicks the real page at 1366x640 and judges the gateway's disk or
the frames the page sent.

Creates the fixtures it destroys (`shellflow/` library scripts, a `ShellFlow/` named query and a timer script
`shellx_timer`) and clears its own first.

Usage:
    SI_GATEWAY_CONFIG=$PWD/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright \
      .venv/bin/python validate_flows.py
"""
import contextlib
import json
import re
import sys
import time
import urllib.parse as up

from run_suite_common import (CONTAINER, GATEWAY_URL, SPA, api, delete_script, docker, finish,
                              first_mutable_project, gateway_exec, open_ide, open_panel_tab, psql, record,
                              sync_playwright, toolbar_more, until, write_script)

PROJECTS = "/usr/local/bin/ignition/data/projects"
PKG = "shellflow"
# One script each for the refused-twice, merge and rename sections.
FRESH = ("heldone", "heldtwo", "mixsetting", "mixtext", "mixkeep", "pulled", "over", "early", "gone", "sent", "slow", "dupa",
         "dupb", "bannerone", "bannertwo", "twicesettings")
NQ = "ShellFlow"
TIMER = "shellx_timer"
WEBDEV_AUDIT = "com.inductiveautomation.webdev/resources/shellflow_audit"
# A project Update event script that takes 3 s. The gateway runs it on every change to the project and a save's
# answer waits for it, so the answer comes 3 s after the file is on disk, as on a busy gateway (review 3 measured 4 s).
UPDATE_SCRIPT = "ignition/update"
UPDATE_MARK = "shellflow fixture"
UPDATE_SOURCE = f"def onUpdate():\n\t# {UPDATE_MARK}: holds a save's answer 3 s\n\timport time\n\ttime.sleep(3)\n"


def disk(project, rel):
    return docker("exec", CONTAINER, "cat", f"{PROJECTS}/{project}/{rel}").stdout


AUDIT_ROWS = ("SELECT count(*), coalesce(max(actor), ''), coalesce(max(action_value), '') FROM audit_events "
              "WHERE action = 'script-ide-write' AND action_target LIKE '%shellflow%callee%'")


# Latency the page can be given, off until a check turns it on. A save's HTTP answer comes back seconds after
# the file is on disk (about 4 s on review 3's rig), and a diagnostics publish can trail the last keystroke:
# both windows depend on how busy the gateway is, so a check that needs one open holds it open itself rather
# than hoping the rig is slow. Only the matching save's answer, and only diagnostics for the matching script,
# are held back; nothing is dropped or changed.
LATENCY_JS = """(() => {
  window.__siSlowSave = null;   // {match, ms}: hold back the answer to a script save whose URL contains match
  window.__siLag = null;        // {match, ms}: hold back publishDiagnostics frames that mention match
  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const slow = window.__siSlowSave;
    const url = decodeURIComponent(typeof input === 'string' ? input : input.url);
    const held = slow && (init?.method || 'GET') === 'POST' && url.includes('/api/scripts/content') && url.includes(slow.match);
    // From the send, not the answer: the file can be on disk, and the next key pressed, before a slow
    // answer arrives. Lets a check prove that key came while this save was unanswered.
    if (held) window.__siHeld = true;
    const res = await nativeFetch(input, init);
    if (held) {
      await new Promise((r) => setTimeout(r, slow.ms));
      window.__siHeld = false;
    }
    return res;
  };
  const Native = window.WebSocket;
  window.WebSocket = class extends Native {
    set onmessage(fn) {
      super.onmessage = fn && ((ev) => {
        const lag = window.__siLag;
        if (lag && typeof ev.data === 'string' && ev.data.includes('publishDiagnostics') && ev.data.includes(lag.match)) {
          setTimeout(() => fn.call(this, ev), lag.ms);
        } else {
          fn.call(this, ev);
        }
      });
    }
    get onmessage() { return super.onmessage; }
  };
})();"""


REFUSE_ONCE_JS = """(match) => {
  const nativeFetch = window.fetch.bind(window);
  let refused = false;
  window.fetch = async (input, init) => {
    const url = decodeURIComponent(typeof input === 'string' ? input : input.url);
    if (!refused && init?.method === 'POST' && url.includes('/api/scripts/content') && url.includes(match)) {
      refused = true;
      return new Response(JSON.stringify({message: 'Unauthorized', status: '401'}),
                          {status: 401, headers: {'Content-Type': 'application/json'}});
    }
    return nativeFetch(input, init);
  };
}"""


def clear(page, csrf, project):
    for mod in ("callee", "caller", "test_flow", "boom", "twice", "lag", "queued", "both", "audit_a", "audit_b", "race", "anyway", "retry", "moved", "loop", "reload",
                *FRESH, "late", "elsewhere", "arrived", "landed", "nowhere"):
        delete_script(page, csrf, project, f"{PKG}.{mod}")
    listing = api(page, "GET", f"api/named-queries?project={project}")["json"]["queries"]
    for q in sorted((q for q in listing if q["path"].startswith(NQ)), key=lambda e: -e["path"].count("/")):
        if q["origin"] != "inherited":
            api(page, "DELETE", f"api/named-queries/content/{up.quote(q['path'], safe='')}?project={project}",
                None, csrf, {"If-Match": q["signature"]})
    scripts = api(page, "GET", f"api/scripts?project={project}")["json"]["scripts"]
    for sc in scripts:
        if sc["path"] == UPDATE_SCRIPT:
            body = api(page, "GET", f"api/scripts/content/{up.quote(UPDATE_SCRIPT, safe='')}?project={project}")["text"]
            if UPDATE_MARK not in body:
                continue    # somebody's real Update script: not ours to remove
        if sc["path"].endswith("/" + TIMER) or sc["path"] in (WEBDEV_AUDIT, UPDATE_SCRIPT):
            api(page, "DELETE", f"api/scripts/content/{up.quote(sc['path'], safe='')}?project={project}",
                None, csrf, {"If-Match": sc["signature"]})


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, session, frames = open_ide(browser, viewport=(1366, 640))
        csrf = session["csrfToken"]
        project = first_mutable_project(page)
        try:
            clear(page, csrf, project)
            write_script(page, csrf, project, f"{PKG}.callee", "def f(a):\n\treturn a\n")
            write_script(page, csrf, project, f"{PKG}.caller", "import shellflow.callee\nshellflow.callee.f(1)\n")
            write_script(page, csrf, project, f"{PKG}.boom", "def go():\n\traise ValueError('boom')\n")
            write_script(page, csrf, project, f"{PKG}.twice", "a = 0\n")
            write_script(page, csrf, project, f"{PKG}.lag", "x = 1\n")
            write_script(page, csrf, project, f"{PKG}.queued", "q = 0\n")
            write_script(page, csrf, project, f"{PKG}.race", "r = 0\n")
            write_script(page, csrf, project, f"{PKG}.both", "b = 0\n")
            write_script(page, csrf, project, f"{PKG}.anyway", "s = 0\n")
            write_script(page, csrf, project, f"{PKG}.retry", "t = 0\n")
            write_script(page, csrf, project, f"{PKG}.moved", "u = 0\n")
            write_script(page, csrf, project, f"{PKG}.loop", "v = 0\n")
            write_script(page, csrf, project, f"{PKG}.reload", "w = 0\n")
            for mod in FRESH:
                write_script(page, csrf, project, f"{PKG}.{mod}", f"{mod[0]} = 0\n")
            write_script(page, csrf, project, f"{PKG}.test_flow",
                         "from scriptide import test, assertEquals\n\n@test\ndef test_ok():\n\tassertEquals(1, 1)\n\n"
                         "@test\ndef test_bad():\n\tassertEquals(1, 2)\n")
            # No fixed wait: the project index behind the call-site lookup is built asynchronously, and the
            # Find References readiness gate in the impact check polls it until it sees the caller.
            context.add_init_script(LATENCY_JS)
            page.reload(wait_until="load")
            page.wait_for_selector(".activity-bar", timeout=20000)
            checks(context, page, frames, csrf, project)
        finally:
            tidy = context.new_page()
            tidy.goto(GATEWAY_URL + SPA, wait_until="load")
            clear(tidy, csrf, project)
            browser.close()
    return finish()


def open_library(page, module_leaf):
    lib = page.get_by_role("button", name="Project Library")
    if lib.get_attribute("aria-expanded") != "true":
        lib.click()
    pkg = page.locator(f'[data-tree-key="p:{PKG}"]')
    if pkg.get_attribute("aria-expanded") != "true":
        pkg.click()
    page.locator(f'[data-tree-key="s:ignition/script-python/{PKG}/{module_leaf}"]').click()
    page.wait_for_selector(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/{module_leaf}']", timeout=15000)


def edit(page, text, leaf="callee"):
    # By the editor's own label: a restored tab or a second editor must not be the one typed into.
    page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/{leaf}']").click()
    page.keyboard.press("Control+a")
    page.keyboard.type(text)


@contextlib.contextmanager
def section(name):
    """A step that throws (a selector that never appears) is reported as a failed check, and the sections
    after it still run, instead of the whole suite ending in a traceback."""
    try:
        yield
    except Exception as e:  # noqa: BLE001 - the point is to keep reporting
        record(f"{name}: the step did not complete", False, f"{type(e).__name__}: {str(e).splitlines()[0][:200]}")


def checks(context, page, frames, csrf, project):
    callee_rel = f"ignition/script-python/{PKG}/callee/code.py"

    # ---- the signature-impact bar: Show the call sites, then Save anyway ------------------------------------------------
    with section("the signature-impact bar"):
        open_library(page, "callee")
        # Readiness, by the user's own route: Find References on `f` lists the caller once the project index
        # has seen it (right after a gateway start it has not), and only then is the impact bar raised.
        page.locator(".cm-content:visible").first.click()
        page.keyboard.press("Control+Home")
        for _ in range(4):
            page.keyboard.press("ArrowRight")
        page.keyboard.press("Shift+F12")
        ready = until(page, lambda: page.locator(".search-panel-file", has_text="caller").count() >= 1, 120)
        record("Find References on a library function lists its caller once the project index is ready", bool(ready),
               page.locator(".search-panel-file").all_inner_texts())
        page.get_by_role("button", name="Scripting", exact=True).click()
        page.get_by_role("button", name="Scripting", exact=True).click() if page.locator(".workspace-rail").count() == 0 else None
        edit(page, "def f(a, b): return a")
        page.keyboard.press("Control+s")
        bar = page.locator(".workspace-savewarn", has_text="Other files call into")
        # A passing run has the bar up within a few seconds. The detail names whichever bar is up: in review 3's
        # failures it was the does-not-parse one, raised on a verdict for the half-typed text.
        t_bar = time.time()
        asked = until(page, lambda: bar.count() == 1, 20)
        record("save: changing a function other files call raises the bar naming the call sites, and writes nothing",
               bool(asked) and disk(project, callee_rel) == "def f(a):\n\treturn a\n",
               [disk(project, callee_rel), round(time.time() - t_bar, 1), page.locator(".workspace-savewarn").all_inner_texts()])
        if asked:
            bar.get_by_role("button", name="Show the call sites").click()
        hit = page.locator(".search-panel-file", has_text="caller")
        shown = until(page, lambda: hit.count() >= 1, 20)
        record("Show the call sites opens the search view listing the caller", bool(shown),
               page.locator(".search-panel-file").all_inner_texts())
        page.get_by_role("button", name="Scripting", exact=True).click()
        if bar.count() == 0:
            page.locator(".cm-content:visible").first.click()
            page.keyboard.press("Control+s")
            bar.wait_for(timeout=20000)
        # The setup writes above were audited too; clear them so the row found below is the UI save's own. The
        # ShellFlow named query's rows too (LIKE is case-sensitive): the named-query audit check at the end must
        # find this run's Save as Named Query, not an earlier run's.
        psql("DELETE FROM audit_events WHERE action = 'script-ide-write' "
             "AND (action_target LIKE '%shellflow%' OR action_target LIKE '%ShellFlow%')")
        bar.get_by_role("button", name="Save anyway").click()
        until(page, lambda: disk(project, callee_rel).strip() == "def f(a, b): return a", 15)
        record("Save anyway on the call-sites bar writes the script",
               disk(project, callee_rel).strip() == "def f(a, b): return a", disk(project, callee_rel))

        # The gateway's own audit table is where a change made through the IDE must land: who, and what kind.
        rows = until(page, lambda: psql(AUDIT_ROWS).split("|")[0] not in ("", "0"), 20)
        row = psql(AUDIT_ROWS).split("|")
        record("the save above reached the gateway's audit table as script-ide-write, by the signed-in admin",
               bool(rows) and row[1] == "admin" and "MODIFY" in row[2], row)

    # ---- the does-not-parse bar: Keep editing leaves the gateway alone, Save anyway writes it ------------------------------
    with section("the does-not-parse bar"):
        edit(page, "def (:")
        # The bar needs the language server's verdict that it does not parse, which arrives a moment after typing.
        until(page, lambda: "No problems" not in page.locator(".status-problems").inner_text(), 60)
        page.keyboard.press("Control+s")
        parse_bar = page.locator(".workspace-savewarn", has_text="does not parse")
        asked = until(page, lambda: parse_bar.count() == 1, 20)
        record("save: a script that does not parse raises its own bar, and writes nothing yet",
               bool(asked) and disk(project, callee_rel).strip() == "def f(a, b): return a")
        parse_bar.get_by_role("button", name="Keep editing").click()
        page.keyboard.press("Control+s")
        parse_bar.wait_for(timeout=20000)
        parse_bar.get_by_role("button", name="Save anyway").click()
        until(page, lambda: disk(project, callee_rel).strip() == "def (:", 15)
        record("Save anyway on the does-not-parse bar writes the broken script as it is",
               disk(project, callee_rel).strip() == "def (:", disk(project, callee_rel))
        edit(page, "def f(a, b): return a")
        page.keyboard.press("Control+s")
        if page.locator(".workspace-savewarn").count() or until(page, lambda: page.locator(".workspace-savewarn").count() == 1, 5):
            page.locator(".workspace-savewarn").get_by_role("button", name="Save anyway").click()

    # ---- two saves in quick succession: the second waits for the first, never a conflict the user did not cause -------
    with section("two saves in quick succession"):
        twice_rel = f"ignition/script-python/{PKG}/twice/code.py"
        refused = []
        page.on("response", lambda r: refused.append(r.status) if "twice" in up.unquote(r.url)
                and "/api/scripts/content" in r.url and r.request.method == "POST" and r.status >= 400 else None)
        open_library(page, "twice")
        # The answer to the first save is held 1.5 s, as a busy gateway answers; the file is on disk before that.
        page.evaluate("window.__siSlowSave = {match: 'shellflow/twice', ms: 1500}")
        edit(page, "a = 1", "twice")
        page.keyboard.press("Control+s")
        page.wait_for_timeout(150)
        edit(page, "a = 2", "twice")
        page.keyboard.press("Control+s")
        tab = page.locator(".tab-label", has_text="twice")
        landed = until(page, lambda: disk(project, twice_rel) == "a = 2" and tab.locator(".tab-dirty").count() == 0, 30)
        page.evaluate("window.__siSlowSave = null")
        dialog = page.locator(".conflict-dialog").count()
        record("save: a second Ctrl+S while the first is on the wire waits for it: no conflict, the second text on disk, a clean tab",
               bool(landed) and not refused and dialog == 0,
               [disk(project, twice_rel), refused, dialog, tab.locator(".tab-dirty").count()])
        if dialog:
            page.keyboard.press("Escape")

    # ---- a Ctrl+S straight after typing is judged on the text it saves, not on the keystroke before ----------------------
    with section("a save judged on the text it saves"):
        lag_rel = f"ignition/script-python/{PKG}/lag/code.py"
        open_library(page, "lag")
        # The verdict on each keystroke is held 1.5 s, as a busy language server answers: when Ctrl+S comes, the
        # newest verdict the page has is for an earlier text.
        page.evaluate("window.__siLag = {match: 'shellflow/lag', ms: 1500}")
        parse_bar = page.locator(".workspace-savewarn", has_text="does not parse")
        notice = page.locator(".workspace-notice")
        edit(page, "x = 1 +", "lag")
        page.keyboard.press("Control+s")
        # While the verdict is held, the save says what it is waiting for.
        checking = until(page, lambda: f"Checking that {PKG}/lag parses before saving" in " ".join(notice.all_inner_texts()), 1.2,
                         step=0.05)
        asked = until(page, lambda: parse_bar.count() == 1, 20)
        record("save: while the verdict on the saved text is still on its way, the page says it is checking that it parses",
               bool(checking) and bool(asked), [bool(checking), bool(asked)])
        record("save: code that stopped parsing on the last keystroke still raises the does-not-parse bar, and writes nothing",
               bool(asked) and disk(project, lag_rel) == "x = 1\n", [bool(asked), disk(project, lag_rel)])
        if asked:
            parse_bar.get_by_role("button", name="Keep editing").click()
        edit(page, "x = 2", "lag")
        page.keyboard.press("Control+s")
        written = until(page, lambda: disk(project, lag_rel) == "x = 2", 20)
        record("save: code that parses again on the last keystroke is written, with no does-not-parse bar",
               bool(written) and parse_bar.count() == 0, [disk(project, lag_rel), parse_bar.count()])
        # A verdict held past the save's 10 s wait: the save goes ahead, and says it had no parse check.
        page.evaluate("window.__siLag = {match: 'shellflow/lag', ms: 13000}")
        edit(page, "x = 3", "lag")
        page.keyboard.press("Control+s")
        unchecked = until(page, lambda: disk(project, lag_rel) == "x = 3"
                          and "without a parse check" in " ".join(notice.all_inner_texts()), 20)
        record("save: a verdict that does not come in time still lets the save through, and the notice says it was saved without a parse check",
               bool(unchecked), [disk(project, lag_rel), notice.all_inner_texts()])
        page.evaluate("window.__siLag = null")
        page.wait_for_timeout(3500)     # the held verdict lands before the next section types
        if parse_bar.count():
            parse_bar.get_by_role("button", name="Keep editing").click()

    # ---- a save queued behind one on the wire is judged on its own result, not on the earlier one's --------------------
    with section("a queued save that stops at the does-not-parse bar"):
        queued_rel = f"ignition/script-python/{PKG}/queued/code.py"
        attrs_url = f"api/scripts/attributes/{up.quote(f'ignition/script-python/{PKG}/queued', safe='')}?project={up.quote(project)}"

        def hint_scope():
            return str(api(page, "GET", attrs_url)["json"]["attributes"].get("hintScope"))

        open_library(page, "queued")
        field = page.locator(".config-strip select").first
        field.wait_for(timeout=15000)
        before = hint_scope()
        wanted = next(o for o in field.locator("option").evaluate_all("els => els.map(e => e.value)")
                      if o not in (before, field.input_value()))
        # The first save's answer is held, so the second is still queued behind it when the file is on disk.
        page.evaluate("window.__siSlowSave = {match: 'shellflow/queued', ms: 4000}")
        edit(page, "q = 1", "queued")
        page.keyboard.press("Control+s")
        first = until(page, lambda: disk(project, queued_rel) == "q = 1", 15)
        edit(page, "def (:", "queued")
        field.select_option(wanted)
        page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/queued']").click()
        page.keyboard.press("Control+s")
        # Without this the check could pass with no race: a first save already answered leaves nothing to queue behind.
        held = page.evaluate("window.__siHeld === true")
        parse_bar = page.locator(".workspace-savewarn", has_text="does not parse")
        asked = until(page, lambda: parse_bar.count() == 1, 30)
        page.wait_for_timeout(2000)     # a settings write sent after all would have reached the gateway by now
        said = " ".join(page.locator(".workspace-notice").all_inner_texts())
        record("save: a save queued behind one on the wire that stops at the does-not-parse bar writes no settings and does not say Saved",
               bool(first) and held and bool(asked) and hint_scope() == before and disk(project, queued_rel) == "q = 1"
               and "Saved" not in said,
               [bool(first), held, bool(asked), before, wanted, hint_scope(), disk(project, queued_rel), said])
        page.evaluate("window.__siSlowSave = null")
        if asked:
            parse_bar.get_by_role("button", name="Keep editing").click()
        # Leave nothing unsaved behind for the sections after this one.
        page.get_by_role("button", name=re.compile(f"^Close {PKG}\\/queued")).click()
        discard = page.get_by_role("button", name="Discard changes")
        if discard.count():
            discard.click()

    # ---- text and settings both unsaved: Ctrl+S, type, Ctrl+S again while the first is still saving --------------------
    with section("a second save of text and settings while the first is on the wire"):
        both_rel = f"ignition/script-python/{PKG}/both/code.py"
        both_url = f"api/scripts/attributes/{up.quote(f'ignition/script-python/{PKG}/both', safe='')}?project={up.quote(project)}"

        def held_scope():
            return str(api(page, "GET", both_url)["json"]["attributes"].get("hintScope"))

        open_library(page, "both")
        field = page.locator(".config-strip select").first
        field.wait_for(timeout=15000)
        before = held_scope()
        wanted = next(o for o in field.locator("option").evaluate_all("els => els.map(e => e.value)")
                      if o not in (before, field.input_value()))
        page.evaluate("window.__siSlowSave = {match: 'shellflow/both', ms: 4000}")
        edit(page, "b = 1", "both")
        field.select_option(wanted)
        page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/both']").click()
        page.keyboard.press("Control+s")
        first = until(page, lambda: disk(project, both_rel) == "b = 1", 15)
        edit(page, "b = 2", "both")
        page.keyboard.press("Control+s")
        held = page.evaluate("window.__siHeld === true")   # the second Ctrl+S came before the first was answered
        dirty = page.locator(".tab-label", has_text="both").locator(".tab-dirty")
        until(page, lambda: disk(project, both_rel) == "b = 2" and held_scope() == wanted and dirty.count() == 0, 30)
        page.wait_for_timeout(2000)     # a late conflict from the second save would be on screen by now
        body, scope, conflicts = disk(project, both_rel), held_scope(), page.locator(".conflict-dialog").count()
        said = " ".join(page.locator(".workspace-notice").all_inner_texts())
        record("save: with text and settings both unsaved a second Ctrl+S during the first raises no conflict and the gateway holds the second text and the setting",  # noqa: E501 - one literal, read by check_inventory.py
               bool(first) and held and body == "b = 2" and scope == wanted and conflicts == 0
               and "Could not save" not in said,
               [bool(first), held, body, before, wanted, scope, conflicts, said])
        page.evaluate("window.__siSlowSave = null")
        if conflicts:
            page.keyboard.press("Escape")
        page.get_by_role("button", name=re.compile(f"^Close {PKG}\\/both")).click()
        discard = page.get_by_role("button", name="Discard changes")
        if discard.count():     # only when the check above failed
            discard.click()

    # ---- "Save anyway" and "Retry the save" write the unsaved settings with the text -----------------------------------
    def open_with_new_setting(leaf):
        """Open a fixture script and change its hint scope without saving. Returns (read the gateway's, wanted)."""
        url = f"api/scripts/attributes/{up.quote(f'ignition/script-python/{PKG}/{leaf}', safe='')}?project={up.quote(project)}"

        def held_scope():
            return str(api(page, "GET", url)["json"]["attributes"].get("hintScope"))

        open_library(page, leaf)
        field = page.locator(".config-strip select").first
        field.wait_for(timeout=15000)
        before = held_scope()
        wanted = next(o for o in field.locator("option").evaluate_all("els => els.map(e => e.value)")
                      if o not in (before, field.input_value()))
        field.select_option(wanted)
        return held_scope, wanted

    def close_leaf(leaf):
        page.get_by_role("button", name=re.compile(f"^Close {PKG}\\/{leaf}")).click()
        discard = page.get_by_role("button", name="Discard changes")
        if discard.count():     # only when the check above failed
            discard.click()

    with section("Save anyway with a setting unsaved"):
        anyway_rel = f"ignition/script-python/{PKG}/anyway/code.py"
        held_scope, wanted = open_with_new_setting("anyway")
        edit(page, "def (:", "anyway")
        until(page, lambda: "No problems" not in page.locator(".status-problems").inner_text(), 60)
        page.keyboard.press("Control+s")
        parse_bar = page.locator(".workspace-savewarn", has_text="does not parse")
        until(page, lambda: parse_bar.count() == 1, 20)
        parse_bar.get_by_role("button", name="Save anyway").click()
        until(page, lambda: disk(project, anyway_rel) == "def (:" and held_scope() == wanted, 20)
        record("Save anyway with a setting also unsaved writes the script and the setting",
               disk(project, anyway_rel) == "def (:" and held_scope() == wanted,
               [disk(project, anyway_rel), held_scope(), wanted])
        close_leaf("anyway")

    with section("Retry the save with a setting unsaved"):
        retry_rel = f"ignition/script-python/{PKG}/retry/code.py"
        held_scope, wanted = open_with_new_setting("retry")
        edit(page, "t = 1", "retry")
        # The first body write of this script is answered 401 in the page, as a lapsed session answers it.
        page.evaluate(REFUSE_ONCE_JS, f"{PKG}/retry")
        page.keyboard.press("Control+s")
        retry = page.get_by_role("button", name="Retry the save")
        asked = until(page, lambda: retry.count() == 1, 20)
        refused = disk(project, retry_rel) == "t = 0\n" and held_scope() != wanted
        open_library(page, "callee")    # another tab is in front when the button is pressed
        if asked:
            retry.click()
        until(page, lambda: disk(project, retry_rel) == "t = 1" and held_scope() == wanted, 20)
        record("Retry the save writes the tab whose save was refused, with its unsaved setting, from another tab",
               bool(asked) and refused and disk(project, retry_rel) == "t = 1" and held_scope() == wanted,
               [bool(asked), refused, disk(project, retry_rel), held_scope(), wanted])
        close_leaf("retry")

    with section("Retry the save with two tabs refused"):
        one, two = (f"ignition/script-python/{PKG}/{leaf}/code.py" for leaf in ("heldone", "heldtwo"))
        for leaf in ("heldone", "heldtwo"):
            page.evaluate(REFUSE_ONCE_JS, f"{PKG}/{leaf}")
        parse_bar = page.locator(".workspace-savewarn", has_text="does not parse")
        banner = page.locator(".workspace-signedout")
        open_library(page, "heldone")
        edit(page, "def (:", "heldone")
        until(page, lambda: "No problems" not in page.locator(".status-problems").inner_text(), 60)
        page.keyboard.press("Control+s")
        parse_bar.get_by_role("button", name="Save anyway").click(timeout=20000)
        banner.wait_for(timeout=20000)
        open_library(page, "heldtwo")
        edit(page, "h = 2", "heldtwo")
        page.keyboard.press("Control+s")
        named = until(page, lambda: f"{PKG}/heldone, {PKG}/heldtwo were not saved" in banner.inner_text(), 20)
        banner.get_by_role("button", name="Retry the save").click()
        asked = until(page, lambda: parse_bar.count() == 1, 20)
        page.wait_for_timeout(1000)     # a second tab saved too early would be on disk, and in front, by now
        front = page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/heldone']").is_visible()
        record("Retry the save with two tabs refused stops at the first one's question, with that tab in front and the other not yet written",
               bool(named) and bool(asked) and front and disk(project, two) == "h = 0\n",
               [bool(named), bool(asked), front, disk(project, two)])
        parse_bar.get_by_role("button", name="Save anyway").click()
        until(page, lambda: disk(project, one) == "def (:" and "heldone" not in banner.inner_text(), 20)
        left = banner.inner_text()
        banner.get_by_role("button", name="Retry the save").click()
        until(page, lambda: disk(project, two) == "h = 2" and banner.count() == 0, 20)
        record("the banner drops a tab once it is saved, and Retry then writes the other and closes it",
               disk(project, one) == "def (:" and "heldtwo was not saved" in left and disk(project, two) == "h = 2"
               and banner.count() == 0, [disk(project, one), left, disk(project, two), banner.count()])
        close_leaf("heldone")
        close_leaf("heldtwo")

    # ---- somebody else writes a script this tab has unsaved work on -----------------------------------------------------
    other = context.new_page()      # a second page, so its reads are not taken for this tab's
    other.goto(GATEWAY_URL + SPA, wait_until="load")
    other.wait_for_selector(".activity-bar", timeout=20000)

    def script_url(route, leaf):
        return f"api/scripts/{route}/{up.quote(f'ignition/script-python/{PKG}/{leaf}', safe='')}?project={up.quote(project)}"

    def other_writes(route, leaf, body_of):
        """Write the script's text or settings as somebody else would, against the signature held now."""
        etag = api(other, "GET", script_url("content", leaf))["etag"]
        body = body_of(api(other, "GET", script_url("attributes", leaf))["json"]["attributes"])
        made = api(other, "POST", script_url(route, leaf), {**body, "baseSignature": etag}, csrf, {"If-Match": etag})
        assert made["status"] == 200, made

    dialog = page.locator(".conflict-dialog")
    with section("a setting changed on the gateway under unsaved settings"):
        moved_rel = f"ignition/script-python/{PKG}/moved/code.py"
        held_scope, wanted = open_with_new_setting("moved")
        field = page.locator(".config-strip select").first
        theirs = next(o for o in field.locator("option").evaluate_all("els => els.map(e => e.value)")
                      if o not in (held_scope(), wanted))
        with page.expect_response(lambda r: r.request.method == "GET" and "/api/scripts/attributes/" in r.url
                                  and "moved" in r.url) as read:
            other_writes("attributes", "moved", lambda now: {"attributes": {**now, "hintScope": int(theirs)}})
            page.evaluate("window.dispatchEvent(new Event('focus'))")   # the watch looks now, not in 20 s
        read.value.finished()
        page.evaluate("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")
        stale = page.locator(".workspace-stale-bar").count()
        record("a setting changed on the gateway leaves the unsaved setting in the form and says the script changed",
               field.input_value() == wanted and stale == 1 and held_scope() == theirs,
               [field.input_value(), wanted, theirs, stale])
        edit(page, "u = 1", "moved")
        page.keyboard.press("Control+s")
        until(page, lambda: dialog.count() == 1, 20)
        listed = " ".join(dialog.locator("[aria-label='Settings that differ']").all_inner_texts())
        record("save: the conflict names the script setting that differs and writes nothing",
               "hintScope" in listed and held_scope() == theirs and disk(project, moved_rel) == "u = 0\n",
               [listed, held_scope(), disk(project, moved_rel)])
        if dialog.count():
            dialog.get_by_role("button", name="Keep mine (overwrite theirs)").click()
        until(page, lambda: disk(project, moved_rel) == "u = 1" and held_scope() == wanted, 20)
        record("Keep mine on a script conflict writes the text and the unsaved setting",
               disk(project, moved_rel) == "u = 1" and held_scope() == wanted,
               [disk(project, moved_rel), held_scope(), wanted])
        close_leaf("moved")

    with section("Reload theirs on a script"):
        reload_rel = f"ignition/script-python/{PKG}/reload/code.py"
        held_scope, wanted = open_with_new_setting("reload")
        field = page.locator(".config-strip select").first
        theirs = next(o for o in field.locator("option").evaluate_all("els => els.map(e => e.value)")
                      if o not in (held_scope(), wanted))
        edit(page, "w = 'mine'", "reload")
        other_writes("attributes", "reload", lambda now: {"attributes": {**now, "hintScope": int(theirs)}})
        other_writes("content", "reload", lambda _now: {"source": "w = 'theirs'\n"})
        page.keyboard.press("Control+s")
        dialog.wait_for()
        dialog.get_by_role("button", name="Reload theirs (discard mine)").click()
        code = page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/reload']")
        dirty = page.locator(".tab-strip .tab.is-active .tab-dirty")
        until(page, lambda: "theirs" in code.inner_text() and field.input_value() == theirs and dirty.count() == 0, 20)
        record("Reload theirs on a script conflict shows the gateway's text and settings and leaves nothing unsaved",
               "theirs" in code.inner_text() and field.input_value() == theirs and dirty.count() == 0
               and disk(project, reload_rel) == "w = 'theirs'\n" and held_scope() == theirs,
               [code.inner_text(), field.input_value(), theirs, dirty.count(), disk(project, reload_rel)])
        if dialog.count():
            page.keyboard.press("Escape")
        close_leaf("reload")

    with section("Reload theirs on a tab the session banner names"):
        banner = page.locator(".workspace-signedout")
        for leaf in ("bannerone", "bannertwo"):
            page.evaluate(REFUSE_ONCE_JS, f"{PKG}/{leaf}")
            open_library(page, leaf)
            edit(page, "b = 'mine'", leaf)
            page.keyboard.press("Control+s")
            until(page, lambda leaf=leaf: banner.count() == 1 and leaf in banner.inner_text(), 20)
        named = banner.inner_text()
        other_writes("content", "bannerone", lambda _now: {"source": "b = 'theirs'"})
        banner.get_by_role("button", name="Retry the save").click()
        dialog.wait_for(timeout=20000)
        dialog.get_by_role("button", name="Reload theirs (discard mine)").click()
        until(page, lambda: "bannerone" not in banner.inner_text(), 10)
        left = banner.inner_text()
        posted = []
        page.on("request", lambda r: posted.append(up.unquote(r.url).split("?")[0].rsplit("/", 1)[1])
                if r.method == "POST" and "/api/scripts/content/" in r.url else None)
        banner.get_by_role("button", name="Retry the save").click()
        rel_two = f"ignition/script-python/{PKG}/bannertwo/code.py"
        until(page, lambda: disk(project, rel_two) == "b = 'mine'" and banner.count() == 0, 20)
        record("Reload theirs drops the tab from the session banner, and Retry the save then sends nothing for it",
               "bannerone" in named and "bannertwo was not saved" in left and posted == ["bannertwo"]
               and disk(project, f"ignition/script-python/{PKG}/bannerone/code.py") == "b = 'theirs'"
               and disk(project, rel_two) == "b = 'mine'" and banner.count() == 0, [named, left, posted, banner.count()])
        close_leaf("bannerone")
        close_leaf("bannertwo")

    with section("settings refused twice"):
        held_scope, wanted = open_with_new_setting("twicesettings")
        before = held_scope()
        edit(page, "t = 'mine'", "twicesettings")
        landed = []

        def written_first(route):
            """Somebody else's save lands just ahead of each settings write, so the gateway's own 409 answers it."""
            if route.request.method == "POST":
                landed.append(len(landed) + 1)
                other_writes("content", "twicesettings", lambda _now: {"source": f"t = 'theirs {landed[-1]}'"})
            route.continue_()

        page.route(re.compile(r"/api/scripts/attributes/.*twicesettings"), written_first)
        notice = page.locator(".workspace-notice")
        try:
            page.keyboard.press("Control+s")
            until(page, lambda: "Save again" in " ".join(notice.all_inner_texts()), 30)
        finally:
            page.unroute(re.compile(r"/api/scripts/attributes/.*twicesettings"))
        said = " ".join(notice.all_inner_texts())
        record("save: when only the settings are refused twice, the page says the text was saved and the settings were not, and keeps them",
               landed == [1, 2] and f"The text of {PKG}/twicesettings was saved, but its settings were not" in said
               and held_scope() == before and page.locator(".config-strip select").first.input_value() == wanted
               and dialog.count() == 0, [landed, said, held_scope(), before, wanted, dialog.count()])
        close_leaf("twicesettings")

    with section("Keep mine then Save anyway"):
        loop_rel = f"ignition/script-python/{PKG}/loop/code.py"
        open_library(page, "loop")
        other_writes("content", "loop", lambda _now: {"source": "v = 'theirs'\n"})
        edit(page, "def (:", "loop")
        until(page, lambda: "No problems" not in page.locator(".status-problems").inner_text(), 60)
        parse_bar = page.locator(".workspace-savewarn", has_text="does not parse")
        anyway = parse_bar.get_by_role("button", name="Save anyway")
        page.keyboard.press("Control+s")
        anyway.click()
        dialog.wait_for()       # their text is in the way
        dialog.get_by_role("button", name="Keep mine (overwrite theirs)").click()
        anyway.wait_for()       # the same text still does not parse: asked again
        anyway.click()
        until(page, lambda: disk(project, loop_rel) == "def (:" or dialog.count() == 1, 20)
        record("Save anyway after Keep mine writes the script without reopening the conflict",
               disk(project, loop_rel) == "def (:" and dialog.count() == 0, [disk(project, loop_rel), dialog.count()])
        if dialog.count():
            page.keyboard.press("Escape")
        close_leaf("loop")

    # ---- both changed the script, in different places: merged and saved, no question -------------------------------------
    def save_leaf(leaf):
        page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/{leaf}']").click()
        page.keyboard.press("Control+s")

    def rel(leaf):
        return f"ignition/script-python/{PKG}/{leaf}/code.py"

    def another_scope(*taken):
        return next(o for o in page.locator(".config-strip select").first.locator("option")
                    .evaluate_all("els => els.map(e => e.value)") if o not in taken)

    dirty = page.locator(".tab-strip .tab.is-active .tab-dirty")
    with section("my setting, their text"):
        held_scope, wanted = open_with_new_setting("mixsetting")
        other_writes("content", "mixsetting", lambda _now: {"source": "m = 'theirs'"})
        save_leaf("mixsetting")
        until(page, lambda: dialog.count() == 1 or (held_scope() == wanted and dirty.count() == 0), 20)
        code = page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/mixsetting']")
        record("save: my setting and somebody else's text both end up on the gateway, with no conflict and no text of mine over theirs",
               dialog.count() == 0 and held_scope() == wanted and disk(project, rel("mixsetting")) == "m = 'theirs'"
               and code.inner_text() == "m = 'theirs'" and dirty.count() == 0,
               [dialog.count(), held_scope(), wanted, disk(project, rel("mixsetting")), code.inner_text()])
        if dialog.count():
            page.keyboard.press("Escape")
        took = page.locator(".workspace-notice", has_text="mixsetting")
        until(page, lambda: took.count() == 1, 10)
        said = took.all_inner_texts()
        page.wait_for_timeout(10000)    # an ordinary notice goes after 8 s
        stayed = took.all_inner_texts()
        page.get_by_role("button", name="Dismiss message").click()
        record("save: the notice that my text was replaced by the gateway's stays until it is dismissed",
               len(said) == 1 and "from the gateway" in said[0] and stayed == said and took.count() == 0, [said, stayed, took.count()])
        close_leaf("mixsetting")

    with section("my text, their setting"):
        open_library(page, "mixtext")
        field = page.locator(".config-strip select").first
        field.wait_for(timeout=15000)
        theirs = another_scope(field.input_value())
        edit(page, "m = 'mine'", "mixtext")
        other_writes("attributes", "mixtext", lambda now: {"attributes": {**now, "hintScope": int(theirs)}})
        save_leaf("mixtext")
        until(page, lambda: dialog.count() == 1 or (disk(project, rel("mixtext")) == "m = 'mine'" and dirty.count() == 0), 20)
        scope = api(other, "GET", script_url("attributes", "mixtext"))["json"]["attributes"].get("hintScope")
        record("save: my text and somebody else's setting both end up on the gateway, with no conflict and their setting not put back",
               dialog.count() == 0 and disk(project, rel("mixtext")) == "m = 'mine'" and str(scope) == theirs
               and field.input_value() == theirs, [dialog.count(), disk(project, rel("mixtext")), scope, theirs])
        if dialog.count():
            page.keyboard.press("Escape")
        close_leaf("mixtext")

    with section("Keep mine with a setting only they changed"):
        open_library(page, "mixkeep")
        field = page.locator(".config-strip select").first
        field.wait_for(timeout=15000)
        theirs = another_scope(field.input_value())
        edit(page, "m = 'mine'", "mixkeep")
        # Their text first. A look by the page's 20 s watch between the two writes then finds their text against my
        # unsaved text, which it does not take silently. Setting first, the watch could take the setting alone into
        # the tab before the save (nothing of mine conflicts with it), and the conflict had no setting left to name.
        other_writes("content", "mixkeep", lambda _now: {"source": "m = 'theirs'"})
        other_writes("attributes", "mixkeep", lambda now: {"attributes": {**now, "hintScope": int(theirs)}})
        save_leaf("mixkeep")
        dialog.wait_for()
        said = " ".join(dialog.get_by_role("note").all_inner_texts())
        asked = dialog.locator("[aria-label='Settings that differ']").count()
        dialog.get_by_role("button", name="Keep mine (overwrite theirs)").click()
        until(page, lambda: disk(project, rel("mixkeep")) == "m = 'mine'" and dirty.count() == 0, 20)
        scope = api(other, "GET", script_url("attributes", "mixkeep"))["json"]["attributes"].get("hintScope")
        record("the conflict says a setting only they changed will be taken, and Keep mine writes my text and leaves that setting",
               "will be taken: hintScope" in said and asked == 0 and disk(project, rel("mixkeep")) == "m = 'mine'"
               and str(scope) == theirs, [said, asked, disk(project, rel("mixkeep")), scope, theirs])
        close_leaf("mixkeep")

    with section("Pull it and keep my changes"):
        held_scope, wanted = open_with_new_setting("pulled")
        field = page.locator(".config-strip select").first
        other_writes("content", "pulled", lambda _now: {"source": "p = 'theirs'"})
        page.evaluate("window.dispatchEvent(new Event('focus'))")   # the watch looks now, not in 20 s
        stale_bar = page.locator(".workspace-stale-bar")
        pull = stale_bar.get_by_role("button", name="Pull it and keep my changes")
        pull.wait_for(timeout=20000)
        ask = stale_bar.get_by_role("button", name="Compare…")
        edit(page, "p = 'mine'", "pulled")
        asks = until(page, lambda: ask.count() == 1 and pull.count() == 0, 5)
        edit(page, "p = 0\n", "pulled")
        offers = until(page, lambda: pull.count() == 1 and ask.count() == 0, 5)
        record("pull: the bar's button turns from Pull it and keep my changes to Compare once text is typed over theirs, and back when it is undone",  # noqa: E501 - one literal, read by check_inventory.py
               bool(asks) and bool(offers), [bool(asks), bool(offers), stale_bar.all_inner_texts()])
        pull.click(timeout=20000)
        code = page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/pulled']")
        until(page, lambda: code.inner_text() == "p = 'theirs'" and pull.count() == 0, 20)
        record("pull: Pull it and keep my changes shows their text and keeps my unsaved setting in the form",
               code.inner_text() == "p = 'theirs'" and field.input_value() == wanted and held_scope() != wanted
               and dirty.count() == 1 and dialog.count() == 0,
               [code.inner_text(), field.input_value(), wanted, held_scope(), dirty.count(), dialog.count()])
        close_leaf("pulled")

    with section("a settings-only save over the same setting"):
        held_scope, wanted = open_with_new_setting("over")
        field = page.locator(".config-strip select").first
        theirs = another_scope(held_scope(), wanted)
        other_writes("attributes", "over", lambda now: {"attributes": {**now, "hintScope": int(theirs)}})
        save_leaf("over")
        until(page, lambda: dialog.count() == 1, 20)
        listed = " ".join(dialog.locator("[aria-label='Settings that differ']").all_inner_texts())
        record("a settings-only save over a setting somebody else changed asks, keeps the typed value in the form and writes nothing",
               "hintScope" in listed and field.input_value() == wanted and held_scope() == theirs,
               [listed, field.input_value(), wanted, held_scope(), theirs])
        if dialog.count():
            dialog.get_by_role("button", name="Cancel").click()
        close_leaf("over")

    # ---- renames: one during a save, one by somebody else, one onto a name another tab holds ------------------------------
    def fill_rename(leaf, to):
        toolbar_more(page, "Document actions", "Rename")
        box = page.get_by_role("dialog", name=f"Rename {leaf}")
        box.get_by_label("New name").fill(to)
        return box

    def press_rename(box):
        box.get_by_role("button", name="Rename", exact=True).click()
        page.locator(".search-panel-status").wait_for(timeout=20000)    # the call-site search it offers
        page.get_by_role("button", name="Scripting", exact=True).click()

    def on_disk(leaf):
        return docker("exec", CONTAINER, "test", "-e", f"{PROJECTS}/{project}/{rel(leaf)}").returncode == 0

    def tabs_on(leaf):
        return page.locator(f".tab-label[title='{project} · ignition/script-python/{PKG}/{leaf}']").count()

    with section("a rename while a save waits for its parse check"):
        writes = []
        page.on("request", lambda r: writes.append(up.unquote(r.url).split("/api/")[1].split("?")[0])
                if r.method == "POST" and "/api/scripts/" in r.url else None)
        open_library(page, "early")
        # The verdict is held 3 s, so the save has read its path and not yet written when Rename is pressed.
        page.evaluate("window.__siLag = {match: 'shellflow/early', ms: 3000}")
        edit(page, "e = 1", "early")
        page.keyboard.press("Control+s")
        box = fill_rename("early", "late")
        before = list(writes)
        press_rename(box)
        page.evaluate("window.__siLag = null")
        until(page, lambda: tabs_on("late") == 1 and dirty.count() == 0, 20)
        page.wait_for_timeout(1000)     # a write to the old path sent after all would be on disk by now
        record("rename: one asked for while a save is under way waits for it: the text is at the new path and the old script does not come back",
               before == [] and disk(project, rel("late")) == "e = 1" and not on_disk("early") and tabs_on("late") == 1
               and dirty.count() == 0, [before, writes, disk(project, rel("late")), on_disk("early"), tabs_on("late")])
        close_leaf("late")

    with section("a save to a script somebody else renamed"):
        open_library(page, "gone")
        edit(page, "g = 'mine'", "gone")
        etag = api(other, "GET", script_url("content", "gone"))["etag"]
        moved = api(other, "POST", f"api/scripts/rename?project={up.quote(project)}",
                    {"path": f"ignition/script-python/{PKG}/gone", "newPath": f"ignition/script-python/{PKG}/elsewhere",
                     "baseSignature": etag}, csrf, {"If-Match": etag})
        save_leaf("gone")
        bar = page.locator(".workspace-savewarn", has_text="gone is no longer on the gateway")
        asked = until(page, lambda: bar.count() == 1, 20)
        code = page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/gone']")
        record("save: a script somebody else renamed is not brought back at its old path: the page says it is gone and keeps the text",
               moved["status"] == 200 and bool(asked) and not on_disk("gone") and code.inner_text() == "g = 'mine'"
               and dirty.count() == 1, [moved["status"], bool(asked), on_disk("gone"), code.inner_text(), dirty.count()])
        if asked:
            bar.get_by_role("button", name="Keep editing").click()
            shut = bar.count() == 0
            save_leaf("gone")
            bar.wait_for(timeout=20000)
            record("save: Keep editing on that bar closes it and writes nothing, and the next save asks again",
                   shut and not on_disk("gone") and code.inner_text() == "g = 'mine'", [shut, on_disk("gone"), code.inner_text()])
            bar.get_by_role("button", name="Create it again").click()
        until(page, lambda: on_disk("gone") and dirty.count() == 0, 20)
        record("save: Create it again writes the script back at its old path, and the renamed one is untouched",
               disk(project, rel("gone")) == "g = 'mine'" and disk(project, rel("elsewhere")) == "g = 0\n"
               and dirty.count() == 0 and bar.count() == 0,
               [disk(project, rel("gone")), disk(project, rel("elsewhere")), dirty.count(), bar.count()])
        close_leaf("gone")

    with section("a write that names a copy which is not there"):
        def nowhere(route):
            return f"api/named-queries/{route}/{up.quote(f'{NQ}/nowhere', safe='')}?project={up.quote(project)}"
        signed = {"If-Match": etag}
        answers = [api(other, "POST", script_url("content", "nowhere"), {"source": "n = 1", "baseSignature": etag}, csrf, signed),
                   api(other, "POST", nowhere("content"), {"sql": "SELECT 1", "baseSignature": etag}, csrf, signed),
                   api(other, "POST", nowhere("settings"), {"settings": {"description": "n"}, "baseSignature": etag}, csrf, signed)]
        made = [on_disk("nowhere"), docker("exec", CONTAINER, "test", "-e",
                                           f"{PROJECTS}/{project}/ignition/named-query/{NQ}/nowhere").returncode == 0]
        record("a script, a query's SQL and a query's settings written with a signature where nothing exists answer 404 and create nothing",
               [a["status"] for a in answers] == [404, 404, 404] and made == [False, False],
               [[a["status"], a["text"][:80]] for a in answers] + [made])

    with section("a rename whose answer was lost"):
        open_library(page, "sent")
        edit(page, "s = 'mine'", "sent")

        def answer_lost(route):
            route.fetch()   # the gateway renames it; only what the page hears about it is replaced
            route.fulfill(status=502, content_type="application/json",
                          body=json.dumps({"error": "The rename got no answer in 30 s"}))
        page.route("**/api/scripts/rename*", answer_lost)
        try:
            press_rename(fill_rename("sent", "arrived"))
        finally:
            page.unroute("**/api/scripts/rename*")
        followed = tabs_on("arrived")
        save_leaf("arrived")
        until(page, lambda: disk(project, rel("arrived")) == "s = 'mine'" and dirty.count() == 0, 20)
        record("rename: one that landed but got no answer still takes the tab with it, and the next save goes to the new path",
               followed == 1 and disk(project, rel("arrived")) == "s = 'mine'" and not on_disk("sent"),
               [followed, disk(project, rel("arrived")), on_disk("sent")])
        close_leaf("arrived")

    with section("a rename that lands after the page gave up on it"):
        open_library(page, "slow")
        edit(page, "s = 'late'", "slow")
        # Not sent on: the page is told there was no answer, and the gateway renames it only afterwards.
        page.route("**/api/scripts/rename*", lambda route: route.fulfill(
            status=502, content_type="application/json", body=json.dumps({"error": "The rename got no answer in 30 s"})))
        try:
            box = fill_rename("slow", "landed")
            box.get_by_role("button", name="Rename", exact=True).click()
            told = until(page, lambda: "Could not rename" in " ".join(page.locator(".workspace-notice").all_inner_texts()), 20)
        finally:
            page.unroute("**/api/scripts/rename*")
        box.get_by_role("button", name="Cancel").click()
        etag = api(other, "GET", script_url("content", "slow"))["etag"]
        moved = api(other, "POST", f"api/scripts/rename?project={up.quote(project)}",
                    {"path": f"ignition/script-python/{PKG}/slow", "newPath": f"ignition/script-python/{PKG}/landed",
                     "baseSignature": etag}, csrf, {"If-Match": etag})
        before = [tabs_on("slow"), dirty.count()]
        save_leaf("slow")
        until(page, lambda: tabs_on("landed") == 1 and dirty.count() == 0, 20)
        record("rename: one that lands only after the page reported no answer is followed by the next save, which writes the new path once and brings nothing back",  # noqa: E501 - one literal, read by check_inventory.py
               bool(told) and moved["status"] == 200 and before == [1, 1] and disk(project, rel("landed")) == "s = 'late'"
               and not on_disk("slow") and tabs_on("landed") == 1 and dirty.count() == 0 and dialog.count() == 0,
               [bool(told), moved["status"], before, disk(project, rel("landed")), on_disk("slow"), tabs_on("landed"),
                dirty.count(), page.locator(".workspace-notice").all_inner_texts()])
        close_leaf("landed")

    with section("a rename onto a name another tab is open on"):
        open_library(page, "dupb")
        open_library(page, "dupa")
        edit(page, "d = 'mine'", "dupa")
        delete_script(other, csrf, project, f"{PKG}.dupb")
        press_rename(fill_rename("dupa", "dupb"))
        until(page, lambda: tabs_on("dupa") == 0, 20)
        code = page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/dupb']")
        shown = [tabs_on("dupb"), code.count(), code.first.inner_text()]
        save_leaf("dupb")
        until(page, lambda: disk(project, rel("dupb")) == "d = 'mine'" and dirty.count() == 0, 20)
        record("rename: onto a name another tab still shows leaves one tab there, with the renamed tab's unsaved text, and it saves",
               shown == [1, 1, "d = 'mine'"] and disk(project, rel("dupb")) == "d = 'mine'" and not on_disk("dupa"),
               [shown, disk(project, rel("dupb")), on_disk("dupa")])
        close_leaf("dupb")
    other.close()

    # ---- Tests: Re-run N failed posts only the failed ids ---------------------------------------------------------------------
    with section("Tests"):
        posts = []
        page.on("request", lambda r: posts.append(r.post_data) if "/api/tests/run" in r.url and r.method == "POST" else None)
        open_panel_tab(page, "Tests")
        run_all = page.locator(".tests-panel-run")
        until(page, lambda: run_all.count() == 1 and run_all.is_enabled(), 20)
        run_all.click()
        rerun = page.locator(".tests-panel-rerun")
        shown = until(page, lambda: rerun.count() == 1, 30)
        first_ids = json.loads(posts[0]) if posts and posts[0] else {}
        before = len(posts)
        if shown:
            rerun.click()
        until(page, lambda: len(posts) == before + 1, 20)
        second = json.loads(posts[-1]) if len(posts) > before else {}
        ids = second.get("ids") or second.get("testIds") or []
        record("Tests: Re-run 1 failed runs only the failing test, and it still fails",
               bool(shown) and "1 failed" in rerun.inner_text() and len(ids) == 1 and "test_bad" in json.dumps(ids)
               and not first_ids.get("ids"), [rerun.inner_text() if rerun.count() else "", first_ids, second])
        page.get_by_role("button", name="Toggle panel").click()

    # ---- a traceback frame opens its script at its line ----------------------------------------------------------------------
    with section("a traceback frame opens its script at its line"):
        page.locator('.activity-item[aria-label="Script Console"]').click()
        page.wait_for_selector(".console-editor .cm-content", timeout=15000)
        page.locator(".console-editor .cm-content").click()
        page.keyboard.press("Control+a")
        page.keyboard.type("import shellflow.boom\nshellflow.boom.go()")
        page.locator(".console-toolbar button.primary").click()
        link = page.locator(".console-frame-link", has_text="boom")
        got = until(page, lambda: link.count() >= 1, 30)
        if got:
            link.first.click()
        until(page, lambda: page.locator(f".cm-content[aria-label='Code editor: ignition/script-python/{PKG}/boom']").count() == 1, 15)
        caret = page.locator(".status-caret")
        until(page, lambda: "Ln 2" in (caret.inner_text() if caret.count() else ""), 10)
        record("a traceback frame in the console opens that script with the caret on the frame's line",
               bool(got) and "Ln 2" in (caret.inner_text() if caret.count() else ""),
               caret.inner_text() if caret.count() else "no caret")

    # ---- Query Browser: column resize, Save as Named Query, Open in editor, Disabled badge ----------------------------------------
    with section("Query Browser"):
        page.locator('.activity-item[aria-label="Query"]').click()
        page.wait_for_selector(".qb-toolbar", timeout=15000)
        page.get_by_label("Datasource").select_option("Postgres_Test")
        page.locator(".qb-editor .cm-content").click()
        page.keyboard.press("Control+a")
        page.keyboard.type("SELECT 1 AS alpha_col, 2 AS beta_col")
        page.keyboard.press("Escape")
        page.locator(".qb-toolbar button.primary").click()
        th = page.locator("th", has_text="alpha_col")
        th.wait_for(timeout=20000)
        w0 = th.bounding_box()["width"]
        handle = page.get_by_role("separator", name="Resize the alpha_col column")
        hb = handle.bounding_box()
        page.mouse.move(hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2)
        # The handle is redrawn with the column's real width as the pointer arrives: wait for that, as a
        # person's hand takes longer than the render, then drag.
        until(page, lambda: abs(float(handle.get_attribute("aria-valuenow")) - th.bounding_box()["width"]) < 2, 5)
        page.mouse.move(hb["x"] + hb["width"] / 2, hb["y"] + hb["height"] / 2)
        page.mouse.down()
        page.mouse.move(hb["x"] + 90, hb["y"] + hb["height"] / 2, steps=8)
        page.mouse.up()
        until(page, lambda: th.bounding_box()["width"] > w0 + 40, 5)
        w1 = th.bounding_box()["width"]
        record("results: dragging a column's resize handle widens that column by about the drag distance",
               80 <= w1 - w0 <= 100, [w0, w1])
        toolbar_more(page, "More Query Browser actions", "Save as Named Query…")
        page.wait_for_selector("#save-nq-path", timeout=10000)
        page.fill("#save-nq-path", f"{NQ}/saved")
        page.get_by_role("dialog").get_by_role("button", name="Save", exact=True).click()
        open_btn = page.get_by_role("button", name="Open in editor")
        shown = until(page, lambda: open_btn.count() == 1, 20)
        saved_sql = disk(project, f"ignition/named-query/{NQ}/saved/query.sql")
        if shown:
            open_btn.click()
        until(page, lambda: page.locator(".nq-editor").count() == 1, 15)
        record("Save as Named Query writes query.sql, and Open in editor opens that query",
               "alpha_col" in saved_sql and page.locator(".nq-editor").count() == 1 and open_btn.count() == 0,
               [saved_sql, shown, page.locator(".nq-editor").count(), open_btn.count(), page.locator(".tab-strip .tab-name").all_inner_texts()])

        page.get_by_role("tab", name="Settings").click()
        enabled = page.get_by_label("Enabled", exact=True)
        enabled.uncheck()
        page.locator(".nq-editor").click()
        page.keyboard.press("Control+s")
        res = f"ignition/named-query/{NQ}/saved/resource.json"
        until(page, lambda: '"enabled": false' in disk(project, res).replace('":false', '": false'), 15)
        page.get_by_role("button", name="Named Queries", exact=True).click()
        for key in (f"f:{NQ}",):
            row = page.locator(f'[data-tree-key="{key}"]')
            row.wait_for(timeout=10000)
            if row.get_attribute("aria-expanded") != "true":
                row.click()
        badge = page.get_by_title("Disabled — this query will not run")
        record("a disabled named query is marked off in the tree, and the resource says enabled false",
               until(page, lambda: badge.count() >= 1, 10) and badge.count() >= 1
               and re.search(r'"enabled"\s*:\s*false', disk(project, res)) is not None, disk(project, res)[:200])

    # ---- a disabled timer script ------------------------------------------------------------------------------------------------
    with section("a disabled timer script"):
        page.get_by_role("button", name="Scripting", exact=True).click()
        events = page.get_by_role("button", name="Gateway Events")
        if events.get_attribute("aria-expanded") != "true":
            events.click()
        page.get_by_label("New Timer script").click()
        dlg = page.locator("[role=dialog][aria-labelledby=newscript-title]")
        dlg.wait_for(timeout=5000)
        page.fill("#newscript-name", TIMER)
        page.keyboard.press("Enter")
        page.wait_for_selector(".config-strip", timeout=15000)
        # A new event script is a draft until it is first saved; its settings are written after that.
        page.locator(".cm-content:visible").first.click()
        page.keyboard.press("Control+s")
        created = f"{PROJECTS}/{project}/ignition/timer/{TIMER}/resource.json"
        until(page, lambda: docker("exec", CONTAINER, "test", "-f", created).returncode == 0, 20)
        en = page.locator(".config-strip").get_by_label("Enabled", exact=True)
        until(page, lambda: en.count() == 1 and en.is_enabled(), 15)
        # Two saves of the settings back to back, the first held on the wire: the second must wait for it and
        # then write what the form holds, not conflict on the old signature and put the gateway's values back.
        timer_res = f"ignition/timer/{TIMER}/resource.json"

        holding = []

        def slow(route):
            holding.append(route)
            page.wait_for_timeout(1500)
            route.continue_()
            holding.remove(route)
        page.route("**/api/scripts/attributes/**", slow)
        try:
            en.check()
            page.locator(".cm-content:visible").first.click()
            page.keyboard.press("Control+s")
            en.uncheck()
            page.locator(".cm-content:visible").first.click()
            page.keyboard.press("Control+s")
            until(page, lambda: '"enabled": true' in disk(project, timer_res), 15)
            wrote = until(page, lambda: re.search(r'"enabled"\s*:\s*false', disk(project, timer_res)) is not None, 20)
        finally:
            # A request still held when the route goes is continued by Playwright itself, and the handler's
            # own continue then raises "Route is already handled": let the ones in hand go first.
            until(page, lambda: not holding, 10)
            page.unroute("**/api/scripts/attributes/**")
        record("a settings save started while another is on the wire waits for it, then writes the form as it is",
               bool(wrote) and not en.is_checked(), [disk(project, timer_res)[-80:], en.is_checked()])
        # Two tabs on the same timer script. A saves its settings and another user the text; B, still on the
        # signature from before, changes Delay alone and saves. The gateway refuses it, and none of it overlaps:
        # B takes theirs and its own change goes through.
        page_b = context.new_page()
        sent_b = []
        page_b.on("response", lambda r: sent_b.append(r.status)
                  if r.request.method == "POST" and "/api/scripts/attributes/" in r.url else None)
        try:
            page_b.goto(GATEWAY_URL + SPA, wait_until="load")
            page_b.wait_for_selector(".activity-bar", timeout=20000)
            events_b = page_b.get_by_role("button", name="Gateway Events")
            if events_b.get_attribute("aria-expanded") != "true":
                events_b.click()
            timers_b = page_b.locator('[data-tree-key="g:timer"]')
            if timers_b.get_attribute("aria-expanded") != "true":
                timers_b.click()
            page_b.locator(f'[data-tree-key="s:ignition/timer/{TIMER}"]').click()
            delay_b = page_b.locator(".config-strip").get_by_label("Delay (ms)")
            until(page_b, lambda: delay_b.count() == 1 and delay_b.is_enabled(), 15)
            # B's watch must not find the change before B saves: it would merge the settings first, and nothing
            # would be refused.
            listing = re.compile(r"/api/scripts\?")
            page_b.route(listing, lambda route: route.abort())
            en.check()
            page.locator(".cm-content:visible").first.click()
            page.keyboard.press("Control+s")
            until(page, lambda: '"enabled": true' in disk(project, timer_res), 15)
            # Another user, in a session of their own, changes the script's text as well.
            with other_user(context) as other_writes:
                theirs = other_writes(project, f"ignition/timer/{TIMER}", "\tpass  # theirs")
            delay_b.fill("4321")
            page_b.locator(".cm-content:visible").first.click()
            page_b.keyboard.press("Control+s")
            notice_b = page_b.locator(".workspace-notice")
            timer_body = f"ignition/timer/{TIMER}/handleTimerEvent.py"
            editor_b = page_b.locator(".cm-content:visible").first
            until(page_b, lambda: "4321" in disk(project, timer_res)
                  and "Also taken from the gateway" in " ".join(notice_b.all_inner_texts()), 20)
            held = disk(project, timer_res)
            record("a settings save refused because another tab saved first takes what they changed and still writes this tab's own change",
                   sent_b == [409, 200] and "4321" in held and '"enabled": true' in held and delay_b.input_value() == "4321"
                   and "# theirs" in disk(project, timer_body) and page_b.locator(".conflict-dialog").count() == 0,
                   [sent_b, notice_b.all_inner_texts(), delay_b.input_value(), held[-120:]])
            page_b.unroute(listing)
            # B's tab now types into the body and saves. The other user's text must survive it: B's tab took
            # their text with the gateway's signature.
            shown = until(page_b, lambda: "# theirs" in editor_b.inner_text(), 10)
            editor_b.click()
            page_b.keyboard.press("Control+End")
            page_b.keyboard.type("\n\tpass  # mine")
            page_b.keyboard.press("Control+s")
            until(page_b, lambda: "# mine" in disk(project, timer_body)
                  or page_b.locator(".conflict-dialog").count() == 1, 20)
            body = disk(project, timer_body)
            dialog_b = page_b.locator(".conflict-dialog").count()
            record("after a refused settings save, this tab's next body save keeps the other user's text on the gateway",
                   theirs == 200 and "# theirs" in body and ("# mine" in body or dialog_b == 1),
                   [theirs, bool(shown), body[-80:], dialog_b, notice_b.all_inner_texts(), editor_b.inner_text()[-60:]])
            if dialog_b:
                page_b.keyboard.press("Escape")
        finally:
            page_b.close()
        # This tab is behind the other user's write too: start it again from the gateway.
        page.reload(wait_until="load")
        page.wait_for_selector(".activity-bar", timeout=20000)
        timers = page.locator('[data-tree-key="g:timer"]')
        if page.get_by_role("button", name="Gateway Events").get_attribute("aria-expanded") != "true":
            page.get_by_role("button", name="Gateway Events").click()
        if timers.get_attribute("aria-expanded") != "true":
            timers.click()
        page.locator(f'[data-tree-key="s:ignition/timer/{TIMER}"]').click()
        en = page.locator(".config-strip").get_by_label("Enabled", exact=True)
        until(page, lambda: en.count() == 1 and en.is_enabled(), 15)
        # A new timer starts with no `enabled` written (shown unticked): tick and save so the attribute exists,
        # then untick and save, and the tree must mark it Disabled.
        en.check()
        page.locator(".cm-content:visible").first.click()
        page.keyboard.press("Control+s")
        until(page, lambda: '"enabled": true' in disk(project, f"ignition/timer/{TIMER}/resource.json"), 15)
        en.uncheck()
        page.locator(".cm-content:visible").first.click()
        page.keyboard.press("Control+s")
        timers = page.locator('[data-tree-key="g:timer"]')
        if timers.get_attribute("aria-expanded") != "true":
            timers.click()
        tbadge = page.get_by_title("Disabled — this script will not run")
        record("a disabled event script is marked off in the tree",
               until(page, lambda: tbadge.count() >= 1, 6) and tbadge.count() >= 1,
               [disk(project, f"ignition/timer/{TIMER}/resource.json")[:300],
                page.locator(".workspace-notice").all_inner_texts(), en.is_checked()])

    # ---- the audit of the other writes: rename, delete, named query, Web Dev settings, import --------------------------
    # Each write is made the way the page makes it (the same route, CSRF token and If-Match), and the row is read
    # back from the gateway's audit table. The script save's own row is checked above.
    with section("the audit of the other writes"):
        audit_checks(page, csrf, project)

    # ---- another user's save landing while mine is on the gateway --------------------------------------------------------
    # Last: the Update script it needs slows every save after it.
    with section("another user's save while mine is on the gateway"):
        race_checks(context, page, csrf, project)


def race_checks(context, page, csrf, project):
    race_rel = f"ignition/script-python/{PKG}/race/code.py"
    upd = f"api/scripts/content/{up.quote(UPDATE_SCRIPT, safe='')}?project={up.quote(project)}"
    made = api(page, "POST", upd, {"source": UPDATE_SOURCE}, csrf)
    try:
        with other_user(context) as other_writes:
            open_library(page, "race")
            edit(page, "r = 1", "race")
            page.keyboard.press("Control+s")
            until(page, lambda: disk(project, race_rel) == "r = 1", 10)
            # My file is on the gateway and my answer is still 3 s away: the other user saves now, on top of mine.
            theirs = other_writes(project, f"ignition/script-python/{PKG}/race", "r = 2  # theirs")
            tab = page.locator(".tab-label", has_text="race")
            until(page, lambda: tab.locator(".tab-dirty").count() == 0, 20)
            edit(page, "r = 3  # mine", "race")
            page.keyboard.press("Control+s")
            dialog = page.locator(".conflict-dialog")
            until(page, lambda: "# mine" in disk(project, race_rel) or dialog.count() == 1, 25)
            body = disk(project, race_rel)
            record("save: another user's save that lands while mine is on the gateway is not overwritten by my next save (the conflict dialog, their text kept)",  # noqa: E501 - one literal, read by check_inventory.py
                   made["status"] == 200 and theirs == 200 and dialog.count() == 1
                   and "# theirs" in body and "# mine" not in body,
                   [made["status"], theirs, dialog.count(), body])
            if dialog.count():
                page.keyboard.press("Escape")
            # The same race on a save of the script and its settings together: the body's answer has no signature,
            # so the settings are refused first, then sent again on top of the other user's text.
            timer_rel = f"ignition/timer/{TIMER}"
            events = page.get_by_role("button", name="Gateway Events")
            if events.get_attribute("aria-expanded") != "true":
                events.click()
            timers = page.locator('[data-tree-key="g:timer"]')
            if timers.get_attribute("aria-expanded") != "true":
                timers.click()
            page.locator(f'[data-tree-key="s:{timer_rel}"]').click()
            delay = page.locator(".config-strip").get_by_label("Delay (ms)")
            until(page, lambda: delay.count() == 1 and delay.is_enabled(), 15)
            delay.fill("2345")
            editor = page.locator(".cm-content:visible").first
            editor.click()
            page.keyboard.press("Control+a")
            page.keyboard.type("pass  # mine2")
            page.keyboard.press("Control+s")
            until(page, lambda: "# mine2" in disk(project, f"{timer_rel}/handleTimerEvent.py"), 10)
            theirs2 = other_writes(project, timer_rel, "pass  # theirs2")
            notice = page.locator(".workspace-notice")
            said = until(page, lambda: "Also taken from the gateway: the text" in " ".join(notice.all_inner_texts()), 20)
            record("save: when another user's save lands while my script and its settings are saving, their text stays, my settings are written and the notice says their text was taken",  # noqa: E501 - one literal, read by check_inventory.py
                   theirs2 == 200 and bool(said) and "2345" in disk(project, f"{timer_rel}/resource.json")
                   and "# theirs2" in disk(project, f"{timer_rel}/handleTimerEvent.py") and "# theirs2" in editor.inner_text(),
                   [theirs2, notice.all_inner_texts(), disk(project, f"{timer_rel}/resource.json")[-120:]])
        signature_checks(page, csrf, project)
    finally:
        listed = api(page, "GET", f"api/scripts?project={up.quote(project)}")["json"]["scripts"]
        for sc in listed:
            if sc["path"] == UPDATE_SCRIPT:
                api(page, "DELETE", upd, None, csrf, {"If-Match": sc["signature"]})


def raced(page, csrf, url, body, etag, landed, theirs):
    """Send one write, make another user's (`theirs`) once `landed` shows it on disk, and return (its status, my answer).
    Needs the slow Update script: my answer is still 3 s away when theirs goes out."""
    page.evaluate("""([url, body, headers]) => {
        window.__siAnswer = null;
        fetch(url, {method: 'POST', credentials: 'include', headers, body: JSON.stringify(body)})
          .then(async (r) => { window.__siAnswer = {status: r.status, json: await r.json()}; });
    }""", [SPA + url, {**body, "baseSignature": etag},
           {"Content-Type": "application/json", "X-CSRF-Token": csrf, "If-Match": etag}])
    on_disk = until(page, landed, 10)
    waiting = page.evaluate("window.__siAnswer === null")
    status = theirs()["status"]
    until(page, lambda: page.evaluate("window.__siAnswer !== null"), 20)
    return [bool(on_disk) and waiting, status], page.evaluate("window.__siAnswer")


def signature_checks(page, csrf, project):
    """The routes' own answers: a signature after a save nobody touched, none after one somebody saved on top of."""
    q = up.quote(project)
    query = up.quote(f"{NQ}/race", safe="")
    sql, settings = (f"api/named-queries/{half}/{query}?project={q}" for half in ("content", "settings"))
    query_dir = f"ignition/named-query/{NQ}/race"
    api(page, "POST", sql, {"sql": "SELECT 1"}, csrf)

    def held(url):
        now = api(page, "GET", url)
        return (now["json"] or {}).get("signature") or (now["etag"] or "").strip('"')

    def write(url, body):
        etag = held(url)
        return api(page, "POST", url, {**body, "baseSignature": etag}, csrf, {"If-Match": etag})

    alone = write(sql, {"sql": "SELECT 11"})
    alone_signature = (alone["json"] or {}).get("signature")
    now = held(settings)
    made, mine = raced(page, csrf, sql, {"sql": "SELECT 2"}, now,
                       lambda: disk(project, f"{query_dir}/query.sql") == "SELECT 2",
                       lambda: write(settings, {"settings": {"description": "theirs"}}))
    record("a query's SQL save answers with its own signature, and with none when another user's settings landed on top of it",
           alone_signature == now and made == [True, 200] and mine["status"] == 200 and "signature" not in mine["json"],
           [alone_signature, now, made, mine])

    alone = write(settings, {"settings": {"description": "alone"}})
    alone_signature = (alone["json"] or {}).get("signature")
    now = held(settings)
    made, mine = raced(page, csrf, settings, {"settings": {"description": "mine"}}, now,
                       lambda: '"mine"' in disk(project, f"{query_dir}/resource.json"),
                       lambda: write(sql, {"sql": "SELECT 3"}))
    record("a query's settings save answers with its own signature, and with none when another user's SQL landed on top of it",
           alone_signature == now and made == [True, 200] and mine["status"] == 200 and "signature" not in mine["json"],
           [alone_signature, now, made, mine])

    config = f"api/webdev/config/{up.quote(WEBDEV_AUDIT, safe='')}?project={q}"
    body = f"api/scripts/content/{up.quote(WEBDEV_AUDIT, safe='')}?project={q}"
    if api(page, "GET", config)["status"] != 200:
        api(page, "POST", body, {"source": "def doGet(request, session):\n\treturn {'json': {}}"}, csrf)
    alone = write(config, {"method": "doGet", "settings": {"enabled": True}})
    alone_signature = (alone["json"] or {}).get("signature")
    now = held(config)
    made, mine = raced(page, csrf, config, {"method": "doGet", "settings": {"enabled": False}}, now,
                       lambda: json.loads(disk(project, f"{WEBDEV_AUDIT}/config.json"))["doGet"]["enabled"] is False,
                       lambda: write(body, {"source": "def doGet(request, session):\n\treturn {'html': 'theirs'}"}))
    record("a Web Dev settings save answers with its own signature, and with none when another user's handler landed on top of it",
           alone_signature == now and made == [True, 200] and mine["status"] == 200 and "signature" not in mine["json"],
           [alone_signature, now, made, mine])


@contextlib.contextmanager
def other_user(context):
    """Another session, logged in on its own (a second browser context). Yields `write(project, path, line)`,
    which appends `line` to a script's body through the IDE's own route and returns the HTTP status. Logged
    in before it is needed: logging in takes longer than the windows these checks write into."""
    other_context, other, other_session, _ = open_ide(context.browser, viewport=(1366, 640))

    def write(project, path, line):
        url = f"api/scripts/content/{up.quote(path, safe='')}?project={up.quote(project)}"
        # The body as the editor reads it (text/plain), with the ETag it was read at.
        text, etag = other.evaluate(
            """async (u) => { const r = await fetch(u, {credentials: 'include', headers: {Accept: 'text/plain'}});
                              return [await r.text(), r.headers.get('ETag')]; }""", SPA + url)
        return api(other, "POST", url, {"source": text.rstrip("\n") + "\n" + line + "\n"},
                   other_session["csrfToken"], {"If-Match": etag})["status"]
    try:
        yield write
    finally:
        other_context.close()


def audit_value(target_like, value_like):
    """The action values of script-ide-write rows on a matching target, polled: the profile writes in the background."""
    sql = ("SELECT coalesce(string_agg(action_value, ' ; '), '') FROM audit_events WHERE action = 'script-ide-write' "
           f"AND action_target LIKE '{target_like}' AND action_value LIKE '{value_like}'")
    return psql(sql)


def audit_checks(page, csrf, project):
    lib = "ignition/script-python/" + PKG
    q = up.quote(project)
    psql("DELETE FROM audit_events WHERE action = 'script-ide-write' AND (action_target LIKE '%shellflow%audit%' "
         "OR action_target LIKE '%shellflow%caller%')")
    write_script(page, csrf, project, f"{PKG}.audit_a", "a = 1\n")
    sig = api(page, "GET", f"api/scripts/content/{up.quote(lib + '/audit_a', safe='')}?project={q}")["etag"]
    renamed = api(page, "POST", f"api/scripts/rename?project={q}",
                  {"path": f"{lib}/audit_a", "newPath": f"{lib}/audit_b", "baseSignature": sig}, csrf, {"If-Match": sig})
    row = until(page, lambda: audit_value("%shellflow%audit_a%", "RENAME to %audit_b%"), 20)
    record("audit: a rename through the IDE reaches the audit table as script-ide-write 'RENAME to <new path>'",
           renamed["status"] == 200 and bool(row), [renamed["status"], row])

    delete_script(page, csrf, project, f"{PKG}.audit_b")
    row = until(page, lambda: audit_value("%shellflow%audit_b%", "DELETE"), 20)
    record("audit: a delete through the IDE reaches the audit table as script-ide-write DELETE", bool(row), row)

    # The named query this suite saved from the Query Browser and then disabled, both through the page above.
    row = until(page, lambda: audit_value(f"%{NQ}%", "%"), 20)
    record("audit: a named query write through the IDE reaches the audit table as script-ide-write",
           bool(row) and ("CREATE" in row or "MODIFY" in row), row)

    made = api(page, "POST", f"api/scripts/content/{up.quote(WEBDEV_AUDIT, safe='')}?project={q}",
               {"source": "def doGet(request, session):\n\treturn {'json': {}}"}, csrf)
    cfg_url = f"api/webdev/config/{up.quote(WEBDEV_AUDIT, safe='')}?project={q}"
    cfg = api(page, "GET", cfg_url)
    cfg_sig = (cfg["json"] or {}).get("signature") or (cfg["etag"] or "").strip('"')
    wrote = api(page, "POST", cfg_url, {"method": "doGet", "settings": {"enabled": True}, "baseSignature": cfg_sig},
                csrf, {"If-Match": cfg_sig})
    row = until(page, lambda: audit_value("%shellflow_audit%", "MODIFY config.json"), 20)
    record("audit: a Web Dev settings write through the IDE reaches the audit table as script-ide-write 'MODIFY config.json'",
           made["status"] == 200 and wrote["status"] == 200 and bool(row), [made["status"], wrote["status"], row])

    # Export one script as the Designer's zip, then import that zip back over it: the import's own write.
    imported = page.evaluate(
        """async ([exportUrl, importUrl, csrf]) => {
             const zip = await (await fetch(exportUrl, {credentials: 'include'})).blob();
             const r = await fetch(importUrl, {method: 'POST', credentials: 'include',
               headers: {'Content-Type': 'application/zip', 'X-CSRF-Token': csrf}, body: zip});
             return r.status;
           }""",
        [f"{SPA}api/scripts/export?project={q}&path={up.quote(lib + '/caller', safe='')}",
         f"{SPA}api/scripts/import?project={q}&path={up.quote(lib + '/caller', safe='')}", csrf])
    row = until(page, lambda: audit_value("%shellflow%caller%", "import %"), 20)
    record("audit: a resource zip import through the IDE reaches the audit table as script-ide-write 'import …'",
           imported == 200 and bool(row), [imported, row])


if __name__ == "__main__":
    sys.exit(main())
