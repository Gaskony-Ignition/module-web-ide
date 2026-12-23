#!/usr/bin/env python3
"""Live validation of the two Query Browser rows only MySQL has: a ';'-separated batch, and an uncommitted
START TRANSACTION; UPDATE that must be rolled back before the connection goes back to the pool.

MySQL accepts a batch only with allowMultiQueries=true on the connect URL, so both run on MySQL_QB_Multi; the
same batch on MySQL_QB_Test (same database, no property) is the contrast that shows the property is what
counts. docker_rig.py makes both datasources on a throwaway MySQL. Each run goes through the route the Query
Browser's Run button posts to, as the signed-in admin, and the database itself is asked what happened.

Creates the table it drops (`scriptide_qbm_<token>`), and drops leftovers of its own first.

Usage:
    SI_GATEWAY_CONFIG=$PWD/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright \
      .venv/bin/python validate_query_browser_mysql.py
"""
import json
import secrets
import sys
import time

from run_suite_common import api, finish, open_ide, record, sync_playwright

PLAIN = "MySQL_QB_Test"
MULTI = "MySQL_QB_Multi"
PREFIX = "scriptide_qbm_"
TABLE = f"{PREFIX}{secrets.token_hex(4)}"


def run_sql(page, csrf, datasource, sql):
    body = {"runId": f"qbm-{time.time_ns()}", "datasource": datasource, "sql": sql}
    return api(page, "POST", "api/db-queries/run", body, csrf)["json"] or {}


def first_rows(result):
    return ((result.get("results") or [{}])[0]).get("rows") or []


def clear(page, csrf):
    left = run_sql(page, csrf, PLAIN, "SELECT table_name FROM information_schema.tables "
                                      f"WHERE table_schema = DATABASE() AND table_name LIKE '{PREFIX}%'")
    for row in first_rows(left):
        run_sql(page, csrf, PLAIN, f"DROP TABLE IF EXISTS {row[0]}")


def checks(page, csrf):
    made = run_sql(page, csrf, PLAIN, f"CREATE TABLE {TABLE} (id INT PRIMARY KEY, note VARCHAR(40))")
    seeded = run_sql(page, csrf, PLAIN, f"INSERT INTO {TABLE} VALUES (1, 'before'), (2, 'before')")
    if not (made.get("ok") and seeded.get("ok")):
        record("fixture: the scratch table is created on MySQL", False, json.dumps([made, seeded])[:300])
        return

    batch = f"SELECT id FROM {TABLE} ORDER BY id; UPDATE {TABLE} SET note = 'batch' WHERE id = 2"
    plain = run_sql(page, csrf, PLAIN, batch)
    multi = run_sql(page, csrf, MULTI, batch)
    results = multi.get("results") or []
    note = first_rows(run_sql(page, csrf, PLAIN, f"SELECT note FROM {TABLE} WHERE id = 2"))
    record("MySQL: with allowMultiQueries=true a ';'-separated batch runs both statements, SELECT then UPDATE, where the same batch without it is one SQL error",  # noqa: E501 - one literal, read by check_inventory.py
           plain.get("ok") is False and multi.get("ok") is True and len(results) == 2
           and "rows" in results[0] and results[1].get("affected") == 1 and note == [["batch"]],
           json.dumps({"without": plain.get("error"), "with": results, "row 2": note})[:400])

    # The row reads unchanged from another connection whether or not the transaction was rolled back (it is not
    # committed either way), so the server is asked too: no transaction holding a modified row may be left open on
    # the pooled connection. Only PostgreSQL also reports the rollback (rollBackIfOpen's Javadoc); MySQL's driver
    # gives no sign, so the report is not asserted here.
    opened = run_sql(page, csrf, MULTI, f"START TRANSACTION; UPDATE {TABLE} SET note = 'should-be-rolled-back' WHERE id = 1")
    after = first_rows(run_sql(page, csrf, PLAIN, f"SELECT note FROM {TABLE} WHERE id = 1"))
    left_open = first_rows(run_sql(page, csrf, PLAIN,
                                   "SELECT count(*) FROM information_schema.innodb_trx WHERE trx_rows_modified > 0"))
    record("MySQL: an uncommitted START TRANSACTION; UPDATE completes and is rolled back: the row is unchanged and no transaction is left open on the server",  # noqa: E501 - one literal, read by check_inventory.py
           opened.get("ok") is True and after == [["before"]] and left_open in ([[0]], [["0"]]),
           json.dumps({"run": {k: opened.get(k) for k in ("ok", "rolledBackTransaction", "error")},
                       "row 1": after, "open transactions with changes": left_open})[:400])


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context, page, session, _frames = open_ide(browser, viewport=(1366, 640))
        csrf = session["csrfToken"]
        try:
            clear(page, csrf)
            checks(page, csrf)
        finally:
            clear(page, csrf)
            browser.close()
    return finish()


if __name__ == "__main__":
    sys.exit(main())
