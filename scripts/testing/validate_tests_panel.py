#!/usr/bin/env python3
"""Live acceptance for the Tests panel and the scriptide Jython test framework.

A real test module is written into a project on the gateway, then the real Tests panel is used:
Run all, Run one test, Why. The framework's behaviour is read from what the gateway's runner
returned for POST /api/tests/run (captured off the page's own request) and from the rows the
panel drew from it: each decorator, each assertion and each mock has a case that must pass
and a case that must fail with the framework's own message.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from run_suite_common import (  # noqa: E402
    api, delete_script, finish, first_mutable_project, gateway_exec, open_ide, psql, record,
    sync_playwright, until, write_script,
)

MODULE = "e2e_run.test_framework"
TAG = "ZZ_e2e_run_tag"
ROW = "E2E-RUN-ROW"

FIXTURE = '''from scriptide import (test, skip, cases, timeout, beforeAll, afterAll, beforeEach, afterEach,
\tassertEquals, assertNotEquals, assertTrue, assertFalse, assertNone, assertNotNone, assertIn,
\tassertNotIn, assertAlmostEquals, assertRaises, assertTagValue, assertDbRowCount, mockTags, mockQuery)
import time

READY = []
CUR = []

@beforeAll
def setup_all():
\tREADY.append('all')

@afterAll
def teardown_all():
\tprint 'AFTERALL-RAN'

@beforeEach
def each_before():
\tCUR.append('be')

@afterEach
def each_after():
\tprint 'AFTEREACH-RAN'
\tdel CUR[:]

def test_pass_hooks():
\tassertEquals(READY, ['all'])
\tassertEquals(CUR, ['be'])

def test_pass_hooks_again():
\tassertEquals(READY, ['all'])
\tassertEquals(CUR, ['be'])

def test_pass_assertions():
\tassertEquals(1 + 1, 2)
\tassertNotEquals(1, 2)
\tassertTrue(1)
\tassertFalse(0)
\tassertNone(None)
\tassertNotNone(0)
\tassertIn('a', 'abc')
\tassertNotIn('z', 'abc')
\tassertAlmostEquals(1.0004, 1.0, 3)

def test_pass_raises_both_forms():
\twith assertRaises(ValueError) as raised:
\t\tint('nope')
\tassertIn('nope', str(raised.exception))
\tcaught = assertRaises(KeyError, lambda: {}['k'])
\tassertNotNone(caught)

@test
def check_decorated():
\tpass

@skip('why skipped')
def test_skipped():
\traise AssertionError('must not run')

@cases((2, 3, 5), (1, 1, 3))
def test_adds(a, b, expected):
\tassertEquals(a + b, expected)

@timeout(0.05)
def test_over_budget():
\ttime.sleep(0.4)

@timeout(30)
def test_within_budget():
\tpass

def test_fail_equals():
\tassertEquals(1 + 1, 3)

def test_fail_not_equals():
\tassertNotEquals(5, 5)

def test_fail_true():
\tassertTrue(0)

def test_fail_false():
\tassertFalse(1)

def test_fail_none():
\tassertNone(1)

def test_fail_not_none():
\tassertNotNone(None)

def test_fail_in():
\tassertIn('z', 'abc')

def test_fail_not_in():
\tassertNotIn('a', 'abc')

def test_fail_almost():
\tassertAlmostEquals(1.1, 1.0, 3)

def test_fail_raises_nothing():
\twith assertRaises(ValueError):
\t\tpass

def test_fail_custom_message():
\tassertEquals(1, 2, 'custom words')

def test_error_not_assertion():
\tint('x')

def test_mock_tags():
\twith mockTags({'[default]e2e/Level': 8.2}) as tags:
\t\tlevel = system.tag.readBlocking(['[default]e2e/Level'])[0].value
\t\tsystem.tag.writeBlocking(['[default]e2e/Cmd'], [5])
\tassertEquals(level, 8.2)
\tassertEquals(tags.writes, [('[default]e2e/Cmd', 5)])

def test_mock_tags_assert_tag_value():
\twith mockTags({'[default]e2e/T': 3}):
\t\tassertTagValue('[default]e2e/T', 3)

def test_fail_tag_value():
\twith mockTags({'[default]e2e/T': 3}):
\t\tassertTagValue('[default]e2e/T', 4)

def test_fail_mock_tags_unmocked_read():
\twith mockTags({}):
\t\tsystem.tag.readBlocking(['[default]e2e/Nope'])

def test_mock_query():
\twith mockQuery({'FROM orders': [[1, 'a'], [2, 'b']]}) as db:
\t\trows = system.db.runQuery('SELECT * FROM orders')
\t\tassertDbRowCount('SELECT * FROM orders', 2)
\tassertEquals(rows[1][1], 'b')
\tassertEquals(len(db.queries), 2)

def test_fail_db_rowcount_mocked():
\twith mockQuery({'FROM orders': [[1], [2]]}):
\t\tassertDbRowCount('SELECT * FROM orders', 5)

def test_fail_mock_query_unanswered():
\twith mockQuery({'FROM orders': [[1]]}):
\t\tsystem.db.runQuery('SELECT * FROM other')

def test_real_tag_value():
\tpath = '[default]%s'
\tsystem.tag.configure('[default]', [{'name': '%s', 'tagType': 'AtomicTag', 'valueSource': 'memory', 'dataType': 'Int4', 'value': 7}], 'o')
\tdeadline = time.time() + 15
\twhile time.time() < deadline:
\t\tread = system.tag.readBlocking([path])[0]
\t\tif read.value == 7 and read.quality.isGood():
\t\t\tbreak
\t\ttime.sleep(0.25)
\tassertTagValue(path, 7)

def test_real_db_rowcount():
\tsystem.db.runUpdateQuery("INSERT INTO oi_customer (customer_code, customer_name) VALUES ('%s', 'run suite')", 'Postgres_Test')
\tassertDbRowCount("SELECT * FROM oi_customer WHERE customer_code = '%s'", 1, 'Postgres_Test')
''' % (TAG, TAG, ROW, ROW)

EXPECT = {
    "test_pass_hooks": ("pass", ""),
    "test_pass_hooks_again": ("pass", ""),
    "test_pass_assertions": ("pass", ""),
    "test_pass_raises_both_forms": ("pass", ""),
    "check_decorated": ("pass", ""),
    "test_skipped": ("skip", "why skipped"),
    "test_adds[0]": ("pass", ""),
    "test_adds[1]": ("fail", "expected 3, got 2"),
    "test_over_budget": ("fail", "over its 0.05 s budget"),
    "test_within_budget": ("pass", ""),
    "test_fail_equals": ("fail", "expected 3, got 2"),
    "test_fail_not_equals": ("fail", "expected something other than 5"),
    "test_fail_true": ("fail", "expected a true value, got 0"),
    "test_fail_false": ("fail", "expected a false value, got 1"),
    "test_fail_none": ("fail", "expected None, got 1"),
    "test_fail_not_none": ("fail", "expected something other than None"),
    "test_fail_in": ("fail", "'z' is not in 'abc'"),
    "test_fail_not_in": ("fail", "'a' is in 'abc', and should not be"),
    "test_fail_almost": ("fail", "expected 1.0, got 1.1 (to 3 decimal places)"),
    "test_fail_raises_nothing": ("fail", "expected ValueError, and nothing was raised"),
    "test_fail_custom_message": ("fail", "custom words"),
    "test_error_not_assertion": ("error", "ValueError"),
    "test_mock_tags": ("pass", ""),
    "test_mock_tags_assert_tag_value": ("pass", ""),
    "test_fail_tag_value": ("fail", "is 3, expected 4"),
    "test_fail_mock_tags_unmocked_read": ("fail", "mockTags has no value for [default]e2e/Nope"),
    "test_mock_query": ("pass", ""),
    "test_fail_db_rowcount_mocked": ("fail", "the query returned 2 row(s), expected 5"),
    "test_fail_mock_query_unanswered": ("fail", "mockQuery has no answer"),
    "test_real_tag_value": ("pass", ""),
    "test_real_db_rowcount": ("pass", ""),
}

page = None
listings = []
runs = []   # (request ids, response json)


def on_response(resp):
    path = resp.url.split("?")[0]
    try:
        if path.endswith("/api/tests") and resp.request.method == "GET":
            listings.append(resp.json())
        elif path.endswith("/api/tests/run"):
            runs.append((json.loads(resp.request.post_data or "{}").get("ids"), resp.status, resp.json()))
    except Exception:  # noqa: BLE001
        pass


def tests_panel():
    return page.locator(".tests-panel")


def cleanup(project, csrf):
    delete_script(page, csrf, project, MODULE)
    gateway_exec(page, project, csrf,
                 f"system.tag.deleteTags(['[default]{TAG}'])")
    psql(f"DELETE FROM oi_customer WHERE customer_code = '{ROW}'")


def main():
    global page
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, session, frames = open_ide(browser, viewport=(1400, 1000))
        csrf = session["csrfToken"]
        project = first_mutable_project(page)
        print(f"Tests panel checks against project '{project}'")
        page.on("response", on_response)
        cleanup(project, csrf)
        write_script(page, csrf, project, MODULE, FIXTURE)
        page.wait_for_timeout(6000)  # the library rebuild is asynchronous
        try:
            page.reload(wait_until="load")
            page.wait_for_selector(".activity-bar", timeout=20000)
            checks(project, csrf)
        finally:
            cleanup(project, csrf)
            browser.close()
    return finish()


def checks(project, csrf):
    # ---- Activity bar: Tests opens the Tests tab of the bottom panel
    tests_btn = page.locator('.activity-item[aria-label="Tests"]')
    before = tests_btn.get_attribute("aria-pressed")
    tests_btn.click()
    until(page, lambda: tests_panel().count() == 1 and listings, 20)
    record("Activity bar: Tests shows the Tests panel and marks the button pressed",
           before == "false" and tests_btn.get_attribute("aria-pressed") == "true"
           and page.locator('.panel-tab.is-active', has_text="Tests").count() == 1
           and page.locator('.activity-item[aria-label="Terminal"]').get_attribute("aria-pressed") == "false", before)

    # ---- GET /api/tests: discovery
    until(page, lambda: tests_panel().locator(".tests-module").count() >= 1, 15)
    listing = listings[-1]
    mod = next((m for m in listing["modules"] if m["module"] == MODULE), None)
    by_function = {t["function"]: t for t in (mod or {"tests": []})["tests"]}
    record("GET /api/tests discovers the module (last name starts with test) with every test and the hooks it has",
           mod and listing["project"] == project and listing["total"] >= len(EXPECT) - 1
           and mod["hasBeforeAll"] and mod["hasAfterAll"] and mod["hasBeforeEach"] and mod["hasAfterEach"],
           mod and {k: v for k, v in mod.items() if k != "tests"})
    record("...a @test function not named test_* is discovered and flagged decorated; @skip is flagged skipped",
           by_function.get("check_decorated", {}).get("decorated") is True
           and by_function.get("test_skipped", {}).get("skipped") is True
           and by_function.get("test_fail_equals", {}).get("decorated") is False, list(by_function)[:5])
    tags = tests_panel().locator(".tests-module-tag").all_inner_texts()
    record("...and the panel lists them: count in the bar and a tag per hook on the module header",
           f'{listing["total"]} tests' in tests_panel().locator(".tests-panel-count").inner_text()
           and set(tags) == {"beforeAll", "beforeEach", "afterEach", "afterAll"}, tags)
    record("...the skipped test shows its skip tag before any run",
           tests_panel().locator(".tests-row", has_text="test_skipped").locator(".tests-row-tag").count() == 1)

    # ---- Run all
    before_runs = len(runs)
    tests_panel().get_by_role("button", name="Run all").click()
    until(page, lambda: len(runs) == before_runs + 1 and tests_panel().locator(".tests-panel-tally").count() == 1, 90)
    ids, status, body = runs[-1] if len(runs) > before_runs else (None, None, {"results": []})
    results = {r["id"].split(".")[-1] if "[" not in r["id"] else r["id"].split(".")[-1]: r for r in body["results"]
               if r["module"] == MODULE}
    record("Run all posts an empty id list and the gateway runs every test of the module",
           ids == [] and status == 200 and set(results) == set(EXPECT), (ids, status, sorted(set(EXPECT) ^ set(results))))
    for name, (want, msg) in EXPECT.items():
        got = results.get(name, {})
        record(f"framework: {name} -> {want}" + (f" ({msg})" if msg else ""),
               got.get("status") == want and msg in (got.get("message") or ""),
               {k: got.get(k) for k in ("status", "message")})
    outputs = [r["output"] for r in body["results"] if r["module"] == MODULE]
    record("framework: beforeAll ran once, afterAll ran once (its output lands on the last test)",
           sum(o.count("AFTERALL-RAN") for o in outputs) == 1 and [r["id"] for r in body["results"] if "AFTERALL-RAN" in r["output"]] == [body["results"][-1]["id"]],
           ([(r["id"], r["output"]) for r in body["results"] if "AFTERALL" in r["output"]], body["results"][-1]["id"]))
    failing_equals = results.get("test_fail_equals", {})
    record("framework: afterEach still runs after a failing test", "AFTEREACH-RAN" in failing_equals.get("output", ""),
           failing_equals.get("output"))
    record("framework: a skipped test's body never runs",
           results.get("test_skipped", {}).get("output", "") == "" and results["test_skipped"]["traceback"] == "")
    record("framework: error is told apart from fail (ValueError traceback, not an assertion)",
           "ValueError" in results["test_error_not_assertion"]["traceback"], results["test_error_not_assertion"]["traceback"][-200:])

    # what the panel drew from that response
    n = {s: sum(1 for v in body["results"] if v["status"] == s) for s in ("pass", "fail", "error", "skip")}
    tally = tests_panel().locator(".tests-panel-tally").inner_text()
    record("Run all: the tally is the gateway's own count of passed, failed, errored and skipped",
           f"{n['pass']} passed" in tally and f"{n['fail']} failed" in tally and f"{n['error']} errored" in tally
           and f"{n['skip']} skipped" in tally, (tally, n))
    row = lambda fn: tests_panel().locator(".tests-row", has=page.locator(f'button.tests-row-name[title="{MODULE}.{fn}"]'))  # noqa: E731
    record("Run all: each row carries its own result class (pass, fail, error, skip)",
           "is-pass" in row("test_pass_assertions").get_attribute("class")
           and "is-fail" in row("test_fail_equals").get_attribute("class")
           and "is-error" in row("test_error_not_assertion").get_attribute("class")
           and "is-skip" in row("test_skipped").get_attribute("class"))

    # ---- Why
    why = row("test_fail_equals").locator("button.tests-row-toggle")
    record("a passing test has no Why; a failing one does", row("test_pass_assertions").locator("button.tests-row-toggle").count() == 0
           and why.inner_text() == "Why" and tests_panel().locator(".tests-row-detail").count() == 0)
    why.click()
    detail = row("test_fail_equals").locator("xpath=..").locator(".tests-row-detail")
    detail_text = detail.inner_text()
    record("Why opens the gateway's message, traceback and output for that failure",
           "expected 3, got 2" in detail_text and "AssertionError" in detail.locator(".tests-row-trace").inner_text()
           and "AFTEREACH-RAN" in detail_text and why.inner_text() == "Hide", detail_text[:300])
    why.click()
    record("Hide closes the detail again", tests_panel().locator(".tests-row-detail").count() == 0)
    row("test_error_not_assertion").locator("button.tests-row-toggle").click()
    record("Why on an errored test shows the exception, not an assertion message",
           "ValueError" in row("test_error_not_assertion").locator("xpath=..").locator(".tests-row-detail").inner_text())

    # ---- Run one test
    before_runs = len(runs)
    one_id = f"{MODULE}.test_pass_hooks"
    page.get_by_role("button", name=f"Run {one_id}", exact=True).click()
    until(page, lambda: len(runs) == before_runs + 1 and not tests_panel().get_by_role("button", name="Running…").count(), 60)
    ids, status, body = runs[-1]
    record("Run one test posts just that test's id and the gateway answers with only that result",
           ids == [one_id] and status == 200 and [r["id"] for r in body["results"]] == [one_id]
           and body["results"][0]["status"] == "pass" and body["passed"] == 1 and body["requested"] == 1, (ids, body))
    record("...the output shows one pass, nothing failed, and the other rows lost their old result",
           "1 passed" in tests_panel().locator(".tests-panel-tally").inner_text()
           and "failed" not in tests_panel().locator(".tests-panel-tally").inner_text()
           and "is-fail" not in (row("test_fail_equals").get_attribute("class") or ""))
    record("...a single-test run still runs its beforeAll and afterAll hooks around it",
           "AFTERALL-RAN" in body["results"][0]["output"] and "AFTEREACH-RAN" in body["results"][0]["output"],
           body["results"][0]["output"])

    # ---- Run one test on a failing one: the panel reports it failed with its message
    before_runs = len(runs)
    page.get_by_role("button", name=f"Run {MODULE}.test_fail_in", exact=True).click()
    until(page, lambda: len(runs) == before_runs + 1, 60)
    page.wait_for_timeout(300)
    row("test_fail_in").locator("button.tests-row-toggle").click()
    record("Run one on a failing test: the row is failed and Why gives the framework's message",
           runs[-1][2]["failed"] == 1 and "is-fail" in row("test_fail_in").get_attribute("class")
           and "'z' is not in 'abc'" in row("test_fail_in").locator("xpath=..").locator(".tests-row-detail").inner_text())

    # ---- real effects of the real-tag and real-db tests, read independently of the framework
    tag_value = gateway_exec(page, project, csrf, f"print system.tag.readBlocking(['[default]{TAG}'])[0].value").strip()
    record("assertTagValue on a real tag: the memory tag the test made really holds 7 on the gateway", tag_value == "7", tag_value)
    rows_in_db = psql(f"SELECT count(*) FROM oi_customer WHERE customer_code = '{ROW}'")
    record("assertDbRowCount on a real query: the row the test inserted is really in Postgres", rows_in_db == "1", rows_in_db)


if __name__ == "__main__":
    sys.exit(main())
