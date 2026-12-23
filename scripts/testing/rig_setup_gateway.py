"""Gateway-side half of rig_setup.sh: what the live suites assume about the gateway.

Run by rig_setup.sh against a fresh rig gateway, with SI_GATEWAY_CONFIG pointing at a
config that still holds the rig's own admin login. It:

  1. adds the datasources Postgres_Test (to the throwaway Postgres) and Postgres_Faulted
     (an address that never answers, so the "faulted datasource" check has one to find);
  2. creates the internal user source `temp` with an Administrator role and an `admin`
     user in it, and points identity provider `default` at it, because validate_query_browser
     creates and deletes users in a source named `temp` and logs in through it;
  3. adds a database audit profile `rig_audit` (on Postgres_Test) as the gateway's audit profile;
  4. writes the new admin password back into the config file;
  5. when QB_MYSQL_HOST is set (docker_rig.py sets it), adds MySQL_QB_Test and MySQL_QB_Multi to that MySQL,
     the second with allowMultiQueries=true on its connect URL, for validate_query_browser_mysql.py.

The Postgres password comes in as QB_PG_PASSWORD, never as an argument or a printed value.
"""

import json
import os
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from playwright.sync_api import sync_playwright  # noqa: E402

import gateway_session as g  # noqa: E402
import validate_query_browser as q  # noqa: E402

CONFIG_FILE = Path(os.environ["SI_GATEWAY_CONFIG"])
PG_HOST = os.environ["QB_PG_HOST"]
PG_PASSWORD = os.environ["QB_PG_PASSWORD"]
PG_USER = os.environ.get("QB_PG_USER", "qb")
PG_DB = os.environ.get("QB_PG_DB", "qbtest")
MY_HOST = os.environ.get("QB_MYSQL_HOST")
MY_PASSWORD = os.environ.get("QB_MYSQL_PASSWORD", "")
PROJECT = "Template"


def run_script(page, source):
    """Run Jython in the Web IDE's own console, which is also a check that it works."""
    csrf = g.assert_authenticated(page)["csrfToken"]
    out = page.evaluate(
        """async ([src, csrf, project]) => new Promise(res => {
          const ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/system/scriptide');
          let out = ''; const t = setTimeout(() => res({ok: false, why: 'timeout ' + out}), 40000);
          ws.onopen = () => ws.send(JSON.stringify({ch: 'exec', msg: {action: 'run', project, csrfToken: csrf, source: src}}));
          ws.onmessage = e => { const f = JSON.parse(e.data); if (f.ch !== 'exec') return; const m = f.msg || {};
            if (m.error) { clearTimeout(t); res({ok: false, why: JSON.stringify(m.error).slice(-400)}); }
            if (m.event === 'output') out += (m.text || '');
            if (m.event === 'finished') { clearTimeout(t); res({ok: !!m.ok, why: out}); } };
        })""",
        [source, csrf, PROJECT],
    )
    if not out["ok"]:
        sys.exit("rig_setup_gateway: script failed: " + str(out["why"]).replace(PG_PASSWORD, "***"))
    return out["why"]


def add_datasources(page):
    run_script(page, (
        "system.db.addDatasource(jdbcDriver='PostgreSQL', name='Postgres_Test', description='rig throwaway', "
        "connectUrl='jdbc:postgresql://%s:5432/%s', username=%r, password=%r, validationQuery='SELECT 1')\n"
        "system.db.addDatasource(jdbcDriver='PostgreSQL', name='Postgres_Faulted', description='rig: deliberately unreachable', "
        "connectUrl='jdbc:postgresql://%s:1/none', username='x', password='x', validationQuery='SELECT 1')\n"
    ) % (PG_HOST, PG_DB, PG_USER, PG_PASSWORD, PG_HOST))
    # A datasource that was just added reads "Reconnecting" for a few seconds; wait for it to settle
    # rather than failing a good rig on a race.
    for _ in range(12):
        status = run_script(page, "print(sorted((r['Name'], r['Status']) for r in system.db.getConnections()))\n"
                                  "try:\n    print(system.db.runScalarQuery('SELECT count(*) FROM oi_customer', 'Postgres_Test'))\n"
                                  "except:\n    print('not yet')\n")
        if "Postgres_Test', u'Valid'" in status and "Postgres_Faulted', u'Faulted'" in status:
            return
        page.wait_for_timeout(5000)
    sys.exit("rig_setup_gateway: datasource states not as expected: " + status)


def add_audit_profile(page):
    """A database audit profile on Postgres_Test, set as the gateway's, so a live check can read the
    module's `script-ide-write` rows back from the table the platform keeps them in."""
    page.goto(g.GATEWAY_URL + "/app/platform/security/audit-profiles", wait_until="load")
    page.wait_for_timeout(2000)
    page.get_by_role("button", name="Create Audit Profile").first.click()
    page.wait_for_timeout(1000)
    page.locator("input[type=radio][value=database]").check()
    page.get_by_role("button", name="Next").click()
    page.wait_for_timeout(1200)
    page.fill("#name-input", "rig_audit")
    page.locator("#database-name-input").click()
    page.get_by_role("option", name="Postgres_Test", exact=True).click()
    page.get_by_role("button", name="Create Audit Profile").last.click()
    page.wait_for_timeout(2500)
    page.goto(g.GATEWAY_URL + "/app/platform/security/settings", wait_until="load")
    page.wait_for_timeout(2500)
    page.locator("#gateway-audit-profile-input").click()
    page.get_by_role("option", name="rig_audit", exact=True).click()
    page.get_by_role("button", name="Save Changes").click()
    page.wait_for_timeout(2500)


def create_temp_source(page):
    page.goto(g.GATEWAY_URL + "/app/platform/security/user-sources", wait_until="load")
    page.wait_for_timeout(1500)
    page.get_by_role("button", name="Create User Source").first.click()
    page.wait_for_timeout(1000)
    page.locator("input[type=radio][value=INTERNAL]").check()
    page.get_by_role("button", name="Next").click()
    page.wait_for_timeout(1000)
    page.fill("#name-input", q.TEMP_USER_SOURCE)
    page.get_by_role("button", name="Create User Source").last.click()
    page.wait_for_timeout(2000)
    # Roles live on the same Manage Users page, on their own tab.
    q._open_manage_users(page, q.TEMP_USER_SOURCE)
    page.get_by_role("tab", name="Roles").click()
    page.wait_for_timeout(1000)
    page.get_by_role("button", name="Create Role").first.click()
    page.wait_for_timeout(800)
    page.fill("#role-name-input", "Administrator")
    page.get_by_role("button", name="Create Role").last.click()
    page.wait_for_timeout(1500)


def create_admin(page, password):
    q.create_temp_user(page, "admin", password)
    q.make_temp_user_admin(page, "admin")
    q._open_manage_users(page, q.TEMP_USER_SOURCE)
    rows = page.locator(".ia-data-grid-row").all_inner_texts()
    if not any(r.startswith("admin") and "Administrator" in r for r in rows):
        sys.exit("rig_setup_gateway: admin user in 'temp' has no Administrator role: " + repr(rows))


def point_idp_at_temp(page):
    page.goto(g.GATEWAY_URL + "/app/platform/security/idps/*", wait_until="load")
    page.wait_for_timeout(3000)
    row = page.locator(".ia-data-grid-row").filter(has=page.locator("text=/^default$/"))
    row.get_by_label("show-more-button").click()
    page.wait_for_timeout(400)
    page.locator("li[data-label='Edit']").click()
    page.wait_for_timeout(2000)
    page.locator("#user-source-input").click()
    page.wait_for_timeout(500)
    page.get_by_role("option", name=q.TEMP_USER_SOURCE, exact=True).click()
    page.wait_for_timeout(500)
    page.get_by_role("button", name="Save Changes").click()
    page.wait_for_timeout(2500)


def add_mysql_datasources(page):
    """Two datasources on one MySQL database, differing only in allowMultiQueries on the connect URL. The stock
    image has no MySQL Connector/J, so they use the MariaDB driver it ships, which speaks to MySQL too."""
    url = f"jdbc:mariadb://{MY_HOST}:3306/qbtest?allowPublicKeyRetrieval=true"
    run_script(page, (
        "system.db.addDatasource(jdbcDriver='MariaDB', name='MySQL_QB_Test', description='rig throwaway MySQL', "
        "connectUrl=%r, username='qb', password=%r, validationQuery='SELECT 1')\n"
        "system.db.addDatasource(jdbcDriver='MariaDB', name='MySQL_QB_Multi', description='rig throwaway MySQL, multi-statement', "
        "connectUrl=%r, username='qb', password=%r, validationQuery='SELECT 1')\n"
    ) % (url, MY_PASSWORD, url + "&allowMultiQueries=true", MY_PASSWORD))
    for _ in range(12):
        status = run_script(page, "print(sorted((r['Name'], r['Status']) for r in system.db.getConnections()))\n")
        if "MySQL_QB_Test', u'Valid'" in status and "MySQL_QB_Multi', u'Valid'" in status:
            return
        page.wait_for_timeout(5000)
    sys.exit("rig_setup_gateway: MySQL datasources not valid: " + status)


def main():
    config = json.loads(CONFIG_FILE.read_text())
    # The `temp` source enforces password complexity the rig's own admin password
    # does not meet, so the suites log in as the new admin with a generated one.
    new_password = secrets.token_urlsafe(14) + "Aa1!x"
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context().new_page()
        g.login(page)
        add_datasources(page)
        if MY_HOST:
            add_mysql_datasources(page)
        add_audit_profile(page)
        create_temp_source(page)
        create_admin(page, new_password)
        point_idp_at_temp(page)
        browser.close()
    config["password"] = new_password
    CONFIG_FILE.write_text(json.dumps(config, indent=2))
    # Prove the new login works before handing back.
    g.CONFIG["password"] = new_password
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_context().new_page()
        g.login(page)
        g.assert_authenticated(page)
        browser.close()
    print("rig_setup_gateway: datasources, temp user source, admin user and identity provider done")


if __name__ == "__main__":
    main()
