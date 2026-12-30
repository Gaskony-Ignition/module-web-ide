"""
Re-take the README's screenshots against the version that is actually deployed.

F3 in `docs/PRODUCT-REVIEW.md`: the README's screenshots were dated 01/09 — before
the themes pass, the split view, the Web Dev tree, named queries and the error
ruler. The house README standard puts screenshots ahead of the feature list
precisely because they are read first, so a stale one is the most expensive
stale thing in the repo.

This exists so they are never stale by accident again: it is a script, it runs
against the live gateway, and it writes into `docs/images/` in place.

**Deliberately not a check.** It asserts nothing and fails nothing — a
screenshot's correctness is a human judgement, and a suite that compared PNGs
would fail on a font hint. Run it after a release deploy, then LOOK at the files.

Run, from the repo root, on the Docker rig (`python scripts/testing/run_live.py --keep deploy_gate` brings one
up with the module installed and writes config.local.json):

    SI_GATEWAY_CONFIG=$PWD/scripts/testing/config.local.json \\
      scripts/testing/.venv/bin/python scripts/testing/capture_readme_shots.py

It works in project `Template` (SI_EDIT_PROJECT to change it) at a laptop-size 1366x640 window, writes only
sample content (a `metallurgy` package, a `mill_shift_log` table in Postgres_Test, a few memory tags) and
removes all of it afterwards.
"""
import json
import os
import struct
import subprocess
import sys
import urllib.parse
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gateway_session import CONFIG, GATEWAY_URL, login          # noqa: E402
from playwright.sync_api import sync_playwright                 # noqa: E402
from wb_common import open_panel_tab                           # noqa: E402

SPA = CONFIG.get("spa_path", "/data/scriptide/")
PROJECT = os.environ.get("SI_EDIT_PROJECT", "Template")

HERE = os.path.dirname(os.path.abspath(__file__))
IMAGES = os.path.abspath(os.path.join(HERE, "..", "..", "docs", "images"))

SHOT_MODULE = "ignition/script-python/metallurgy/shift_totals"
TEST_MODULE = "ignition/script-python/metallurgy/test_totals"
# The package resource too — deleting the scripts inside leaves the folder, and
# an empty folder per run is exactly the debris these screenshots must not show.
FIXTURE_FOLDER = "ignition/script-python/metallurgy"
FIXTURES = (SHOT_MODULE, TEST_MODULE, FIXTURE_FOLDER)

# The Query Browser shot runs against a real configured datasource instead of
# the script fixtures above — a table already on the gateway, not one this
# script has to create and tear down.
QUERY_DATASOURCE = "Postgres_Test"
QUERY_TABLE = "mill_shift_log"
QUERY_SQL = "\n".join([
    "SELECT shift_date, shift, throughput_t, recovery_pct, grind_um",
    "FROM mill_shift_log",
    "ORDER BY shift_date DESC, shift",
    "LIMIT 20",
])
# Sample rows, made for the shot and dropped after it: the rig's database has no table worth showing.
QUERY_SETUP = [
    f"DROP TABLE IF EXISTS {QUERY_TABLE}",
    f"CREATE TABLE {QUERY_TABLE} (shift_date date, shift text, throughput_t numeric(8,1), "
    "recovery_pct numeric(5,2), grind_um integer)",
    f"INSERT INTO {QUERY_TABLE} SELECT d::date, s, round((4200 + 300 * sin(n) - k * 140)::numeric, 1), "
    "round((88 + 2 * cos(n) - k * 0.6)::numeric, 2), 150 + (n % 7) * 3 + k * 4 "
    "FROM generate_series(1, 14) AS n, LATERAL (SELECT date '2026-12-01' + n AS d) AS dd, "
    "unnest(ARRAY['Day', 'Night'], ARRAY[0, 1]) AS sk(s, k)",
]

# The fixture names are deliberately PLAUSIBLE rather than obviously ours. An
# earlier pass used `_si_shots`, and the Tests panel puts the module name on
# screen — so the README's own screenshots advertised a test fixture in two
# places. A screenshot is a claim about what the tool looks like in use.

# A body worth photographing: enough shape to look like real code, short enough
# that the whole thing is on screen at 1600x1000.
DEMO_SOURCE = "\n".join([
    "\"\"\"Shift totals for the concentrator, read straight off the tag provider.\"\"\"",
    "",
    "SHIFT_TAGS = [",
    "\t'[default]Mill/Throughput',",
    "\t'[default]Mill/Recovery',",
    "\t'[default]Mill/GrindSize',",
    "]",
    "",
    "def shiftTotals(shift):",
    "\t\"\"\"Return the shift's totals as a dict, keyed by the tag's leaf name.\"\"\"",
    "\tvalues = system.tag.readBlocking(SHIFT_TAGS)",
    "\ttotals = {}",
    "\tfor path, qv in zip(SHIFT_TAGS, values):",
    "\t\ttotals[path.split('/')[-1]] = qv.value",
    "\tlogger = system.util.getLogger('Concentrator')",
    "\tlogger.infof('Shift %s totals: %s', shift, totals)",
    "\treturn totals",
    "",
    "def recoveryLoss(before, after):",
    "\treturn round(before - after, 2)",
    "",
])

TEST_SOURCE = "\n".join([
    "from metallurgy.shift_totals import recoveryLoss",
    "",
    "def setUp():",
    "\tglobal ORDERS",
    "\tORDERS = [{'qty': 4, 'price': 25.0}, {'qty': 1, 'price': 9.5}]",
    "",
    "def test_recovery_loss_is_rounded():",
    "\tassert recoveryLoss(91.234, 88.1) == 3.13",
    "",
    "def test_order_total():",
    "\ttotal = sum(o['qty'] * o['price'] for o in ORDERS)",
    "\tassert total == 109.5",
    "",
    "def test_discount_applies_over_a_hundred():",
    "\ttotal = sum(o['qty'] * o['price'] for o in ORDERS)",
    "\tassert total * 0.9 == 98.0, 'expected the 10% discount to land on 98.55'",
    "",
])


def api(page, method, url, csrf="", body=None):
    return page.evaluate(
        """async ([spa, method, url, csrf, body]) => {
             const headers = {'Accept': 'application/json'};
             if (csrf) headers['X-CSRF-Token'] = csrf;
             if (body !== null) headers['Content-Type'] = 'application/json';
             const res = await fetch(spa + url, {
               method, credentials: 'include', headers,
               body: body === null ? undefined : JSON.stringify(body)});
             return {status: res.status, text: await res.text()};
           }""",
        [SPA, method, url, csrf, body])


def run_sql(page, csrf, sql):
    return api(page, "POST", "api/db-queries/run", csrf,
               {"runId": f"shots-{abs(hash(sql))}", "datasource": QUERY_DATASOURCE, "sql": sql})


def q(value):
    return urllib.parse.quote(str(value))


def entry_for(page, path):
    scripts = json.loads(api(page, "GET", f"api/scripts?project={q(PROJECT)}")["text"])
    return next((e for e in scripts.get("scripts", []) if e.get("path") == path), None)


def write(page, csrf, path, source):
    found = entry_for(page, path)
    return page.evaluate(
        """async ([spa, url, csrf, source, ifMatch]) => {
             const headers = {'Accept': 'application/json',
                              'Content-Type': 'application/json',
                              'X-CSRF-Token': csrf};
             if (ifMatch) headers['If-Match'] = ifMatch;
             const res = await fetch(spa + url, {method: 'POST', credentials: 'include',
               headers, body: JSON.stringify({source})});
             return res.status;
           }""",
        [SPA, f"api/scripts/content/{urllib.parse.quote(path, safe='')}?project={q(PROJECT)}",
         csrf, source, (found or {}).get("signature")])


def remove_fixtures(page, csrf):
    for path in FIXTURES:
        found = entry_for(page, path)
        if not found:
            continue
        page.evaluate(
            """async ([spa, url, csrf, ifMatch]) => {
                 await fetch(spa + url, {method: 'DELETE', credentials: 'include',
                   headers: {'X-CSRF-Token': csrf, 'If-Match': ifMatch}});
               }""",
            [SPA, f"api/scripts/content/{urllib.parse.quote(path, safe='')}?project={q(PROJECT)}",
             csrf, found.get("signature") or ""])


def expand_tree(page):
    for _ in range(6):
        shut = page.locator('.file-tree [aria-expanded="false"]')
        if shut.count() == 0:
            return
        for i in range(shut.count()):
            try:
                shut.nth(i).click(timeout=1500)
            except Exception:
                pass
        page.wait_for_timeout(250)


def open_row(page, label):
    expand_tree(page)
    row = page.locator(
        f'.file-tree .file-tree-item:has(.file-tree-name:text-is("{label}"))')
    if row.count() == 0:
        row = page.locator('.file-tree .file-tree-item').filter(has_text=label)
    if row.count() == 0:
        return False
    row.first.click()
    page.wait_for_timeout(2500)
    return True


def shot(page, name, cut_above=None, cut_below=0):
    """Write one screenshot, optionally cropped to end above a selector.

    `cut_below` trims a fixed number of pixels off the bottom; `cut_above` ends
    the shot where a selector begins. The latter exists for the Problems panel. Its second section is what the
    GATEWAY has logged, which on a lab rig is dozens of "no audit profile
    configured" warnings carrying sha256 hashes and old fixture names. That is a
    real feature and it is not what this picture is about, so the shot ends
    where that list begins rather than showing it as though it were the point.
    """
    path = os.path.join(IMAGES, name)
    clip = None
    if cut_below:
        size = page.viewport_size
        clip = {"x": 0, "y": 0, "width": size["width"],
                "height": size["height"] - cut_below}
    if cut_above:
        try:
            box = page.locator(cut_above).first.bounding_box()
            if box and box["y"] > 200:
                size = page.viewport_size
                clip = {"x": 0, "y": 0, "width": size["width"], "height": int(box["y"]) - 8}
        except Exception:
            clip = None
    page.screenshot(path=path, clip=clip)
    stamp(path)
    print(f"  wrote {os.path.relpath(path, os.getcwd())}")


# The commit the pictures were taken from, written into each PNG as a tEXt chunk. It records which build a
# picture shows, and it means a picture retaken from a later build is a change git can see even when not one
# pixel moved, so the README gate's dates follow the UI the picture was checked against.
SOURCE = "Web IDE README screenshot, capture_readme_shots.py, commit " + subprocess.run(
    ["git", "-C", HERE, "rev-parse", "--short=12", "HEAD"], capture_output=True, text=True).stdout.strip()


def stamp(path):
    with open(path, "rb") as f:
        data = f.read()
    body = b"Source\x00" + SOURCE.encode("latin-1")
    chunk = struct.pack(">I", len(body)) + b"tEXt" + body + struct.pack(">I", zlib.crc32(b"tEXt" + body))
    end_of_ihdr = 8 + 8 + 13 + 4    # signature, IHDR length and type, IHDR data, CRC
    with open(path, "wb") as f:
        f.write(data[:end_of_ihdr] + chunk + data[end_of_ihdr:])


TAG_FOLDER = "[default]WebIDE_Line1"
TAG_UDT = "[default]_types_/WebIDE_Motor"


def close_second_pane(page):
    """Close every tab in the right-hand pane, so the next shot has the whole
    editor area — the split shot leaves one open."""
    for _ in range(10):
        panes = page.locator(".workspace-pane")
        if panes.count() < 2:
            return
        closer = panes.nth(1).locator(".tab-close").first
        if not closer.count():
            return
        closer.click()
        page.wait_for_timeout(300)


def capture_tag_browser(page, csrf):
    """A small line of memory tags and one UDT instance, made for the shot and
    removed after it, so the picture shows every kind of node the tree draws."""
    def tag(name, data_type, value):
        return {"name": name, "tagType": "AtomicTag", "valueSource": "memory",
                "dataType": data_type, "value": value}

    for path in (TAG_FOLDER, TAG_UDT):
        api(page, "POST", "api/tags/delete", csrf, {"paths": [path]})
    api(page, "POST", "api/tags/create", csrf, {"basePath": "[default]_types_", "collision": "Overwrite",
        "json": json.dumps({"name": "WebIDE_Motor", "tagType": "UdtType",
                            "tags": [dict(tag("Speed", "Float8", 1450.5), engUnit="rpm", engHigh=3000,
                                     tooltip="Shaft speed", historyEnabled=True),
                                     tag("Running", "Boolean", True)]})})
    api(page, "POST", "api/tags/create", csrf, {"basePath": "[default]", "collision": "Overwrite",
        "json": json.dumps({"name": "WebIDE_Line1", "tagType": "Folder", "tags": [
            tag("Count", "Int4", 1287), tag("Mode", "String", "Auto"), tag("Rate", "Float8", 42.75),
            {"name": "Motor1", "tagType": "UdtInstance", "typeId": "WebIDE_Motor",
             "tags": [{"name": "Speed", "tagType": "AtomicTag", "engHigh": 1800}]}]})})
    try:
        close_second_pane(page)
        page.locator('.activity-item[aria-label="Tags"]').click()
        page.wait_for_selector("[role=tree]", timeout=20000)
        # A UDT member, so the form shows inherited values dimmed beside the
        # one the instance overrides.
        for path in ("[default]", TAG_FOLDER, TAG_FOLDER + "/Motor1"):
            page.locator(f'[role=treeitem][data-path="{path}"] .tag-tree-chevron').click()
            page.wait_for_timeout(1500)
        page.locator(f'[role=treeitem][data-path="{TAG_FOLDER}/Motor1/Speed"]').click()
        page.wait_for_selector(".tag-form", timeout=20000)
        page.wait_for_timeout(6000)  # one poll, so every value in the tree is drawn
        shot(page, "tag-editor.png")
    finally:
        for path in (TAG_FOLDER, TAG_UDT):
            api(page, "POST", "api/tags/delete", csrf, {"paths": [path]})


with sync_playwright() as p:
    browser = p.chromium.launch()
    # A laptop-size window, the size every screen here is made to work at first. All eight are
    # taken by this one script at this one size, so none reads as the odd one out.
    context = browser.new_context(viewport={"width": 1366, "height": 640},
                                  device_scale_factor=2)
    page = context.new_page()
    login(page)

    # ---------- the gateway's own navigation ----------
    page.goto(GATEWAY_URL + "/web/home", wait_until="load", timeout=30000)
    page.wait_for_timeout(4000)
    # A lab gateway runs on a two-hour trial, and an expired-trial banner across
    # the bottom of the page is not what this screenshot is about. Reset it if
    # the button is there; carry on if it is not, because a licensed gateway has
    # no button and that is the state we want anyway.
    try:
        reset = page.get_by_role("button", name="Reset Trial")
        if reset.count():
            reset.first.click()
            page.wait_for_timeout(3000)
            page.reload(wait_until="load", timeout=30000)
            page.wait_for_timeout(3000)
    except Exception as e:
        print(f"  (trial reset skipped: {e})")
    # The trial strip is pinned to the bottom of the gateway's own page. Even
    # reset it says "Trial Mode", which is a fact about this lab rig and not
    # about the module, so the shot stops above it.
    # At a laptop height the Web IDE entry is below the fold under the expanded Designer, Perspective and
    # Vision groups: fold those so the entry this picture is about is on screen.
    for group in ("Designer", "Perspective", "Vision"):
        try:
            page.locator("nav, aside, [class*=nav]").get_by_text(group, exact=True).first.click(timeout=3000)
            page.wait_for_timeout(400)
        except Exception as e:
            print(f"  (could not fold {group}: {e})")
    page.wait_for_timeout(1000)
    shot(page, "gateway-nav.png", cut_below=90)

    page.goto(GATEWAY_URL + SPA, wait_until="load", timeout=30000)
    page.wait_for_selector(".file-tree-header", timeout=20000)
    session = json.loads(page.evaluate(
        "async (spa) => JSON.stringify(await (await fetch(spa + 'api/auth/session',"
        " {credentials:'include'})).json())", SPA))
    csrf = session.get("csrfToken")

    page.select_option(".workspace-project select", PROJECT)
    page.wait_for_timeout(1500)
    write(page, csrf, SHOT_MODULE, DEMO_SOURCE)
    write(page, csrf, TEST_MODULE, TEST_SOURCE)
    page.reload(wait_until="load", timeout=30000)
    page.wait_for_selector(".file-tree-header", timeout=20000)
    page.select_option(".workspace-project select", PROJECT)
    page.wait_for_timeout(2000)

    # ---------- editing ----------
    open_row(page, "shift_totals")
    page.wait_for_timeout(2500)
    shot(page, "editor.png")

    # ---------- completions ----------
    # Typed where a person would: a second read in shiftTotals. The line sits high in the editor and the side bar
    # and outline are closed, so the list and its description open beside the code and cover neither the line
    # being typed nor each other.
    page.keyboard.press("Control+B")
    if page.locator(".outline-close").count():
        page.locator(".outline-close").first.click()
    # The tag list folded too, which lifts the line far enough for the whole description to end above the status bar.
    page.locator('.cm-foldGutter [title="Fold line"]').first.click()
    page.wait_for_timeout(300)
    line = page.locator(".cm-line", has_text="values = system.tag.readBlocking").first
    line.click()
    page.keyboard.press("End")
    page.keyboard.press("Enter")
    page.keyboard.type("limits = system.tag.read", delay=90)
    page.wait_for_selector(".cm-tooltip-autocomplete", timeout=10000)
    page.wait_for_timeout(1500)
    page.keyboard.press("ArrowDown")    # readBlocking, the one this script uses
    page.wait_for_timeout(1500)
    shot(page, "completion.png")
    page.keyboard.press("Escape")

    # ---------- a diagnostic ----------
    # Undo the completion typing FIRST, so the broken line is the only thing wrong in the file.
    for _ in range(30):
        page.keyboard.press("Control+Z")
    page.keyboard.press("Control+B")
    page.wait_for_timeout(1200)
    page.keyboard.press("Control+End")
    page.keyboard.type("\ndef gradeLoss(before after):\nreturn round(before - after, 3)", delay=55)    # the editor indents the second line itself
    # The squiggle, the gutter mark and the ruler entry all arrive on the server's answer, not on the keystroke.
    page.wait_for_timeout(4500)
    # And the Problems panel, because a squiggle is a few pixels wide in a README thumbnail while a row of text is
    # readable. The panel takes the bottom of the editor, so the broken line is brought back into view after it opens.
    open_panel_tab(page, "Problems")
    page.wait_for_timeout(1500)
    page.locator(".cm-content").first.click()
    page.keyboard.press("Control+End")
    page.wait_for_timeout(500)
    # The gateway events folded, so the script being edited shows in the tree above the cut.
    page.locator(".file-tree").get_by_text("Gateway Events", exact=True).click()
    # From a whole line, not a sliver of one: the panel's divider is dragged up by the part of a line that shows at
    # the top of the editor, and the script scrolled to its end again.
    to_end = "e => { e.scrollTop = e.scrollHeight; }"
    page.locator(".cm-scroller").first.evaluate(to_end)
    page.wait_for_timeout(500)
    sliver = page.locator(".cm-scroller").first.evaluate("""e => {
        const top = e.getBoundingClientRect().top;
        const cut = [...e.querySelectorAll('.cm-line')].map(l => l.getBoundingClientRect())
            .find(r => r.top < top - 0.5 && r.bottom > top + 0.5);
        return cut ? Math.ceil(cut.bottom - top) : 0;
    }""")
    if sliver:
        divider = page.get_by_role("separator", name="Resize the panel").bounding_box()
        x, y = divider["x"] + divider["width"] / 2, divider["y"] + divider["height"] / 2
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x, y - sliver, steps=3)
        page.mouse.up()
        page.mouse.move(x, 5)
        page.wait_for_timeout(300)
        page.locator(".cm-scroller").first.evaluate(to_end)
    page.wait_for_timeout(1500)
    shot(page, "diagnostic.png", cut_above=".problems-runtime")
    page.locator(".file-tree").get_by_text("Gateway Events", exact=True).click()

    # Drop the deliberate breakage rather than leaving it in the buffer: the
    # next shot is of a working editor.
    for _ in range(40):
        page.keyboard.press("Control+Z")
    page.wait_for_timeout(1500)

    # ---------- the Tests panel ----------
    open_panel_tab(page, "Tests")
    page.wait_for_selector(".tests-panel", timeout=20000)
    # The panel at full height, so the failed test's message fits on a laptop screen.
    page.get_by_role("button", name="Maximise panel").click()
    page.wait_for_timeout(3000)
    if page.locator(".tests-panel-run").count():
        page.locator(".tests-panel-run").click()
        try:
            page.wait_for_selector(".tests-panel-tally", timeout=120000)
        except Exception:
            pass
        page.wait_for_timeout(1500)
        toggle = page.locator(".tests-row-toggle").first
        if toggle.count():
            toggle.click()
            page.wait_for_timeout(800)
    shot(page, "tests.png")
    page.get_by_role("button", name="Restore panel size").click()

    # ---------- two scripts side by side ----------
    # The split is the answer to "I want to see two of these at once", and until
    # 1.18.0 the README had no picture of it — the compare view's shot occupied
    # the slot instead. A fresh page, so the two panes hold exactly the two
    # scripts being shown and not whatever the earlier shots left open.
    page.reload(wait_until="load", timeout=30000)
    page.wait_for_selector(".file-tree-header", timeout=20000)
    page.select_option(".workspace-project select", PROJECT)
    page.wait_for_timeout(2000)
    open_row(page, "shift_totals")
    open_row(page, "test_totals")
    # The outline closed, so both panes get the width a laptop has.
    if page.locator(".outline-close").count():
        page.locator(".outline-close").first.click()
    page.locator(".tab-strip-action").first.click()
    page.wait_for_timeout(2500)
    shot(page, "split.png")

    # ---------- the Database Query Browser ----------
    # Against a real configured datasource, not the script fixtures above: the
    # Query Browser runs ad hoc SQL over whatever JDBC connection the gateway
    # has, so this shot means nothing without real rows on the other end.
    # It opens as an editor tab, so the schema tree, the SQL and the result grid
    # already have the full height.
    close_second_pane(page)
    for sql in QUERY_SETUP:
        run_sql(page, csrf, sql)
    page.locator('.activity-item[aria-label="Query"]').click()
    page.wait_for_selector(".qb-toolbar", timeout=20000)
    page.wait_for_timeout(500)
    page.select_option(".qb-toolbar select", QUERY_DATASOURCE)
    page.wait_for_selector(f'.qb-table-name:text-is("{QUERY_TABLE}")', timeout=15000)
    table_row = page.locator(f'.qb-node:has(.qb-table-name:text-is("{QUERY_TABLE}"))')
    table_row.locator(".qb-disclosure").click()
    page.wait_for_timeout(1500)
    qb_editor = page.locator(".qb-editor .cm-content")
    qb_editor.click()
    page.keyboard.press("Control+A")
    page.keyboard.type(QUERY_SQL, delay=15)
    page.wait_for_timeout(300)
    page.locator(".qb-toolbar button.primary").click()
    page.wait_for_selector(".qb-table", timeout=20000)
    page.wait_for_timeout(1000)
    shot(page, "query-browser.png")

    # ---------- the Tag Browser ----------
    capture_tag_browser(page, csrf)

    # ---------- clean up ----------
    page.reload(wait_until="load", timeout=30000)
    page.wait_for_selector(".file-tree-header", timeout=20000)
    page.select_option(".workspace-project select", PROJECT)
    page.wait_for_timeout(1500)
    remove_fixtures(page, csrf)
    run_sql(page, csrf, f"DROP TABLE IF EXISTS {QUERY_TABLE}")
    left = [f for f in FIXTURES if entry_for(page, f)]
    print(f"  cleanup: {', '.join(left) if left else 'every fixture removed'}")
    browser.close()

print("\nScreenshots written. LOOK at them before committing — this script "
      "asserts nothing.")
