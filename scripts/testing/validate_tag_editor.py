#!/usr/bin/env python3
"""End-to-end validation of the Designer-style tag editor: every tag route, the
Tags side-bar tree, the property/JSON editor tabs and the layout, driven the way
a user does it in a real browser at 1366x640 and 1920x1080.

Sections (E2E_ONLY=A,P,B,C,D,E,F,G selects some; the default is all):
  A  API: every route, signature/409, reset-by-removal, model, rename/move/copy,
     import/export round trip, CSRF, no session, audit lines
  P  policy: execution switched off in policy.properties (restored exactly)
  B  Tags tree UI: expand/collapse, live values, polling, every context-menu
     item, keyboard, multi-select, drag and drop, disabled items
  C  Editor UI: property form, JSON tab, save, reset, alarms, history, scripts,
     parameters, dirty/close, conflict, retarget on rename/move, close on delete
  D  Layout: no page scroll and no stray scroll bar at both sizes, screenshots
  E  Console + Query as editor-area tabs: state survives, pop-out, split, outline
  F  Split-pane tag editing: two tags, one per pane, both forms render, both save
  G  Theme sweep: every theme with a UDT-member tag open in Properties

Every API check runs through the SAME Playwright page `deploy_gate.py` logs in
with. Fixtures are `ZZ_e2e_*` under [default] and [default]_types_ and nothing
else on the gateway is touched. This suite creates the fixtures it destroys:
it removes anything named ZZ_e2e_* before it starts and again in `finally`.

Drag and drop: Playwright's real mouse (down, move, up) is used, which makes
Chromium fire native HTML5 dragstart/dragover/drop. Ctrl is held through the
keyboard so the drop carries ctrlKey. If the native path does not fire, the
suite says so and falls back to dispatching the events with a DataTransfer.

Usage:
    export SI_GATEWAY_CONFIG=$PWD/config.local.json PLAYWRIGHT_BROWSERS_PATH=$HOME/.cache/ms-playwright
    .venv/bin/python validate_tag_editor.py [screenshot-dir]
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from gateway_session import CONFIG, GATEWAY_URL, assert_authenticated, login  # noqa: E402
from scroll_audit import JS_SCROLL_AUDIT, at_each_size, in_view  # noqa: E402
from tag_documents import CHOICES, Rounds  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

SPA = CONFIG.get("spa_path", "/data/scriptide/").rstrip("/")
CONTAINER = CONFIG.get("container_name")
POLICY_FILE = "/usr/local/bin/ignition/data/modules/scriptide/policy.properties"
PROVIDER = "default"
ROOT = f"[{PROVIDER}]"
TYPES = f"{ROOT}_types_"
PFX = "ZZ_e2e_"
F = PFX + "f"
FP = ROOT + F
UDT = PFX + "Motor"
UDT_PATH = f"{TYPES}/{UDT}"
DEST = PFX + "dest"
DESTP = ROOT + DEST
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(tempfile.gettempdir()) / "web-ide-e2e"
ONLY = set(filter(None, os.environ.get("E2E_ONLY", "").upper().split(",")))
RUN_START = time.time()

JS_FETCH = """async ([method, url, body, csrf]) => {
  const headers = {'Content-Type': 'application/json'};
  if (csrf) headers['X-CSRF-Token'] = csrf;
  const r = await fetch(url, {method, credentials: 'include', headers,
    body: body === null ? undefined : (typeof body === 'string' ? body : JSON.stringify(body))});
  let j = null, t = null;
  try { t = await r.text(); j = JSON.parse(t); } catch (e) {}
  return {status: r.status, json: j, text: t};
}"""

# The scroll surfaces that are meant to scroll: the tag tree's rows, the
# property form, the script tree, and CodeMirror's own scroller (the JSON /
# script editing surface). Anything else is a stray bar.
SCROLL_WHITELIST = ("tag-tree-rows", "tag-form", "file-tree", "cm-scroller")

results = []


def record(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f"  -- {str(detail)[:400]}"))


def want(section):
    return not ONLY or section in ONLY


def until(cond, timeout=15.0, step=0.15):
    """Poll `cond` until it returns truthy; return that value (or the last falsy one)."""
    end = time.time() + timeout
    val = None
    while time.time() < end:
        try:
            val = cond()
        except Exception:  # noqa: BLE001 - a flaky read is just "not yet"
            val = None
        if val:
            return val
        # Through Playwright, not time.sleep: the sync API only delivers page
        # events (request listeners) while it is being called.
        if C.page is not None:
            C.page.wait_for_timeout(step * 1000)
        else:
            time.sleep(step)
    return val


def atomic(name, data_type="Int4", value=0, **extra):
    return {"name": name, "tagType": "AtomicTag", "valueSource": "memory",
            "dataType": data_type, "value": value, **extra}


class Ctx:
    page = None
    csrf = ""
    context = None


C = Ctx()


def call(method, path, body=None, token=True):
    tok = C.csrf if (method == "POST" and token is True) else (token if isinstance(token, str) else None)
    return C.page.evaluate(JS_FETCH, [method, SPA + path, body, tok])


def q(path):
    from urllib.parse import quote
    return quote(path, safe="")


def create(base, config, collision="Overwrite"):
    return call("POST", "/api/tags/create", {"basePath": base, "json": json.dumps(config), "collision": collision})


def delete(*paths):
    return call("POST", "/api/tags/delete", {"paths": list(paths)})


def read_values(*paths):
    r = call("POST", "/api/tags/read", {"paths": list(paths)})
    return (r["json"] or {}).get("values", [])


def edit(path):
    r = call("GET", "/api/tags/edit?path=" + q(path))
    if r["status"] != 200:
        return None
    j = r["json"]
    j["local_obj"] = json.loads(j["local"])
    j["resolved_obj"] = json.loads(j["resolved"])
    return j


def ok(r):
    """The ok of a JSON answer; None for one that is not JSON (an HTML 500), so the check fails with its text."""
    return (r["json"] or {}).get("ok")


def save(path, obj, signature):
    return call("POST", "/api/tags/save", {"path": path, "json": json.dumps(obj), "signature": signature})


def browse(path):
    r = call("GET", "/api/tags/browse?path=" + q(path))
    return (r["json"] or {}).get("children", []) if r["status"] == 200 else None


def names(path):
    return [c["name"] for c in browse(path) or []]


def exists(path):
    return edit(path) is not None


def norm(node):
    """A config with its children in name order: the platform does not promise child order."""
    if isinstance(node, dict):
        out = {k: norm(v) for k, v in node.items()}
        if isinstance(out.get("tags"), list):
            out["tags"] = sorted(out["tags"], key=lambda t: t.get("name", ""))
        return out
    if isinstance(node, list):
        return [norm(v) for v in node]
    return node


def cleanup():
    """Remove everything this suite could have made, and nothing else."""
    for base in (ROOT, TYPES):
        for kid in browse(base) or []:
            if kid["name"].startswith(PFX):
                delete(f"{base}/{kid['name']}" if not base.endswith("]") else base + kid["name"])


def make_fixture():
    """The shared tag set the API and UI sections start from."""
    cleanup()
    r = create(TYPES, {"name": UDT, "tagType": "UdtType",
                       "parameters": {"unit": {"dataType": "String", "value": "rpm"}},
                       "tags": [atomic("Speed", "Float8", 3.5, deadband=0.5), atomic("Run", "Boolean", False)]}, "Abort")
    assert r["json"]["ok"], r["text"]
    r = create(ROOT, {"name": F, "tagType": "Folder", "tags": [
        atomic("a1", "Int4", 1),
        atomic("dup1", "Int4", 2),
        {"name": "m1", "tagType": "UdtInstance", "typeId": UDT, "tags": [{"name": "Speed", "value": 7.5}]},
        {"name": "sub", "tagType": "Folder", "tags": [atomic("leaf", "Int4", 9)]},
    ]}, "Abort")
    assert r["json"]["ok"], r["text"]


# ======================================================================
# main
# ======================================================================

def pg_query(sql):
    """One value from the rig's throwaway Postgres (named from the gateway container)."""
    pg = CONTAINER.replace("rig-", "qb-postgres-", 1)
    r = subprocess.run(["docker", "exec", pg, "psql", "-U", "qb", "-d", "qbtest", "-At", "-c", sql],
                       capture_output=True, text=True, timeout=60)
    return r.stdout.strip() if r.returncode == 0 else f"psql failed: {r.stderr[:120]}"


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    if CONTAINER:  # the audit table outlives a run; clear this suite's own rows so the check below sees only this run's
        pg_query("DELETE FROM audit_events WHERE action = 'script-ide-execute' AND action_target LIKE '%tag-%'")
    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(viewport={"width": 1366, "height": 640}, accept_downloads=True)
        try:
            context.grant_permissions(["clipboard-read", "clipboard-write"], origin=GATEWAY_URL)
        except Exception:  # noqa: BLE001
            pass
        page = context.new_page()
        login(page)
        session = assert_authenticated(page)
        C.page, C.csrf, C.context = page, session["csrfToken"], context
        page.on("dialog", lambda d: d.accept())  # a stray browser dialog must never hang the run
        cleanup()
        try:
            if want("A"):
                api_checks()
            if want("P"):
                policy_checks()
            if any(want(x) for x in "BCDEFG"):
                make_fixture()
                page.goto(GATEWAY_URL + SPA + "/", wait_until="load")
                page.wait_for_selector(".activity-bar", timeout=20000)
            if want("B"):
                tree_checks()
            if want("C"):
                editor_checks()
            if want("D"):
                layout_checks()
            if want("E"):
                tool_tab_checks()
            if want("F"):
                split_tag_checks()
            if want("G"):
                theme_checks()
            screenshot_checks()
        except Exception as e:  # noqa: BLE001 - a step that cannot complete is a failed check, not a traceback
            try:
                page.screenshot(path=str(SHOTS / "failure.png"))
                print("failure screenshot:", SHOTS / "failure.png")
                print("tabs:", tabs(), "dialogs:", page.locator("[role=dialog],[role=alertdialog]").count())
            except Exception:  # noqa: BLE001
                pass
            where = [f for f in traceback.extract_tb(e.__traceback__) if f.filename == __file__][-1]
            record("the run reached its end", False, f"stopped at line {where.lineno} ({where.line}): "
                   f"{type(e).__name__}: {e}")
        finally:
            cleanup()
            left = [n for n in names(ROOT) + names(TYPES) if n.startswith(PFX)]
            record("fixtures are gone after cleanup", not left, left)
            browser.close()

    failed = [n for n, ok in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} passed")
    for name in failed:
        print("  FAILED:", name)
    return 1 if failed else 0


# ======================================================================
# A. API
# ======================================================================

def api_checks():
    print("A. API")
    make_fixture()

    # ---- providers, browse
    r = call("GET", "/api/tags/providers")
    record("providers lists the default provider", PROVIDER in (r["json"] or {}).get("providers", []), r["text"])
    kids = browse(FP) or []
    by = {k["name"]: k for k in kids}
    record("browse returns each child with name, hasChildren, objectType, dataType",
           {"a1", "m1", "sub"} <= set(by) and all({"name", "hasChildren", "objectType", "dataType"} <= set(k) for k in kids),
           json.dumps(kids)[:300])
    record("browse types the instance UdtInstance (expandable) and the folder Folder",
           by["m1"]["objectType"] == "UdtInstance" and by["m1"]["hasChildren"] and by["sub"]["objectType"] == "Folder", json.dumps(by)[:300])
    record("browse of _types_ types the definition UdtType",
           any(k["name"] == UDT and k["objectType"] == "UdtType" for k in browse(TYPES) or []))
    record("browse of an unknown provider is a 404", call("GET", "/api/tags/browse?path=%5BNoSuchProvider_zz%5D")["status"] == 404)
    for bad in ["", "%5Bunclosed", "%20"]:
        record(f"browse with bad path '{bad}' is a 400", call("GET", "/api/tags/browse?path=" + bad)["status"] == 400)

    # ---- read / write / config
    w = call("POST", "/api/tags/write", {"path": FP + "/a1", "value": 42})
    v = read_values(FP + "/a1")
    record("write then read back an Int4", ok(w) is True and v and v[0]["value"] == 42 and v[0]["good"], f"{w['text']} {v}")
    w = call("POST", "/api/tags/write", {"path": FP + "/nosuch", "value": 1})
    record("a write to a missing tag reports not ok", w["status"] == 200 and ok(w) is False, w["text"])
    record("a write with no value is a 400", call("POST", "/api/tags/write", {"path": FP + "/a1"})["status"] == 400)
    record("a read with no paths is a 400", call("POST", "/api/tags/read", {"paths": []})["status"] == 400)
    c = call("GET", "/api/tags/config?path=" + q(FP))
    cfg = json.loads((c["json"] or {}).get("json", "{}"))
    record("config of a folder returns its recursive JSON", cfg.get("tagType") == "Folder" and len(cfg.get("tags", [])) == 4, c["text"][:200])
    record("config with no path is a 400", call("GET", "/api/tags/config")["status"] == 400)

    # ---- edit
    a = edit(FP + "/a1")
    record("edit of an atomic tag: local, resolved, 64-hex signature, tagType, not inherited, not a member",
           a and a["tagType"] == "AtomicTag" and re.fullmatch(r"[0-9a-f]{64}", a["signature"])
           and a["isInherited"] is False and a["udtMember"] is False and a["inherited"] == {}
           and a["local_obj"]["valueSource"] == "memory" and a["resolved_obj"] == a["local_obj"], json.dumps(a)[:300])
    record("edit's signature is stable across two reads", edit(FP + "/a1")["signature"] == a["signature"])
    inst = edit(FP + "/m1")
    record("edit of a UDT instance: UdtInstance, typeId local, inherited carries the definition's parameters",
           inst["tagType"] == "UdtInstance" and inst["local_obj"]["typeId"] == UDT
           and inst["inherited"].get("parameters", {}).get("unit", {}).get("value") == "rpm", json.dumps(inst)[:400])
    spd = edit(FP + "/m1/Speed")
    record("edit of an overridden member: udtMember and isInherited, local holds only the override",
           spd["udtMember"] is True and spd["isInherited"] is True and spd["local_obj"].get("value") == 7.5
           and "dataType" not in spd["local_obj"], json.dumps(spd)[:400])
    record("...inherited carries the definition's value and dataType; resolved has the override over them",
           spd["inherited"].get("value") == 3.5 and spd["inherited"].get("dataType") == "Float8"
           and spd["resolved_obj"].get("value") == 7.5 and spd["resolved_obj"].get("dataType") == "Float8", json.dumps(spd)[:500])
    run = edit(FP + "/m1/Run")
    record("edit of an untouched member: local is name+tagType only, resolved has everything inherited",
           set(run["local_obj"]) == {"name", "tagType"} and run["resolved_obj"].get("dataType") == "Boolean"
           and run["resolved_obj"].get("valueSource") == "memory", json.dumps(run)[:400])
    d = edit(UDT_PATH)
    record("edit of a UDT definition: UdtType with its parameters, no children in local",
           d["tagType"] == "UdtType" and "unit" in d["local_obj"]["parameters"] and "tags" not in d["local_obj"], json.dumps(d)[:300])
    record("edit of a folder: Folder", edit(FP)["tagType"] == "Folder")
    record("edit of a missing tag is a 404", call("GET", "/api/tags/edit?path=" + q(FP + "/nope"))["status"] == 404)
    record("edit with no path is a 400", call("GET", "/api/tags/edit")["status"] == 400)

    # ---- save
    obj = dict(a["local_obj"])
    obj["tooltip"] = "e2e tip"
    obj["documentation"] = "doc"
    s1 = save(FP + "/a1", obj, a["signature"])
    a2 = edit(FP + "/a1")
    record("save writes the edited properties and returns the new signature",
           s1["status"] == 200 and ok(s1) and s1["json"]["signature"] == a2["signature"] != a["signature"]
           and a2["local_obj"].get("tooltip") == "e2e tip" and a2["local_obj"].get("documentation") == "doc", s1["text"])
    stale = save(FP + "/a1", {**a2["local_obj"], "tooltip": "stale write"}, a["signature"])
    record("save against a stale signature is a 409 and carries the current signature",
           stale["status"] == 409 and stale["json"].get("signature") == a2["signature"], stale["text"])
    record("...and the stale write changed nothing", edit(FP + "/a1")["local_obj"].get("tooltip") == "e2e tip")
    obj2 = {k: v for k, v in a2["local_obj"].items() if k not in ("tooltip", "documentation")}
    s2 = save(FP + "/a1", obj2, a2["signature"])
    a3 = edit(FP + "/a1")
    record("reset by removing a key really reverts: the keys are gone from local and resolved",
           ok(s2) and "tooltip" not in a3["local_obj"] and "documentation" not in a3["local_obj"]
           and "tooltip" not in a3["resolved_obj"], json.dumps(a3["local_obj"]))
    ren = save(FP + "/a1", {**a3["local_obj"], "name": "other"}, a3["signature"])
    record("save with a changed name is a 400 (rename is its own act)", ren["status"] == 400, ren["text"])
    ty = save(FP + "/a1", {**a3["local_obj"], "tagType": "Folder"}, a3["signature"])
    record("save with a changed tagType is a 400", ty["status"] == 400, ty["text"])
    record("save of a JSON array is a 400",
           call("POST", "/api/tags/save", {"path": FP + "/a1", "json": "[1]", "signature": a3["signature"]})["status"] == 400)
    record("save with missing fields is a 400", call("POST", "/api/tags/save", {"path": FP + "/a1"})["status"] == 400)
    record("save of a missing tag is a 404", save(FP + "/nope", {"name": "nope"}, "x")["status"] == 404)
    bad = save(FP + "/a1", {**a3["local_obj"], "dataType": "NotAType"}, a3["signature"])
    record("save of an invalid configuration never 500s", bad["status"] < 500, bad["text"])

    # member override reset
    sp = edit(FP + "/m1/Speed")
    s = save(FP + "/m1/Speed", {k: v for k, v in sp["local_obj"].items() if k != "value"}, sp["signature"])
    sp2 = edit(FP + "/m1/Speed")
    record("removing a member's override reverts it to the definition's value (3.5)",
           ok(s) and "value" not in sp2["local_obj"] and sp2["resolved_obj"]["value"] == 3.5, json.dumps(sp2)[:400])
    s = save(FP + "/m1/Speed", {**sp2["local_obj"], "value": 8.25}, sp2["signature"])
    sp3 = edit(FP + "/m1/Speed")
    record("an override can be re-added and is local", ok(s) and sp3["local_obj"].get("value") == 8.25 and sp3["resolved_obj"]["value"] == 8.25)

    # UDT definition save keeps members; instance save keeps member overrides
    d = edit(UDT_PATH)
    dobj = json.loads(json.dumps(d["local_obj"]))
    dobj["parameters"]["site"] = {"dataType": "String", "value": "pit1"}
    s = save(UDT_PATH, dobj, d["signature"])
    d2 = edit(UDT_PATH)
    record("UDT definition save adds the parameter...", ok(s) and "site" in d2["local_obj"]["parameters"], s["text"])
    record("...and keeps its members (and their values)",
           {"Speed", "Run"} <= set(names(UDT_PATH)) and edit(UDT_PATH + "/Speed")["local_obj"].get("value") == 3.5, names(UDT_PATH))
    record("...and the instance inherits the new parameter",
           "site" in edit(FP + "/m1")["inherited"].get("parameters", {}))
    i = edit(FP + "/m1")
    iobj = json.loads(json.dumps(i["local_obj"]))
    iobj["parameters"] = {"unit": {"dataType": "String", "value": "rpm2"}}
    s = save(FP + "/m1", iobj, i["signature"])
    i2 = edit(FP + "/m1")
    record("UDT instance save writes its parameter override...", ok(s) and i2["local_obj"].get("parameters", {}).get("unit", {}).get("value") == "rpm2", s["text"])
    record("...and keeps its member overrides",
           {"Speed", "Run"} <= set(names(FP + "/m1")) and edit(FP + "/m1/Speed")["local_obj"].get("value") == 8.25, names(FP + "/m1"))

    # A save's signature comes back only if the tag read back is the one sent. The platform fills in or drops
    # something of its own for each of these kinds, which must not be taken for another user's change.
    def signed(path, change):
        now = edit(path)
        answer = save(path, {**now["local_obj"], **change}, now["signature"])
        return [ok(answer), (answer["json"] or {}).get("signature") == edit(path)["signature"]], answer["text"]

    got, text = signed(UDT_PATH, {"documentation": "signed"})
    record("a save of a UDT definition nobody else touched answers with the tag's signature", got == [True, True], text)
    got, text = signed(FP + "/m1", {"documentation": "signed"})
    record("a save of a UDT instance nobody else touched answers with the tag's signature", got == [True, True], text)
    got, text = signed(FP + "/m1/Speed", {"documentation": "signed"})
    record("a save of an instance's member nobody else touched answers with the tag's signature", got == [True, True], text)
    got, text = signed(FP + "/sub", {"documentation": "signed"})
    record("a save of a folder nobody else touched answers with the tag's signature", got == [True, True], text)
    # A memory tag whose value was written at runtime: "save writes the edited properties and returns the new
    # signature" above is that save (a1 is written at runtime before it is read for editing).

    # ---- model
    def model(cfg, path=FP + "/a1"):
        r = call("POST", "/api/tags/model", {"path": path, "json": json.dumps(cfg)})
        return r, {p["name"]: p for p in (r["json"] or {}).get("properties", [])}

    base = {"name": "a1", "tagType": "AtomicTag", "dataType": "Int4"}
    r, mem = model({**base, "valueSource": "memory"})
    record("model returns descriptors with name, type, default, allowedValues, category, label",
           r["status"] == 200 and all({"name", "type", "default", "allowedValues", "category", "label"} <= set(p) for p in mem.values()) and "value" in mem, r["text"][:200])
    record("model for a memory tag has no OPC properties", "opcItemPath" not in mem and "opcServer" not in mem)
    _, opc = model({**base, "valueSource": "opc"})
    record("model for an opc tag adds opcServer and opcItemPath", {"opcServer", "opcItemPath"} <= set(opc))
    _, expr = model({**base, "valueSource": "expr"})
    record("model for an expression tag adds expression and executionMode", {"expression", "executionMode"} <= set(expr))
    _, hon = model({**base, "valueSource": "memory", "historyEnabled": True})
    record("history sub-properties appear only when historyEnabled",
           "historyProvider" in hon and "sampleMode" in hon and "historyProvider" not in mem and "sampleMode" not in mem,
           sorted(set(hon) - set(mem)))
    _, lin = model({**base, "valueSource": "memory", "scaleMode": "Linear"})
    record("scaleMode other than Off adds the scaling properties", "rawLow" in lin and "rawLow" not in mem, sorted(set(lin) - set(mem)))
    record("model with bad JSON is a 400", call("POST", "/api/tags/model", {"path": FP + "/a1", "json": "{nope"})["status"] == 400)
    record("model with missing fields is a 400", call("POST", "/api/tags/model", {"path": FP + "/a1"})["status"] == 400)
    record("model for an unknown provider is a 404",
           call("POST", "/api/tags/model", {"path": "[NoSuchProvider_zz]x", "json": json.dumps(base)})["status"] == 404)

    # ---- rename
    r = call("POST", "/api/tags/rename", {"path": FP + "/a1", "newName": "a1x"})
    record("rename moves the tag to its new name", ok(r) and "a1x" in names(FP) and "a1" not in names(FP), r["text"])
    r = call("POST", "/api/tags/rename", {"path": FP + "/dup1", "newName": "a1x"})
    record("rename onto an existing name is a 409 that says the name is taken, and changes nothing",
           r["status"] == 409 and "already exists" in r["json"]["error"] and "dup1" in names(FP), r["text"])
    r = call("POST", "/api/tags/rename", {"path": FP + "/dup1", "newName": "A1X"})
    record("the collision check ignores case, as Ignition tag names do",
           r["status"] == 409 and "dup1" in names(FP), r["text"])
    for bad in ["", "a/b", "[x]", " lead", "trail "]:
        record(f"rename to the bad name {bad!r} is a 400",
               call("POST", "/api/tags/rename", {"path": FP + "/a1x", "newName": bad})["status"] == 400)
    record("rename with missing fields is a 400", call("POST", "/api/tags/rename", {"path": FP + "/a1x"})["status"] == 400)
    record("rename of a missing tag never 500s",
           call("POST", "/api/tags/rename", {"path": FP + "/nope", "newName": "zz"})["status"] < 500)

    # ---- move / copy / duplicate
    r = call("POST", "/api/tags/move", {"paths": [FP + "/dup1"], "destination": FP, "copy": True})
    record("duplicate (copy into its own folder) increments the trailing number: dup1 -> dup2",
           ok(r) and "dup2" in names(FP) and "dup1" in names(FP), f"{r['text']} {names(FP)}")
    call("POST", "/api/tags/move", {"paths": [FP + "/dup1"], "destination": FP, "copy": True})
    record("...and again: dup3", "dup3" in names(FP), names(FP))
    r = call("POST", "/api/tags/move", {"paths": [FP + "/dup1"], "destination": FP + "/sub", "copy": True})
    record("copy into another folder keeps the source", ok(r) and "dup1" in names(FP + "/sub") and "dup1" in names(FP))
    r = call("POST", "/api/tags/move", {"paths": [FP + "/dup1"], "destination": FP + "/sub", "copy": False})
    record("move onto an existing name refuses (Abort) and keeps both", ok(r) is False and "dup1" in names(FP), r["text"])
    r = call("POST", "/api/tags/move", {"paths": [FP + "/a1x"], "destination": FP + "/sub", "copy": False})
    record("move relocates the tag: gone from the source, present in the destination",
           ok(r) and "a1x" not in names(FP) and "a1x" in names(FP + "/sub"), r["text"])
    r = call("POST", "/api/tags/move", {"paths": [FP + "/sub"], "destination": FP + "/m1", "copy": True})
    record("copying a folder into a UDT instance is refused or no-ops, never a 500", r["status"] < 500, r["text"])
    record("move with no paths is a 400", call("POST", "/api/tags/move", {"paths": [], "destination": FP})["status"] == 400)
    record("move to an unknown provider is a 404 or 400",
           call("POST", "/api/tags/move", {"paths": [FP + "/dup1"], "destination": "[NoSuchProvider_zz]"})["status"] in (400, 404))

    # ---- a move of two under Abort where one name is taken: whether the other still moves is the platform's to say
    create(FP, {"name": "ab_src", "tagType": "Folder", "tags": [atomic("free", value=1), atomic("taken", value=2)]})
    create(FP, {"name": "ab_dest", "tagType": "Folder", "tags": [atomic("taken", value=99)]})
    r = call("POST", "/api/tags/move", {"paths": [FP + "/ab_src/free", FP + "/ab_src/taken"],
                                        "destination": FP + "/ab_dest", "copy": False, "collision": "Abort"})
    src, dest = names(FP + "/ab_src"), names(FP + "/ab_dest")
    print(f"  [INFO] Abort with one of two names taken: 'free' {'moved' if 'free' in dest else 'stayed'}; answer {r['text']}")
    record("a move of two tags under Abort where one name is taken says so, overwrites nothing and loses neither",
           r["status"] == 200 and ok(r) is False and "taken" in src and ("free" in src) != ("free" in dest)
           and edit(FP + "/ab_dest/taken")["local_obj"].get("value") == 99
           and edit(FP + "/ab_src/taken")["local_obj"].get("value") == 2, [r["text"], src, dest])
    delete(FP + "/ab_src", FP + "/ab_dest")

    # ---- whole numbers longer than the 64 bits the platform keeps
    create(FP, {"name": "long", "tagType": "Folder",
                "tags": [atomic("i8", "Int8", 5), atomic("f8", "Float8", 5), atomic("i4", "Int4", 5)]})
    long_write = call("POST", "/api/tags/write", {"path": FP + "/long/i8", "value": 1e19})
    before = edit(FP + "/long/i8")
    long_save = save(FP + "/long/i8", {**before["local_obj"], "value": 2**64 + 1}, before["signature"])
    record("a write and a save of a number longer than 64 bits to an Int8 are a 400 saying so, and leave its value",
           [long_write["status"], long_save["status"]] == [400, 400]
           and all("too long for a whole number" in (r["json"] or {}).get("error", "") for r in (long_write, long_save))
           and read_values(FP + "/long/i8")[0]["value"] == 5 and edit(FP + "/long/i8")["signature"] == before["signature"],
           [long_write["text"], long_save["text"], read_values(FP + "/long/i8")])
    w = call("POST", "/api/tags/write", {"path": FP + "/long/f8", "value": 1e19})
    v = read_values(FP + "/long/f8")
    record("...and a Float8 takes the same number", w["status"] == 200 and ok(w) is True
           and float(v[0]["value"]) == 1e19, [w["text"], v])
    # an Int4 would wrap the first to -1294967296 and cut the second to 4
    before = edit(FP + "/long/i4")
    said = []
    for number in (3000000000, 4.7):
        for r in (call("POST", "/api/tags/write", {"path": FP + "/long/i4", "value": number}),
                  save(FP + "/long/i4", {**before["local_obj"], "value": number}, before["signature"])):
            said.append([r["status"], (r["json"] or {}).get("error", "")])
    record("a write and a save of 3000000000 and of 4.7 to an Int4 are a 400 saying what fits, and leave its value",
           all(status == 400 and "-2147483648 to 2147483647" in error for status, error in said)
           and read_values(FP + "/long/i4")[0]["value"] == 5 and edit(FP + "/long/i4")["signature"] == before["signature"],
           [said, read_values(FP + "/long/i4")])
    # the platform reads a property's number into its own type: 3000000000 would be kept as -1294967296
    create(FP, atomic("props", historyMaxAge=7), "Overwrite")
    before = edit(FP + "/props")
    bad = {**before["local_obj"], "historyMaxAge": 3000000000}
    said = [[r["status"], (r["json"] or {}).get("error", "")] for r in (
        save(FP + "/props", bad, before["signature"]),
        call("POST", "/api/tags/write", {"path": FP + "/props.historyMaxAge", "value": 3000000000}),
        create(FP, bad, "Overwrite"),
        call("POST", "/api/tags/import", {"basePath": FP, "content": json.dumps(bad), "format": "json",
                                          "collision": "Overwrite"}))]
    after = edit(FP + "/props")
    record("a save, a write, a create and an import of a tag property out of its type's range are a 400 naming the property and the range, and leave the tag",  # noqa: E501 - one literal, read by check_inventory.py
           all(status == 400 and "historyMaxAge" in error and "-2147483648 to 2147483647" in error for status, error in said)
           and after["local_obj"].get("historyMaxAge") == 7 and after["signature"] == before["signature"],
           [said, after["local_obj"]])
    said = []
    for number in ("3000000000", "4.7", "1e3", 4.7):
        bad = {**before["local_obj"], "historyMaxAge": number}
        for r in (save(FP + "/props", bad, before["signature"]),
                  call("POST", "/api/tags/write", {"path": FP + "/props.historyMaxAge", "value": number}),
                  create(FP, bad, "Overwrite"),
                  call("POST", "/api/tags/import", {"basePath": FP, "content": json.dumps(bad), "format": "json",
                                                    "collision": "Overwrite"})):
            said.append([r["status"], (r["json"] or {}).get("error", "")])
    after = edit(FP + "/props")
    record("a save, a write, a create and an import of a tag property given 4.7, or 3000000000, 4.7 and 1e3 as text, are a 400 naming the property and the range, and leave the tag",  # noqa: E501 - one literal, read by check_inventory.py
           all(status == 400 and "historyMaxAge" in error and "-2147483648 to 2147483647" in error for status, error in said)
           and after["local_obj"].get("historyMaxAge") == 7 and after["signature"] == before["signature"],
           [said, after["local_obj"]])
    # as text the platform would round the first to 5 and drop the second
    create(FP, atomic("text4", "Int4", 5), "Overwrite")
    before = edit(FP + "/text4")
    said = []
    for number in ("4.7", "3000000000"):
        bad = {**before["local_obj"], "value": number}
        for r in (save(FP + "/text4", bad, before["signature"]),
                  call("POST", "/api/tags/write", {"path": FP + "/text4", "value": number}),
                  create(FP, bad, "Overwrite"),
                  call("POST", "/api/tags/import", {"basePath": FP, "content": json.dumps(bad), "format": "json",
                                                    "collision": "Overwrite"})):
            said.append([r["status"], (r["json"] or {}).get("error", "")])
    record("a save, a write, a create and an import of 4.7 and 3000000000 sent as text to an Int4 are a 400 saying what fits, and leave its value",  # noqa: E501 - one literal, read by check_inventory.py
           all(status == 400 and "-2147483648 to 2147483647" in error for status, error in said)
           and read_values(FP + "/text4")[0]["value"] == 5 and edit(FP + "/text4")["signature"] == before["signature"],
           [said, read_values(FP + "/text4")])
    # the platform would keep these as 1, 0 and 0
    said = []
    for text in ("1e3", "0x10", ""):
        for r in (save(FP + "/text4", {**before["local_obj"], "value": text}, before["signature"]),
                  call("POST", "/api/tags/write", {"path": FP + "/text4", "value": text})):
            said.append([r["status"], (r["json"] or {}).get("error", "")])
    record("a save and a write of 1e3, of 0x10 and of empty text to an Int4 are a 400 saying it is not a whole number, and leave its value",  # noqa: E501 - one literal, read by check_inventory.py
           all(status == 400 and "is not a whole number" in error for status, error in said)
           and read_values(FP + "/text4")[0]["value"] == 5 and edit(FP + "/text4")["signature"] == before["signature"],
           [said, read_values(FP + "/text4")])
    before = edit(FP + "/text4")
    r = save(FP + "/text4", {**before["local_obj"], "value": "7"}, before["signature"])
    record("...and 7 sent as text is kept as 7",
           r["status"] == 200 and r["json"]["ok"] is True and edit(FP + "/text4")["local_obj"].get("value") == 7,
           [r["text"], edit(FP + "/text4")["local_obj"]])
    delete(FP + "/long", FP + "/props", FP + "/text4")
    # What a bound data type comes to is not known on a save, so its text is not judged. What the running gateway
    # makes of it is the platform's to say, and is only printed.
    bound = {"bindType": "parameter", "binding": "{kind}"}
    made = create(TYPES, {"name": UDT + "_bound", "tagType": "UdtType",
                          "parameters": {"kind": {"dataType": "String", "value": "Int4"}},
                          "tags": [{**atomic("v", value=5), "dataType": bound}]}, "Overwrite")
    put = create(FP, {"name": "bound1", "tagType": "UdtInstance", "typeId": UDT + "_bound"}, "Overwrite")
    member = f"{TYPES}/{UDT}_bound/v"
    before = edit(member)
    r = save(member, {**before["local_obj"], "value": "4.7"}, before["signature"])
    after = edit(member)["local_obj"]
    record("a save of 4.7 as text to a tag whose data type is bound to a UDT parameter is accepted, and the stored configuration holds the text as typed",  # noqa: E501 - one literal, read by check_inventory.py
           made["json"]["ok"] and put["json"]["ok"] and r["status"] == 200 and r["json"]["ok"] is True
           and after.get("dataType") == bound and after.get("value") == "4.7",
           [made["text"], put["text"], r["text"], after])
    until(lambda: read_values(FP + "/bound1/v")[0]["good"], 5)
    shown = read_values(FP + "/bound1/v")[0]
    print(f"  [INFO] 4.7 as text in an instance where the bound type is Int4: value {shown['value']!r}, quality {shown['quality']}")
    delete(FP + "/bound1")
    delete(f"{TYPES}/{UDT}_bound")
    bound_member_checks()
    new_instance_checks()
    keep_both_checks()
    exact_number_checks()
    skip_checks()
    stop_checks()
    null_checks()
    new_name_checks()
    whole_truth_checks()
    as_sent_checks()
    everyday_checks()
    stored_not_read_checks()
    inherited_value_checks()
    random_documents()

    # ---- export / import round trip
    ex = call("GET", "/api/tags/export?path=" + q(FP + "/sub"))
    exo = json.loads((ex["json"] or {}).get("json", "{}"))
    record("export of one folder is its recursive config (not wrapped)",
           ex["status"] == 200 and exo.get("name") == "sub" and exo.get("tagType") == "Folder" and len(exo.get("tags", [])) >= 3, ex["text"][:200])
    ex2 = call("GET", "/api/tags/export?path=" + q(FP + "/sub/leaf") + "&path=" + q(FP + "/dup2"))
    exo2 = json.loads((ex2["json"] or {}).get("json", "{}"))
    record("export of several is {\"tags\":[..]}", [t["name"] for t in exo2.get("tags", [])] == ["leaf", "dup2"], ex2["text"][:200])
    record("export with no path is a 400", call("GET", "/api/tags/export")["status"] == 400)
    record("export of a missing tag is a 404", call("GET", "/api/tags/export?path=" + q(FP + "/nope"))["status"] == 404)
    create(ROOT, {"name": DEST, "tagType": "Folder"}, "Abort")
    imp = call("POST", "/api/tags/import", {"basePath": DESTP, "content": ex["json"]["json"], "format": "json", "collision": "Abort"})
    back = call("GET", "/api/tags/export?path=" + q(DESTP + "/sub"))
    record("import of an export recreates it, and re-exporting gives the same configuration (round trip)",
           ok(imp) and norm(json.loads(back["json"]["json"])) == norm(exo), f"{imp['text']} {back['text'][:900]} vs {json.dumps(exo)[:900]}")
    imp2 = call("POST", "/api/tags/import", {"basePath": DESTP, "content": ex["json"]["json"], "format": "json", "collision": "Abort"})
    record("importing again with Abort reports ok:false", imp2["status"] == 200 and ok(imp2) is False, imp2["text"])
    imp3 = call("POST", "/api/tags/import", {"basePath": DESTP, "content": json.dumps({"tags": [atomic("viaWrapper", "Int4", 3)]}), "format": "json"})
    record("import accepts the {\"tags\":[..]} wrapper", ok(imp3) and "viaWrapper" in names(DESTP), imp3["text"])
    record("import with a bad format is a 400",
           call("POST", "/api/tags/import", {"basePath": DESTP, "content": "{}", "format": "csv"})["status"] == 400)
    record("import with blank content is a 400",
           call("POST", "/api/tags/import", {"basePath": DESTP, "content": " ", "format": "json"})["status"] == 400)
    record("import of broken JSON never 500s",
           call("POST", "/api/tags/import", {"basePath": DESTP, "content": "{not json", "format": "json"})["status"] < 500)
    record("import under an unknown provider is a 404",
           call("POST", "/api/tags/import", {"basePath": "[NoSuchProvider_zz]", "content": "{}", "format": "json"})["status"] == 404)

    # ---- XML export / import: the Designer's 8.x format, nested, under a base path
    xml_roundtrip()

    # ---- create / delete edge cases (the route kept from the old browser)
    r = create(FP, {"name": "x"}, "Abort")
    record("create without a tagType never 500s", r["status"] < 500, r["text"])
    record("delete with no paths is a 400", call("POST", "/api/tags/delete", {"paths": []})["status"] == 400)
    record("delete under an unknown provider is a 404", delete("[NoSuchProvider_zz]x")["status"] == 404)
    create(FP, atomic("d1"), "Overwrite")
    create(FP, atomic("d2"), "Overwrite")
    r = delete(FP + "/d1", FP + "/d2")
    record("delete removes several paths in one call", ok(r) and not ({"d1", "d2"} & set(names(FP))), r["text"])

    # ---- security: CSRF and no session
    probes = [("/api/tags/read", {"paths": [FP + "/dup2"]}),
              ("/api/tags/write", {"path": FP + "/dup2", "value": 99}),
              ("/api/tags/create", {"basePath": FP, "json": json.dumps(atomic("csrf")), "collision": "Abort"}),
              ("/api/tags/delete", {"paths": [FP + "/dup2"]}),
              ("/api/tags/save", {"path": FP + "/dup2", "json": json.dumps({"name": "dup2", "tagType": "AtomicTag", "tooltip": "csrf"}), "signature": edit(FP + "/dup2")["signature"]}),
              ("/api/tags/model", {"path": FP + "/dup2", "json": json.dumps(base)}),
              ("/api/tags/rename", {"path": FP + "/dup2", "newName": "csrf"}),
              ("/api/tags/move", {"paths": [FP + "/dup2"], "destination": FP + "/sub", "copy": False}),
              ("/api/tags/import", {"basePath": FP, "content": json.dumps(atomic("csrf")), "format": "json"})]
    before = (names(FP), edit(FP + "/dup2")["signature"], read_values(FP + "/dup2")[0]["value"])
    for path, body in probes:
        nt = call("POST", path, body, token=False)
        bt = call("POST", path, body, token="wrong-token")
        record(f"POST {path} with no CSRF token is a 403", nt["status"] == 403, nt["text"][:100])
        record(f"POST {path} with a wrong CSRF token is a 403", bt["status"] == 403, bt["text"][:100])
    after = (names(FP), edit(FP + "/dup2")["signature"], read_values(FP + "/dup2")[0]["value"])
    record("the CSRF-refused requests changed nothing", before == after, f"{before} {after}")

    def anon(path, method="GET", body=None):
        req = urllib.request.Request(GATEWAY_URL + SPA + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json"} if body is not None else {})
        try:
            urllib.request.urlopen(req, timeout=10)
            return 200
        except urllib.error.HTTPError as e:
            return e.code

    routes = [("GET", "/api/tags/providers"), ("GET", "/api/tags/browse?path=%5Bdefault%5D"),
              ("GET", "/api/tags/config?path=%5Bdefault%5D"), ("GET", "/api/tags/edit?path=%5Bdefault%5D"),
              ("GET", "/api/tags/export?path=%5Bdefault%5D"), ("POST", "/api/tags/read"),
              ("POST", "/api/tags/write"), ("POST", "/api/tags/create"), ("POST", "/api/tags/delete"),
              ("POST", "/api/tags/save"), ("POST", "/api/tags/model"), ("POST", "/api/tags/rename"),
              ("POST", "/api/tags/move"), ("POST", "/api/tags/import")]
    for method, path in routes:
        record(f"no session -> 401 on {method} {path.split('?')[0]}", anon(path, method, {} if method == "POST" else None) == 401)

    # ---- audit: every mutation kind reached the gateway's audit table (the rig's database audit profile)
    if CONTAINER:
        for kind, marker in [("tag-write", f"tag-write:{FP}/a1"), ("tag-create", "tag-create:"), ("tag-delete", "tag-delete"),
                             ("tag-save", f"tag-save:{FP}/a1"), ("tag-rename", f"tag-rename:{FP}/a1"),
                             ("tag-copy", f"tag-copy:{FP}"), ("tag-move", f"tag-move:{FP}/sub"),
                             ("tag-import", f"tag-import:{DESTP}")]:
            sql = ("SELECT coalesce(max(actor), '') FROM audit_events WHERE action = 'script-ide-execute' "
                   f"AND action_target LIKE '%{marker}%'")
            # The audit profile writes to its table in the background: poll for the row, not a fixed wait.
            who = pg_query(sql)
            for _ in range(30):
                if who:
                    break
                time.sleep(1)
                who = pg_query(sql)
            record(f"a {kind} reached ExecAudit with its target and the admin user", who == "admin", f"{marker}: actor={who!r}")


def make_bound(**instances):
    """A UDT with a member bound to {kind}, inside another that hands its own {outer} on, and an instance per keyword
    given its data type. A tag named `keep` in each is a plain Int4."""
    text = lambda value: {"dataType": "String", "value": value}  # noqa: E731
    bind = lambda name: {"bindType": "parameter", "binding": "{" + name + "}"}  # noqa: E731
    made = [create(TYPES, {"name": UDT + "_kind", "tagType": "UdtType", "parameters": {"kind": text("Int4"), "kind2": text("Int2")},
                           "tags": [{**atomic("v", value=5), "dataType": bind("kind")}, atomic("keep", value=5)]}),
            create(TYPES, {"name": UDT + "_nest", "tagType": "UdtType", "parameters": {"outer": text("Int4")},
                           "tags": [{"name": "in", "tagType": "UdtInstance", "typeId": UDT + "_kind",
                                     "parameters": {"kind": text(bind("outer"))}}]}),
            create(FP, {"name": "nested", "tagType": "UdtInstance", "typeId": UDT + "_nest", "parameters": {"outer": text("Int1")}})]
    made += [create(FP, {"name": name, "tagType": "UdtInstance", "typeId": UDT + "_kind", "parameters": {"kind": text(kind)}})
             for name, kind in instances.items()]
    assert all(ok(r) for r in made), [r["text"] for r in made]
    paths = [f"{FP}/{name}/v" for name in instances] + [FP + "/nested/in/v"]
    assert until(lambda: all(r["good"] for r in read_values(*paths)), 10), read_values(*paths)


def drop_bound(*names):
    delete(*[f"{FP}/{name}" for name in (*names, "nested")])
    delete(f"{TYPES}/{UDT}_nest")
    delete(f"{TYPES}/{UDT}_kind")


def bound_member_checks():
    """An instance's member whose data type is bound to a parameter: judged by what the parameter says there."""
    make_bound(four="Int4", two="Int2", eight="Int8", real="Float8")

    def sent(path, value, **more):
        """[status, body, the member's own configuration afterwards] of a save"""
        now = edit(path)
        r = save(path, {**now["local_obj"], "value": value, **more}, now["signature"])
        return [r["status"], r["json"] or {}, edit(path)["local_obj"]]

    plain = {"name": "v", "tagType": "AtomicTag"}
    ranges = {"four": "-2147483648 to 2147483647", "two": "-32768 to 32767", "nested/in": "-128 to 127"}
    seen = []
    for name, value in (("four", 3000000000), ("four", "3000000000"), ("four", 4.7), ("two", 40000), ("nested/in", 300)):
        seen.append([ranges[name], *sent(f"{FP}/{name}/v", value)])
    record("a save of a number an instance's member cannot hold, its data type bound to a UDT parameter, is a 400 naming the range of the type the parameter gives, and leaves the member",  # noqa: E501 - one literal, read by check_inventory.py
           all(status == 400 and body.get("error", "").endswith("the range is " + held) and after == plain
               for held, status, body, after in seen), seen)
    written = [call("POST", "/api/tags/write", {"path": f"{FP}/{name}/v", "value": value})
               for name, value in (("four", 3000000000), ("two", 40000), ("nested/in", 300), ("four", 4.7))]
    values = read_values(f"{FP}/four/v", f"{FP}/two/v", f"{FP}/nested/in/v")
    record("a write of one to such a member is refused in the same way, and leaves its value",
           all(r["status"] == 400 and "the range is" in r["text"] for r in written) and [v["value"] for v in values] == [5, 5, 5],
           [[r["text"] for r in written], values])
    held = [sent(f"{FP}/{name}/v", value) for name, value in
            (("four", 2147483647), ("two", 32767), ("nested/in", 127), ("eight", 3000000000), ("real", 4.7))]
    record("...and one that fits what the parameter gives, 3000000000 in an Int8 and 4.7 in a Float8 included, is saved as it is",
           all(status == 200 and body.get("ok") is True and "signature" in body for status, body, _ in held)
           and [after.get("value") for *_, after in held] == [2147483647, 32767, 127, 3000000000, 4.7], held)

    # The type of these is not known before the write: a binding the same save changes, and tags created over members.
    other = {"bindType": "parameter", "binding": "{kind2}"}
    status, body, after = sent(f"{FP}/four/v", 3000000000, dataType=other)
    said = " ".join(body.get("results", []))
    record("a save that changes the binding as well, so the type is not known before it, is not called a success when the gateway keeps another value: it says which",  # noqa: E501 - one literal, read by check_inventory.py
           status == 200 and body.get("ok") is False and after.get("value") != 3000000000
           and "3000000000 was not kept" in said and ("no value" if after.get("value") is None else f"stored {after['value']}") in said,
           [body, after])
    made = create(f"{FP}/two", {"name": "v", "tagType": "AtomicTag", "value": 3000000000}, "MergeOverwrite")
    brought = call("POST", "/api/tags/import", {"basePath": f"{FP}/two", "format": "json", "collision": "Overwrite",
                                                "content": json.dumps({"tags": [{"name": "keep", "tagType": "AtomicTag", "value": 3000000000}]})})
    stored = [edit(f"{FP}/two/{name}")["local_obj"].get("value") for name in ("v", "keep")]
    record("a create over an instance's member is refused by the type that it has, and an import that stored no value answers ok: false and says so",
           stored == [32767, None] and made["status"] == 400 and ok(brought) is False
           and "the range is -32768 to 32767" in made["text"] and "3000000000 was not kept: the gateway stored no value" in brought["text"],
           [made["text"], brought["text"], stored])

    # A changed parameter: the override in the member is what no longer fits.
    now = edit(FP + "/eight")
    now["local_obj"]["parameters"]["kind"]["value"] = "Int2"
    r = save(FP + "/eight", now["local_obj"], now["signature"])
    after = edit(FP + "/eight/v")["local_obj"]
    record("a save of an instance whose changed parameter makes the gateway drop a member's value says so, and is not called a success",
           after.get("value", "absent") is None and ok(r) is False
           and "was not kept: the gateway stored no value for 'eight/v'" in r["text"], [r["text"], after])
    drop_bound("four", "two", "eight", "real")


def import_json(base, tags, collision="Abort"):
    return call("POST", "/api/tags/import", {"basePath": base, "format": "json", "collision": collision,
                                             "content": json.dumps({"tags": tags})})


def new_instance(name, *tags, kind=None, type_id=UDT + "_kind", **more):
    """A new instance of make_bound's UDT with these values given to its members."""
    given = {"parameters": {"kind": {"dataType": "String", "value": kind}}} if kind else {}
    return {"name": name, "tagType": "UdtInstance", "typeId": type_id, **given, **more,
            "tags": [{"name": tag, "tagType": "AtomicTag", "value": value} for tag, value in tags]}


def new_instance_checks():
    """A new UDT instance whose document gives a member a value its type cannot hold, created and imported."""
    make_bound()
    made, big, used = FP + "/made", 3000000000, []

    def new_name():
        """A name no case has had: see keep_both_checks."""
        used.append(f"made{'abcdefghijklmnopqrstuvwxyz'[len(used)]}")
        return used[-1]

    held = "the range is "
    int4, int2 = held + "-2147483648 to 2147483647", held + "-32768 to 32767"
    cases = [(new_instance("made", ("keep", big)), int4), (new_instance("made", ("keep", 4.7)), int4),
             (new_instance("made", ("keep", str(big))), int4), (new_instance("made", ("v", big)), int4),
             (new_instance("made", ("v", 40000), kind="Int2"), int2),
             ({"name": "made", "tagType": "Folder", "tags": [new_instance("one", ("v", 40000), kind="Int2")]}, int2)]
    seen = []
    for config, said in cases:
        for r in (create(FP, config, "Abort"), create(FP, config), import_json(FP, [config]), import_json(FP, [config], "Overwrite")):
            seen.append([r["status"], r["text"], said in r["text"], exists(made)])
            if exists(made):
                delete(made)
    record("a create and an import of a new UDT instance with a child value its type cannot hold are a 400 naming the range, and make nothing",  # noqa: E501 - one literal, read by check_inventory.py
           len(seen) == 24 and all(status == 400 and said and not there for status, _, said, there in seen),
           [each for each in seen if each[0] != 400 or not each[2] or each[3]] or seen[0])

    seen = []
    for how in (lambda c: create(FP, c, "Abort"), lambda c: import_json(FP, [c])):
        at = new_name()
        r = how(new_instance(at, ("keep", 2147483647), ("v", big), kind="Int8"))
        seen.append([ok(r), [v["value"] for v in read_values(f"{FP}/{at}/keep", f"{FP}/{at}/v")]])
        delete(f"{FP}/{at}")
    record("...and values that fit, 3000000000 in the Int8 the instance's parameter gives included, are kept and read as they are",
           seen == [[True, [2147483647, big]]] * 2, seen)

    # The type is not known before these: the parameter comes through another instance, names no data type, or the
    # definition is in the same document.
    nested = {"name": "made", "tagType": "UdtInstance", "typeId": UDT + "_nest", "parameters": {"outer": {"dataType": "String", "value": "Int2"}},
              "tags": [{"name": "in", "tagType": "UdtInstance", "tags": [{"name": "v", "tagType": "AtomicTag", "value": 40000}]}]}
    seen = []
    for config, member in ((nested, "in/v"), (new_instance("made", ("v", big), kind="Double"), "v")):
        # With Ignore the platform leaves the value out, so the member reads the definition's.
        for how, reads in ((lambda c: create(FP, c, "Abort"), 0), (lambda c: create(FP, c), 0),
                           (lambda c: import_json(FP, [c]), 0), (lambda c: import_json(FP, [c], "Ignore"), 5)):
            at = new_name()
            r = how({**config, "name": at})
            seen.append([r["status"], ok(r), " was not kept: " in r["text"] and f"{at}/{member}'" in r["text"], r["text"],
                         read_values(f"{FP}/{at}/{member}")[0]["value"] == reads])
            delete(f"{FP}/{at}")
    record("...one whose type is not known before the write is not called a success by a create or an import, with Abort and Ignore too: the member is named, and reads another value",  # noqa: E501 - one literal, read by check_inventory.py
           len(seen) == 8 and all(each[:3] == [200, False, True] and each[4] for each in seen),
           [each for each in seen if each[:3] != [200, False, True] or not each[4]] or seen[0])

    seen = []
    for how in (lambda c: create(FP, c, "Ignore"), lambda c: import_json(FP, [c], "Ignore")):
        at = new_name()
        r = how(new_instance(at, ("keep", 7), ("v", 5)))
        seen.append([ok(r), r["text"], [v["value"] for v in read_values(f"{FP}/{at}/keep", f"{FP}/{at}/v")], at])
        delete(f"{FP}/{at}")
    record("...and with Ignore, where the platform leaves out a new instance's own values even when they fit, the one that differs is named",
           all(each[0] is False and f"7 was not kept: the gateway reads 5 for '{each[3]}/keep'" in each[1] and f"{each[3]}/v" not in each[1]
               and each[2] == [5, 5] for each in seen), seen)

    create(FP, new_instance("made"), "Abort")
    renamed = import_json(FP, [nested], "Rename")
    fresh = [name for name in names(FP) if name not in ("nested", "made") and exists(f"{FP}/{name}/in/v")]
    record("...and with Rename the tag that got the new name is the one judged and named",
           ok(renamed) is False and len(fresh) == 1 and f"'{fresh[0]}/in/v' is Int2" in renamed["text"]
           and read_values(made + "/v")[0]["value"] == 5, [renamed["text"], fresh])
    left = import_json(FP, [new_instance("made", ("v", 40000), kind="Double")], "Ignore")
    record("an import that skips an instance already there does not blame it for the values that were not written",
           ok(left) is True and read_values(made + "/v")[0]["value"] == 5, [left["text"], read_values(made + "/v")])
    delete(made, *[f"{FP}/{name}" for name in fresh])

    own = {"name": "_types_", "tagType": "Folder", "tags": [
        {"name": UDT + "_own", "tagType": "UdtType", "tags": [atomic("wide", "Int8", 5), atomic("four", value=5)]}]}
    # The definition there now says Int4 for the member that the document's own says is an Int8.
    create(TYPES, {"name": UDT + "_own", "tagType": "UdtType", "tags": [atomic("wide", value=5), atomic("four", value=5)]})
    both = import_json(ROOT, [own, {**new_instance(PFX + "own", ("wide", big), ("four", big), type_id=UDT + "_own")}], "Overwrite")
    wide = read_values(f"{ROOT}{PFX}own/wide")[0]["value"]
    record("an import that brings the definition with the instance judges each value by it: the one that fits is kept, the other named",
           ok(both) is False and wide == big and f"'{PFX}own/four'" in both["text"] and "/wide" not in both["text"], [both["text"], wide])
    delete(f"{ROOT}{PFX}own", f"{TYPES}/{UDT}_own")

    # No data type at all: the platform makes the tag an Int4, and a parameter an Integer.
    plain = create(FP, {"name": "made", "tagType": "AtomicTag", "value": big}, "Abort")
    reads = read_values(made)[0]["value"]
    delete(made)
    typed = create(FP, new_instance("typed", parameters={"kind": {"value": "Int8"}}), "Abort")
    parameter = (edit(FP + "/typed") or {"local_obj": {}})["local_obj"].get("parameters")
    delete(FP + "/typed")
    record("a new tag, and an instance's parameter, given a value without the data type it needs are not called a success either",
           [ok(plain), reads, ok(typed)] == [False, 0, False] and "'made' is Int4" in plain["text"]
           and "stored no value for parameter" in typed["text"], [plain["text"], reads, typed["text"], parameter])
    drop_bound()


def folder(name, *tags):
    return {"name": name, "tagType": "Folder", "tags": list(tags)}


def tree(path, own=False):
    """What is under a path, read back from the gateway: {name: value, or the same for a tag with tags in it}. `own`:
    without the members of an instance that have nothing of their own."""
    def of(tag):
        return {t["name"]: of(t) if "tags" in t or t["tagType"] == "Folder" else t.get("value") for t in tag.get("tags", [])
                if not (own and tag["tagType"] == "UdtInstance" and len(t) == 2)}
    r = call("GET", "/api/tags/export?path=" + q(path))
    return of(json.loads(r["json"]["json"])) if r["status"] == 200 else None


def xml_of(*paths):
    return call("GET", "/api/tags/export?format=xml" + "".join("&path=" + q(p) for p in paths))["json"]["xml"]


def import_xml(base, content, collision="Abort"):
    return call("POST", "/api/tags/import", {"basePath": base, "format": "xml", "collision": collision, "content": content})


def keep_both_checks():
    """An import with Rename of a folder whose name is taken: the platform's own leaves the new folder empty.

    Every case has a folder of its own: the platform can give a tag made at the path of one just deleted the value that one
    had (seen with system.tag.configure and deleteTags alone)."""
    types, boxes = UDT + "_keep", []
    create(TYPES, {"name": types, "tagType": "UdtType", "tags": [atomic("m", value=5)]})
    one = lambda value: {"name": "one", "tagType": "UdtInstance", "typeId": types,  # noqa: E731
                         "tags": [{"name": "m", "tagType": "AtomicTag", "value": value}]}
    old = folder("Area", atomic("a", value=1), one(6), folder("sub", atomic("d", value=2)))
    new = folder("Area", atomic("a", value=100), atomic("b", value=101), one(600), folder("sub", atomic("d", value=200), one(7)))
    was = {"a": 1, "one": {"m": 6}, "sub": {"d": 2}}
    whole = {"a": 100, "b": 101, "one": {"m": 600}, "sub": {"d": 200, "one": {"m": 7}}}

    def fresh(*tags):
        boxes.append(f"{FP}/keepboth{len(boxes)}")
        create(FP, folder(boxes[-1].split("/")[-1], *tags))
        return boxes[-1]

    xml = xml_of(fresh(new) + "/Area")
    seen = []
    for how in (lambda: import_json(box, [new], "Rename"), lambda: import_xml(box, xml, "Rename")):
        box = fresh(old)
        r = how()
        seen.append([ok(r), tree(box), r["text"]])
    record("a JSON and an XML import with Rename of a folder whose name is taken make the new folder complete, its instances and folders in it, and leave the old one as it was",  # noqa: E501 - one literal, read by check_inventory.py
           all(each[:2] == [True, {"Area": was, "Area 1": whole}] for each in seen), seen)

    box = fresh(folder("Area", atomic("a", value=1)), folder("Area 1", atomic("a", value=2)), folder("Beta", atomic("a", value=3)), atomic("t", value=4))
    r = import_json(box, [folder("Area", atomic("a", value=10)), folder("Free", atomic("a", value=20)),
                          folder("BETA", atomic("b", value=30), one(40)), atomic("t", value=50)], "Rename")
    record("...and two such folders in one file, one of them spelled in another case, get the next free name beside a folder and a tag of their own",
           ok(r) is True and tree(box) == {"Area": {"a": 1}, "Area 1": {"a": 2}, "Beta": {"a": 3}, "t": 4, "Area 2": {"a": 10},
                                           "Free": {"a": 20}, "BETA 1": {"b": 30, "one": {"m": 40}}, "t 1": 50}, [r["text"], tree(box)])

    box = fresh(atomic("t", value=4))
    r = import_json(box, [atomic("t", value=50), atomic("t", value=51), atomic("u", value=52), atomic("u", value=53)], "Rename")
    record("...and two tags with one name in the file are both made", ok(r) is True
           and tree(box) == {"t": 4, "t 1": 50, "t 2": 51, "u": 52, "u 1": 53}, [r["text"], tree(box)])

    box = fresh(folder("Area", atomic("a", value=1)))
    r = call("POST", "/api/tags/import", {"basePath": box, "format": "json", "collision": "Rename", "content": json.dumps(
        {"tagType": "Provider", "name": "", "tags": [folder("Area", atomic("a", value=100))]})})
    record("...and so is a folder in the export of a whole tag provider",
           ok(r) is True and tree(box) == {"Area": {"a": 1}, "Area 1": {"a": 100}}, [r["text"], tree(box)])

    # A folder of definitions, the one that builds on another first, and an instance of it.
    group = PFX + "group_a"
    def definitions(value):
        return folder(group, {"name": "Child", "tagType": "UdtType", "typeId": f"{group}/Base",
                              "tags": [{"name": "m", "tagType": "AtomicTag", "value": value + 1}]},
                      {"name": "Base", "tagType": "UdtType", "tags": [atomic("m", value=value), atomic("n", value=value)]})
    user = folder(PFX + "user", {"name": "i", "tagType": "UdtInstance", "typeId": f"{group}/Child",
                                 "tags": [{"name": "n", "tagType": "AtomicTag", "value": 9}]})
    import_json(ROOT, [folder("_types_", definitions(50)), user], "Overwrite")
    xml = xml_of(f"{TYPES}/{group}", ROOT + PFX + "user")
    xml = as_provider(xml)
    seen = []
    for how in (lambda: import_json(ROOT, [user, folder("_types_", definitions(50))], "Rename"), lambda: import_xml(ROOT, xml, "Rename")):
        delete(ROOT + PFX + "user", f"{TYPES}/{group}")
        import_json(TYPES, [definitions(5)], "Overwrite")
        r = how()
        type_id = (edit(ROOT + PFX + "user/i") or {"local_obj": {}})["local_obj"].get("typeId")
        seen.append([ok(r), tree(f"{TYPES}/{group}"), tree(f"{TYPES}/{group} 1"), type_id,
                     [v["value"] for v in read_values(ROOT + PFX + "user/i/m", ROOT + PFX + "user/i/n")], r["text"]])
        delete(f"{TYPES}/{group} 1")
    record("...and so is a taken folder of UDT definitions, which an instance in the same file then goes by",
           all(each[:5] == [True, {"Child": {"m": 6, "n": None}, "Base": {"m": 5, "n": 5}},
                            {"Child": {"m": 51, "n": None}, "Base": {"m": 50, "n": 50}}, f"{group} 1/Child", [51, 9]] for each in seen), seen)
    delete(ROOT + PFX + "user")
    brought = create(ROOT, {"tags": [folder("_types_", definitions(70))]}, "Rename")
    record("a create with Rename that brings _types_ is a 400 and changes no definition",
           brought["status"] == 400 and tree(f"{TYPES}/{group}")["Base"] == {"m": 5, "n": 5}, [brought["text"], tree(f"{TYPES}/{group}")])
    delete(f"{TYPES}/{group}")

    box = fresh(folder("Area", atomic("t", value=1)), atomic("top", value=1))
    before = names(ROOT)
    prop = lambda value: f'<Property name="Value">{value}</Property><Property name="DataType">2</Property>'  # noqa: E731
    legacy = ('<?xml version="1.0" encoding="UTF-8"?><Tags><Tag name="Area" type="Folder" path=""/>'
              f'<Tag name="t" type="DB" path="Area">{prop(3)}</Tag><Tag name="sub" type="Folder" path="Area"/>'
              f'<Tag name="u" type="DB" path="Area/sub">{prop(4)}</Tag><Tag name="top" type="DB" path="">{prop(5)}</Tag></Tags>')
    r = import_xml(box, legacy, "Rename")
    record("a pre-8 XML import with Rename gives the taken folder and tag new names under the chosen folder, and makes nothing elsewhere",
           ok(r) is True and tree(box) == {"Area": {"t": 1}, "top": 1, "Area 1": {"t": 3, "sub": {"u": 4}}, "top 1": 5}
           and names(ROOT) == before, [r["text"], tree(box), names(ROOT)])
    broken = import_xml(box, '<Tags MinVersion="8.0.0"><Tag', "Rename")
    record("broken XML with Rename is a 400", broken["status"] == 400, broken["text"])

    box = fresh()
    r = import_json(box, [folder("mixed", atomic("a", value=1), {"name": "Lost", "tagType": "UdtType", "tags": [atomic("m")]})])
    record("an import whose UDT definition the gateway leaves out of an ordinary folder is not called a success, and names it",
           tree(box) == {"mixed": {"a": 1}} and ok(r) is False and "'mixed/Lost' was not made" in r["text"], [r["text"], tree(box)])
    delete(*boxes)
    delete(f"{TYPES}/{types}")


def exact_number_checks():
    """Whole numbers beyond 2^53 for a UDT instance's members, and text with a space or a plus sign."""
    big, name, inst = 9007199254740993, UDT + "_big", FP + "/big"   # a path for each value: see keep_both_checks
    create(TYPES, {"name": name, "tagType": "UdtType",
                   "parameters": {"kind": {"dataType": "String", "value": "Int8"}, "size": {"dataType": "Integer", "value": 1}},
                   "tags": [atomic("m", "Int8", 5), atomic("many", "Int8Array", [5]), atomic("four", value=5),
                            {**atomic("v", value=5), "dataType": {"bindType": "parameter", "binding": "{kind}"}}]})

    def instance(as_name="big", **values):
        return {"name": as_name, "tagType": "UdtInstance", "typeId": name,
                "tags": [{"name": tag, "tagType": "AtomicTag", "value": value} for tag, value in values.items()]}

    def held(at):
        """The digits as the gateway writes them: Python reads any whole number exactly."""
        return [edit(f"{at}/{tag}")["local_obj"].get("value") for tag in ("m", "many")] + [str(read_values(at + "/v")[0]["value"])]

    seen = []
    for sign, word in ((1, "over"), (-1, "under")):
        want_held = [sign * big, [sign * big, 7, -sign * big], str(sign * big)]
        given = lambda n: instance(word + n, m=sign * big, many=[sign * big, 7, -sign * big], v=sign * big)  # noqa: E731,B023
        for at, how in ((word + "1", lambda: create(FP, given("1"), "Abort")), (word + "2", lambda: import_json(FP, [given("2")])),
                        (word + "in/" + word + "3", lambda: import_json(FP, [folder(word + "in", given("3"))]))):
            r = how()
            now = held(f"{FP}/{at}")
            seen.append([ok(r) is True and now == want_held, r["text"], now])
        delete(*[f"{FP}/{word}{n}" for n in ("1", "2", "in")])
    record("a create and an import of a whole number beyond 2^53 for a new UDT instance's Int8, Int8Array and bound member keep every digit, negative too",
           len(seen) == 6 and all(each[0] for each in seen), seen)

    create(FP, instance())
    seen = []
    for tag, value in (("m", big), ("m", -big), ("many", [big, -big]), ("v", big)):
        now = edit(f"{inst}/{tag}")
        r = save(f"{inst}/{tag}", {**now["local_obj"], "value": value}, now["signature"])
        after = edit(f"{inst}/{tag}")
        stored = after["local_obj"].get("value")
        seen.append([ok(r) is True and stored == value
                     and r["json"].get("signature") == after["signature"], r["text"], stored])
    record("...and so does a save, which hands back the signature of what is stored", all(each[0] for each in seen), seen)
    now = edit(inst)
    r = save(inst, {**now["local_obj"], "documentation": "saved"}, now["signature"])
    record("a save of the instance itself keeps every digit of its members",
           ok(r) is True and edit(inst)["local_obj"].get("documentation") == "saved" and held(inst) == [-big, [big, -big], str(big)], [r["text"], held(inst)])
    delete(inst)

    inst = FP + "/text"
    create(FP, instance("text"))
    seen = []
    for tag, value, reads in (("four", "7 ", 7), ("v", "8 ", 8)):
        now = edit(f"{inst}/{tag}")
        saved = save(f"{inst}/{tag}", {**now["local_obj"], "value": value}, now["signature"])
        seen.append([ok(saved), read_values(f"{inst}/{tag}")[0]["value"] == reads, saved["text"]])
    written = call("POST", "/api/tags/write", {"path": inst + "/four", "value": "9 "})
    seen.append([ok(written), read_values(inst + "/four")[0]["value"] == 9, written["text"]])
    plain = create(FP, atomic("spaced", value="6 "))
    seen.append([ok(plain), read_values(FP + "/spaced")[0]["value"] == 6, plain["text"]])
    record("a whole number sent as text with a space after it is kept as that number by a save, a write and a create",
           all(each[:2] == [True, True] for each in seen), seen)
    delete(FP + "/spaced")

    before = [edit(f"{inst}/{tag}")["local_obj"] for tag in ("four", "v")]
    seen = []
    for tag in ("four", "v"):
        now = edit(f"{inst}/{tag}")
        seen.append(save(f"{inst}/{tag}", {**now["local_obj"], "value": "+5"}, now["signature"]))
    other = instance("plus", four="+5")
    seen += [create(FP, other, "Abort"), import_json(FP, [other])]
    record("text with a plus sign in front, which the gateway would drop, is a 400 on a save, a create and an import, and changes nothing",
           all(r["status"] == 400 and "plus sign" in r["text"] for r in seen) and not exists(FP + "/plus")
           and [edit(f"{inst}/{tag}")["local_obj"] for tag in ("four", "v")] == before, [r["text"] for r in seen])
    delete(FP + "/plus")

    more = {"size": {"dataType": "Integer", "value": 2}, "colour": {"dataType": "String", "value": "red"}}
    now = edit(inst)
    seen = [save(inst, {**now["local_obj"], "parameters": more}, now["signature"])]
    kept = [edit(inst)["local_obj"].get("parameters")]
    for how in (lambda c: create(FP, c, "Abort"), lambda c: import_json(FP, [c]), lambda c: import_json(FP, [c], "Ignore")):
        delete(inst)
        inst = f"{FP}/more{len(seen)}"
        seen.append(how({**instance(f"more{len(seen)}"), "parameters": more}))
        kept.append(edit(inst)["local_obj"].get("parameters"))
    record("a UDT parameter that the definition does not have is named by a save, a create and an import, which are not called a success",
           kept == [{"size": more["size"]}] * 4 and all(
               ok(r) is False and "colour" in r["text"] and "no such parameter" in r["text"] and "size" not in r["text"] for r in seen),
           [[r["text"] for r in seen], kept])
    delete(inst, f"{TYPES}/{name}")


def skip_checks():
    """Skip (Ignore) leaves out what a new instance's members are given, also where the definition has no value."""
    name, made = UDT + "_skip", FP + "/skip"
    empty = [("Float8", 1.5), ("String", "text"), ("Boolean", True), ("Int4", 3), ("Int4Array", [1, 2])]
    create(TYPES, {"name": name, "tagType": "UdtType", "tags": [
        *[{"name": kind, "tagType": "AtomicTag", "valueSource": "memory", "dataType": kind} for kind, _ in empty],
        atomic("same", value=5), atomic("list", "Int4Array", [1, 2]), atomic("equal", "Int4Array", [1, 2])]})

    def instance(as_name, *given, **more):
        return {"name": as_name, "tagType": "UdtInstance", "typeId": name,
                "tags": [{"name": tag, "tagType": "AtomicTag", "value": value} for tag, value in given] + more.pop("tags", [])}

    given = [*empty, ("same", 5), ("list", [1, 3]), ("equal", [1, 2])]
    # An export of one that has them, under the name the import is to give it.
    create(FP, folder("source", instance("skip3", *given)))
    xml = xml_of(FP + "/source/skip3")
    seen = []
    for at, how in (("skip1", lambda c: import_json(FP, [c], "Ignore")), ("skip2", lambda c: create(FP, c, "Ignore")),
                    ("skip3", lambda c: import_xml(FP, xml, "Ignore"))):
        r = how(instance(at, *given))
        said = [each for each in r["json"]["results"] if "was not kept" in each]
        seen.append([ok(r), sorted(each.split("'")[1] for each in said) == sorted(f"{at}/{tag}" for tag in [k for k, _ in empty] + ["list"]),
                     read_values(f"{FP}/{at}/Float8")[0]["value"], said])
        delete(f"{FP}/{at}")
    delete(FP + "/source")
    record("with Ignore a value is named too where the definition has none, or another list: a number, text, a Boolean and an array, from JSON and from XML",
           all(each[:3] == [False, True, None] for each in seen), seen)
    r = import_json(FP, [instance("skip", tags=[{"name": "same", "tagType": "AtomicTag", "enabled": False, "documentation": "mine"}])], "Ignore")
    stored = edit(made + "/same")["local_obj"]
    record("...and so is a property that a member was given",
           "enabled" not in stored and ok(r) is False and "'skip/same'" in r["text"] and "enabled" in r["text"] and "documentation" in r["text"],
           [r["text"], stored])
    delete(made, f"{TYPES}/{name}")

    # What is left out and is the definition's anyway loses nothing.
    table = {"columns": [{"name": "a", "type": "java.lang.Integer"}], "rows": [[1], [2]]}
    other = {**table, "rows": [[1], [3]]}
    create(TYPES, {"name": name, "tagType": "UdtType", "tags": [
        atomic("same", value=5, documentation="ours", engUnit="kW"), {**atomic("table", "DataSet"), "value": table},
        {**atomic("table2", "DataSet"), "value": table}]})

    def member(tag, **given):
        return {"name": tag, "tagType": "AtomicTag", **given}

    given = instance("equal", tags=[member("same", documentation="ours", enabled=True, engUnit="kW"), member("table", value=table)])
    create(FP, folder("source", instance("equalx", tags=[member("same", documentation="ours", engUnit="kW")])))
    xml = xml_of(FP + "/source/equalx")
    equal = [import_json(FP, [given], "Ignore"), create(FP, {**given, "name": "equal2"}, "Ignore"), import_xml(FP, xml, "Ignore")]
    differs = import_json(FP, [instance("differs", tags=[member("same", documentation="ours", engUnit="MW"), member("table", value=table),
                                                         member("table2", value=other)])], "Ignore")
    left = [edit(f"{FP}/{at}/same")["local_obj"] for at in ("equal", "equal2", "equalx", "differs")]
    said = [each for each in differs["json"]["results"] if "not kept" in each]
    record("...but not what the definition, or the default, has in the same way: a property and a table; of the others only the one that differs is",
           left == [{"name": "same", "tagType": "AtomicTag"}] * 4 and [ok(r) for r in equal] == [True] * 3
           and ok(differs) is False and len(said) == 2 and any(each.startswith("engUnit: ") for each in said)
           and any("'differs/table2'" in each for each in said), [[r["text"] for r in equal], said, left])
    more = import_json(TYPES, [{"name": name, "tagType": "UdtType", "tags": [atomic("same", value=5), atomic("extra", value=1)]}], "Ignore")
    record("an import with Ignore of a definition that is there adds the member that only the file's has, and names nothing",
           ok(more) is True and tree(f"{TYPES}/{name}").get("extra") == 1, [more["text"], tree(f"{TYPES}/{name}")])
    delete(*[f"{FP}/{at}" for at in ("source", "equal", "equal2", "equalx", "differs")], f"{TYPES}/{name}")

    # Finding a stored tag must not take a look at every other one: eight times the tags then take sixty-four times as long.
    took = {}
    for count in (1500, 12000):
        many = [folder(f"many{count}", *[atomic(f"t{i}", value=i) for i in range(count)])]
        import_json(FP, many, "Overwrite")
        for policy in ("Overwrite", "Ignore", "Overwrite", "Ignore"):
            start = time.time()
            r = import_json(FP, many, policy)
            assert ok(r), r["text"][:300]
            took[policy, count] = min(took.get((policy, count), 1e9), time.time() - start)
        delete(f"{FP}/many{count}")
    record("an import of 12000 tags that are there takes no more than sixteen times as long as one of 1500, with Ignore and with Overwrite",
           all(took[policy, 12000] < 16 * took[policy, 1500] for policy in ("Ignore", "Overwrite")), took)


def stop_file(letter, value=50):
    """A file of definitions, one in a folder and one beside it, with a folder of tags beside them. The names are used once."""
    group, lone, top = f"{PFX}stop_{letter}g", f"{PFX}stop_{letter}d", f"{PFX}stop_{letter}"
    udt = lambda name, *more: {"name": name, "tagType": "UdtType", "tags": [atomic("m", value=value), *more]}  # noqa: E731
    tags = folder(top, atomic("a", value=value), {"name": "i", "tagType": "UdtInstance", "typeId": f"{group}/K",
                                                  "tags": [{"name": "m", "tagType": "AtomicTag", "value": value + 1}]})
    return group, lone, top, [folder("_types_", folder(group, udt("K")), udt(lone)), tags]


def as_provider(xml):
    """An export's tags in the wrapper that the export of a whole provider has."""
    start, end = xml.index("<Tag "), xml.rindex("</Tags>")
    return xml[:start] + '<Tag name="" type="Provider"><Tags>' + xml[start:end] + "</Tags></Tag></Tags>"


def stop_checks():
    """Abort: the platform makes what is new, puts it in the folders that are there too, and leaves out each other tag that is."""
    def gone(group, lone, top):
        delete(ROOT + top, f"{TYPES}/{group}", f"{TYPES}/{lone}")

    def provider_json(tags):
        return call("POST", "/api/tags/import", {"basePath": ROOT, "format": "json", "collision": "Abort",
                                                 "content": json.dumps({"tagType": "Provider", "name": "", "tags": tags})})

    def exported(letter):
        """The same file as XML, exported from the gateway, which then does not have it any more."""
        # Under other names: a tag made where one was deleted a moment before can get the deleted one's value.
        group, lone, top, tags = stop_file(letter + "x")
        import_json(ROOT, tags, "Overwrite")
        xml = xml_of(f"{TYPES}/{group}", f"{TYPES}/{lone}", ROOT + top)
        gone(group, lone, top)
        return xml.replace(f"stop_{letter}x", f"stop_{letter}")

    def ways(first):
        """(names, how to import) for JSON, XML and both forms of a whole provider's export"""
        letters = [chr(ord(first) + n) for n in range(4)]
        made = [stop_file(letter) for letter in letters]
        xml = {n: exported(letters[n]) for n in (1, 3)}
        return [(made[0][:3], lambda: import_json(ROOT, made[0][3])), (made[1][:3], lambda: import_xml(ROOT, xml[1])),
                (made[2][:3], lambda: provider_json(made[2][3])), (made[3][:3], lambda: import_xml(ROOT, as_provider(xml[3])))]

    def held(group, lone, top):
        return [tree(f"{TYPES}/{group}"), tree(f"{TYPES}/{lone}"), tree(ROOT + top)]

    whole = [{"K": {"m": 50}}, {"m": 50}, {"a": 50, "i": {"m": 51}}]
    seen = []
    for at, how in ways("a"):
        r = how()
        seen.append([ok(r), held(*at), r["text"]])
        again = how()
        seen[-1] += [ok(again), held(*at), again["json"]["results"][-1], again["json"].get("notKept"), at]
        gone(*at)
    record("an import with Abort of a file with _types_ and a folder beside it, none of it there, is a success: JSON, XML and the export of a whole provider",
           len(seen) == 4 and all(each[:2] == [True, whole] for each in seen), [each[:3] for each in seen])
    record("...and the same import again says which were there, that nothing was made, and changes nothing",
           all(each[3:5] == [False, whole] and each[6] is None and each[5].endswith("were not imported; nothing was made")
               and " and 1 more were there already" in each[5] and len(set(each[5].split("'")[1::2])) == 3
               and set(each[5].split("'")[1::2]) < {f"_types_/{each[7][0]}/K", f"_types_/{each[7][1]}", each[7][2] + "/a", each[7][2] + "/i"}
               for each in seen), [each[3:] for each in seen])

    seen = []
    for (group, lone, top), how in ways("e"):
        # The folders are there, and none of the file's tags.
        import_json(ROOT, [folder("_types_", folder(group, {"name": "Old", "tagType": "UdtType", "tags": [atomic("m", value=1)]})),
                           folder(top, atomic("old", value=1))], "Overwrite")
        r = how()
        seen.append([ok(r), held(group, lone, top), r["text"]])
        gone(group, lone, top)
    record("...and so is one that only adds to folders that are there",
           all(each[:2] == [True, [{"Old": {"m": 1}, "K": {"m": 50}}, {"m": 50}, {"old": 1, "a": 50, "i": {"m": 51}}]] for each in seen), seen)

    seen = []
    for (group, lone, top), how in ways("i"):
        import_json(ROOT, [folder("_types_", {"name": lone, "tagType": "UdtType", "tags": [atomic("m", value=1)]}),
                           folder(top, atomic("a", value=1))], "Overwrite")
        r = how()
        said = [each for each in r["json"]["results"] if each != "Good"]
        seen.append([ok(r), held(group, lone, top) == [{"K": {"m": 50}}, {"m": 1}, {"a": 1, "i": {"m": 51}}],
                     len(said) == 1 and sorted(said[0].split(" were there")[0].split(", ")) == sorted([f"'_types_/{lone}'", f"'{top}/a'"])
                     and said[0].endswith("; everything else in the file was made"), said, held(group, lone, top)])
        gone(group, lone, top)
    record("...while one that meets a definition and a tag that are there names those two and no other, says the rest was made, and leaves them as they were",
           all(each[:3] == [False, True, True] for each in seen), seen)

    group, lone, top, tags = stop_file("m")
    import_json(ROOT, [folder("_types_", folder(group, {"name": "K", "tagType": "UdtType", "tags": [atomic("m", value=1)]}))], "Overwrite")
    tags[1]["tags"][1]["tags"].append({"name": "new", "tagType": "AtomicTag", "value": 3})   # the definition there has no such member
    r = import_json(ROOT, tags)
    record("...and with something else refused as well it does not say that the rest was made",
           ok(r) is False and f"'_types_/{group}/K' was there already and was not imported" in r["json"]["results"]
           and "Bad_Unsupported" in r["text"] and "everything else" not in r["text"], r["text"])
    gone(group, lone, top)


def null_checks():
    """An explicit null is an override: without it a member has its definition's value again."""
    name = UDT + "_null"
    create(TYPES, {"name": name, "tagType": "UdtType", "tags": [
        atomic("m", value=5, documentation="ours", engUnit="kW"), atomic("s", "String", "abc"), atomic("big", "Int8", 5)]})
    document = {"a": None, "b": 1, "c": {"d": [None]}}

    def instance(at, **more):
        return {"name": at, "tagType": "UdtInstance", "typeId": name, "tags": [
            {"name": "m", "tagType": "AtomicTag", "value": None, "documentation": None, "engUnit": None},
            {"name": "s", "tagType": "AtomicTag", "value": None}, {"name": "big", "tagType": "AtomicTag", "value": 9007199254740993}], **more}

    def held(at):
        m = edit(f"{FP}/{at}/n/m")["local_obj"]
        return [m.get("value", "none"), m.get("documentation", "none"), m.get("engUnit", "none"),
                *[each["value"] for each in read_values(f"{FP}/{at}/n/m", f"{FP}/{at}/n/s")], edit(f"{FP}/{at}/doc")["local_obj"].get("value")]

    kept = [None, None, None, None, None, document]
    file = lambda at: folder(at, instance("n"), {**atomic("doc", "Document"), "value": document})  # noqa: E731
    seen = []
    for choice in ("Abort", "Overwrite", "Rename", "MergeOverwrite"):
        at = "null" + choice
        for how, r in (("import", import_json(FP, [file(at)], choice)), ("create", create(FP, file(at + "c"), choice))):
            seen.append([ok(r) is True and held(at + "c" * (how == "create")) == kept, choice, how, r["text"], held(at + "c" * (how == "create"))])
    # Taken: the file is written again with the new name.
    r = import_json(FP, [file("nullRename")], "Rename")
    seen.append([ok(r) is True and held("nullRename 1") == kept, "Rename, taken", r["text"], held("nullRename 1")])
    record("an explicit null in a member's value and settings and in a Document is kept by an import and a create with every choice that writes it, beside a large number too",  # noqa: E501 - one literal, read by check_inventory.py
           len(seen) == 9 and all(each[0] for each in seen), [each for each in seen if not each[0]] or seen[0])
    r = import_json(FP, [instance("nullSkip")], "Ignore")
    reads = [v["value"] for v in read_values(FP + "/nullSkip/m", FP + "/nullSkip/s")]
    record("...and with Ignore, which leaves it out, it is named",
           reads == [5, "abc"] and ok(r) is False and all(f"null was not kept: the gateway reads {has} for 'nullSkip/{tag}'" in each
                                                         for tag, has, each in (("m", 5, "".join(r["json"]["results"])), ("s", '"abc"', "".join(r["json"]["results"]))))
           and "documentation" in r["text"] and "engUnit" in r["text"], [reads, r["text"]])

    out = call("GET", "/api/tags/export?path=" + q(FP + "/nullAbort"))["json"]["json"]
    back = import_json(FP, [{**json.loads(out), "name": "nullBack"}])
    record("the JSON export writes every null, and importing it gives the same",
           ok(back) is True and held("nullBack") == kept and '"documentation": null' in out and '"a": null' in out, [back["text"], held("nullBack"), out])
    at = FP + "/nullAbort/n"
    seen = []
    for path in (at + "/m", at):
        now = edit(path)
        r = save(path, {**now["local_obj"], "enabled": False}, now["signature"])
        seen.append([ok(r), "signature" in r["json"], held("nullAbort") == kept, edit(path)["local_obj"].get("enabled"), r["text"]])
    record("a save of a member with a null, and of its instance, for another setting keeps every null", all(each[:4] == [True, True, True, False] for each in seen), seen)
    create(TYPES, {"name": name + "2", "tagType": "UdtType", "tags": [atomic("list", "Int4Array", [5])]})
    r = create(FP, {"name": "holes", "tagType": "UdtInstance", "typeId": name + "2", "tags": [{"name": "list", "tagType": "AtomicTag", "value": [1, None]}]})
    stored = edit(FP + "/holes/list")["local_obj"].get("value")
    record("a null in a member's list of whole numbers, which the gateway stores as 0, is named", stored == [1, 0] and ok(r) is False and "without the null" in r["text"],
           [stored, r["text"]])
    delete(*[f"{FP}/null{choice}{more}" for choice in ("Abort", "Overwrite", "Rename", "MergeOverwrite") for more in ("", "c")],
           FP + "/nullRename 1", FP + "/nullSkip", FP + "/nullBack", FP + "/holes", f"{TYPES}/{name}", f"{TYPES}/{name}2")


def new_name_checks():
    """Keep both with numbered names, one definition, and other imports at the same time."""
    name, box = UDT + "_names", FP + "/names"
    create(TYPES, {"name": name, "tagType": "UdtType", "parameters": {"p": {"dataType": "String", "value": "x"}}, "tags": [atomic("m", value=5)]})

    def motor(at, value):
        return {"name": at, "tagType": "UdtInstance", "typeId": name, "tags": [{"name": "m", "tagType": "AtomicTag", "value": value}]}

    motors = [f"Motor{n}" for n in range(1, 11)]
    seen = []
    for n in range(5):
        create(FP, folder(f"names{n}", *[motor(at, 1) for at in motors]))
        r = import_json(box + str(n), [motor(at, 101 + i) for i, at in enumerate(motors)], "Rename")
        now = tree(box + str(n))
        seen.append([ok(r) is True and now == {**{at: {"m": 1} for at in motors}, **{f"Motor{n}": {"m": 90 + n} for n in range(11, 21)}},
                     r["text"], now])
        delete(box + str(n))
    record("ten numbered instances whose names are taken are all made with Rename, each with its own value, five times over",
           all(each[0] for each in seen), [each for each in seen if not each[0]] or seen[0])
    create(FP, folder("names", motor("Motor1", 1), atomic("Pump", value=1)))
    r = import_json(box, [motor("Motor1", 100), motor("Motor2", 200), atomic("Pump", value=3), atomic("Pump 1", value=4)], "Rename")
    record("...and where only some are taken every tag is made and nothing is said to be lost",
           ok(r) is True and tree(box) == {"Motor1": {"m": 1}, "Pump": 1, "Motor3": {"m": 100}, "Motor2": {"m": 200}, "Pump 2": 3, "Pump 1": 4},
           [r["text"], tree(box)])
    delete(box)

    one, group = PFX + "own_a", PFX + "own_g"
    seen = []
    for letter, how in (("j", "json"), ("x", "xml")):
        lone, both, use = f"{one}{letter}", f"{group}{letter}", f"{PFX}use_{letter}"
        file = [folder("_types_", folder(both, {"name": "K", "tagType": "UdtType", "tags": [atomic("m", value=60)]}),
                       {"name": lone, "tagType": "UdtType", "tags": [atomic("m", value=50)]}),
                folder(use, {"name": "i", "tagType": "UdtInstance", "typeId": lone}, {"name": "j", "tagType": "UdtInstance", "typeId": f"[default]_types_/{both}/K"},
                       {"name": "other", "tagType": "UdtInstance", "typeId": f"{both}/Other"})]
        there = [folder("_types_", folder(both, *[{"name": at, "tagType": "UdtType", "tags": [atomic("m", value=6)]} for at in ("K", "Other")]),
                        {"name": lone, "tagType": "UdtType", "tags": [atomic("m", value=5)]})]
        if how == "xml":
            # Exported while the gateway has the file's own; `Other` is there for the instance only.
            import_json(ROOT, [*there, *file], "Overwrite")
            import_json(ROOT, file, "Overwrite")
            delete(f"{TYPES}/{both}/Other")
            content = xml_of(f"{TYPES}/{both}", f"{TYPES}/{lone}", ROOT + use)
            delete(ROOT + use, f"{TYPES}/{both}", f"{TYPES}/{lone}")
        import_json(ROOT, there, "Overwrite")
        r = import_json(ROOT, file, "Rename") if how == "json" else import_xml(ROOT, content, "Rename")
        seen.append([ok(r), [(edit(f"{ROOT}{use}/{at}") or {"local_obj": {}})["local_obj"].get("typeId", "").replace("[default]_types_/", "") for at in ("i", "j", "other")]
                     == [f"{lone} 1", f"{both} 1/K", f"{both}/Other"],
                     [v["value"] for v in read_values(*[f"{ROOT}{use}/{at}/m" for at in ("i", "j", "other")])], r["text"]])
        delete(ROOT + use, *[f"{TYPES}/{at}" for at in (both, both + " 1", lone, lone + " 1")])
    record("with Rename a taken definition gets a new name too, and the file's instances go by the file's own; one it does not have stays the gateway's",
           all(each[:3] == [True, True, [50, 60, 6]] for each in seen), seen)

    create(FP, folder("names", folder("Area", atomic("a", value=1))))
    file = [folder("Area", atomic("a", value=100), motor("one", 600), folder("sub", atomic("d", value=7)))]
    body = {"basePath": box, "format": "json", "collision": "Rename", "content": json.dumps({"tags": file})}
    answers = C.page.evaluate("""async ([url, body, csrf]) => Promise.all([1, 2, 3, 4].map(() => fetch(url, {method: 'POST', credentials: 'include',
        headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf}, body: JSON.stringify(body)}).then((r) => r.json())))""",
                              [SPA + "/api/tags/import", body, C.csrf])
    whole = {"a": 100, "one": {"m": 600}, "sub": {"d": 7}}
    record("four imports of one file at the same time, with Rename, each make a whole folder of their own",
           [each.get("ok") for each in answers] == [True] * 4 and tree(box) == {"Area": {"a": 1}, **{f"Area {n}": whole for n in range(1, 5)}},
           [answers, tree(box)])
    delete(box, f"{TYPES}/{name}")


def whole_truth_checks():
    """What the platform answers Good for, and does otherwise."""
    name, box = UDT + "_truth", FP + "/truth"
    create(TYPES, {"name": name, "tagType": "UdtType", "tags": [atomic("m", value=5), atomic("d", "Document"), atomic("n", "Int8", 9007199254740992),
                                                               {**atomic("t", "DataSet"), "value": {"columns": [{"name": "a", "type": "java.lang.Integer"}], "rows": [[1], [2]]}}]})
    member = lambda tag, **given: {"name": tag, "tagType": "AtomicTag", **given}  # noqa: E731
    made = lambda at, *tags, **more: {"name": at, "tagType": "UdtInstance", "typeId": name, "tags": list(tags), **more}  # noqa: E731

    create(FP, folder("truth", folder("sub", atomic("old", value=1)), made("i", member("m", value=6)), atomic("plain", value=1)))
    r = import_json(box, [atomic("sub", value=4), atomic("i", value=4), folder("plain")], "MergeOverwrite")
    record("an import with MergeOverwrite of one kind of tag over another, which the gateway leaves as it is, names each and is not called a success",
           ok(r) is False and tree(box, own=True) == {"sub": {"old": 1}, "i": {"m": 6}, "plain": 1}
           and all(f"'{at}' was not made: what is there is {kind}" in r["text"] for at, kind in (("sub", "a folder"), ("i", "a UDT instance"), ("plain", "a tag"))),
           [r["text"], tree(box)])
    nested = [[9007199254740993, 1], [1, 2]]
    r = import_json(box, [made("list", member("d", value=nested))])
    record("a large whole number in a list in a list, which only a Document holds, stays a number",
           ok(r) is True and edit(box + "/list/d")["local_obj"].get("value") == nested, [r["text"], edit(box + "/list/d")["local_obj"]])
    seen = []
    for choice in ("Abort", "Overwrite", "Ignore", "MergeOverwrite"):
        r = import_json(box, [folder("twice" + choice, atomic("x", value=1), atomic("X", value=2))], choice)
        seen.append([ok(r) is False and f"'twice{choice}/X' is in the file twice" in r["text"], r["text"], tree(f"{box}/twice{choice}")])
    record("a tag that is in a folder of the file twice is named, with every choice but Rename, which keeps the first",
           all(each[0] for each in seen) and ok(import_json(box, [folder("twiceRename", atomic("x", value=1), atomic("x", value=2))], "Rename")) is False, seen)

    # An Overwrite keeps the old value when only one of the two tags says "enabled": true.
    seen = []
    for n, (there, sent) in enumerate((({}, {"enabled": True}), ({"enabled": True}, {}))):
        for how in ("import", "create", "save"):
            for path, first, second in ((f"on{n}{how}", atomic(f"on{n}{how}", value=1, **there), atomic(f"on{n}{how}", "String", "new", **sent)),
                                        (f"in{n}{how}/m", made(f"in{n}{how}", member("m", value=6, **there)), made(f"in{n}{how}", member("m", value=7, **sent)))):
                create(box, first)
                if how == "save":
                    now = edit(f"{box}/{path}")
                    one = {key: each for key, each in now["local_obj"].items() if key != "enabled"}
                    r = save(f"{box}/{path}", {**one, **(second if "/" not in path else second["tags"][0])}, now["signature"])
                else:
                    r = import_json(box, [second], "Overwrite") if how == "import" else create(box, second)
                has = edit(f"{box}/{path}")["local_obj"].get("value")
                seen.append([ok(r) is True and has == (7 if "/" in path else "new"), path, has, r["text"]])
    record("a new value that comes with, or without, an explicit enabled: true is stored by an import with Overwrite, a create and a save",
           len(seen) == 12 and all(each[0] for each in seen), [each for each in seen if not each[0]] or seen[0])

    other = {"name": name + "2", "tagType": "UdtType", "tags": [atomic("m", "Boolean", True)]}
    create(TYPES, other)
    create(box, made("moves", member("m", value=9, documentation="mine")))
    r = import_json(box, [{**made("moves"), "typeId": name + "2"}], "MergeOverwrite")
    record("a merge that gives an instance another definition says that its members' own values are not kept",
           edit(box + "/moves")["local_obj"]["typeId"] == name + "2" and ok(r) is False and "'moves' goes by another definition now" in r["text"], r["text"])

    # A Document in a tag that becomes a DataSet: the platform makes it a table with the Document in its one cell, which its own
    # JSON writer never gets to the end of.
    was = {"a": [1, None]}
    create(TYPES, {"name": name + "4", "tagType": "UdtType", "tags": [member("m", valueSource="memory", dataType="Document")]})
    create(box, folder("tables", atomic("merged", "Document", was), {**made("i", member("m", value=was)), "typeId": name + "4"}))
    seen = [import_json(box + "/tables", [{"name": "merged", "tagType": "AtomicTag", "dataType": "DataSet"}], "MergeOverwrite")]
    definition = edit(f"{TYPES}/{name}4/m")
    seen.append(save(f"{TYPES}/{name}4/m", {**definition["local_obj"], "dataType": "DataSet"}, definition["signature"]))
    out = [call("GET", f"/api/tags/export?format={form}&path=" + q(box + "/tables"))["status"] for form in ("json", "xml")]
    cells = []
    for at in ("merged", "i/m"):
        now = edit(f"{box}/tables/{at}") or {"local_obj": {}, "signature": ""}
        saved = save(f"{box}/tables/{at}", {**now["local_obj"], "documentation": "typed"}, now["signature"])
        has = (edit(f"{box}/tables/{at}") or {"local_obj": {}})["local_obj"].get("value")
        table = json.loads(has) if isinstance(has, str) else {}
        cells.append([ok(saved), [json.loads(each) for line in table.get("rows", []) for each in line]])
    record("a tag with a Document that becomes a DataSet, by a merge or because its definition did, is still read, saved and exported, with the Document as text in the table",  # noqa: E501 - one literal, read by check_inventory.py
           [ok(r) for r in seen] == [False, False] and all(f"tables/{at}' had" in r["text"] and "has a table now" in r["text"] for at, r in zip(("merged", "i/m"), seen)) and cells == [[True, [was]]] * 2 and out == [200, 200], [[r["text"][:200] for r in seen], cells, out])

    # Ignore: a definition that is there gets the file's new members, and their overrides are left out.
    create(TYPES, {"name": name + "3", "tagType": "UdtType", "tags": [atomic("x")]})
    r = import_json(TYPES, [{"name": name + "3", "tagType": "UdtType", "tags": [atomic("x"), made("in", member("m", value=9))]}], "Ignore")
    record("...and one with Ignore that adds a member to a definition names what that member was given and did not get",
           ok(r) is False and edit(f"{TYPES}/{name}3/in/m")["local_obj"].get("value") is None and f"9 was not kept: the gateway reads 5 for '{name}3/in/m'" in r["text"], r["text"])
    r = import_json(box, [made("digit", member("n", value=9007199254740993))], "Ignore")
    record("...and a whole number that differs from the definition's in its last digit is named by an import with Ignore",
           ok(r) is False and "9007199254740993 was not kept: the gateway reads 9007199254740992 for 'digit/n'" in r["text"], r["text"])

    table = {"columns": [{"name": "a", "type": "java.lang.Integer"}], "rows": [[1], [2]]}
    create(FP, folder("source", made("tabled", member("t", value=table), member("m", value=1234567)), made("null", member("m", value=30000))))
    xml = [xml_of(f"{FP}/source/{at}") for at in ("tabled", "null")]
    r = import_xml(box, xml[0], "Ignore")
    record("an import of XML with Ignore does not name a table that is the definition's, and does name a large number, which such a file writes with commas",
           "1,234,567" in xml[0] and ok(r) is False and "tabled/t" not in r["text"] and "'tabled/m'" in r["text"], [r["text"], xml[0]])
    seen = [import_xml(box, xml[0].replace("tabled", "commas")), import_xml(box, xml[1].replace(">30,000<", ">3,000,000,000<").replace('"null"', '"nulled"'))]
    record("...and one with Abort takes that number as it is, and does not say that everything was made where a value became none",
           ok(seen[0]) is True and edit(box + "/commas/m")["local_obj"].get("value") == 1234567
           and edit(box + "/nulled/m")["local_obj"].get("value") is None and ok(seen[1]) is False and "stored no value for 'nulled/m'" in seen[1]["text"],
           [each["text"] for each in seen])
    delete(box, FP + "/source", *[f"{TYPES}/{name}{n}" for n in ("", "2", "3")])

    # The platform's import takes a folder without a tag for one of definitions.
    root, seen = PFX + "bare", []
    empty = folder(root, folder("in", folder("deep")), folder("beside"))
    create(FP, folder("source", empty))
    xml = xml_of(f"{FP}/source/{root}")
    for how in (lambda: import_json(ROOT, [empty]), lambda: import_xml(ROOT, xml), lambda: import_json(ROOT, [empty], "Rename")):
        r = how()
        seen.append([ok(r), tree(ROOT + root), tree(f"{ROOT}{root} 1"), exists(f"{TYPES}/{root}"), r["text"]])
    beside = import_json(FP + "/source", [folder("bare", folder("in")), atomic("tag", value=3)])
    under = tree(FP + "/source")
    delete(ROOT + root, f"{ROOT}{root} 1", FP + "/source")
    bare = {"in": {"deep": {}}, "beside": {}}
    record("a folder without a tag in it that is imported into the provider itself is made there, not among the definitions, from JSON and from XML",
           [each[:4] for each in seen] == [[True, bare, None, False], [True, bare, None, False], [True, bare, bare, False]], seen)
    record("...and into another folder it is made as well, with what is beside it in the file",
           ok(beside) is True and under.get("bare") == {"in": {}} and under.get("tag") == 3, [beside["text"], under])


def as_sent_checks():
    """A tag has the value it was sent, or the answer says which one it has; and what somebody else writes is theirs."""
    name, box = UDT + "_sent", FP + "/sent"
    create(TYPES, {"name": name, "tagType": "UdtType", "tags": [atomic("on", "Boolean", False), atomic("f", "Float8", 1.5)]})
    member = lambda tag, value: {"name": tag, "tagType": "AtomicTag", "value": value}  # noqa: E731
    made = lambda at, *tags: {"name": at, "tagType": "UdtInstance", "typeId": name, "tags": list(tags)}  # noqa: E731
    stored = lambda at: edit(f"{box}/{at}")["local_obj"].get("value", "none")  # noqa: E731

    # Text for a date or a Boolean, over a value that is there
    seen = []
    for how in ("Overwrite", "MergeOverwrite"):
        create(FP, folder("sent", atomic("d", "DateTime", 1), atomic("on", "Boolean", False)))
        r = import_json(box, [atomic("d", "DateTime", "2026-01-01 00:00:00"), atomic("on", "Boolean", "True")], how)
        seen.append([ok(r), r["json"]["results"], stored("d"), stored("on")])
        delete(box)
    record("text for a date and for a Boolean, over tags with other values, is stored and called a success by an import with Overwrite and MergeOverwrite",
           seen == [[True, ["Good", "Good"], 1767225600000, True]] * 2, seen)

    # Somebody else's write: thirty tags' own scripts answer their first 5 with 777. Another tag has to be saved again in the
    # same import.
    answers = {"eventScripts": [{"eventid": "valueChanged", "script":
               "\tonce = str(tagPath) + '_once'\n\tif currentValue.value == 5 and system.tag.readBlocking([once])[0].value == 0:\n"
               "\t\tsystem.tag.writeBlocking([str(tagPath), once], [777, 1])"}]}
    theirs, others = range(0, 3000, 100), [n for n in range(3000) if n % 100]
    create(FP, folder("sent", atomic("again", value=1), *[atomic(f"t{n}_once", value=0) for n in theirs],
                      *[{**atomic(f"t{n}", value=1), **answers} if n in theirs else atomic(f"t{n}", value=1) for n in range(3000)]))
    r = import_json(box, [atomic("again", value=2, enabled=True), *[{**atomic(f"t{n}", value=5), **(answers if n in theirs else {})} for n in range(3000)]], "Overwrite")
    until(lambda: all(each["value"] == 777 for each in read_values(*[f"{box}/t{n}" for n in theirs])), 6)
    time.sleep(0.5)
    has = tree(box)
    record("a value that a script writes while an import with Overwrite runs, or just after it, stays, though another tag has to be saved again",
           ok(r) is True and has["again"] == 2 and [has[f"t{n}"] for n in theirs] == [777] * 30 and all(has[f"t{n}"] == 5 for n in others),
           [[each for each in r["json"]["results"] if each != "Good"][:3], has["again"], [has[f"t{n}"] for n in theirs]])
    delete(box)

    # A tag that was a memory tag, is something else, and becomes one again: the platform has the old value ready
    kinds = {"expr": {"expression": "3+1"}, "opc": {"opcServer": "Ignition OPC UA Server", "opcItemPath": "x"}}
    create(FP, folder("sent"))
    seen = []
    for kind, given in kinds.items():
        for how in ("import", "merge", "save"):
            for data_type, old, new in (("Int4", 12, 2), ("String", "a", "b")):
                at = f"{kind}{how}{data_type}"
                create(box, atomic(at, data_type, old))
                create(box, {"name": at, "tagType": "AtomicTag", "valueSource": kind, "dataType": data_type, **given})
                if how == "save":
                    now = edit(f"{box}/{at}")
                    r = save(f"{box}/{at}", atomic(at, data_type, new), now["signature"])
                else:
                    r = import_json(box, [atomic(at, data_type, new)], "Overwrite" if how == "import" else "MergeOverwrite")
                seen.append([ok(r) is True and stored(at) == new and read_values(f"{box}/{at}")[0]["value"] == new, at, stored(at), r["text"][:120]])
    record("a tag that becomes a memory tag again, from an expression or OPC, has the value it was sent by an import with Overwrite, with MergeOverwrite and a save",
           len(seen) == 12 and all(each[0] for each in seen), [each for each in seen if not each[0]] or seen[0])

    # 0 and 1 for a Boolean
    seen = []
    for n, (one, wants) in enumerate(((1, True), (0, False), ("1", True), ("FALSE", False))):
        ways = [create(box, atomic(f"c{n}", "Boolean", one)), import_json(box, [atomic(f"i{n}", "Boolean", one)], "Abort"),
                import_json(box, [made(f"u{n}", member("on", one))], "Abort")]
        for at in (f"m{n}", f"s{n}", f"w{n}"):
            create(box, atomic(at, "Boolean", not wants))
        ways.append(import_json(box, [member(f"m{n}", one)], "MergeOverwrite"))
        now = edit(f"{box}/s{n}")
        ways.append(save(f"{box}/s{n}", {**now["local_obj"], "value": one}, now["signature"]))
        ways.append(call("POST", "/api/tags/write", {"path": f"{box}/w{n}", "value": one}))
        reads = [each["value"] for each in read_values(*[f"{box}/{at}{n}" for at in "cimsw"], f"{box}/u{n}/on")]
        seen.append([[ok(each) for each in ways] == [True] * 6 and reads == [wants] * 6, one, reads, [each["text"][:80] for each in ways]])
    record("0 and 1 for a Boolean are false and true, by a create, an import, a merge, a save, a write and for an instance's member",
           all(each[0] for each in seen), [each for each in seen if not each[0]])
    r = import_json(box, [atomic("bits", "BooleanArray", [0, 1])], "Abort")
    record("...and in a Boolean array", ok(r) is True and stored("bits") == [False, True], [r["text"], stored("bits")])

    # What a type cannot hold
    seen = []
    for data_type, wrong, why in (("Boolean", 0.5, "neither true nor false"), ("Boolean", "abc", "neither true nor false"), ("Float8", "true", "not a number"),
                                  ("Float8", "2026-01-01", "not a number"), ("DateTime", True, "not a date"), ("Int4", [1, 2], "not one value"),
                                  ("Int4Array", 7, "not a list"), ("BooleanArray", [1, "abc"], "neither true nor false"), ("DataSet", 300, "not a table")):
        create(box, atomic("w", data_type, None))
        before = edit(f"{box}/w")
        asked = [create(box, atomic("new", data_type, wrong)), import_json(box, [atomic("new", data_type, wrong)], "Abort"),
                 import_json(box, [member("w", wrong)], "MergeOverwrite"), save(f"{box}/w", {**before["local_obj"], "value": wrong}, before["signature"]),
                 call("POST", "/api/tags/write", {"path": f"{box}/w", "value": wrong})]
        good = all(each["status"] == 400 and why in each["text"] for each in asked)
        seen.append([good and edit(f"{box}/w")["local"] == before["local"] and not exists(f"{box}/new"), data_type, wrong, [each["text"][:90] for each in asked]])
        delete(f"{box}/w")
    for wrong in (2, "yes"):
        # False for a document that names the type, and true for a write or a merge of the value alone.
        create(box, atomic("w", "Boolean", None))
        now = edit(f"{box}/w")
        asked = [create(box, atomic("new", "Boolean", wrong)), import_json(box, [atomic("new", "Boolean", wrong)], "Abort"),
                 save(f"{box}/w", {**now["local_obj"], "value": wrong}, now["signature"])]
        taken = import_json(box, [member("w", wrong)], "MergeOverwrite")
        seen.append([all(each["status"] == 400 for each in asked) and not exists(f"{box}/new") and ok(taken) is True and read_values(f"{box}/w")[0]["value"] is True, "Boolean", wrong,
                     [each["text"][:90] for each in [*asked, taken]]])
        delete(f"{box}/w")
    for tag, wrong in (("on", "abc"), ("f", "1e3")):
        r = import_json(box, [made("inst", member(tag, wrong))], "Abort")
        seen.append([r["status"] == 400 and not exists(f"{box}/inst"), tag, wrong, r["text"]])
    record("a value that its data type cannot hold is a 400 on a create, an import, a merge, a save and a write, and changes nothing",
           len(seen) == 13 and all(each[0] for each in seen), [each for each in seen if not each[0]])
    text = "".join(f'<Tag name="{at}" type="AtomicTag"><Property name="valueSource">memory</Property><Property name="dataType">{kind}</Property>'
                   f'<Property name="value">{value}</Property></Tag>' for at, kind, value in (("x1", "Boolean", "yes"), ("x2", "Int4", "1e3"), ("x3", "Int4", "1e3")))
    create(box, atomic("x3", "Int4", 5))
    r = import_xml(box, f'<Tags MinVersion="8.0.0" locale="en_US">{text}</Tags>', "Overwrite")
    record("...and an import of XML, which is not checked before, names those it did not keep, new or not, and not the yes that is true",
           ok(r) is False and stored("x1") is True and "'x2'" in r["text"] and "'x3'" in r["text"] and "'x1'" not in r["text"], [r["text"], stored("x1")])

    # A String can hold the text null, which is also how XML has a Document without a value
    create(TYPES, {"name": name + "_text", "tagType": "UdtType", "tags": [atomic("m", "String", "d")]})
    create(box, folder("texts", atomic("t", "String", "12"), {"name": "i", "tagType": "UdtInstance", "typeId": name + "_text", "tags": [member("m", "12")]}))
    given = '<Property name="value">null</Property><Property name="enabled">true</Property>'
    r = import_xml(box + "/texts", f'''<Tags MinVersion="8.0.0" locale="en_US"><Tag name="t" type="AtomicTag"><Property name="valueSource">memory</Property>
        <Property name="dataType">String</Property>{given}</Tag><Tag name="i" type="UdtInstance"><Property name="typeId">{name}_text</Property>
        <Tags><Tag name="m" type="AtomicTag">{given}</Tag></Tags></Tag></Tags>''', "Overwrite")
    record("the text null in an XML file is stored as that text by an import with Overwrite, for a tag and for an instance's member that had another",
           ok(r) is True and [stored("texts/t"), stored("texts/i/m")] == ["null", "null"], [r["text"], stored("texts/t"), stored("texts/i/m")])

    table = lambda one, day: {"columns": [{"name": "n", "type": "java.lang.Integer"}, {"name": "d", "type": "java.util.Date"}],  # noqa: E731
                              "rows": [[one, 1767225600000 + day * 86400000], [None, None]]}
    create(FP, folder("tables", atomic("ds", "DataSet", table(2, 1), enabled=True)))
    xml = xml_of(FP + "/tables/ds")
    seen = []
    for at, old in (("other", {"columns": [{"name": "z", "type": "java.lang.String"}], "rows": [["old"]]}), ("none", None)):
        create(box, folder(at, atomic("ds", "DataSet", old)))
        r = import_xml(f"{box}/{at}", xml, "Overwrite")
        has = stored(at + "/ds")
        seen.append([ok(r) is True and isinstance(has, str) and json.loads(has)["rows"] == table(2, 1)["rows"], at, r["text"], has])
    record("a table in an XML file, with a date and an empty row, is stored over another one, and over none, that the platform would have left there",
           all(each[0] for each in seen), [each for each in seen if not each[0]])
    delete(FP + "/tables")

    # A definition's member gets another data type, under the instances' own values
    seen = []
    for how in ("save", "Overwrite", "MergeOverwrite"):
        kind = f"{name}_{how}"
        typed = lambda data_type: {"name": kind, "tagType": "UdtType", "tags": [atomic("m", data_type, 5)]}  # noqa: E731,B023
        create(TYPES, typed("Int4"))
        create(box, folder(how, *[{"name": at, "tagType": "UdtInstance", "typeId": kind, "tags": [member("m", value)]} for at, value in (("big", 70000), ("small", 7))]))
        if how == "save":
            now = edit(f"{TYPES}/{kind}/m")
            r = save(f"{TYPES}/{kind}/m", {**now["local_obj"], "dataType": "Int2"}, now["signature"])
        else:
            r = import_json(TYPES, [typed("Int2")], how)
        seen.append([ok(r) is False and "sent/" + how + "/big/m' had 70000 of its own, which Int2 does not hold, and has 0 now" in r["text"] and "small" not in r["text"]
                     and [stored(f"{how}/{at}/m") for at in ("big", "small")] == [0, 7], how, r["text"]])
    record("a save, and an import with Overwrite or MergeOverwrite, that gives a definition's member another data type names the instance whose own value changed",
           len(seen) == 3 and all(each[0] for each in seen), [each for each in seen if not each[0]])
    bound = {"name": name + "_bound", "tagType": "UdtType", "parameters": {"k": {"dataType": "String", "value": "Int4"}},
             "tags": [{**atomic("m"), "dataType": {"bindType": "parameter", "binding": "{k}"}}]}
    create(TYPES, bound)
    create(box, {"name": "own", "tagType": "UdtInstance", "typeId": name + "_bound", "tags": [member("m", 70000)]})
    now = edit(f"{box}/own")
    r = save(f"{box}/own", {**now["local_obj"], "parameters": {"k": {"dataType": "String", "value": "Boolean"}}}, now["signature"])
    record("...and so does a save of an instance whose parameter is its member's data type", ok(r) is False and "own/m' had 70000 of its own, which Boolean does not hold, and has true now" in r["text"], r["text"])

    # What the file leaves out goes, also a number that is stored as text because its type is bound
    big = 9007199254740993
    create(TYPES, {**bound, "name": name + "_big", "parameters": {"k": {"dataType": "String", "value": "Int8"}}, "tags": [*bound["tags"], atomic("n", "Int8Array", [1])]})
    seen = []
    for at, had, now in (("gone", {**member("m", big), "enabled": True}, []), ("gone2", {**member("n", [big, 3]), "enabled": True}, [{"name": "n", "tagType": "AtomicTag", "tooltip": "t"}])):
        one = {"name": at, "tagType": "UdtInstance", "typeId": name + "_big"}
        create(box, {**one, "tags": [had]})
        r = import_json(box, [{**one, "tags": now}], "Overwrite")
        seen.append([ok(r) is True and stored(f"{at}/{had['name']}") == "none", at, r["text"], stored(f"{at}/{had['name']}")])
    record("an import with Overwrite of an instance without a member's value takes that member's own away, a number beyond 2^53 with a bound type too",
           all(each[0] for each in seen), [each for each in seen if not each[0]])
    create(TYPES, {"name": name + "_table", "tagType": "UdtType", "tags": [{"name": "t", "tagType": "AtomicTag", "valueSource": "memory", "dataType": "DataSet"}]})
    created = {"name": "tabled", "tagType": "UdtInstance", "typeId": name + "_table"}
    create(box, {**created, "tags": [member("t", table(1, 0))]})
    r = import_json(box, [{**created, "tags": [{**member("t", table(7, 3)), "enabled": True}]}], "Overwrite")
    record("...and a table of a member is stored over the one it had, which an explicit enabled: true would leave there",
           ok(r) is True and json.loads(stored("tabled/t"))["rows"] == table(7, 3)["rows"], [r["text"], stored("tabled/t")])
    create(box, {"name": "list", "tagType": "UdtInstance", "typeId": name + "_big", "tags": [{**member("n", [big, -big]), "enabled": False}]})
    r = import_xml(box, xml_of(box + "/list"), "Overwrite")
    record("an import of XML with a list of such numbers, which has commas in it, keeps every digit and names nothing",
           ok(r) is True and stored("list/n") == [big, -big], [r["text"], stored("list/n")])

    seen = [call("POST", "/api/tags/import", {"basePath": FP, "format": "json", "collision": "Abort", "content": raw}) for raw in ('{"tags": {"a": 1}}', '{"tags": []}', '{"name": null, "tagType": "AtomicTag"}')]
    seen.append(import_xml(FP, '<Tags MinVersion="8.0.0" locale="en_US"></Tags>', "Abort"))
    record("an import of a file with no tag in it says so and is not called a success", all(ok(r) is False and "There is no tag in this file" in r["text"] for r in seen),
           [r["text"] for r in seen])
    r = import_json(box, [atomic("named"), {"name": None, "tagType": "AtomicTag"}], "Abort")
    record("...and a tag without a name beside others is said to be left out", ok(r) is False and "without a name" in r["text"] and exists(f"{box}/named"), r["text"])
    delete(box, *[f"{TYPES}/{name}{end}" for end in ("", "_text", "_save", "_Overwrite", "_MergeOverwrite", "_bound", "_big", "_table")])


RUN_SCRIPT = """async ([project, source, csrfToken]) => new Promise((done) => {
    const ws = new WebSocket((location.protocol === 'https:' ? 'wss://' : 'ws://') + location.host + '/system/scriptide');
    const end = (said) => { ws.close(); done(said); };
    setTimeout(() => end('no answer'), 20000);
    ws.onopen = () => ws.send(JSON.stringify({ch: 'exec', msg: {action: 'run', project, source, csrfToken}}));
    ws.onmessage = (e) => { if (/finished|"error"/.test(e.data)) end(e.data); }; })"""


def everyday_checks():
    """What 2.1.1 did rightly, and a check before or after the write must not stand in the way of."""
    name, box = UDT + "_day", FP + "/day"
    create(FP, folder("day"))
    member = lambda tag, value: {"name": tag, "tagType": "AtomicTag", "value": value}  # noqa: E731
    made = lambda at, *tags: {"name": at, "tagType": "UdtInstance", "typeId": name, "tags": list(tags)}  # noqa: E731
    stored = lambda at: (edit(f"{box}/{at}") or {"local_obj": {"value": "no tag"}})["local_obj"].get("value", "none")  # noqa: E731

    # A tag without a value, as the tree's menu makes one: another data type, and then another save
    seen = []
    for data_type in ("String", "Float8", "Boolean", "DateTime", "Int4Array"):
        create(box, {"name": data_type, "tagType": "AtomicTag", "valueSource": "memory", "dataType": "Int4"})
        now = edit(f"{box}/{data_type}")
        first = save(f"{box}/{data_type}", {**now["local_obj"], "dataType": data_type}, now["signature"])
        second = save(f"{box}/{data_type}", {**now["local_obj"], "dataType": data_type, "documentation": "d"}, first["json"].get("signature", "none"))
        seen.append([ok(first) is True and ok(second) is True, data_type, first["text"], second["text"]])
    record("a tag without a value that is given another data type can be saved again at once", all(each[0] for each in seen), [each for each in seen if not each[0]])

    # The value that the platform leaves in a tag which has one from somewhere else
    sources = {"expr": {"expression": "1"}, "opc": {"opcServer": "Ignition OPC UA Server", "opcItemPath": "x"}, "reference": {"sourceTagPath": "[default]x"},
               "derived": {"sourceTagPath": "[default]x", "deriveExpressionGetter": "{source}", "deriveExpressionSetter": "{value}"}}
    create(box, folder("other"))
    seen = []
    for source, given in sources.items():
        for had, value, data_type in (("String", "abc", "Boolean"), ("String", "abc", "Int4"), ("Int4", 70000, "Int2"), ("Int4", 5, "Int4Array")):
            at = f"{source}_{had}_{data_type}"
            create(box + "/other", atomic(at, had, value))
            r = import_json(box + "/other", [{"name": at, "tagType": "AtomicTag", "valueSource": source, "dataType": data_type, **given}], "MergeOverwrite")
            now = edit(f"{box}/other/{at}")
            again = save(f"{box}/other/{at}", {**now["local_obj"], "documentation": "d"}, now["signature"])
            seen.append([ok(r) is True and ok(again) is True and "value" in now["local_obj"], at, r["text"], again["text"]])
    record("an expression, OPC, reference or derived tag that still has a value of an earlier data type can be saved, and nothing is said of that value",
           len(seen) == 16 and all(each[0] for each in seen), [each for each in seen if not each[0]])
    create(TYPES, {"name": name, "tagType": "UdtType", "tags": [atomic("m", "String", "a"), atomic("on", "Boolean", False), atomic("list", "Int4Array", [1])]})
    create(box + "/other", made("i", member("m", "abc")))
    create(TYPES, {"name": name, "tagType": "UdtType", "tags": [{"name": "m", "tagType": "AtomicTag", "valueSource": "expr", "expression": "1", "dataType": "Int4"}]}, "MergeOverwrite")
    backup = json.loads(call("GET", "/api/tags/export?path=" + q(box + "/other"))["json"]["json"])
    answers = [import_json(box, [backup], choice) for choice in ("Overwrite", "MergeOverwrite", "Ignore")]
    delete(box + "/other")
    answers.append(import_json(box, [backup], "Abort"))
    record("...and the gateway's own export of them all, with an instance that has such a value, can be imported again with every choice",
           all(ok(r) is True for r in answers) and len(names(box + "/other")) == 17, [[r["text"] for r in answers], names(box + "/other")])

    # Lists, words and forms of numbers that the platform reads rightly
    seen = []
    for at, data_type, wrote, has in (("w1", "BooleanArray", "[true, false]", [True, False]), ("w2", "DateTimeArray", "[1767225600000]", [1767225600000]),
                                      ("w3", "StringArray", "[a, b]", ["a", "b"]), ("w4", "StringArray", "abc", ["abc"]), ("w5", "Int4Array", "[1, 2]", [1, 2]),
                                      ("w6", "Float8Array", "[1.5, 2]", [1.5, 2]), ("w7", "Int4Array", "", []), ("w8", "Boolean", "yes", True), ("w9", "Boolean", 2, True),
                                      ("w10", "Boolean", "off", False), ("w11", "Int4", "1,234", 1234), ("w12", "Float8", "5d", 5), ("w13", "Int8", "1E3", 1000)):
        create(box, atomic(at, data_type, None))
        r = call("POST", "/api/tags/write", {"path": f"{box}/{at}", "value": wrote})
        seen.append([ok(r) is True and stored(at) == has, data_type, wrote, r["text"], stored(at)])
    record("a list written to an array tag, and a word for a Boolean, 1,234, 5d and 1E3, are stored as what they say", all(each[0] for each in seen),
           [each for each in seen if not each[0]])
    create(box, atomic("w14", "Int4Array", [7]))
    r = [call("POST", "/api/tags/write", {"path": f"{box}/w14", "value": wrote}) for wrote in ("[]", "[1,2]", 5)]
    record("...and one that the platform would store as another list is a 400, and leaves the tag's", [each["status"] for each in r] == [400] * 3 and stored("w14") == [7],
           [[each["text"] for each in r], stored("w14")])
    create(TYPES, {"name": name + "2", "tagType": "UdtType", "tags": [atomic("on", "Boolean", False), atomic("list", "Int4Array", [1]), atomic("n", "Float8", 1)]})
    r = import_json(box, [{**made("forms", member("on", "yes"), member("list", "[1, 2]"), member("n", "1,234.5")), "typeId": name + "2"},
                          atomic("f1", "Int4", "1,234"), atomic("f2", "Float8", "5L"), atomic("f3", "Int4", [5])])
    has = [stored(at) for at in ("forms/on", "forms/list", "forms/n", "f1", "f2", "f3")]
    record("an import of such forms, for tags and for an instance's members, stores them and is called a success", ok(r) is True and has == [True, [1, 2], 1234.5, 1234, 5, 5], [r["text"], has])

    # A script that writes all the while, and a definition's member that gets another data type
    counted = name + "_count"
    create(TYPES, {"name": counted, "tagType": "UdtType", "tags": [atomic("n", value=0)]})
    live = lambda *given: create(box, folder("live", *[{"name": at, "tagType": "UdtInstance", "typeId": counted, "tags": [member("n", value)]}  # noqa: E731
                                                       for at, value in given]))
    project = call("GET", "/api/projects")["json"]["projects"][0]["name"]

    def writing(each):
        """A gateway script that does this over and over, until the folder is gone; it has begun when this returns."""
        create(box, atomic("begun", value=0))
        return C.page.evaluate(RUN_SCRIPT, [project, f"""
import time
def run():
    start, n = time.time(), 0
    while time.time() - start < 10 and (n % 50 or system.tag.exists('{box}/live')):
        n += 1
        {each}
        if n == 9: system.tag.writeBlocking(['{box}/begun'], [1])
system.util.invokeAsynchronous(run)
""", C.csrf]), until(lambda: read_values(box + "/begun")[0]["value"] == 1, 8)
    # One after the other: while the definition is saved some of them get another number, and not again before they are read.
    live(*[(f"i{k}", 1) for k in range(600)])
    started = writing(f"system.tag.writeBlocking(['{box}/live/i%d/n' % (n % 600)], [2 + n / 600 % 90])")
    moving = until(lambda: read_values(f"{box}/live/i0/n")[0]["value"] not in (None, 1), 8)
    r = import_json(TYPES, [{"name": counted, "tagType": "UdtType", "tags": [atomic("n", "Int8", 0)]}], "MergeOverwrite")
    record("a definition's member gets a larger data type while a script counts in the instances: what it wrote is not called changed by that",
           bool(moving) and ok(r) is True, [r["text"][:300], started])
    delete(box + "/live")
    # So many of them that the one is written again well before they have all been read.
    live(("late", 70000), *[(f"lost{k}", 70000) for k in range(1500)])
    writing(f"if system.tag.readBlocking(['{box}/live/late/n'])[0].value != 70000: system.tag.writeBlocking(['{box}/live/late/n'], [7 + n % 2])")
    now = edit(f"{TYPES}/{counted}/n")
    r = save(f"{TYPES}/{counted}/n", {**now["local_obj"], "dataType": "Int2"}, now["signature"])
    has = read_values(f"{box}/live/late/n")[0]["value"]
    record("...and with a smaller one the value that was lost is named, and not the one in whose place somebody wrote another after it",
           ok(r) is False and r["text"].count("/n' had 70000 of its own, which Int2 does not hold, and has 0 now") == 1500 and "/late" not in r["text"] and has in (7, 8),
           [r["text"][:400], has])
    delete(box + "/live")

    r = import_json(box, [folder("nameless", atomic("a"), {"name": None, "tagType": "AtomicTag"}, folder("in", {"tagType": "AtomicTag", "value": 1}))])
    record("a tag without a name inside a folder of the file is said to be left out, at any depth",
           ok(r) is False and "without a name in 'nameless'" in r["text"] and "without a name in 'nameless/in'" in r["text"] and exists(box + "/nameless/a"), r["text"])
    delete(box)
    speed_checks(name)
    delete(*[f"{TYPES}/{name}{end}" for end in ("", "2", "_count")])


def stored_not_read_checks():
    """What a tag reads is not always what it has: a Replace over such a tag, and a Merge, whose other alarms, scripts and values stay."""
    name, box = UDT + "_raw", FP + "/raw"
    create(FP, folder("raw"))
    member = lambda tag, *value, **more: {"name": tag, "tagType": "AtomicTag", **({"value": value[0]} if value else {}), **more}  # noqa: E731
    made = lambda at, *tags, kind=name: {"name": at, "tagType": "UdtInstance", "typeId": kind, "tags": list(tags)}  # noqa: E731
    stored = lambda at, key="value": (edit(f"{box}/{at}") or {"local_obj": {key: "no tag"}})["local_obj"].get(key, "none")  # noqa: E731
    project = call("GET", "/api/projects")["json"]["projects"][0]["name"]
    run = lambda source: C.page.evaluate(RUN_SCRIPT, [project, source, C.csrf])  # noqa: E731
    on, scale = {"enabled": True}, {"scaleMode": "Linear", "rawLow": 0, "rawHigh": 100, "scaledLow": 0, "scaledHigh": 10}

    # With an explicit enabled: true in one of the two only the platform goes on with the old value
    seen = []
    for at, old, new, more, wrote in (("linear", 20, 60, scale, None), ("root", 20, 60, {**scale, "scaleMode": "Square_Root"}, None), ("limit", 200, 60, {"engLow": 0, "engHigh": 100, "engLimitMode": "Clamp_Both"}, None),
                                      ("deadband", 50, 60, {"deadband": 20}, "55"), ("default", 0.5, 0.6, {}, "0.50005"), ("bad", 1, 60, {}, "Q(20.0, C.Bad)"), ("uncertain", 1, 60, {}, "Q(20.0, C.Uncertain)")):
        create(TYPES, {"name": name, "tagType": "UdtType", "tags": [atomic("m", "Float8", 1.5, **more), {"name": "deep", "tagType": "Folder", "tags": [atomic("d", value=1)]}]})
        for first in (True, False):
            there, sent, n = on if first else {}, {} if first else on, f"{at}{int(first)}"
            create(box, folder(n, atomic("t", "Float8", old, **more, **there), made("i", member("m", old, **there)), made("j", member("m", old, **on))))
            if wrote:
                paths = [f"{box}/{n}/{tag}" for tag in ("t", "i/m", "j/m")]
                run("from com.inductiveautomation.ignition.common.model.values import BasicQualifiedValue as Q, QualityCode as C\n"
                    f"system.tag.writeBlocking({paths!r}, [{wrote}] * 3)")
            r = import_json(f"{box}/{n}", [atomic("t", "Float8", new, **more, **sent), made("i", member("m", new, **sent)), made("j", member("m", tooltip="t"))], "Overwrite")
            has = [stored(f"{n}/{tag}") for tag in ("t", "i/m", "j/m")]
            seen.append([ok(r) is True and has == [new, new, "none"], n, r["text"], has])
    record("an import with Overwrite over tags and members that read another value than they have, scaled, limited, in a deadband or of no good quality, stores what the file has",
           len(seen) == 14 and all(each[0] for each in seen), [each for each in seen if not each[0]])
    # The file itself has the scaling, by a parameter, that makes the old 200 read as the 20 it is to get
    create(TYPES, {"name": name + "_s", "tagType": "UdtType", "parameters": {"s": {"dataType": "String", "value": "Off"}},
                   "tags": [{**atomic("m", "Float8", 1.5, **scale), "scaleMode": {"bindType": "parameter", "binding": "{s}"}}]})
    create(box, made("later", member("m", 200, **on), kind=name + "_s"))
    r = import_json(box, [{**made("later", member("m", 20), kind=name + "_s"), "parameters": {"s": {"dataType": "String", "value": "Linear"}}}], "Overwrite")
    record("...also where the file brings the scaling with it", ok(r) is True and stored("later/m") == 20, [r["text"], stored("later/m")])
    create(TYPES, {"name": name, "tagType": "UdtType", "tags": [atomic("m", "Float8", 1.5), {"name": "deep", "tagType": "Folder", "tags": [atomic("d", value=1)]}]})
    create(box, folder("quiet", made("off", member("m", 20, **on, documentation="d")), {**made("deep"), "tags": [{"name": "deep", "tagType": "Folder", "tags": [member("d", 7, **on)]}]}))
    now = edit(box + "/quiet/off/m")
    save(box + "/quiet/off/m", {**now["local_obj"], "enabled": False}, now["signature"])
    r = import_json(box + "/quiet", [made("off", member("m", tooltip="t")), made("deep")], "Overwrite")
    has = [stored("quiet/off/m"), stored("quiet/deep/deep/d")]
    record("...and the value of a member that was switched off, or is in a folder of its instance, goes when the file has none for it", ok(r) is True and has == ["none", "none"], [r["text"], has])

    # Somebody writes to a tag that has another data type now; its value must not be sent once more
    create(box, atomic("theirs", "String", "x"), "Overwrite")
    create(box, atomic("again", value=0))
    create(box, atomic("begun", value=0))
    run(f"""
import time
def run():
    start, n, mine = time.time(), 0, 0
    while time.time() - start < 8 and mine < 400:
        n += 1
        value = system.tag.readBlocking(['{box}/theirs'])[0].value
        if value == 5 and mine: system.tag.writeBlocking(['{box}/again'], [1])
        if value == 5 or mine:
            mine += 1
            system.tag.writeBlocking(['{box}/theirs'], [700 + n % 50])
        if n == 5: system.tag.writeBlocking(['{box}/begun'], [1])
system.util.invokeAsynchronous(run)
""")
    until(lambda: read_values(box + "/begun")[0]["value"] == 1, 8)
    r = import_json(box, [atomic("theirs", value=5), *[atomic(f"more{k}", value=k) for k in range(1500)]], "Overwrite")
    time.sleep(.5)
    has = [each["value"] for each in read_values(box + "/theirs", box + "/again")]
    record("a value that somebody writes after an import, to a tag that got another data type by it, is not written over", ok(r) is True and has[0] >= 700 and has[1] == 0, [r["text"][-300:], has])

    # A merge: alarms by their name, scripts by their event
    alarm = lambda at, point, **more: {"name": at, "mode": "AboveValue", "setpointA": point, **more}  # noqa: E731
    script = lambda event, text: {"eventid": event, "script": text}  # noqa: E731
    create(TYPES, {"name": name, "tagType": "UdtType", "tags": [atomic("m", value=5)]})
    seen = []
    for key, by, old, sent in (("alarms", "name", [alarm("Hi", 80.0)], [alarm("Lo", 10.0)]), ("alarms", "name", [alarm("Hi", 80.0, label="L"), alarm("Lo", 10.0)], [{"name": "Hi", "setpointA": 90.0}]),
                               ("eventScripts", "eventid", [script("valueChanged", "\tpass")], [script("qualityChanged", "\tx = 1")]),
                               ("eventScripts", "eventid", [script("valueChanged", "\tpass"), script("qualityChanged", "\tpass")], [script("valueChanged", "\tx = 1")])):
        create(box, folder("merge", atomic("t", value=1, **{key: old}), made("i", member("m", **{key: old}))))
        r = import_json(box + "/merge", [member("t", **{key: sent}), made("i", member("m", **{key: sent}))], "MergeOverwrite")
        wants = {each[by]: {**next((one for one in old if one[by] == each[by]), {}), **next((one for one in sent if one[by] == each[by]), {})} for each in [*old, *sent]}
        has = [{each[by]: each for each in stored(at, key)} for at in ("merge/t", "merge/i/m")]
        seen.append([ok(r) is True and has == [wants, wants], key, r["text"], has])
    record("an import with MergeOverwrite of an alarm or a script leaves the tag's others and is called a success", len(seen) == 4 and all(each[0] for each in seen), [each for each in seen if not each[0]])
    create(box, folder("merge", atomic("t", value=1, eventScripts=[script("valueChanged", "\tpass")])))
    r = import_json(box + "/merge", [member("t", eventScripts=[{"eventid": "valueChanged", "enabled": False}])], "MergeOverwrite")
    record("...and one that the gateway drops, a script with no text, is named", ok(r) is False and "eventScripts: the gateway has something else for 't'" in r["text"], r["text"])

    seen = []
    create(box, folder("typed", atomic("a", value=70000), atomic("b", "String", "abc"), atomic("c", value=7), made("i", member("m", 70000))))
    r = import_json(box + "/typed", [member("a", dataType="Int2"), member("b", dataType="Int4"), member("c", dataType="Int2"), made("i", member("m", dataType="Int2"))], "MergeOverwrite")
    said = ["typed/a' had 70000 of its own, which Int2 does not hold, and has 0 now", "typed/b' had \\\"abc\\\" of its own, which Int4 does not hold", "typed/i/m' had 70000 of its own, which Int2 does not hold, and has 0 now"]
    record("an import with MergeOverwrite that gives a tag or a member another data type and no value names the value that was lost, and not one that fits",
           ok(r) is False and all(each in r["text"] for each in said) and "typed/c'" not in r["text"] and stored("typed/c") == 7, r["text"])

    # A definition's parameter that a data type is bound to, a whole number in a Float4, a date with a part of a millisecond
    bound = lambda kind: {"name": name + "_b", "tagType": "UdtType", "parameters": {"k": {"dataType": "String", "value": kind}},  # noqa: E731
                          "tags": [{**atomic("m"), "dataType": {"bindType": "parameter", "binding": "{k}"}}]}
    create(TYPES, bound("Int4"))
    create(box, made("bound", member("m", 70000), kind=name + "_b"))
    r = import_json(TYPES, [bound("Int2")], "Overwrite")
    record("an import that gives a definition another parameter, which a data type is bound to, names the instance's value that was lost",
           ok(r) is False and "raw/bound/m' had 70000 of its own, which Int2 does not hold" in r["text"], r["text"])
    create(TYPES, {"name": name + "_f", "tagType": "UdtType", "tags": [atomic("m", value=5), atomic("d", "DateTime", 1)]})
    create(box, made("float", member("m", 16777217), kind=name + "_f"))
    now = edit(f"{TYPES}/{name}_f/m")
    r = save(f"{TYPES}/{name}_f/m", {**now["local_obj"], "dataType": "Float4"}, now["signature"])
    record("...and so does a Float4 for 16777217, which it has no room for", ok(r) is False and "raw/float/m' had 16777217 of its own, which Float4 does not hold" in r["text"], r["text"])
    r = import_json(box, [made("dated", member("d", 1767225600000.5), kind=name + "_f"), atomic("date", "DateTime", 1767225600000.5)], "Overwrite")
    record("a date with a part of a millisecond, which the gateway leaves out, is not called lost", ok(r) is True and abs(stored("date") - 1767225600000) <= 1, [r["text"], stored("date")])

    create(box, {"name": "back", "tagType": "AtomicTag", "valueSource": "expr", "expression": "1", "dataType": "Int4"})
    now = edit(box + "/back")
    sent = {key: each for key, each in now["local_obj"].items() if key != "expression"} | {"valueSource": "memory", "value": 7}
    first = save(box + "/back", sent, now["signature"])
    second = save(box + "/back", {**sent, "documentation": "d"}, first["json"].get("signature", "none"))
    record("an expression tag that becomes a memory tag with a value can be saved again at once", ok(first) is True and ok(second) is True, [first["text"], second["text"]])
    create(box, atomic("list", "StringArray", ["x"]))
    r = [call("POST", "/api/tags/write", {"path": box + "/list", "value": "[]"}), import_json(box, [atomic("list", "StringArray", '["a", "b"]')], "Overwrite")]
    record("text for a list is refused as text, and [] written to a list of text as what it would be", [each["status"] for each in r] == [400, 400] and "one empty value" in r[0]["text"]
           and "is text, and only a list is kept here" in r[1]["text"] and stored("list") == ["x"], [[each["text"] for each in r], stored("list")])
    delete(box, *[f"{TYPES}/{name}{end}" for end in ("", "_b", "_f", "_s")])


def inherited_value_checks():
    """A member that has its value from the definition, and another data type: the platform makes the converted value the instance's own, and says nothing."""
    name, box = UDT + "_inh", FP + "/inh"
    create(FP, folder("inh"))
    member = lambda tag, **more: {"name": tag, "tagType": "AtomicTag", **more}  # noqa: E731
    made = lambda at, *tags, kind=name, **more: {"name": at, "tagType": "UdtInstance", "typeId": kind, "tags": list(tags), **more}  # noqa: E731
    kind = lambda end, *tags, **more: {"name": name + end, "tagType": "UdtType", "tags": list(tags), **more}  # noqa: E731
    local = lambda path: (edit(path) or {"local_obj": {"no": "tag"}})["local_obj"]  # noqa: E731
    reads = lambda path: read_values(path)[0]["value"]  # noqa: E731
    has = lambda path: edit(path)["inherited"].get("value") if path.startswith(TYPES) else reads(path)  # noqa: E731 - definitions read nothing
    bound = {**atomic("m", value=70000), "dataType": {"bindType": "parameter", "binding": "{k}"}}
    k = lambda data_type: {"parameters": {"k": {"dataType": "String", "value": data_type}}}  # noqa: E731
    lost = lambda at, whose="from its UDT definition": f"inh/{at}' had 70000 {whose}, which Int2 does not hold, and has "  # noqa: E731

    def reset():
        """The definition m = 70000, one that builds on it, one with an instance and a folder in it, and instances of all three."""
        delete(box + "/i", box + "/own", box + "/derived", box + "/outer", box + "/bound", *[f"{TYPES}/{name}{end}" for end in ("_outer", "_derived", "_bound", "")])
        create(TYPES, kind("", atomic("m", value=70000)))
        create(TYPES, kind("_derived", typeId=name))
        create(TYPES, kind("_outer", made("in"), {"name": "deep", "tagType": "Folder", "tags": [atomic("d", value=70000)]}))
        create(TYPES, kind("_bound", bound, **k("Int4")))
        for each in (made("i"), made("own", member("m", value=70001)), made("derived", kind=name + "_derived"), made("outer", kind=name + "_outer"), made("bound", kind=name + "_bound")):
            create(box, each)
    reset()

    def typed(path, data_type, **more):
        now = edit(path)
        return save(path, {**now["local_obj"], "dataType": data_type, **more}, now["signature"])
    seen = []
    for path in (box + "/i/m", box + "/derived/m", box + "/outer/in/m", box + "/outer/deep/d", f"{TYPES}/{name}_derived/m"):
        r = typed(path, "Int2")
        seen.append([r["status"] == 400 and "from its UDT definition does not fit the new data type" in r["text"] and "70000" in r["text"]
                     and not {"value", "dataType"} & set(local(path)) and has(path) == 70000, path, r["text"], local(path)])
    record("a save that gives a member a data type without room for the value from its definition is a 400 with the reason, in an instance, a nested one, a folder and a derived definition, and writes nothing",
           len(seen) == 5 and all(each[0] for each in seen), [each for each in seen if not each[0]])
    seen = []
    for path in (box + "/i/m", box + "/outer/in/m", f"{TYPES}/{name}_derived/m"):
        r = [typed(path, "Int8")]
        r.append(save(path, {**local(path), "documentation": "d"}, r[0]["json"].get("signature", "none")))
        kept = has(path)
        r.append(save(path, {key: each for key, each in local(path).items() if key not in ("dataType", "value")}, r[1]["json"].get("signature", "none")))
        seen.append([all(ok(each) is True for each in r) and kept == 70000 and has(path) == 70000 and "dataType" not in local(path), path, [each["text"] for each in r], kept, local(path)])
    record("...one with room for it is saved, and so are the next save and the one that takes the data type back, each with the signature of the one before",
           all(each[0] for each in seen), [each for each in seen if not each[0]])
    r = [typed(box + "/derived/m", "Int2", value=5), typed(box + "/outer/deep/d", "Int2", valueSource="expr", expression="1")]
    record("...and one that brings a value that fits, or none because it becomes an expression, is not refused", all(ok(each) is True for each in r) and local(box + "/derived/m").get("value") == 5, [each["text"] for each in r])

    r = typed(f"{TYPES}/{name}/m", "Int2", value=5)
    record("...and a definition's member saved with another data type and a value that fits it names what instances had of their own, and not itself",
           ok(r) is False and lost("own/m", "of its own").replace("70000", "70001") in r["text"] and "_types_" not in r["text"] and "from its UDT definition" not in r["text"], r["text"])

    seen = []
    for choice in ("MergeOverwrite", "Overwrite"):
        reset()
        r = import_json(box, [made("i", member("m", dataType="Int2")), made("derived", member("m", dataType="Int8"), kind=name + "_derived"), made("outer", made("in", member("m", dataType="Int2")), kind=name + "_outer")], choice)
        said = r["text"]
        seen.append([ok(r) is False and said.count(lost("i/m")) == 1 and said.count(lost("outer/in/m")) == 1 and "derived" not in said, choice, said])
    record("an import that gives an instance's members another data type and no value names each whose value from the definition was lost, and not the one that fits",
           all(each[0] for each in seen), [each for each in seen if not each[0]])

    reset()
    r = import_json(TYPES, [kind("", member("m", dataType="Int2"))], "MergeOverwrite")
    said = r["text"]
    record("an import with MergeOverwrite of a definition's member with another data type and no value names the definition's own value, which no longer fits, and the instances' that were lost, each once",
           ok(r) is False and said.count(f"'_types_/{name}/m' still has 70000, which Int2 does not hold") == 1 and said.count(lost("own/m", "of its own").replace("70000", "70001")) == 1
           and all(said.count(lost(at)) == 1 for at in ("i/m", "derived/m", "outer/in/m")), said)
    reset()
    r = import_json(TYPES, [kind("_derived", member("m", dataType="Int2"), typeId=name)], "MergeOverwrite")
    record("...and so does one of a definition that builds on another, for its own instances alone", ok(r) is False and lost("derived/m") in r["text"] and "inh/i/m" not in r["text"] and "outer" not in r["text"], r["text"])
    reset()
    r = import_json(TYPES, [kind("", atomic("m", "Int2", 5))], "Overwrite")
    record("...and one that gives the definition a value that fits names only the value that an instance had of its own",
           ok(r) is False and "inh/own/m' had 70001 of its own" in r["text"] and "from its UDT definition" not in r["text"] and "still has" not in r["text"] and reads(box + "/i/m") == 5, r["text"])

    reset()
    inside = {"name": "inh", "tagType": "Folder", "tags": [made("i", member("m", value=5)), made("outer", made("in", member("m", value=6)), kind=name + "_outer"), made("own", member("m", tooltip="t"))]}
    r = import_json("[default]", [folder("_types_", kind("", member("m", dataType="Int2"))), {"name": FP.rsplit("]", 1)[1], "tagType": "Folder", "tags": [inside]}], "MergeOverwrite")
    record("...and one file that has the instances too names the value that it leaves one of them, and not those that it gives another",
           ok(r) is False and r["text"].count(lost("derived/m")) == 1 and r["text"].count(lost("own/m", "of its own").replace("70000", "70001")) == 1 and "inh/i/m" not in r["text"] and "outer/in" not in r["text"]
           and [reads(box + at) for at in ("/i/m", "/outer/in/m")] == [5, 6], r["text"])

    seen = []
    for at, ask in (("the instance's, merged", lambda: import_json(box, [made("bound", kind=name + "_bound", **k("Int2"))], "MergeOverwrite")),
                    ("the instance's, replaced", lambda: import_json(box, [made("bound", kind=name + "_bound", **k("Int2"))], "Overwrite")),
                    ("the instance's, saved", lambda: save(box + "/bound", {**local(box + "/bound"), **k("Int2")}, edit(box + "/bound")["signature"])),
                    ("the definition's, replaced", lambda: import_json(TYPES, [kind("_bound", bound, **k("Int2"))], "Overwrite")),
                    ("the definition's, saved", lambda: save(f"{TYPES}/{name}_bound", {**local(f"{TYPES}/{name}_bound"), **k("Int2")}, edit(f"{TYPES}/{name}_bound")["signature"]))):
        reset()
        r = ask()
        seen.append([ok(r) is False and r["text"].count(lost("bound/m")) == 1, at, r["text"]])
    record("another parameter, which a member's data type is bound to, has the value from the definition named as well: an instance's or a definition's, saved or imported",
           len(seen) == 5 and all(each[0] for each in seen), [each for each in seen if not each[0]])

    # What is not to be said, or not twice
    reset()
    create(TYPES, kind("_bound", bound, atomic("n", value=70000), **k("Int4")), "Overwrite")
    import_json(TYPES, [kind("_bound", member("n", dataType="Int2"))], "MergeOverwrite")
    create(box, made("bound", kind=name + "_bound"), "Overwrite")
    r = import_json(TYPES, [kind("_bound", **k("Int2"))], "MergeOverwrite")
    record("a member that keeps its data type, and had no room for the value before either, is not named with one that gets another", ok(r) is False and lost("bound/m") in r["text"] and "/n'" not in r["text"], r["text"])
    reset()
    create(box, made("bound", member("m", value=70000), kind=name + "_bound", **k("Int4")), "Overwrite")
    r = import_json(box, [made("bound", member("m", dataType="Int2"), kind=name + "_bound", **k("Int2"))], "MergeOverwrite")
    record("a member that gets another data type by the file and by its parameter is named once", ok(r) is False and r["text"].count("had 70000") == 1, r["text"])
    r = import_json(box, [made("own", member("m", dataType="Int2", valueSource="expr", expression="1")), made("i", member("m", dataType="Int2", valueSource="expr", expression="1"))], "MergeOverwrite")
    record("a member that becomes an expression with the new data type has no value that could be lost", ok(r) is True and [reads(f"{box}/{at}/m") for at in ("own", "i")] == [1, 1], r["text"])
    create(TYPES, kind("_scaled", atomic("m", "Int8", 1, scaleMode="Linear", rawLow=0, rawHigh=100, scaledLow=0, scaledHigh=10)))
    r = import_json(box, [made("scaled", member("m", value=9007199254740993), kind=name + "_scaled")])
    record("a whole number beyond 2^53 imported for a member that its definition scales, which reads as another one, is not called lost",
           ok(r) is True and local(box + "/scaled/m").get("value") == 9007199254740993 and reads(box + "/scaled/m") != 9007199254740993, [r["text"], local(box + "/scaled/m")])

    # A deadband goes to a list as well
    project = call("GET", "/api/projects")["json"]["projects"][0]["name"]
    lists = [(f"{at}{n}", data_type, file, wrote) for at, data_type, file, wrote in (("one", "Int4Array", [1], [2]), ("two", "Int4Array", [1, 2], [1, 3]), ("part", "Float8Array", [1.5], [2.5])) for n in range(30)]
    dead = lambda **more: folder("dead", *[atomic(at, data_type, file, deadband=5.0, **more) for at, data_type, file, _ in lists])  # noqa: E731
    create(box, dead(enabled=True))
    paths = [f"{box}/dead/{at}" for at, *_ in lists]
    C.page.evaluate(RUN_SCRIPT, [project, f"system.tag.writeBlocking({paths!r}, {[wrote for *_, wrote in lists]!r})", C.csrf])
    time.sleep(.5)
    # The gateway holds the reading back for most of them, not for all: a list that it has not read yet has no deadband to go by
    held = sum(each["value"] != wrote for each, (*_, wrote) in zip(read_values(*paths), lists))
    had = [local(path).get("value") for path in paths] == [wrote for *_, wrote in lists]
    r = import_json(box, [dead()], "Overwrite")
    seen = [[local(path).get("value") == file, path, local(path).get("value")] for path, (_, _, file, _) in zip(paths, lists)]
    record("an import with Overwrite over a list with a deadband, of one number or of two, which a script wrote to, stores what the file has",
           held > 0 and had and ok(r) is True and all(each[0] for each in seen), [held, had, r["text"][:200], [each for each in seen if not each[0]][:5]])

    # Another definition with a member of that name, and an old value that its type does not hold
    status = f"{TYPES}/{name}_a/status"
    seen = []
    for at, left in (("memory", {"dataType": "Boolean"}), ("OPC", {"dataType": "Boolean", "valueSource": "opc", "opcServer": "Ignition OPC UA Server", "opcItemPath": "x"}), ("expression", {"dataType": "Boolean", "valueSource": "expr", "expression": "1"})):
        delete(*[f"{TYPES}/{name}{end}" for end in ("_a", "_b")])
        create(TYPES, kind("_a", atomic("status", value=3)))
        create(TYPES, kind("_b", atomic("status", "String", "Stopped")))
        r = [import_json(TYPES, [kind("_b", member("status", **left))], "MergeOverwrite")]
        named = f"'_types_/{name}_b/status' still has" in r[0]["text"]
        seen.append([ok(r[0]) is (at != "memory") and named is (at == "memory") and local(f"{TYPES}/{name}_b/status").get("value") == "Stopped", at, r[0]["text"]])
        r = [typed(status, "Int8"), import_json(TYPES, [kind("_a", member("status", dataType="Int4"))], "MergeOverwrite"), import_json(TYPES, [kind("_a", atomic("status", "Float8", 3))], "Overwrite")]
        seen.append([all(ok(each) is True for each in r), at, [each["text"] for each in r]])
    record("a definition's member that becomes an OPC or expression tag of another type in an import with MergeOverwrite is not said to have its old value still, and one that stays a memory tag is",
           all(each[0] for each in seen[::2]), [each for each in seen[::2] if not each[0]])
    record("...and a save, a merge and a replace of another definition, whose member has the same name and gets another data type, say nothing of it", len(seen) == 6 and all(each[0] for each in seen[1::2]), [each for each in seen[1::2] if not each[0]])

    delete(box + "/derived", box + "/outer", f"{TYPES}/{name}_outer", f"{TYPES}/{name}_derived")
    create(TYPES, kind("", atomic("m", value=70000)), "Overwrite")
    create(TYPES, kind("_derived", member("m", value=70001), typeId=name))
    create(box, made("derived", kind=name + "_derived"))
    r = import_json(TYPES, [kind("", member("m", dataType="Int2"))], "MergeOverwrite")
    record("...and one that builds on the written one is not said to have its own, but its instance's that was lost is named",
           ok(r) is False and f"'_types_/{name}/m' still has 70000" in r["text"] and "_derived/m'" not in r["text"] and "inh/derived/m' had 70001 from its UDT definition" in r["text"], r["text"])

    # What a save of a member leaves in it is that save's own, and what a script writes meanwhile is not
    create(TYPES, kind("_same", atomic("gain", "Float4", 0.1), atomic("table", "DataSet", {"columns": [{"name": "a", "type": "java.lang.Integer"}], "rows": [[1]]})))
    create(box, made("same", kind=name + "_same"))
    now = edit(box + "/same/gain")
    first = save(box + "/same/gain", {**now["local_obj"], "dataType": "Float8"}, now["signature"])
    second = save(box + "/same/gain", {**now["local_obj"], "dataType": "Float8", "documentation": "d"}, first["json"].get("signature", "none"))
    record("a member with a Float4's 0.1 from its definition that is saved as a Float8 can be saved again at once", ok(first) is True and ok(second) is True, [first["text"], second["text"]])
    seen = []
    for sent in ('{"columns": [{"name": "a", "type": "java.lang.Integer"}], "rows": [[2], [3]]}', ""):
        first = save(box + "/same/table", {**local(box + "/same/table"), "value": sent}, edit(box + "/same/table")["signature"])
        second = save(box + "/same/table", {**local(box + "/same/table"), "value": sent, "documentation": "d"}, first["json"].get("signature", "none"))
        seen.append([ok(first) is True and ok(second) is True and json.loads(local(box + "/same/table")["value"])["rows"] == (json.loads(sent)["rows"] if sent else []), sent, first["text"], second["text"]])
    record("...and so can a DataSet member with a new table, or an empty one", all(each[0] for each in seen), [each for each in seen if not each[0]])
    create(TYPES, kind("", atomic("m", value=70000)), "Overwrite")
    create(box, folder("race", *[made(f"i{n}") for n in range(40)]))
    C.page.evaluate(RUN_SCRIPT, [project, f"""
import time
def run():
    start, at = time.time(), 0
    while time.time() - start < 40 and at < 40:
        path = '{box}/race/i%d/m' % at
        if str(system.tag.readBlocking([path + '.DataType'])[0].value) == 'Int8':
            system.tag.writeBlocking([path], [6])
            at += 1
system.util.invokeAsynchronous(run)
""", C.csrf])
    first = [typed(f"{box}/race/i{n}/m", "Int8")["json"].get("signature") for n in range(40)]
    wrote = until(lambda: all(each["value"] == 6 for each in read_values(*[f"{box}/race/i{n}/m" for n in range(40)])), 10)
    second = [save(f"{box}/race/i{n}/m", {**local(f"{box}/race/i{n}/m"), "value": 70000}, first[n] or "none")["status"] for n in range(40)]
    record("a value that a script writes to a member while its new data type is being saved is a conflict for the next save, and is not written over",
           bool(wrote) and None in first and second == [409] * 40 and all(each["value"] == 6 for each in read_values(*[f"{box}/race/i{n}/m" for n in range(40)])), [first.count(None), wrote, second])

    create(box, made("kept", member("m", dataType="Int2")))
    now = edit(box + "/kept/m")
    r = save(box + "/kept/m", {**now["local_obj"], "documentation": "d"}, now["signature"])
    record("a member that had its data type before, without room for its definition's value, can be saved with another setting", ok(r) is True and local(box + "/kept/m").get("documentation") == "d", r["text"])
    create(TYPES, kind("_case", {"name": "Deep", "tagType": "Folder", "tags": [atomic("Speed", value=70000)]}))
    deep = lambda **more: made("cased", {"name": "Deep", "tagType": "Folder", "tags": [member("Speed", **more)]}, kind=name + "_case")  # noqa: E731
    create(box, deep(value=70000))
    r = import_json(box, [deep(dataType="Int2")], "Overwrite")
    record("a lost value is named with the member's path as it is spelled, and with what the member reads now where it has none of its own",
           ok(r) is False and "inh/cased/Deep/Speed' had 70000" in r["text"] and "and has 0 now" in r["text"] and "value" not in local(box + "/cased/Deep/Speed"), [r["text"], local(box + "/cased/Deep/Speed")])

    # A table that is emptied
    table = lambda n: {"columns": [{"name": "a", "type": "java.lang.Integer"}], "rows": [[n]]}  # noqa: E731
    create(box, atomic("table", "DataSet", table(1)))
    seen = []
    sent = edit(box + "/table")["local_obj"]
    for step in ("first", "second", "third", "after a script"):
        if step == "after a script":
            C.page.evaluate(RUN_SCRIPT, [project, f"system.tag.writeBlocking(['{box}/table'], [system.dataset.toDataSet(['b'], [[2]])])", C.csrf])
            seen.append([local(box + "/table").get("value") is not None, "written by the script"])
        # As a tab does, which goes on with what it opened: the gateway's copy of the first table is in it
        r = save(box + "/table", {**sent, "value": "", "documentation": step}, edit(box + "/table")["signature"])
        seen.append([ok(r) is True and local(box + "/table").get("value") is None and reads(box + "/table") is None, step, r["text"], local(box + "/table")])
    record("a DataSet tag saved with an empty value stays without one on the second and the third save, and after a script wrote another table",
           len(seen) == 5 and all(each[0] for each in seen), [each for each in seen if not each[0]])
    delete(box, *[f"{TYPES}/{name}{end}" for end in ("_outer", "_derived", "_bound", "_scaled", "_a", "_b", "_same", "_case", "")])


def speed_checks(name):
    """What is there already is not read again one configuration at a time. One read of those is the measure, whatever the machine does besides."""
    box = FP + "/many"
    kind = {"name": name + "_many", "tagType": "UdtType", "tags": [atomic("m", value=5)]}
    create(TYPES, kind)
    create(FP, folder("many", *[{"name": f"i{k}", "tagType": "UdtInstance", "typeId": name + "_many", "tags": [{"name": "m", "tagType": "AtomicTag", "value": k}]} for k in range(2000)]))
    tags = [atomic(f"t{k}", value=k) for k in range(12000)]
    import_json(box, tags)

    def middle(ask):
        took = []
        for _ in range(3):
            start = time.time()
            r = ask()
            took.append(time.time() - start)
            if r["status"] != 200 or "json" not in r["json"] and ok(r) is not True:
                return 99
        return sorted(took)[1]
    config = middle(lambda: call("GET", "/api/tags/config?path=" + q(box)))
    took = middle(lambda: import_json(box, tags, "Ignore"))
    record("an import with Ignore of 12000 tags that are there takes less time than one read of their configurations", took < .8 * config, [config, took])
    took = middle(lambda: import_json(TYPES, [kind], "Overwrite"))
    record("...and one of a definition that changes no data type takes a small part of it, however many instances there are", took < config / 4, [config, took])
    delete(box, f"{TYPES}/{name}_many")


def random_documents():
    """Files made up from fixed seeds, on a gateway that has part of them; see tag_documents.py."""
    rounds, wrong = Rounds(sys.modules[__name__]), []
    for seed in range(1, 25):
        for choice in CHOICES:
            problem = rounds.run(seed, choice)
            if problem:
                wrong.append([seed, choice, *problem])
    record("24 made-up files, each imported with all five choices onto a gateway that has part of it: what is stored is what the choice promises, or the answer says what is not",  # noqa: E501 - one literal, read by check_inventory.py
           not wrong, [len(wrong), wrong[:2]])


def xml_roundtrip():
    xsrc, xdst = PFX + "xsrc", PFX + "xdst"
    create(ROOT, {"name": xsrc, "tagType": "Folder", "tags": [
        {"name": "Sub", "tagType": "Folder", "tags": [
            atomic("m1", "Int4", 5, documentation="a <b> & c",
                   alarms=[{"name": "Hi", "mode": "AboveValue", "setpointA": 10.0, "priority": "High", "label": "lbl"}]),
            {"name": "e1", "tagType": "AtomicTag", "valueSource": "expr", "dataType": "Float8", "expression": "1+2"},
            {"name": "o1", "tagType": "AtomicTag", "valueSource": "opc", "dataType": "Int4",
             "opcServer": "Ignition OPC UA Server", "opcItemPath": "ns=1;s=[x]y"}]},
        {"name": "inst", "tagType": "UdtInstance", "typeId": UDT,
         "parameters": {"unit": {"dataType": "String", "value": "rad"}}, "tags": [{"name": "Speed", "value": 8.5}]},
    ]}, "Overwrite")
    create(ROOT, {"name": xdst, "tagType": "Folder"}, "Overwrite")
    xp = ROOT + xsrc
    ex = call("GET", "/api/tags/export?format=xml&path=" + q(xp))
    xml = (ex["json"] or {}).get("xml", "")
    record("export format=xml returns the Designer's XML (MinVersion, nested Tags, UdtInstance, alarms)",
           ex["status"] == 200 and 'MinVersion="8' in xml and 'type="UdtInstance"' in xml
           and 'name="alarms"' in xml and xml.count("<Tags>") >= 2, ex["text"][:300])
    imp = call("POST", "/api/tags/import", {"basePath": ROOT + xdst, "content": xml, "format": "xml", "collision": "Abort"})
    record("XML import under a base path succeeds", imp["status"] == 200 and ok(imp), imp["text"])
    a = json.loads(call("GET", "/api/tags/export?path=" + q(xp))["json"]["json"])
    b = json.loads(call("GET", "/api/tags/export?path=" + q(ROOT + xdst + "/" + xsrc))["json"]["json"])
    record("XML export -> XML import into another folder: recursive configs are equal (nesting, alarms, OPC, UDT instance parameters)",
           norm(a) == norm(b), f"{json.dumps(norm(a))[:700]} vs {json.dumps(norm(b))[:700]}")

    # a UDT definition: parameter + member + alarm, round tripped through _types_
    u2 = PFX + "Motor2"
    create(TYPES, {"name": u2, "tagType": "UdtType", "parameters": {"unit": {"dataType": "String", "value": "rpm"}},
                   "tags": [atomic("Speed", "Float8", 3.5, alarms=[{"name": "Hi", "mode": "AboveValue", "setpointA": 3.0}])]}, "Overwrite")
    before = json.loads(call("GET", "/api/tags/export?path=" + q(f"{TYPES}/{u2}"))["json"]["json"])
    uxml = (call("GET", "/api/tags/export?format=xml&path=" + q(f"{TYPES}/{u2}"))["json"] or {}).get("xml", "")
    delete(f"{TYPES}/{u2}")
    r = call("POST", "/api/tags/import", {"basePath": TYPES, "content": uxml, "format": "xml", "collision": "Abort"})
    after = call("GET", "/api/tags/export?path=" + q(f"{TYPES}/{u2}"))
    record("a UDT definition (parameter, member, alarm) survives XML export then import into _types_",
           ok(r) and after["status"] == 200 and norm(json.loads(after["json"]["json"])) == norm(before),
           f"{r['text']} {after['text'][:500]}")

    # the pre-8 flat format: path attributes count from the provider root; the base path must still apply
    legacy = ('<?xml version="1.0" encoding="UTF-8"?><Tags>'
              f'<Tag name="{PFX}L" type="Folder" path=""/>'
              f'<Tag name="Sub" type="Folder" path="{PFX}L"/>'
              f'<Tag name="mm" type="DB" path="{PFX}L/Sub"><Property name="DataType">Int4</Property>'
              '<Property name="ValueSource">memory</Property></Tag></Tags>')
    r = call("POST", "/api/tags/import", {"basePath": ROOT + xdst, "content": legacy, "format": "xml", "collision": "Overwrite"})
    record("a pre-8 flat XML import lands under the base path, nested",
           ok(r) and exists(f"{ROOT}{xdst}/{PFX}L/Sub/mm") and not exists(f"{ROOT}{PFX}L"), r["text"])
    record("export with an unknown format is a 400",
           call("GET", "/api/tags/export?format=csv&path=" + q(xp))["status"] == 400)
    record("XML export of a missing tag is a 404",
           call("GET", "/api/tags/export?format=xml&path=" + q(xp + "/nope"))["status"] == 404)
    record("XML import of broken XML never 500s",
           call("POST", "/api/tags/import", {"basePath": ROOT + xdst, "content": "<Tags MinVersion=\"8.0.0\"><Tag", "format": "xml"})["status"] < 500)
    delete(xp, ROOT + xdst)


# ======================================================================
# P. policy
# ======================================================================

def policy_checks():
    print("P. POLICY (execution switched off)")
    if not CONTAINER:
        print("  (no container_name in config; skipped)")
        return
    make_fixture()
    exists_file = subprocess.run(["docker", "exec", CONTAINER, "sh", "-c", f"test -f {POLICY_FILE}"],
                                 capture_output=True, timeout=15).returncode == 0
    backup = subprocess.run(["docker", "exec", CONTAINER, "cat", POLICY_FILE], capture_output=True,
                            timeout=15).stdout if exists_file else None
    try:
        subprocess.run(["docker", "exec", CONTAINER, "sh", "-c",
                        f"echo 'com.gaskony.scriptide.execution.enabled=false' > {POLICY_FILE}"],
                       check=True, capture_output=True, timeout=15)
        time.sleep(3.5)  # the policy file is re-statted every 2 s
        a = edit(FP + "/a1")
        mutations = [
            ("write", "/api/tags/write", {"path": FP + "/a1", "value": 5}),
            ("create", "/api/tags/create", {"basePath": FP, "json": json.dumps(atomic("pol")), "collision": "Abort"}),
            ("delete", "/api/tags/delete", {"paths": [FP + "/a1"]}),
            ("save", "/api/tags/save", {"path": FP + "/a1", "json": a["local"], "signature": a["signature"]}),
            ("rename", "/api/tags/rename", {"path": FP + "/a1", "newName": "polx"}),
            ("move", "/api/tags/move", {"paths": [FP + "/a1"], "destination": FP + "/sub", "copy": True}),
            ("import", "/api/tags/import", {"basePath": FP, "content": json.dumps(atomic("pol")), "format": "json"}),
        ]
        codes = {n: call("POST", p, b)["status"] for n, p, b in mutations}
        record("execution.enabled=false refuses every mutation route with 403", all(c == 403 for c in codes.values()), codes)
        reads = {
            "providers": call("GET", "/api/tags/providers")["status"],
            "browse": call("GET", "/api/tags/browse?path=" + q(FP))["status"],
            "config": call("GET", "/api/tags/config?path=" + q(FP))["status"],
            "edit": call("GET", "/api/tags/edit?path=" + q(FP + "/a1"))["status"],
            "export": call("GET", "/api/tags/export?path=" + q(FP + "/a1"))["status"],
            "read": call("POST", "/api/tags/read", {"paths": [FP + "/a1"]})["status"],
            "model": call("POST", "/api/tags/model", {"path": FP + "/a1", "json": a["local"]})["status"],
        }
        record("...while every read route (incl. edit, export, model) still works", all(c == 200 for c in reads.values()), reads)
        k = set(names(FP))
        record("...and nothing was changed", "a1" in k and "pol" not in k and "polx" not in k and "a1" not in names(FP + "/sub"), k)
    finally:
        if backup is None:
            subprocess.run(["docker", "exec", CONTAINER, "rm", "-f", POLICY_FILE], capture_output=True, timeout=15)
        else:
            subprocess.run(["docker", "exec", "-i", CONTAINER, "sh", "-c", f"cat > {POLICY_FILE}"],
                           input=backup, capture_output=True, timeout=15)
        time.sleep(3.5)
    now = subprocess.run(["docker", "exec", CONTAINER, "cat", POLICY_FILE], capture_output=True, timeout=15)
    record("the policy file is restored exactly",
           (backup is None and now.returncode != 0) or (backup is not None and now.stdout == backup))
    w = call("POST", "/api/tags/write", {"path": FP + "/a1", "value": 6})
    record("...and mutations work again", w["status"] == 200 and ok(w), w["text"])


# ======================================================================
# UI helpers
# ======================================================================

def pg():
    return C.page


def row(path):
    return pg().locator(f'.tag-tree-row[data-path="{path}"]')


def tree_open():
    return pg().locator(".tag-tree-rows").count() == 1


def open_tags_view():
    if not tree_open():
        pg().locator('.activity-item[aria-label="Tags"]').click()
        pg().wait_for_selector(".tag-tree-rows", timeout=10000)
        pg().wait_for_selector('.tag-tree-row[data-path="[default]"]', timeout=10000)


def expanded(path):
    return row(path).get_attribute("aria-expanded") == "true"


def expand(path):
    """Expand a row by clicking its chevron, every ancestor first."""
    open_tags_view()
    close = path.index("]")
    chain = [path[:close + 1]]
    for part in [p for p in path[close + 1:].split("/") if p]:
        prev = chain[-1]
        chain.append(prev + part if prev.endswith("]") else prev + "/" + part)
    for p in chain:
        row(p).wait_for(state="attached", timeout=10000)
        if row(p).get_attribute("aria-expanded") == "false":
            row(p).locator(".tag-tree-chevron").click()
            until(lambda p=p: expanded(p), 6)
    pg().wait_for_timeout(250)


def row_text(path):
    return row(path).inner_text()


def ctx(path, item, modifiers=None):
    """Right-click a row and choose a menu item; returns whether it was enabled."""
    row(path).scroll_into_view_if_needed()
    row(path).click(button="right", modifiers=modifiers)
    mi = pg().get_by_role("menuitem", name=item, exact=True)
    mi.wait_for(state="visible", timeout=5000)
    enabled = mi.is_enabled()
    if enabled:
        mi.click()
    else:
        pg().keyboard.press("Escape")
    return enabled


def menu_state(path, modifiers=None):
    row(path).click(button="right", modifiers=modifiers)
    pg().locator(".context-menu").wait_for(state="visible", timeout=5000)
    state = {}
    for mi in pg().locator(".context-menu [role=menuitem]").all():
        state[mi.inner_text().strip()] = mi.is_enabled()
    heading = pg().locator(".context-menu-heading").inner_text() if pg().locator(".context-menu-heading").count() else ""
    pg().keyboard.press("Escape")
    pg().wait_for_selector(".context-menu", state="detached", timeout=3000)
    return state, heading


def dialog():
    return pg().locator(".tag-dialog")


def fill_dialog(name=None, choice=None, submit=True):
    dialog().wait_for(state="visible", timeout=5000)
    if name is not None:
        pg().locator("#tag-dialog-input").fill(name)
    if choice is not None:
        pg().locator("#tag-dialog-choice").select_option(label=choice)
    if submit:
        dialog().locator("button[type=submit]").click()


def dialog_gone():
    return pg().locator(".tag-dialog").count() == 0


def notice():
    loc = pg().locator(".workspace-notice")
    return loc.inner_text() if loc.count() else ""


def tabs():
    # One evaluation, not .all() then inner_text() per tab: a tab that closes between the two makes
    # inner_text() wait out Playwright's 30 s timeout for an element that is gone.
    names = pg().locator(".tab-strip .tab .tab-name").evaluate_all("els => els.map(e => e.textContent)")
    return [n.replace("•", "").replace("●", "").strip() for n in names]


def active_tab():
    loc = pg().locator(".tab-strip .tab.is-active .tab-name")
    return loc.first.inner_text().strip() if loc.count() else None


def close_all_tabs():
    for _ in range(40):
        closers = pg().locator(".tab-strip .tab-close")
        if closers.count() == 0:
            break
        try:
            closers.first.click(timeout=2000)  # a tab can vanish between count() and click()
        except Exception:  # noqa: BLE001
            continue
        pg().wait_for_timeout(120)
        if pg().locator('[role=alertdialog]:has-text("before closing")').count():
            pg().get_by_role("button", name="Discard changes", exact=True).click()
            pg().wait_for_timeout(120)


def dirty_tab():
    return pg().locator(".tab-strip .tab.is-active .tab-dirty").count() == 1


def section(title):
    return pg().locator(f'section.tag-form-section[aria-label="{title}"]')


def field(label, sect):
    return section(sect).get_by_label(label, exact=True)


def open_tag(path):
    """Expand to a tag and click its row; wait for its editor."""
    parent = path.rsplit("/", 1)[0] if "/" in path[path.index("]"):] else path[:path.index("]") + 1]
    expand(parent)
    row(path).click()
    pg().wait_for_selector(f'section.tag-doc[aria-label="Tag {path}"]', timeout=10000)
    pg().wait_for_selector(".tag-form-section", timeout=10000)


def json_tab():
    pg().locator("#tag-doc-tab-json").click()
    pg().wait_for_selector("#tag-doc-panel-json .cm-content", state="visible")


def props_tab():
    pg().locator("#tag-doc-tab-properties").click()


def json_buffer():
    return pg().locator("#tag-doc-panel-json .cm-content").inner_text()


def set_json(text):
    json_tab()
    pg().locator("#tag-doc-panel-json .cm-content").click()
    pg().keyboard.press("Control+A")
    pg().keyboard.insert_text(text)
    pg().wait_for_timeout(250)


def save_ctrl_s():
    pg().keyboard.press("Control+S")


def wait_saved(path, pred, timeout=8):
    """Poll the gateway until `pred(edit-info)` holds."""
    def check():
        e = edit(path)
        return e if e and pred(e) else None
    return until(check, timeout)


def wait_tree_value(path, text, timeout=20):
    return until(lambda: text in row_text(path), timeout)


# ======================================================================
# B. tree
# ======================================================================

def tree_checks():
    print("B. TREE UI")
    page = pg()
    reads = []
    page.on("request", lambda req: reads.append(time.time()) if "/api/tags/read" in req.url else None)

    open_tags_view()
    record("the Tags activity button opens the Tags view (role=tree, rail titled Tags)",
           page.locator('.tag-tree-rows[role=tree]').count() == 1 and page.locator(".rail-title").inner_text().strip().lower() == "tags"
           and page.locator('.activity-item[aria-label="Tags"]').get_attribute("aria-pressed") == "true")
    record("the bottom panel no longer has a Tags tab", page.locator('.activity-item[aria-label="Tags"]').count() == 1)
    page.get_by_role("button", name="Refresh", exact=True).click()
    row(ROOT).click(button="right")
    mbox = page.locator(".context-menu").bounding_box()
    page.keyboard.press("Escape")
    record("the 20-item context menu fits inside the 1366x640 window (every item reachable)",
           mbox and mbox["y"] >= 0 and mbox["y"] + mbox["height"] <= 640, mbox)
    record("providers are listed at level 1 and collapsed",
           row(ROOT).count() == 1 and row(ROOT).get_attribute("aria-level") == "1" and row(ROOT).get_attribute("aria-expanded") == "false")

    # expand / collapse by click
    row(ROOT).locator(".tag-tree-chevron").click()
    record("clicking the chevron expands a provider", until(lambda: expanded(ROOT), 5) is True)
    types_row = row(f"{ROOT}_types_")
    until(lambda: types_row.count() == 1, 6)
    record("the _types_ folder is shown as 'Data Types' (and sorts first)",
           types_row.count() == 1 and types_row.locator(".tag-tree-name").inner_text() == "Data Types"
           and page.locator('.tag-tree-row[aria-level="2"]').first.get_attribute("data-path") == f"{ROOT}_types_",
           page.locator('.tag-tree-row[aria-level="2"]').first.get_attribute("data-path"))
    record("a child folder row is level 2", row(FP).get_attribute("aria-level") == "2")
    row(ROOT).locator(".tag-tree-chevron").click()
    record("clicking the chevron again collapses it and hides the children",
           until(lambda: not expanded(ROOT), 5) and row(FP).count() == 0)
    # by keyboard
    row(ROOT).click()
    page.keyboard.press("ArrowRight")
    record("ArrowRight expands the focused provider", until(lambda: expanded(ROOT), 5) is True)
    page.keyboard.press("ArrowRight")
    record("ArrowRight on an open row moves to its first child",
           until(lambda: row(f"{ROOT}_types_").get_attribute("aria-selected") == "true", 5) is True)
    page.keyboard.press("ArrowLeft")
    record("ArrowLeft on a child moves back to the parent", until(lambda: row(ROOT).get_attribute("aria-selected") == "true", 5) is True)
    page.keyboard.press("ArrowLeft")
    record("ArrowLeft on an open row collapses it", until(lambda: not expanded(ROOT), 5) is True)
    page.keyboard.press("ArrowRight")
    until(lambda: expanded(ROOT), 5)
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    record("ArrowDown moves the selection down the rows",
           until(lambda: page.locator('.tag-tree-row[aria-selected="true"]').count() == 1
                 and page.locator('.tag-tree-row[aria-selected="true"]').get_attribute("data-path") not in (ROOT, f"{ROOT}_types_"), 20))
    page.keyboard.press("Home")
    record("Home goes to the first row", until(lambda: row(ROOT).get_attribute("aria-selected") == "true", 5) is True)

    expand(FP)
    expand(FP + "/m1")
    expand(f"{ROOT}_types_")
    record("a folder expands to its tags, an instance to its members, Data Types to the definitions",
           row(FP + "/a1").count() == 1 and row(FP + "/m1/Speed").count() == 1 and row(UDT_PATH).count() == 1)
    record("the roving tabindex: exactly one row is a tab stop",
           page.locator('.tag-tree-row[tabindex="0"]').count() == 1)

    # live values
    until(lambda: "Good" in row_text(FP + "/a1"), 20)  # the name 'a1' already has a digit, so wait for the quality
    record("an atomic tag row shows its value and quality inline", re.search(r"\b1\b", row_text(FP + "/a1")) and "Good" in row_text(FP + "/a1"), row_text(FP + "/a1"))
    call("POST", "/api/tags/write", {"path": FP + "/a1", "value": 1234})
    record("an outside write appears inline on the next poll (~5 s)", wait_tree_value(FP + "/a1", "1234"), row_text(FP + "/a1"))

    # polling stops when another view is active
    page.locator('.activity-item[aria-label="Scripting"]').click()
    page.wait_for_timeout(500)
    reads.clear()
    page.wait_for_timeout(8000)
    record("no /api/tags/read requests while another side-bar view is active", len(reads) == 0, f"{len(reads)} reads")
    page.locator('.activity-item[aria-label="Tags"]').click()
    page.wait_for_selector(".tag-tree-rows")
    got = until(lambda: len(reads) >= 1, 7)
    record("polling resumes when the Tags view is shown again", bool(got), len(reads))
    record("the tree's expansion survived switching views", row(FP + "/a1").count() == 1)
    reads.clear()
    page.wait_for_timeout(11500)
    record("while shown it reads about every 5 s", 1 <= len(reads) <= 4, f"{len(reads)} reads in 11.5 s")

    # ---- New ... kinds
    kinds = [("New Memory Tag", "n_mem", "memory"), ("New OPC Tag", "n_opc", "opc"), ("New Expression Tag", "n_expr", "expr"),
             ("New Query Tag", "n_db", "db"), ("New Reference Tag", "n_ref", "reference"), ("New Derived Tag", "n_der", "derived")]
    for item, name, source in kinds:
        ctx(FP, item)
        dialog().wait_for(state="visible")
        title = pg().locator("#tag-dialog-title").inner_text()
        fill_dialog(name)
        ok = until(lambda: exists(f"{FP}/{name}"), 8)
        e = edit(f"{FP}/{name}")
        record(f"{item} creates a {source} AtomicTag (dialog titled '{title}')",
               ok and e["tagType"] == "AtomicTag" and e["local_obj"].get("valueSource") == source, json.dumps(e and e["local_obj"]))
        until(dialog_gone, 5)
    record("each new tag shows in the tree and opens in an editor tab",
           until(lambda: all(row(f"{FP}/{n}").count() == 1 for _, n, _ in kinds) and {n for _, n, _ in kinds} <= set(tabs()), 8) is True, tabs())
    close_all_tabs()

    # dialog validation
    ctx(FP, "New Memory Tag")
    pg().locator("#tag-dialog-input").fill("bad/name")
    record("a new-tag name with / is refused as you type and Create stays disabled",
           dialog().locator(".tag-dialog-problem").count() == 1 and dialog().locator("button[type=submit]").is_disabled())
    pg().locator("#tag-dialog-input").fill("n_mem")
    dialog().locator("button[type=submit]").click()
    record("creating over an existing name shows the gateway's refusal in the dialog and creates nothing",
           until(lambda: "Refused" in (dialog().inner_text() if dialog().count() else ""), 6) is True)
    dialog().get_by_role("button", name="Cancel", exact=True).click()
    record("Cancel closes the dialog", until(dialog_gone, 4) is True)
    close_all_tabs()

    # New Folder
    ctx(FP, "New Folder")
    fill_dialog("n_folder")
    record("New Folder creates a Folder (and opens no tab)",
           until(lambda: exists(FP + "/n_folder"), 8) and edit(FP + "/n_folder")["tagType"] == "Folder" and tabs() == [], tabs())

    # New UDT Definition: only under Data Types
    st, _ = menu_state(FP)
    record("New UDT Definition is disabled outside Data Types", st.get("New UDT Definition") is False, st)
    st, _ = menu_state(f"{ROOT}_types_")
    record("New UDT Definition is enabled on Data Types", st.get("New UDT Definition") is True, st)
    ctx(f"{ROOT}_types_", "New UDT Definition")
    fill_dialog(PFX + "UiDef")
    d = until(lambda: edit(f"{TYPES}/{PFX}UiDef"), 8)
    record("New UDT Definition under Data Types creates a UdtType", d and d["tagType"] == "UdtType", d)
    close_all_tabs()

    # New UDT Instance
    ctx(FP, "New UDT Instance…")
    dialog().wait_for(state="visible")
    options = pg().locator("#tag-dialog-choice option").all_inner_texts()
    record("New UDT Instance lists the provider's UDT definitions", UDT in options and PFX + "UiDef" in options, options)
    fill_dialog("n_inst", choice=UDT)
    e = until(lambda: edit(FP + "/n_inst"), 8)
    record("New UDT Instance creates a UdtInstance of the chosen definition",
           e and e["tagType"] == "UdtInstance" and e["local_obj"].get("typeId") == UDT, e and e["local_obj"])
    close_all_tabs()

    # Rename (menu) retargets open tab
    open_tag(FP + "/n_mem")
    ctx(FP + "/n_mem", "Rename")
    record("the rename dialog is prefilled with the current name", pg().locator("#tag-dialog-input").input_value() == "n_mem")
    pg().locator("#tag-dialog-input").fill("n_mem")
    record("renaming to the same name is refused as you type", dialog().locator("button[type=submit]").is_disabled())
    fill_dialog("n_mem2")
    record("Rename (menu) renames on the gateway", until(lambda: exists(FP + "/n_mem2") and not exists(FP + "/n_mem"), 8) is True)
    # The gateway having the new name (above) does not mean the tree has re-rendered yet: wait for the
    # state being asserted, and report what was actually there if it never arrives.
    def renamed_in_ui():
        return row(FP + "/n_mem2").count() == 1 and row(FP + "/n_mem").count() == 0 and "n_mem2" in tabs() and "n_mem" not in tabs()
    record("...the tree shows the new name and the open tab followed it", until(renamed_in_ui, 8) is True,
           [row(FP + "/n_mem2").count(), row(FP + "/n_mem").count(), tabs()])
    close_all_tabs()
    # Rename (F2)
    row(FP + "/n_opc").click()
    pg().keyboard.press("F2")
    dialog().wait_for(state="visible")
    pg().locator("#tag-dialog-input").fill("n_opc7")
    pg().keyboard.press("Enter")
    record("Rename (F2 then Enter) renames", until(lambda: exists(FP + "/n_opc7") and not exists(FP + "/n_opc"), 8) is True)
    close_all_tabs()

    # Duplicate
    ctx(FP + "/n_mem2", "Duplicate")
    record("Duplicate (menu) copies beside the tag, incrementing the trailing number",
           until(lambda: exists(FP + "/n_mem3"), 8) is True and exists(FP + "/n_mem2"), names(FP))
    row(FP + "/n_opc7").click()
    pg().keyboard.press("Control+d")
    record("Duplicate (Ctrl+D) copies the selected tag: n_opc7 -> n_opc8", until(lambda: exists(FP + "/n_opc8"), 8) is True, names(FP))
    close_all_tabs()

    # Copy + Paste
    ctx(FP + "/n_expr", "Copy")
    record("Copy shows the clipboard hint in the toolbar",
           until(lambda: "1 tag copied" in (page.locator(".tag-tree-hint").inner_text() if page.locator(".tag-tree-hint").count() else ""), 4) is True)
    ctx(FP + "/n_folder", "Paste")
    record("Paste into a folder puts a copy there and keeps the source",
           until(lambda: exists(FP + "/n_folder/n_expr"), 8) is True and exists(FP + "/n_expr"))
    row(FP + "/n_ref").click()
    pg().keyboard.press("Control+c")
    row(FP + "/n_folder").click()
    pg().keyboard.press("Control+v")
    record("Ctrl+C then Ctrl+V on a folder also copies", until(lambda: exists(FP + "/n_folder/n_ref"), 8) is True and exists(FP + "/n_ref"))
    # Cut + Paste
    ctx(FP + "/n_db", "Cut")
    record("Cut marks the row cut", until(lambda: row(FP + "/n_db").get_attribute("class").find("is-cut") >= 0, 4) is True)
    ctx(FP + "/n_folder", "Paste")
    record("Paste after Cut moves the tag (source gone)",
           until(lambda: exists(FP + "/n_folder/n_db") and not exists(FP + "/n_db"), 8) is True)
    record("...and the cut is used up by its paste", until(lambda: page.locator(".tag-tree-hint").count() == 0, 4) is True)

    # Write value
    ctx(FP + "/n_mem2", "Write Value…")
    pg().locator("#tag-dialog-input").fill("abc")
    record("Write Value refuses a non-number for an Int4 as you type",
           dialog().locator(".tag-dialog-problem").count() == 1 and dialog().locator("button[type=submit]").is_disabled())
    fill_dialog("55")
    v = until(lambda: (read_values(FP + "/n_mem2") or [{}])[0].get("value") == 55, 8)
    record("Write Value writes to the gateway", bool(v))
    record("...and the tree shows it", wait_tree_value(FP + "/n_mem2", "55", 9), row_text(FP + "/n_mem2"))
    create(FP, atomic("n_list", "BooleanArray", [False]))
    page.get_by_role("button", name="Refresh", exact=True).click()
    row(FP + "/n_list").wait_for(timeout=10000)
    ctx(FP + "/n_list", "Write Value…")
    fill_dialog("[true, false]")
    record("Write Value writes a list to an array tag", until(lambda: edit(FP + "/n_list")["local_obj"].get("value") == [True, False], 8) is True and until(dialog_gone, 5) is True,
           edit(FP + "/n_list")["local_obj"])

    # A new tag that gets its data type before it has a value
    ctx(FP, "New Memory Tag")
    fill_dialog("n_typed")
    page.wait_for_selector(f'section.tag-doc[aria-label="Tag {FP}/n_typed"]', timeout=10000)
    page.wait_for_selector(".tag-form-section", timeout=10000)
    field("Data Type", "Value").select_option("String")
    page.locator(".workspace-save").click()
    wait_saved(FP + "/n_typed", lambda e: e["local_obj"].get("dataType") == "String")
    until(lambda: notice().startswith("Saved"), 8)
    field("Documentation", "Metadata").fill("the second save")
    page.locator(".workspace-save").click()
    again = wait_saved(FP + "/n_typed", lambda e: e["local_obj"].get("documentation") == "the second save")
    record("a new memory tag whose Data Type was changed and saved can be changed and saved again, with no question about somebody else",
           bool(again) and page.locator("[role=alertdialog],[role=dialog]").count() == 0, [notice(), again and again["local_obj"]])
    if page.locator("[role=alertdialog],[role=dialog]").count():
        page.keyboard.press("Escape")
    close_all_tabs()
    st, _ = menu_state(FP)
    record("Write Value is disabled on a folder", st.get("Write Value…") is False, st)
    close_all_tabs()

    # Copy Path. The REAL clipboard, read back: needs a secure context (http://localhost, as the Docker rig
    # is, or https). On a plain-HTTP gateway address navigator.clipboard does not exist and this fails
    # with None instead of reading what a patched copy event saw.
    ctx(FP + "/n_mem2", "Copy Path")
    clip = until(lambda: page.evaluate("async () => navigator.clipboard ? await navigator.clipboard.readText() : null"), 3)
    record("Copy Path copies the full path", clip == FP + "/n_mem2", clip)

    # Export
    ctx(FP + "/n_mem2", "Export…")
    dialog().wait_for(state="visible", timeout=5000)
    record("Export asks for a format first, defaulting to JSON",
           pg().locator("#tag-dialog-choice").input_value() == "JSON"
           and pg().locator("#tag-dialog-choice option").all_inner_texts() == ["JSON", "XML"])
    with page.expect_download(timeout=10000) as dl:
        dialog().locator("button[type=submit]").click()
    path = dl.value.path()
    body = json.loads(Path(path).read_text())
    record("Export downloads <name>.json holding the tag's configuration",
           dl.value.suggested_filename == "n_mem2.json" and body.get("name") == "n_mem2" and body.get("tagType") == "AtomicTag"
           and body.get("valueSource") == "memory", f"{dl.value.suggested_filename} {body}")
    ctx(FP + "/n_folder", "Export…")
    dialog().wait_for(state="visible", timeout=5000)
    with page.expect_download(timeout=10000) as dl2:
        dialog().locator("button[type=submit]").click()
    body2 = json.loads(Path(dl2.value.path()).read_text())
    record("Export of a folder carries its children", body2.get("tagType") == "Folder" and {t["name"] for t in body2.get("tags", [])} >= {"n_expr", "n_ref", "n_db"}, body2)

    ctx(FP + "/n_folder", "Export…")
    fill_dialog(choice="XML", submit=False)
    with page.expect_download(timeout=10000) as dl3:
        dialog().locator("button[type=submit]").click()
    xml_text = Path(dl3.value.path()).read_text()
    record("Export as XML downloads <name>.xml in the Designer's format",
           dl3.value.suggested_filename == "n_folder.xml" and 'MinVersion="8' in xml_text and 'name="n_expr"' in xml_text,
           f"{dl3.value.suggested_filename} {xml_text[:200]}")

    # Import
    tmp = Path(tempfile.mkdtemp()) / "imp.json"
    tmp.write_text(json.dumps({"name": "n_imported", "tagType": "AtomicTag", "valueSource": "memory", "dataType": "Int4", "value": 11}))
    with page.expect_file_chooser(timeout=8000) as fc:
        ctx(FP + "/sub", "Import…")
    fc.value.set_files(str(tmp))
    dialog().wait_for(state="visible", timeout=8000)
    record("the tag import file input is named, and the tree is the 'Tag providers' list",
           page.get_by_label("Choose a tag export to import").count() == 1 and page.get_by_label("Tag providers").count() >= 1)
    record("choosing a file opens the import dialog with the collision choice",
           "imp.json" in pg().locator("#tag-dialog-title").inner_text()
           and pg().locator("#tag-dialog-choice option").evaluate_all("e => e.map(o => o.value)")
           == ["Abort", "Overwrite", "Rename", "Ignore", "MergeOverwrite"]
           and pg().locator("#tag-dialog-choice option").all_inner_texts()
           == ["Stop at each tag that exists, and make the rest", "Replace the existing tag", "Keep both (the new tag gets a new name)",
               "Skip tags that exist, and add what they do not have", "Merge into the existing tag (the imported values win)"])
    dialog().locator("button[type=submit]").click()
    record("Import (file chooser) creates the tag under the chosen folder", until(lambda: exists(FP + "/sub/n_imported"), 8) is True)
    with page.expect_file_chooser(timeout=8000) as fc2:
        ctx(FP + "/sub", "Import…")
    fc2.value.set_files(str(tmp))
    dialog().wait_for(state="visible", timeout=8000)
    dialog().locator("button[type=submit]").click()
    record("importing the same file again with Abort is reported as refused",
           until(lambda: "refused" in notice().lower() or "Refused" in (dialog().inner_text() if dialog().count() else ""), 8) is True, notice())
    if dialog().count():
        dialog().get_by_role("button", name="Cancel", exact=True).click()
    close_all_tabs()

    # Refresh (toolbar + menu)
    create(FP, atomic("outside1"))
    page.get_by_role("button", name="Refresh", exact=True).click()
    record("the Refresh button shows a tag created elsewhere", until(lambda: row(FP + "/outside1").count() == 1, 6) is True)
    create(FP, atomic("outside2"))
    ctx(FP, "Refresh")
    record("the Refresh menu item does too", until(lambda: row(FP + "/outside2").count() == 1, 6) is True)

    # Delete: cancel, confirm, key
    open_tag(FP + "/outside1")
    ctx(FP + "/outside1", "Delete")
    ad = page.locator('.tag-dialog[role=alertdialog]')
    record("Delete (menu) asks for confirmation and names the tag", ad.count() == 1 and "outside1" in ad.inner_text(), ad.count())
    ad.get_by_role("button", name="Cancel", exact=True).click()
    record("Cancel leaves the tag and its tab in place", exists(FP + "/outside1") and "outside1" in tabs() and until(dialog_gone, 4))
    ctx(FP + "/outside1", "Delete")
    page.locator('.tag-dialog[role=alertdialog]').get_by_role("button", name="Delete", exact=True).click()
    record("Confirming deletes it on the gateway and closes its open tab",
           until(lambda: not exists(FP + "/outside1"), 8) is True and until(lambda: "outside1" not in tabs(), 4) is True, tabs())
    row(FP + "/outside2").click()
    page.keyboard.press("Delete")
    page.locator('.tag-dialog[role=alertdialog]').wait_for(state="visible", timeout=5000)
    page.locator('.tag-dialog[role=alertdialog]').get_by_role("button", name="Delete", exact=True).click()
    record("the Delete key (then confirm) deletes the selected tag", until(lambda: not exists(FP + "/outside2"), 8) is True)
    create(FP, atomic("outside3"))
    ctx(FP, "Refresh")
    until(lambda: row(FP + "/outside3").count() == 1, 6)
    unknown = f"The delete of '{FP}/outside3' was sent, but its outcome is unknown: no answer in 30 s"

    def answer_lost(route):
        route.fetch()   # the gateway deletes the tag; only what the page hears about it is replaced
        route.fulfill(status=502, content_type="application/json", body=json.dumps({"error": unknown, "outcomeUnknown": True}))

    page.route("**/api/tags/delete", answer_lost)
    row(FP + "/outside3").click()
    page.keyboard.press("Delete")
    page.locator('.tag-dialog[role=alertdialog]').get_by_role("button", name="Delete", exact=True).click()
    record("a delete whose outcome is unknown says so in the gateway's words and re-reads the tree",
           until(lambda: unknown in notice(), 8) is True and "failed" not in notice()
           and until(lambda: row(FP + "/outside3").count() == 0, 6) is True, [notice(), row(FP + "/outside3").count()])
    page.unroute("**/api/tags/delete")
    close_all_tabs()

    # A save the gateway could not report on. The request reaches the gateway; only its answer is replaced.
    lost = f"The save of '{FP}/lost1' was sent, but its outcome is unknown: no answer in 30 s"
    unread = "Reading it back afterwards timed out: no answer in 30 s: reopen the tag before editing it again."

    def save_lost(route):
        route.fetch()
        route.fulfill(status=502, content_type="application/json", body=json.dumps({"error": lost, "outcomeUnknown": True}))

    def save_unread(route):
        answer = route.fetch()
        route.fulfill(response=answer, json={**answer.json(), "warning": unread})

    def saved_with(leaf, handler, typed, expected):
        """Save a fresh tag through `handler`: (the gateway holds it and the page says `expected`, detail)."""
        create(FP, atomic(leaf))
        ctx(FP, "Refresh")
        until(lambda: row(FP + "/" + leaf).count() == 1, 6)
        open_tag(FP + "/" + leaf)
        field("Documentation", "Metadata").fill(typed)
        page.route("**/api/tags/save", handler)
        page.locator(".workspace-save").click()
        written = wait_saved(FP + "/" + leaf, lambda e: e["local_obj"].get("documentation") == typed)
        said = until(lambda: expected in notice(), 8) is True
        result = bool(written) and said and "Could not save" not in notice(), [bool(written), notice()]
        page.unroute("**/api/tags/save")
        # One click, not close_all_tabs: an unsaved tab asks first.
        page.locator(".tab-strip .tab.is-active .tab-close").click()
        discard = page.get_by_role("button", name="Discard changes", exact=True)
        if discard.count():
            discard.click()
        return result

    record("a save whose outcome is unknown says so in the gateway's words",
           *saved_with("lost1", save_lost, "written, answer lost", lost))
    record("a save the gateway could not read back says it was saved and why it could not",
           *saved_with("unread1", save_unread, "written, not read back", f"Saved unread1. {unread}"))

    # multi-select
    create(FP, atomic("ms1"))
    create(FP, atomic("ms2"))
    create(FP, atomic("ms3"))
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/ms3").count() == 1, 6)
    close_all_tabs()
    row(FP + "/ms1").click()
    row(FP + "/ms3").click(modifiers=["Control"])
    sel = [r.get_attribute("data-path") for r in page.locator('.tag-tree-row[aria-selected="true"]').all()]
    record("Ctrl-click adds a row to the selection (and does not move to the middle one)",
           set(sel) == {FP + "/ms1", FP + "/ms3"}, sel)
    st, heading = menu_state(FP + "/ms3", modifiers=None)
    record("the menu over a multi-selection is headed '2 tags' and Rename is disabled",
           heading == "2 tags" and st.get("Rename") is False and st.get("Write Value…") is False, f"{heading} {st}")
    row(FP + "/ms1").click()
    row(FP + "/ms3").click(modifiers=["Shift"])
    sel = [r.get_attribute("data-path") for r in page.locator('.tag-tree-row[aria-selected="true"]').all()]
    record("Shift-click selects the whole range", {FP + "/ms1", FP + "/ms2", FP + "/ms3"} <= set(sel), sel)
    ctx(FP + "/ms2", "Copy")
    record("Copy of several says how many", until(lambda: "3 tags copied" in page.locator(".tag-tree-hint").inner_text(), 4) is True)
    ctx(FP + "/sub", "Paste")
    record("Paste puts all three copies in the folder",
           until(lambda: {"ms1", "ms2", "ms3"} <= set(names(FP + "/sub")), 8) is True, names(FP + "/sub"))
    row(FP + "/ms1").click()
    row(FP + "/ms3").click(modifiers=["Shift"])
    page.keyboard.press("Delete")
    ad = page.locator('.tag-dialog[role=alertdialog]')
    ad.wait_for(state="visible", timeout=5000)
    record("Delete of a selection asks once for all of them", "Delete 3 tags?" in ad.inner_text(), ad.inner_text())
    ad.get_by_role("button", name="Delete", exact=True).click()
    record("...and removes them all", until(lambda: not any(exists(f"{FP}/{n}") for n in ("ms1", "ms2", "ms3")), 8) is True)
    record("...leaving the pasted copies alone", {"ms1", "ms2", "ms3"} <= set(names(FP + "/sub")))

    # drag and drop
    dnd_checks()

    # a provider row has no destructive items
    st, _ = menu_state(ROOT)
    record("the provider row's menu disables Rename/Duplicate/Cut/Delete but allows Copy Path/Refresh/New",
           st.get("Rename") is False and st.get("Delete") is False and st.get("Cut") is False and st.get("Duplicate") is False
           and st.get("Copy Path") is True and st.get("Refresh") is True and st.get("New Folder") is True, st)

    # menu is complete
    expected = ["New Memory Tag", "New OPC Tag", "New Expression Tag", "New Query Tag", "New Reference Tag", "New Derived Tag",
                "New Folder", "New UDT Instance…", "New UDT Definition", "Rename", "Duplicate", "Copy", "Cut", "Paste", "Delete",
                "Copy Path", "Export…", "Import…", "Write Value…", "Refresh"]
    st, _ = menu_state(FP + "/n_mem2")
    record("the context menu has every documented item", list(st) == expected, list(st))

    # disabled items with execution off (reload so the session picks the policy up)
    ui_execution_off()


def dnd_checks():
    page = pg()
    create(FP, {"name": "dnd_dest", "tagType": "Folder"}, "Abort")
    create(FP, atomic("dnd1", "Int4", 1), "Overwrite")
    create(FP, atomic("dnd2", "Int4", 2), "Overwrite")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/dnd_dest").count() == 1 and row(FP + "/dnd2").count() == 1, 6)

    def drag(src, dst, ctrl=False):
        """Drag with the real mouse; returns True once something changed is the caller's job."""
        # A message strip left by the previous action sits above the editor area and arrives a moment
        # after it, which shifts every row down while the mouse is still aimed at the old position.
        while page.locator(".workspace-notice-dismiss").count():
            page.locator(".workspace-notice-dismiss").first.click()
            page.wait_for_timeout(200)
        # Both rows must be on screen: the tree is a scroll container, and a row
        # scrolled out of it has a box the mouse would land on something else in.
        page.evaluate("""([a, b]) => {
          const rows = Array.from(document.querySelectorAll('.tag-tree-row'));
          const ra = rows.find((r) => r.dataset.path === a).getBoundingClientRect();
          const rb = rows.find((r) => r.dataset.path === b).getBoundingClientRect();
          const box = document.querySelector('.tag-tree-rows');
          const view = box.getBoundingClientRect();
          // centre the pair in the visible part of the tree
          box.scrollTop += ((ra.top + rb.top) / 2 + ra.height / 2) - (view.top + view.height / 2);
        }""", [src, dst])
        page.wait_for_timeout(200)
        s = row(src).bounding_box()
        d = row(dst).bounding_box()
        page.evaluate("""() => { window.__dnd = []; for (const t of ['pointerdown', 'dragstart', 'dragover', 'drop', 'dragend', 'click'])
            document.addEventListener(t, (e) => window.__dnd.push(t + ':' + (e.target.closest && e.target.closest('.tag-tree-row') ? e.target.closest('.tag-tree-row').dataset.path.split('/').pop() : e.target.tagName)), {capture: true, once: false}); }""")
        if ctrl:
            page.keyboard.down("Control")
        page.mouse.move(s["x"] + 40, s["y"] + s["height"] / 2)
        page.mouse.down()
        page.mouse.move(s["x"] + 50, s["y"] + s["height"] / 2 + 4, steps=4)
        page.mouse.move(d["x"] + 40, d["y"] + d["height"] / 2, steps=10)
        page.mouse.up()
        if ctrl:
            page.keyboard.up("Control")
        if os.environ.get("E2E_DEBUG_DND"):
            print("      dnd events:", page.evaluate("window.__dnd"), "box", s, d)

    used = set()

    def dnd(src, dst, done, ctrl=False):
        """Native mouse drag, retried once. There is no synthetic fallback: a drag that only lands when
        the test fires the events itself says nothing about a person dragging with a mouse."""
        for attempt in range(2):
            page.wait_for_timeout(700)  # let an in-flight tree refresh finish: it re-renders the dragged row
            drag(src, dst, ctrl)
            if until(done, 5):
                used.add("native mouse (real HTML5 drag events)")
                return True
        return False

    moved = dnd(FP + "/dnd1", FP + "/dnd_dest", lambda: exists(FP + "/dnd_dest/dnd1") and not exists(FP + "/dnd1"))
    record("drag-and-drop onto a folder moves the tag", moved, names(FP))
    # open tab follows a drag move
    open_tag(FP + "/dnd2")
    dnd(FP + "/dnd2", FP + "/dnd_dest", lambda: exists(FP + "/dnd_dest/dnd2"))
    record("...and an open tab on the dragged tag follows it",
           until(lambda: pg().locator(f'section.tag-doc[aria-label="Tag {FP}/dnd_dest/dnd2"]').count() == 1, 6) is True,
           [e.get_attribute("aria-label") for e in pg().locator("section.tag-doc").all()])
    close_all_tabs()
    create(FP, atomic("dnd3", "Int4", 3), "Overwrite")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/dnd3").count() == 1, 6)
    copied = dnd(FP + "/dnd3", FP + "/dnd_dest", lambda: exists(FP + "/dnd_dest/dnd3") and exists(FP + "/dnd3"), ctrl=True)
    record("Ctrl-drag onto a folder copies (the source stays)", copied, names(FP))
    print("      drag and drop: native mouse only")
    # a folder cannot be dropped into itself
    if row(FP + "/dnd_dest/dnd1").count():
        drag(FP + "/dnd_dest", FP + "/dnd_dest/dnd1")
        page.wait_for_timeout(800)
    record("a folder cannot be dropped into itself or its children", exists(FP + "/dnd_dest") and not exists(FP + "/dnd_dest/dnd_dest"))
    # a drop onto a non-container does nothing
    create(FP, atomic("dnd4", "Int4", 4), "Overwrite")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/dnd4").count() == 1, 6)
    drag(FP + "/dnd4", FP + "/n_mem2")
    page.wait_for_timeout(800)
    record("dropping onto a plain tag does nothing", exists(FP + "/dnd4") and not exists(FP + "/n_mem2/dnd4"))


def ui_execution_off():
    if not CONTAINER:
        return
    page = pg()
    exists_file = subprocess.run(["docker", "exec", CONTAINER, "sh", "-c", f"test -f {POLICY_FILE}"],
                                 capture_output=True, timeout=15).returncode == 0
    backup = subprocess.run(["docker", "exec", CONTAINER, "cat", POLICY_FILE], capture_output=True,
                            timeout=15).stdout if exists_file else None
    try:
        subprocess.run(["docker", "exec", CONTAINER, "sh", "-c",
                        f"echo 'com.gaskony.scriptide.execution.enabled=false' > {POLICY_FILE}"],
                       check=True, capture_output=True, timeout=15)
        time.sleep(3.5)
        page.reload(wait_until="load")
        page.wait_for_selector(".activity-bar", timeout=20000)
        open_tags_view()
        expand(FP)
        st, _ = menu_state(FP + "/n_mem2")
        off = ["New Memory Tag", "New OPC Tag", "New Expression Tag", "New Query Tag", "New Reference Tag", "New Derived Tag",
               "New Folder", "New UDT Instance…", "New UDT Definition", "Rename", "Duplicate", "Cut", "Paste", "Delete", "Import…", "Write Value…"]
        on = ["Copy", "Copy Path", "Export…", "Refresh"]
        record("with execution off every changing item is disabled", all(st.get(i) is False for i in off), {i: st.get(i) for i in off})
        record("...and Copy, Copy Path, Export and Refresh stay enabled", all(st.get(i) is True for i in on), {i: st.get(i) for i in on})
        tip = pg().locator('.context-menu [role=menuitem]:has-text("Delete")').get_attribute("title") if False else None
        row(FP + "/n_mem2").click(button="right")
        title = page.get_by_role("menuitem", name="Delete", exact=True).get_attribute("title")
        page.keyboard.press("Escape")
        record("...a disabled item says why (title)", title and "Execution is switched off" in title, title)
        row(FP + "/n_mem2").click()
        page.wait_for_selector('section.tag-doc', timeout=8000)
        record("an open tag is read-only with a note and Save disabled",
               until(lambda: page.locator(".tag-doc-note").count() == 1 and page.locator(".workspace-save").is_disabled()
                     and page.locator(".tag-form-section-body[disabled]").count() >= 1, 6) is True,
               {"note": page.locator(".tag-doc-note").count(), "sections": page.locator(".tag-form-section-body[disabled]").count()})
        row(FP + "/n_mem2").click()
        page.keyboard.press("F2")
        page.keyboard.press("Delete")
        page.wait_for_timeout(500)
        record("F2 and Delete do nothing while execution is off", pg().locator(".tag-dialog").count() == 0)
        close_all_tabs()
    finally:
        if backup is None:
            subprocess.run(["docker", "exec", CONTAINER, "rm", "-f", POLICY_FILE], capture_output=True, timeout=15)
        else:
            subprocess.run(["docker", "exec", "-i", CONTAINER, "sh", "-c", f"cat > {POLICY_FILE}"],
                           input=backup, capture_output=True, timeout=15)
        time.sleep(3.5)
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar", timeout=20000)
    open_tags_view()
    expand(FP)
    st, _ = menu_state(FP + "/n_mem2")
    record("after the policy is restored and the page reloaded the menu is enabled again", st.get("Delete") is True and st.get("Rename") is True, st)


# ======================================================================
# C. editor
# ======================================================================

def editor_checks():
    print("C. EDITOR UI")
    page = pg()
    # a clean slate of tags for the editor
    delete(FP)
    create(ROOT, {"name": F, "tagType": "Folder", "tags": [
        atomic("e1", "Int4", 10),
        {"name": "eo", "tagType": "AtomicTag", "valueSource": "opc", "dataType": "Int4", "opcServer": "Ignition OPC UA Server", "opcItemPath": "ns=1;s=x"},
        {"name": "ee", "tagType": "AtomicTag", "valueSource": "expr", "dataType": "Int4", "expression": "1 + 1"},
        {"name": "m1", "tagType": "UdtInstance", "typeId": UDT, "tags": [{"name": "Speed", "value": 7.5, "deadband": 0.25}]},
        {"name": "sub", "tagType": "Folder"},
    ]}, "Abort")
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar", timeout=20000)
    open_tags_view()
    expand(FP)

    # ---- which sections each kind shows
    open_tag(FP + "/e1")
    secs = [s.get_attribute("aria-label") for s in page.locator("section.tag-form-section").all()]
    record("a memory tag's Properties tab (the default) shows Basic, Value, Numeric, Metadata, Security, Scripting, Alarms and History",
           page.locator("#tag-doc-tab-properties").get_attribute("aria-selected") == "true"
           and all(s in secs for s in ["Basic", "Value", "Numeric", "Metadata", "Security", "Scripting", "Alarms", "History"]), secs)
    record("...and its header names the path and the tag type", page.locator(".tag-doc-path").inner_text() == FP + "/e1"
           and page.locator(".tag-doc-type").inner_text().strip() != "", page.locator(".tag-doc-type").inner_text())
    record("a memory tag has no OPC fields", field("OPC Item Path", "Value").count() == 0 and field("OPC Server", "Value").count() == 0)
    record("the Name field is read-only with a hint to rename from the tree",
           field("Name", "Basic").get_attribute("readonly") is not None)
    open_tag(FP + "/eo")
    record("an OPC tag shows OPC Server and OPC Item Path with their values",
           field("OPC Item Path", "Value").input_value() == "ns=1;s=x" and field("OPC Server", "Value").count() == 1,
           field("OPC Item Path", "Value").count())
    open_tag(FP + "/ee")
    record("an expression tag shows Expression (with its text) and Execution Mode",
           field("Expression", "Value").input_value() == "1 + 1" and field("Execution Mode", "Value").count() == 1,
           field("Expression", "Value").count())
    record("...and no OPC fields", field("OPC Item Path", "Value").count() == 0)
    close_all_tabs()

    # ---- edit, dirty, Ctrl+S, Save tag, Reset
    open_tag(FP + "/e1")
    record("a freshly opened tag is clean", not dirty_tab() and page.locator(".workspace-save").is_disabled())
    field("Value", "Value").fill("20")
    record("editing a field marks the tab and the header dirty and enables Save tag",
           dirty_tab() and page.locator(".tag-doc-dirty").count() == 1 and page.locator(".workspace-save").is_enabled()
           and page.get_by_label("Unsaved changes", exact=True).count() == 1)
    field("Value", "Value").press("Control+s")
    ok = wait_saved(FP + "/e1", lambda e: e["local_obj"].get("value") == 20)
    record("Ctrl+S saves: the gateway's local config has value 20", bool(ok), ok and ok["local_obj"])
    record("...the tab is clean again and the notice says Saved", until(lambda: not dirty_tab(), 5) is True and "Saved" in notice(), notice())
    field("Documentation", "Metadata").fill("typed by e2e")
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/e1", lambda e: e["local_obj"].get("documentation") == "typed by e2e")
    record("the Save tag button saves too (Documentation)", bool(ok), ok and ok["local_obj"])
    record("an overridden field has a Reset button; the Name has none",
           page.get_by_role("button", name="Reset Documentation to inherited/default", exact=True).count() == 1
           and page.get_by_role("button", name="Reset Name to inherited/default", exact=True).count() == 0
           and page.get_by_title("Remove this override").count() >= 1)
    page.get_by_role("button", name="Reset Documentation to inherited/default", exact=True).click()
    record("Reset removes the override from the buffer (dirty, key gone from the JSON tab)",
           dirty_tab() and "documentation" not in json.loads(json_buffer()) and field("Documentation", "Metadata").input_value() == "", json_buffer()[:200])
    props_tab()
    save_ctrl_s_in_form()
    ok = wait_saved(FP + "/e1", lambda e: "documentation" not in e["local_obj"])
    record("saving after Reset reverts it on the gateway (key gone from local AND resolved)",
           bool(ok) and "documentation" not in ok["resolved_obj"], ok and ok["local_obj"])
    # dataType select + valueSource triggers the model
    field("Value Source", "Value").select_option("opc")
    record("changing Value Source re-asks the model: OPC fields appear",
           until(lambda: field("OPC Item Path", "Value").count() == 1, 6) is True)
    page.get_by_role("button", name="Reload", exact=True).click()
    page.locator(".conflict-dialog").wait_for(state="visible", timeout=8000)
    page.get_by_role("button", name="Reload theirs (discard mine)", exact=True).click()
    record("Reload on a dirty tab raises the conflict dialog; 'Reload theirs' discards the edit",
           until(lambda: not dirty_tab() and page.locator(".conflict-dialog").count() == 0, 6) is True
           and field("Value Source", "Value").input_value() == "memory", field("Value Source", "Value").input_value())
    record("...and nothing was written", edit(FP + "/e1")["local_obj"].get("valueSource") == "memory")
    page.get_by_role("button", name="Reload", exact=True).click()
    page.wait_for_timeout(600)
    record("Reload on a clean tab re-reads silently", page.locator(".conflict-dialog").count() == 0 and not dirty_tab())

    # ---- UDT instance member: inherited dimmed, override, reset
    expand(FP + "/m1")
    row(FP + "/m1/Run").click()
    page.wait_for_selector(f'section.tag-doc[aria-label="Tag {FP}/m1/Run"]')
    page.wait_for_selector(".tag-form-section")
    rowv = section("Value").locator(".tag-form-row", has=page.locator("label", has_text=re.compile(r"^Value$")))
    record("an untouched UDT member shows its inherited Value dimmed (italic, muted) with no Reset",
           "is-inherited" in rowv.get_attribute("class") and rowv.locator("input").evaluate("e => getComputedStyle(e).fontStyle") == "italic"
           and page.get_by_role("button", name="Reset Value to inherited/default", exact=True).count() == 0)
    record("...Data Type and Value Source show the definition's values",
           field("Data Type", "Value").input_value() == "Boolean" and field("Value Source", "Value").input_value() == "memory")
    page.screenshot(path=str(SHOTS / "03-udt-member-inherited.png"))
    field("Value", "Value").check()
    ok = wait_saved(FP + "/m1/Run", lambda e: False, 0.1)
    page.keyboard.press("Control+s")
    ok = wait_saved(FP + "/m1/Run", lambda e: e["local_obj"].get("value") is True)
    record("overriding a member and saving makes it local on the gateway", bool(ok), ok and ok["local_obj"])
    record("...the row is no longer dimmed and now has a Reset button",
           "is-overridden" in section("Value").locator(".tag-form-row").filter(has=page.locator("label", has_text=re.compile(r"^Value$"))).get_attribute("class")
           and page.get_by_role("button", name="Reset Value to inherited/default", exact=True).count() == 1)
    page.get_by_role("button", name="Reset Value to inherited/default", exact=True).click()
    page.keyboard.press("Control+s") if False else None
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/m1/Run", lambda e: "value" not in e["local_obj"])
    record("Reset + save puts the member back to inherited on the gateway (value false again)",
           bool(ok) and ok["resolved_obj"].get("value") is False, ok and ok["resolved_obj"])
    row(FP + "/m1/Speed").click()
    page.wait_for_selector(f'section.tag-doc[aria-label="Tag {FP}/m1/Speed"]')
    page.wait_for_selector(".tag-form-section")
    record("an overridden member shows its override (7.5) normally, with Reset",
           field("Value", "Value").input_value() == "7.5" and page.get_by_role("button", name="Reset Value to inherited/default", exact=True).count() == 1)
    page.get_by_role("button", name="Reset Value to inherited/default", exact=True).click()
    record("after Reset the form shows the definition's 3.5 dimmed",
           until(lambda: field("Value", "Value").input_value() == "3.5", 6) is True, field("Value", "Value").input_value())
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/m1/Speed", lambda e: "value" not in e["local_obj"])
    record("...and saving makes the gateway agree", bool(ok) and ok["resolved_obj"]["value"] == 3.5, ok and ok["resolved_obj"])
    # Reset after text the number field refuses: the refused text must not stay in the box.
    rowd = section("Numeric").locator(".tag-form-row", has=page.locator("label", has_text=re.compile(r"^Deadband$")))
    field("Deadband", "Numeric").fill("abc")
    record("text a number field refuses, typed over a member's overridden Deadband (0.25), is marked invalid",
           field("Deadband", "Numeric").get_attribute("aria-invalid") == "true" and "is-overridden" in rowd.get_attribute("class"),
           [field("Deadband", "Numeric").input_value(), rowd.get_attribute("class")])
    page.get_by_role("button", name="Reset Deadband to inherited/default", exact=True).click()
    record("Reset after refused text shows the definition's Deadband 0.5 dimmed, not the refused text",
           until(lambda: field("Deadband", "Numeric").input_value() == "0.5", 6) is True
           and "is-inherited" in rowd.get_attribute("class")
           and field("Deadband", "Numeric").evaluate("e => getComputedStyle(e).fontStyle") == "italic"
           and field("Deadband", "Numeric").get_attribute("aria-invalid") is None,
           [field("Deadband", "Numeric").input_value(), rowd.get_attribute("class"), field("Deadband", "Numeric").get_attribute("aria-invalid")])
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/m1/Speed", lambda e: "deadband" not in e["local_obj"])
    record("...and saving reverts the override on the gateway (deadband gone from local, resolved 0.5)",
           bool(ok) and ok["resolved_obj"].get("deadband") == 0.5, ok and ok["resolved_obj"])
    # An override equal to the definition's: Reset changes no value, so the box has to be told to drop the text.
    field("Value", "Value").fill("4")
    field("Value", "Value").fill("3.5")
    said = [page.get_by_role("button", name="Reset Value to inherited/default", exact=True).count()]
    field("Value", "Value").fill("abc")
    said.append(field("Value", "Value").get_attribute("aria-invalid"))
    page.get_by_role("button", name="Reset Value to inherited/default", exact=True).click()
    record("Reset of a Value overridden with the definition's own 3.5 drops the text the box refused and shows 3.5",
           said == [1, "true"] and until(lambda: field("Value", "Value").input_value() == "3.5", 6) is True
           and field("Value", "Value").get_attribute("aria-invalid") is None
           and page.locator(".tag-form-error").count() == 0,
           [said, field("Value", "Value").input_value(), field("Value", "Value").get_attribute("aria-invalid")])
    close_all_tabs()

    # ---- alarms
    open_tag(FP + "/e1")
    section("Alarms").scroll_into_view_if_needed()
    record("a tag with no alarms says so", "No alarms" in section("Alarms").inner_text())
    section("Alarms").get_by_role("button", name="Add alarm", exact=True).click()
    record("Add alarm adds one and selects it", section("Alarms").locator(".tag-form-alarm-item").count() == 1 and dirty_tab())
    ag = section("Alarms").locator(".tag-form-alarm-edit")
    ag.get_by_label("Name", exact=True).fill("HighTemp")
    ag.get_by_label("Mode", exact=True).select_option("AboveValue")
    ag.get_by_label("Setpoint", exact=True).fill("50")
    ag.get_by_label("Priority", exact=True).select_option("High")
    page.screenshot(path=str(SHOTS / "04-alarms.png"))
    page.keyboard.press("Control+s")
    ok = wait_saved(FP + "/e1", lambda e: any(a.get("name") == "HighTemp" for a in e["local_obj"].get("alarms", [])))
    al = (ok or {"local_obj": {}})["local_obj"].get("alarms", [{}])[0]
    record("saving an alarm: the gateway holds name, mode, setpoint and priority",
           bool(ok) and al.get("mode") == "AboveValue" and al.get("setpointA") == 50 and al.get("priority") == "High", al)
    ag.get_by_label("Setpoint", exact=True).fill("60")
    ag.get_by_label("Priority", exact=True).select_option("Critical")
    ag.get_by_label("Mode", exact=True).select_option("BetweenValues")
    record("a mode that needs a second setpoint shows High Setpoint", ag.get_by_label("High Setpoint", exact=True).count() == 1)
    ag.get_by_label("High Setpoint", exact=True).fill("90")
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/e1", lambda e: e["local_obj"].get("alarms", [{}])[0].get("priority") == "Critical")
    al = (ok or {"local_obj": {}})["local_obj"].get("alarms", [{}])[0]
    record("editing an alarm saves the changes", bool(ok) and al.get("setpointA") == 60 and al.get("setpointB") == 90 and al.get("mode") == "BetweenValues", al)
    section("Alarms").get_by_role("button", name="Duplicate", exact=True).click()
    record("Duplicate makes a copy with a free name", section("Alarms").locator(".tag-form-alarm-item").count() == 2)
    section("Alarms").get_by_role("button", name="Delete", exact=True).click()
    section("Alarms").get_by_role("button", name="Delete", exact=True).click()
    record("Delete removes the selected alarm (twice -> none left)", section("Alarms").locator(".tag-form-alarm-item").count() == 0)
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/e1", lambda e: not e["local_obj"].get("alarms"))
    record("saving with all alarms deleted leaves none on the gateway", bool(ok), ok and ok["local_obj"].get("alarms"))

    # ---- history
    section("History").scroll_into_view_if_needed()
    record("History sub-properties are hidden until History Enabled is on", field("Storage Provider", "History").count() == 0)
    field("History Enabled", "History").check()
    record("enabling history re-asks the model: Storage Provider and Sample Mode appear",
           until(lambda: field("Storage Provider", "History").count() == 1 and field("Sample Mode", "History").count() == 1, 6) is True)
    prov_opts = field("Storage Provider", "History").locator("option").all_inner_texts()
    mode_opts = field("Sample Mode", "History").locator("option").all_inner_texts()
    prov = next((o for o in prov_opts if o), None)
    mode = mode_opts[-1] if mode_opts else None
    if prov:
        field("Storage Provider", "History").select_option(label=prov)
    if mode:
        field("Sample Mode", "History").select_option(label=mode)
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/e1", lambda e: e["local_obj"].get("historyEnabled") is True)
    record("saving history: historyEnabled true with the chosen provider and sample mode on the gateway",
           bool(ok) and (not prov or ok["local_obj"].get("historyProvider") == prov) and (not mode or ok["local_obj"].get("sampleMode") == mode),
           f"{ok and ok['local_obj']} prov={prov} mode={mode}")
    print(f"      history provider options: {prov_opts}; sample modes: {mode_opts}")

    # ---- event script
    section("Scripting").scroll_into_view_if_needed()
    section("Scripting").get_by_label("Add event script", exact=True).select_option(label="Value Changed")
    cm = section("Scripting").locator(".tag-form-code .cm-content")
    cm.wait_for(state="visible", timeout=5000)
    cm.click()
    page.keyboard.press("Control+A")
    page.keyboard.insert_text("\tsystem.util.getLogger('e2e').info('changed')")
    record("an event script gets a CodeMirror editor with its def signature shown",
           "valueChanged(tag, tagPath" in section("Scripting").locator(".tag-form-script-sig").inner_text() and dirty_tab())
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/e1", lambda e: any(s.get("eventid") == "valueChanged" for s in e["local_obj"].get("eventScripts", [])))
    sc = next((s for s in (ok or {"local_obj": {}})["local_obj"].get("eventScripts", []) if s.get("eventid") == "valueChanged"), {})
    record("saving a valueChanged script: the gateway holds its body, tab-indented",
           bool(ok) and sc.get("script", "").startswith("\t") and "getLogger('e2e')" in sc.get("script", ""), sc)
    section("Scripting").get_by_role("button", name="Remove Value Changed script", exact=True).click()
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/e1", lambda e: not e["local_obj"].get("eventScripts"))
    record("removing the script and saving drops it", bool(ok), ok and ok["local_obj"].get("eventScripts"))
    close_all_tabs()

    # ---- UDT definition parameters
    expand(TYPES)
    open_tag(UDT_PATH)
    secs = [s.get_attribute("aria-label") for s in page.locator("section.tag-form-section").all()]
    record("a UDT definition shows a Parameters section with its existing parameter",
           "Parameters" in secs and section("Parameters").get_by_role("cell", name="unit").count() >= 0 and "unit" in section("Parameters").inner_text(), secs)
    section("Parameters").get_by_label("New parameter", exact=True).fill("e2eparam")
    section("Parameters").get_by_role("button", name="Add parameter", exact=True).click()
    section("Parameters").get_by_label("e2eparam value", exact=True).fill("42")
    section("Parameters").get_by_label("e2eparam data type", exact=True).select_option("Integer")
    page.locator(".workspace-save").click()
    ok = wait_saved(UDT_PATH, lambda e: "e2eparam" in e["local_obj"].get("parameters", {}))
    pr = (ok or {"local_obj": {"parameters": {}}})["local_obj"]["parameters"].get("e2eparam", {})
    record("adding a parameter and saving: name, type and value are on the gateway", bool(ok) and pr.get("dataType") == "Integer" and str(pr.get("value")) == "42", pr)
    record("...and the definition's members survived the save", {"Speed", "Run"} <= set(names(UDT_PATH)), names(UDT_PATH))
    section("Parameters").get_by_role("button", name="Remove parameter e2eparam", exact=True).click()
    page.locator(".workspace-save").click()
    ok = wait_saved(UDT_PATH, lambda e: "e2eparam" not in e["local_obj"].get("parameters", {}))
    record("removing the parameter and saving drops it", bool(ok))
    section("Parameters").get_by_label("New parameter", exact=True).fill("e2enone")
    section("Parameters").get_by_role("button", name="Add parameter", exact=True).click()
    section("Parameters").get_by_label("e2enone data type", exact=True).select_option("Integer")
    page.locator(".workspace-save").click()
    ok = wait_saved(UDT_PATH, lambda e: "e2enone" in e["local_obj"].get("parameters", {}))
    pr = ok["local_obj"]["parameters"]["e2enone"] if ok else {}
    record("a new parameter changed to Integer and saved with no value is on the gateway with none, not 0",
           bool(ok) and pr.get("dataType") == "Integer" and pr.get("value") is None, [pr, notice()])
    # The gateway never answers with a type it does not have, so the JSON tab puts one in front of the form.
    json_tab()
    typed = json.loads(json_buffer())
    typed["parameters"]["e2enone"] = {"dataType": "Double", "value": 1}
    set_json(json.dumps(typed, indent=2))
    props_tab()
    kind = section("Parameters").get_by_label("e2enone data type", exact=True)
    opened = [kind.input_value(), kind.locator("option").all_inner_texts(),
              "The gateway has no Double type and treats this as Integer." in section("Parameters").inner_text()]
    json_tab()
    opened.append(json.loads(json_buffer())["parameters"]["e2enone"].get("dataType"))
    props_tab()
    kind.select_option("Float")
    section("Parameters").get_by_label("e2enone value", exact=True).fill("4.7")
    page.locator(".workspace-save").click()
    ok = wait_saved(UDT_PATH, lambda e: e["local_obj"].get("parameters", {}).get("e2enone", {}).get("value") == 4.7)
    record("a UDT parameter of type Double is shown as Double with a note that the gateway treats it as Integer, only the gateway's types are offered, and one picked from them is saved",  # noqa: E501 - one literal, read by check_inventory.py
           opened == ["Double", ["Double", "String", "Integer", "Float"], True, "Double"] and bool(ok)
           and ok["local_obj"]["parameters"]["e2enone"].get("dataType") == "Float", [opened, ok and ok["local_obj"], notice()])
    section("Parameters").get_by_role("button", name="Remove parameter e2enone", exact=True).click()
    page.locator(".workspace-save").click()
    wait_saved(UDT_PATH, lambda e: "e2enone" not in e["local_obj"].get("parameters", {}))
    close_all_tabs()

    # ---- JSON tab
    open_tag(FP + "/e1")
    json_tab()
    record("the JSON tab shows the tag's own configuration as JSON",
           json.loads(json_buffer()).get("valueSource") == "memory" and not dirty_tab())
    page.screenshot(path=str(SHOTS / "05-json-tab.png"))
    cur = json.loads(json_buffer())
    cur["documentation"] = "from the JSON tab"
    set_json(json.dumps(cur, indent=2))
    props_tab()
    record("an edit on the JSON tab marks it dirty and the Properties tab reflects it",
           dirty_tab() and field("Documentation", "Metadata").input_value() == "from the JSON tab")
    json_tab()
    set_json('{"name": "e1", "tagType": "AtomicTag", "valueSource": ')
    err = page.locator(".tag-doc-error")
    record("invalid JSON shows an alert in the editor",
           err.count() == 1 and "does not parse" in err.inner_text(), err.count())
    page.keyboard.press("Control+s")
    page.wait_for_timeout(800)
    record("Ctrl+S with invalid JSON writes nothing, and says why in the message strip",
           edit(FP + "/e1")["local_obj"].get("documentation") is None
           and "not valid JSON" in (page.locator(".workspace-notice").inner_text() if page.locator(".workspace-notice").count() else ""),
           page.locator(".workspace-notice").all_inner_texts())
    props_tab()
    record("the Properties tab explains it cannot show unparseable JSON", "does not parse" in page.locator(".tag-form-message").inner_text())
    set_json(json.dumps(cur, indent=2))
    record("fixing the JSON clears the alert and re-enables Save", page.locator(".tag-doc-error").count() == 0 and page.locator(".workspace-save").is_enabled())
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/e1", lambda e: e["local_obj"].get("documentation") == "from the JSON tab")
    record("saving from the JSON tab writes it", bool(ok))
    # cleanup doc override
    obj = dict(ok["local_obj"]) if ok else {}
    obj.pop("documentation", None)
    if ok:
        save(FP + "/e1", obj, ok["signature"])
    page.get_by_role("button", name="Reload", exact=True).click()
    page.wait_for_timeout(700)

    # ---- closing a dirty tab
    props_tab()
    field("Tooltip", "Metadata").fill("unsaved")
    page.locator(".tab-strip .tab.is-active .tab-close").click()
    pc = page.locator('[role=alertdialog]:has-text("before closing")')
    record("closing a dirty tab asks to save first", pc.count() == 1 and "Save e1 before closing?" in pc.inner_text(), pc.count())
    pc.get_by_role("button", name="Cancel", exact=True).click()
    record("Cancel keeps the tab and its edit", "e1" in tabs() and dirty_tab())
    page.locator(".tab-strip .tab.is-active .tab-close").click()
    page.get_by_role("button", name="Discard changes", exact=True).click()
    record("Discard changes closes the tab without writing", "e1" not in tabs() and edit(FP + "/e1")["local_obj"].get("tooltip") is None)
    open_tag(FP + "/e1")
    field("Tooltip", "Metadata").fill("saved on close")
    page.locator(".tab-strip .tab.is-active .tab-close").click()
    page.locator('[role=alertdialog]:has-text("before closing")').get_by_role("button", name="Save and close", exact=True).click()
    record("Save and close in the close prompt writes the tag",
           bool(wait_saved(FP + "/e1", lambda e: e["local_obj"].get("tooltip") == "saved on close")))
    record("...and then closes the tab", until(lambda: "e1" not in tabs(), 6) is True, tabs())
    close_all_tabs()

    # ---- conflict
    open_tag(FP + "/e1")
    e = edit(FP + "/e1")
    save(FP + "/e1", {**e["local_obj"], "tooltip": "changed by someone else"}, e["signature"])
    field("Documentation", "Metadata").fill("mine")
    field("Documentation", "Metadata").press("Control+s")
    cd = page.locator(".conflict-dialog")
    cd.wait_for(state="visible", timeout=8000)
    record("saving a tag changed on the gateway since it was opened raises the conflict dialog with a diff",
           "changed on the gateway" in cd.inner_text() and cd.locator(".conflict-row").count() > 1, cd.inner_text()[:150])
    record("the conflict dialog calls it a tag, not a script",
           "This tag was written" in cd.inner_text() and "This script" not in cd.inner_text(), cd.inner_text()[:200])
    record("...and nothing of mine was written yet", edit(FP + "/e1")["local_obj"].get("documentation") is None)
    cd.get_by_role("button", name="Cancel", exact=True).click()
    record("Cancel keeps my edit pending", dirty_tab() and until(lambda: page.locator(".conflict-dialog").count() == 0, 4) is True)
    field("Documentation", "Metadata").press("Control+s")
    page.locator(".conflict-dialog").wait_for(state="visible", timeout=8000)
    page.get_by_role("button", name="Keep mine (overwrite theirs)", exact=True).click()
    ok = wait_saved(FP + "/e1", lambda e: e["local_obj"].get("documentation") == "mine")
    record("'Keep mine' overwrites: the gateway now holds my Documentation", bool(ok), ok and ok["local_obj"])
    record("...then the tab is clean", until(lambda: not dirty_tab(), 5) is True)
    # Reload theirs path
    e = edit(FP + "/e1")
    save(FP + "/e1", {**e["local_obj"], "tooltip": "theirs again"}, e["signature"])
    field("Documentation", "Metadata").fill("mine 2")
    field("Documentation", "Metadata").press("Control+s")
    page.locator(".conflict-dialog").wait_for(state="visible", timeout=8000)
    page.get_by_role("button", name="Reload theirs (discard mine)", exact=True).click()
    record("'Reload theirs' discards mine and shows the gateway's copy",
           until(lambda: field("Tooltip", "Metadata").count() == 1 and field("Tooltip", "Metadata").input_value() == "theirs again", 6) is True
           and field("Documentation", "Metadata").input_value() == "mine" and not dirty_tab())
    close_all_tabs()

    # ---- retarget on rename/move, close on delete
    create(FP, atomic("rt1", "Int4", 1), "Overwrite")
    create(FP, atomic("rt2", "Int4", 2), "Overwrite")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/rt2").count() == 1, 6)
    open_tag(FP + "/rt1")
    ctx(FP + "/rt1", "Rename")
    fill_dialog("rt1b")
    record("renaming a tag in the tree retargets its open (clean) tab: label, header path and content",
           until(lambda: pg().locator(f'section.tag-doc[aria-label="Tag {FP}/rt1b"]').count() == 1, 8) is True
           and "rt1b" in tabs() and page.locator(".tag-doc-path").inner_text() == FP + "/rt1b"
           and field("Name", "Basic").input_value() == "rt1b", tabs())
    field("Tooltip", "Metadata").fill("dirty over rename")
    ctx(FP + "/rt1b", "Rename")
    fill_dialog("rt1c")
    until(lambda: exists(FP + "/rt1c"), 8)
    record("renaming under a dirty tab keeps the unsaved edit and brings its name along",
           until(lambda: pg().locator(f'section.tag-doc[aria-label="Tag {FP}/rt1c"]').count() == 1, 8) is True and dirty_tab()
           and json.loads(json_buffer()).get("name") == "rt1c" if (json_tab() or True) else False, json_buffer()[:150])
    props_tab()
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/rt1c", lambda e: e["local_obj"].get("tooltip") == "dirty over rename")
    record("the first save after a rename under unsaved edits writes them to the renamed tag, with no conflict over the page's own rename",
           bool(ok) and page.locator(".conflict-dialog").count() == 0 and until(lambda: not dirty_tab(), 5) is True
           and not exists(FP + "/rt1b"), [ok and ok["local_obj"], exists(FP + "/rt1b")])
    # move
    ctx(FP + "/rt1c", "Cut")
    ctx(FP + "/sub", "Paste")
    until(lambda: exists(FP + "/sub/rt1c"), 8)
    record("moving the tag (Cut/Paste) retargets the open tab to the new path",
           until(lambda: pg().locator(f'section.tag-doc[aria-label="Tag {FP}/sub/rt1c"]').count() == 1, 8) is True and not exists(FP + "/rt1c"), tabs())
    # somebody else edits the same property first: then the rename must not hide it
    create(FP, atomic("rt3", "Int4", 3), "Overwrite")
    create(FP, atomic("rt4", "Int4", 4), "Overwrite")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/rt4").count() == 1, 6)
    open_tag(FP + "/rt3")
    field("Tooltip", "Metadata").fill("mine")
    e = edit(FP + "/rt3")
    save(FP + "/rt3", {**e["local_obj"], "tooltip": "theirs"}, e["signature"])
    ctx(FP + "/rt3", "Rename")
    fill_dialog("rt3b")
    until(lambda: pg().locator(f'section.tag-doc[aria-label="Tag {FP}/rt3b"]').count() == 1, 8)
    page.locator(".workspace-save").click()
    asked = until(lambda: page.locator(".conflict-dialog").count() == 1, 8)
    now = edit(FP + "/rt3b")
    record("the first save after a rename asks when somebody else had changed the tag before it, and writes nothing",
           asked is True and "rt3b" in page.locator(".conflict-dialog h2").inner_text()
           and now and now["local_obj"].get("tooltip") == "theirs", now and now["local_obj"])
    if asked:
        page.locator(".conflict-dialog").get_by_role("button", name="Cancel", exact=True).click()

    # a rename asked for while a save is on the wire
    open_tag(FP + "/rt4")
    field("Tooltip", "Metadata").fill("saved before the rename")
    held, renames = [], []
    page.route("**/api/tags/save", held.append)
    page.on("request", lambda r: renames.append(r.url) if "/api/tags/rename" in r.url else None)
    try:
        page.locator(".workspace-save").click()
        until(lambda: len(held) == 1, 8)
        ctx(FP + "/rt4", "Rename")
        fill_dialog("rt4b")
        page.wait_for_timeout(1500)     # a rename that did not wait would have gone out by now
        waited = len(held) == 1 and not renames and exists(FP + "/rt4")
        held[0].continue_()
        ok = wait_saved(FP + "/rt4b", lambda e: e["local_obj"].get("tooltip") == "saved before the rename")
    finally:
        page.unroute("**/api/tags/save")
    record("a tag rename asked for while a save is under way waits for it: the edit is on the renamed tag and the old one does not come back",
           waited and bool(ok) and not exists(FP + "/rt4") and len(renames) == 1
           and page.locator(".conflict-dialog").count() == 0
           and until(lambda: pg().locator(f'section.tag-doc[aria-label="Tag {FP}/rt4b"]').count() == 1 and not dirty_tab(), 8) is True,
           [waited, ok and ok["local_obj"], exists(FP + "/rt4"), renames, tabs()])
    # delete
    ctx(FP + "/sub", "Delete")
    page.locator('.tag-dialog[role=alertdialog]').get_by_role("button", name="Delete", exact=True).click()
    record("deleting the folder holding an open tag closes that tab",
           until(lambda: "rt1c" not in tabs(), 20) is True and not exists(FP + "/sub"), tabs())
    close_all_tabs()

    # a rename that lands after the page gave up on it
    create(FP, atomic("late1", "Int4", 5), "Overwrite")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/late1").count() == 1, 6)
    open_tag(FP + "/late1")
    field("Tooltip", "Metadata").fill("typed before it landed")
    unknown = f"The rename of '{FP}/late1' was sent, but its outcome is unknown: no answer in 30 s"
    # Not sent on: the page is told there was no answer, and the gateway renames it only afterwards.
    page.route("**/api/tags/rename", lambda route: route.fulfill(
        status=502, content_type="application/json", body=json.dumps({"error": unknown, "outcomeUnknown": True})))
    try:
        ctx(FP + "/late1", "Rename")
        fill_dialog("late2")
        told = until(lambda: unknown in dialog().inner_text(), 8)
    finally:
        page.unroute("**/api/tags/rename")
    dialog().get_by_role("button", name="Cancel", exact=True).click()
    stayed = "late1" in tabs() and dirty_tab()
    late = call("POST", "/api/tags/rename", {"path": FP + "/late1", "newName": "late2"})
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/late2", lambda e: e["local_obj"].get("tooltip") == "typed before it landed")
    record("a tag rename that lands only after the page reported no answer is followed by the next save, which writes the new path and brings nothing back",  # noqa: E501 - one literal, read by check_inventory.py
           told is True and stayed and late["status"] == 200 and bool(ok) and not exists(FP + "/late1")
           and until(lambda: "late2" in tabs() and "late1" not in tabs() and not dirty_tab(), 8) is True
           and page.locator(".conflict-dialog").count() == 0,
           [told, stayed, late["text"], ok and ok["local_obj"], exists(FP + "/late1"), tabs(), notice()])
    close_all_tabs()

    # a move of two that lands in part: pt1 is really moved, alone, and the answer says pt2 was refused
    create(FP, {"name": "part", "tagType": "Folder"}, "Overwrite")
    create(FP, atomic("pt1", "Int4", 1), "Overwrite")
    create(FP, atomic("pt2", "Int4", 2), "Overwrite")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/pt2").count() == 1 and row(FP + "/part").count() == 1, 6)
    for leaf in ("pt1", "pt2"):
        open_tag(FP + "/" + leaf)
        field("Tooltip", "Metadata").fill(f"typed in {leaf}")
    moves = []

    def move_the_first(route):
        sent = route.request.post_data_json
        answer = route.fetch(post_data={**sent, "paths": [FP + "/pt1"]})
        moves.append([sent["paths"], answer.json()["ok"]])
        route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": False, "results": ["Good", "Bad"]}))

    page.route("**/api/tags/move", move_the_first)
    try:
        row(FP + "/pt1").click()
        row(FP + "/pt2").click(modifiers=["Control"])
        ctx(FP + "/pt2", "Cut")
        ctx(FP + "/part", "Paste")
        until(lambda: page.locator(f'section.tag-doc[aria-label="Tag {FP}/part/pt1"]').count() == 1, 8)
    finally:
        page.unroute("**/api/tags/move")
    landed = [exists(FP + "/part/pt1"), exists(FP + "/pt1"), exists(FP + "/pt2"), exists(FP + "/part/pt2")]
    wrote = []
    for leaf, path in (("pt1", FP + "/part/pt1"), ("pt2", FP + "/pt2")):
        page.locator(".tab-strip .tab", has_text=leaf).click()
        page.locator(".workspace-save").click()
        wrote.append(bool(wait_saved(path, lambda e, leaf=leaf: e["local_obj"].get("tooltip") == f"typed in {leaf}")))
    record("a move of two tags where only one moves takes along the tab of the one that moved, leaves the other's, and each saves where its tag is",  # noqa: E501 - one literal, read by check_inventory.py
           moves == [[[FP + "/pt1", FP + "/pt2"], True]] and landed == [True, False, True, False] and wrote == [True, True]
           and not exists(FP + "/pt1") and not exists(FP + "/part/pt2") and page.locator(".conflict-dialog").count() == 0,
           [moves, landed, wrote, exists(FP + "/pt1"), exists(FP + "/part/pt2"), tabs(), notice()])
    close_all_tabs()

    # whole numbers JavaScript rounds
    big = 9007199254740993
    create(FP, atomic("big8", "Int8", big), "Overwrite")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/big8").count() == 1, 6)
    before = edit(FP + "/big8")["local_obj"].get("value")
    open_tag(FP + "/big8")
    shown = field("Value", "Value").input_value()
    field("Tooltip", "Metadata").fill("only this")
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/big8", lambda e: e["local_obj"].get("tooltip") == "only this")
    record("editing only the tooltip of an Int8 tag holding 9007199254740993 leaves its value exact on the gateway",
           before == big and shown == str(big) and bool(ok) and ok["local_obj"].get("value") == big
           and read_values(FP + "/big8")[0].get("value") == str(big),
           [before, shown, ok and ok["local_obj"], read_values(FP + "/big8")])
    close_all_tabs()
    ctx(FP + "/big8", "Write Value…")
    fill_dialog("9007199254740995")
    record("Write Value writes an Int8 beyond 2^53 digit for digit",
           until(lambda: read_values(FP + "/big8")[0].get("value") == "9007199254740995", 8) is True,
           read_values(FP + "/big8"))
    until(dialog_gone, 5)
    ctx(FP + "/big8", "Write Value…")
    fill_dialog("9223372036854775808", submit=False)
    said, held = dialog().inner_text(), dialog().locator("button[type=submit]").is_disabled()
    dialog().get_by_role("button", name="Cancel", exact=True).click()
    record("Write Value refuses a number too long for an Int8, saying what fits, and the tag keeps its value",
           "from -9223372036854775808 to 9223372036854775807" in said and held
           and read_values(FP + "/big8")[0].get("value") == "9007199254740995", [said, held, read_values(FP + "/big8")])

    # a number the tag's type would change
    create(FP, atomic("small4", "Int4", 5), "Overwrite")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/small4").count() == 1, 6)
    open_tag(FP + "/small4")
    said = []
    for typed in ("3000000000", "4.7"):
        field("Value", "Value").fill(typed)
        said.append(until(lambda: page.locator(".tag-form-error").count() == 1, 4) is True
                    and page.locator(".tag-form-error").inner_text())
    field("Tooltip", "Metadata").fill("still 5")
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/small4", lambda e: e["local_obj"].get("tooltip") == "still 5")
    record("3000000000 and 4.7 typed as an Int4's value are refused, saying what fits, and saving leaves the value it had",
           all(text and "from -2147483648 to 2147483647" in text for text in said) and bool(ok)
           and ok["local_obj"].get("value") == 5 and read_values(FP + "/small4")[0].get("value") == 5,
           [said, ok and ok["local_obj"], read_values(FP + "/small4")])
    close_all_tabs()

    # a property's number its type would change, typed as JSON
    create(FP, atomic("json4", historyMaxAge=7), "Overwrite")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/json4").count() == 1, 6)
    before = edit(FP + "/json4")
    open_tag(FP + "/json4")
    json_tab()
    set_json(json.dumps({**json.loads(json_buffer()), "historyMaxAge": 3000000000}, indent=2))
    page.locator(".workspace-save").click()
    told = until(lambda: "historyMaxAge" in notice() and "-2147483648 to 2147483647" in notice(), 8)
    after = edit(FP + "/json4")
    record("3000000000 typed on the JSON tab for a whole-number property is refused on saving, naming the property and the range, and the tag on the gateway is unchanged",  # noqa: E501 - one literal, read by check_inventory.py
           told is True and dirty_tab() and after["local_obj"].get("historyMaxAge") == 7
           and after["signature"] == before["signature"], [notice(), after["local_obj"]])
    set_json(json.dumps({**json.loads(json_buffer()), "historyMaxAge": "1e3"}, indent=2))
    page.locator(".workspace-save").click()
    told = until(lambda: "historyMaxAge" in notice() and "1e3" in notice()
                 and "-2147483648 to 2147483647" in notice(), 8)
    after = edit(FP + "/json4")
    record("text that is no plain whole number, typed on the JSON tab for one, is refused in the same way, and the tag on the gateway is unchanged",  # noqa: E501 - one literal, read by check_inventory.py
           told is True and dirty_tab() and after["local_obj"].get("historyMaxAge") == 7
           and after["signature"] == before["signature"], [notice(), after["local_obj"]])
    set_json(json.dumps({**json.loads(json_buffer()), "historyMaxAge": 2147483647}, indent=2))
    page.locator(".workspace-save").click()
    ok = wait_saved(FP + "/json4", lambda e: e["local_obj"].get("historyMaxAge") == 2147483647)
    record("...and the most it holds is saved from there", bool(ok), [notice(), edit(FP + "/json4")["local_obj"]])
    close_all_tabs()

    # a value for a data type bound to a UDT parameter: the page cannot know the type, and sends what was typed
    create(TYPES, {"name": UDT + "_bound", "tagType": "UdtType",
                   "parameters": {"kind": {"dataType": "String", "value": "Int4"}},
                   "tags": [{**atomic("v", value=5), "dataType": {"bindType": "parameter", "binding": "{kind}"}}]}, "Overwrite")
    member = f"{TYPES}/{UDT}_bound/v"
    page.get_by_role("button", name="Refresh", exact=True).click()
    expand(TYPES)
    until(lambda: row(f"{TYPES}/{UDT}_bound").count() == 1, 6)
    open_tag(member)
    field("Value", "Value").fill("4.7")
    said = page.locator(".tag-form-error").count()
    page.locator(".workspace-save").click()
    ok = wait_saved(member, lambda e: e["local_obj"].get("value") == "4.7")
    record("4.7 typed in the Value box of a tag whose data type is bound to a UDT parameter is saved as typed, with no error",
           said == 0 and bool(ok) and ok["local_obj"].get("dataType") == {"bindType": "parameter", "binding": "{kind}"}
           and not dirty_tab(), [said, notice(), edit(member)["local_obj"]])
    close_all_tabs()
    delete(f"{TYPES}/{UDT}_bound")

    # the same on an instance's member, where the parameter gives the type
    make_bound(two="Int2")
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/two").count() == 1, 6)
    expand(FP + "/two")
    member = FP + "/two/v"
    open_tag(member)
    field("Value", "Value").fill("40000")
    page.locator(".workspace-save").click()
    until(lambda: notice(), 8)
    said = notice()
    refused = [edit(member)["local_obj"], field("Value", "Value").input_value()]
    record("40000 typed in the Value box of an instance's member, its data type bound to a parameter that says Int2, is refused with Int2's range, and the box keeps it",  # noqa: E501 - one literal, read by check_inventory.py
           "the range is -32768 to 32767" in said and refused == [{"name": "v", "tagType": "AtomicTag"}, "40000"], [said, refused])
    json_tab()
    set_json(json.dumps({**json.loads(json_buffer()), "value": 3000000000,
                         "dataType": {"bindType": "parameter", "binding": "{kind2}"}}, indent=2))
    page.locator(".workspace-save").click()
    until(lambda: "was not kept" in notice(), 8)
    said, typed = notice(), json.loads(json_buffer())
    on_gateway = edit(member)["local_obj"].get("value")
    record("a value the gateway did not keep is said on the page, not called saved, and what was typed stays in the tab",
           "3000000000 was not kept" in said and "Saved" not in said and typed.get("value") == 3000000000 and dirty_tab()
           and on_gateway != 3000000000, [said, typed, on_gateway])
    seen = at_each_size(page, lambda: in_view(page.locator(".workspace-notice").first), SCROLL_WHITELIST)
    record("...and that message is shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar",
           all(not faults and shown for faults, shown in seen.values()), seen)
    set_json(json.dumps({**typed, "value": 12}, indent=2))
    page.locator(".workspace-save").click()
    ok = wait_saved(member, lambda e: e["local_obj"].get("value") == 12)
    record("...and the corrected value then saves with no conflict",
           bool(ok) and page.locator("[role=dialog]").count() == 0 and not dirty_tab(), [notice(), edit(member)["local_obj"]])
    close_all_tabs()

    # the same for a new instance, which the page makes from a file
    def import_file(config, choice=None, name="new.json", look=lambda: None, into=FP):
        path = Path(tempfile.mkdtemp()) / name
        path.write_text(config if isinstance(config, str) else json.dumps(config))
        while page.locator(".workspace-notice-dismiss").count():   # what the last save or import said
            page.locator(".workspace-notice-dismiss").first.click()
        with page.expect_file_chooser(timeout=8000) as chooser:
            ctx(into, "Import…")
        chooser.value.set_files(str(path))
        dialog().wait_for(state="visible", timeout=8000)
        look()
        if choice:
            page.locator("#tag-dialog-choice").select_option(choice)
        dialog().locator("button[type=submit]").click()
        until(lambda: notice(), 8)
        told = notice()
        seen = at_each_size(page, lambda: in_view(page.locator(".workspace-notice").first), SCROLL_WHITELIST)
        if dialog().count():
            dialog().get_by_role("button", name="Cancel", exact=True).click()
        return told, seen

    said, seen = import_file(new_instance("made", ("keep", 3000000000)))
    record("importing a file with a new instance whose member cannot hold its value is refused on the page, naming the range, and makes nothing",
           "the range is -2147483648 to 2147483647" in said and "Imported" not in said and not exists(FP + "/made"), said)
    told, looked = import_file(new_instance("made", ("v", 3000000000), kind="Double"))
    record("...and where the type is not known before the write, the page says which value was not kept and never that it was imported",
           "3000000000 was not kept" in told and "made/v" in told and "Imported" not in told, told)
    record("...both messages are shown whole at 1366x640 and 1920x1080 with no page scroll or stray scroll bar",
           all(not faults and shown for each in (seen, looked) for faults, shown in each.values()), [seen, looked])
    delete(FP + "/made")

    # Keep both, on a folder that is there
    def both(name, a, keep):
        return folder(name, atomic("a", value=a), new_instance("one", ("keep", keep)))

    create(FP, folder("source", both("bothx", 100, 600)))
    as_xml = xml_of(FP + "/source/bothx")
    lines = []

    def look():
        shown = dialog().locator(".tag-dialog-hint")
        lines.append([shown.inner_text() if shown.count() else "",
                      at_each_size(page, lambda: in_view(dialog()), SCROLL_WHITELIST)])

    seen = []
    for name, config, file in (("bothj", both("bothj", 100, 600), "new.json"), ("bothx", as_xml, "new.xml")):
        create(FP, both(name, 1, 6))
        told, _ = import_file(config, "Rename", file, look)
        kept = [{k: v if k == "a" else v["keep"] for k, v in (tree(f"{FP}/{at}") or {}).items()} for at in (name, name + " 1")]
        seen.append([told, kept])
    record("Keep both on the page, for a folder that is there, makes the new folder with everything in it, from a JSON and an XML file, and says it was imported",
           [told.startswith(f"Imported new.{kind}") for (told, _), kind in zip(seen, ("json", "xml"))] == [True, True]
           and all(kept == [{"a": 1, "one": 6}, {"a": 100, "one": 600}] for _, kept in seen), seen)
    record("the import dialog says that numbers in an XML file are not checked, for an XML file only",
           lines[0][0] == "" and "Numbers in an XML file are not checked" in lines[1][0], lines)
    record("...and with that line it fits at 1366x640 and 1920x1080 with no page scroll or stray scroll bar",
           all(not faults and shown for faults, shown in lines[1][1].values()), lines[1])
    delete(*[f"{FP}/{at}" for at in ("source", "bothj", "bothj 1", "bothx", "bothx 1")])

    # Stop, for a file with definitions, a definition beside a folder of them, and tags
    group, lone, top, tags = stop_file("p")
    clean = lambda: delete(ROOT + top, f"{TYPES}/{group}", f"{TYPES}/{lone}")  # noqa: E731
    told, seen = import_file({"tags": tags}, "Abort", into=ROOT)
    made = [tree(f"{TYPES}/{group}"), tree(f"{TYPES}/{lone}"), tree(ROOT + top)]
    record("Stop on the page, for a file with _types_ and tags that are not there, makes them all and says it was imported",
           told.startswith("Imported new.json") and made == [{"K": {"m": 50}}, {"m": 50}, {"a": 50, "i": {"m": 51}}], [told, made])
    clean()
    group, lone, top, tags = stop_file("q")
    create(TYPES, {"name": lone, "tagType": "UdtType", "tags": [atomic("m", value=1)]})
    told, looked = import_file({"tags": tags}, "Abort", into=ROOT)
    made = [tree(f"{TYPES}/{group}"), tree(f"{TYPES}/{lone}"), tree(ROOT + top)]
    record("...and where one definition is there, says that this one was not imported and everything else was made",
           told.startswith(f"Import: '_types_/{lone}' was there already and was not imported; everything else in the file was made")
           and made == [{"K": {"m": 50}}, {"m": 1}, {"a": 50, "i": {"m": 51}}], [told, made])
    record("...both of these are shown whole at 1366x640 and 1920x1080 with nothing scrolling that should not",
           all(not faults and shown for each in (seen, looked) for faults, shown in each.values()), [seen, looked])
    clean()

    # Skip, with forty there already
    there = [new_instance(f"s{i}") for i in range(40)]
    create(FP, folder("skipped", *there))
    told, seen = import_file(folder("skipped", *there, new_instance("fresh", ("keep", 77))), "Ignore")
    record("Skip on the page, with forty instances there and one new, says only which value was not kept",
           told.startswith("Import: 77 was not kept") and "skipped/fresh/keep" in told and "Good" not in told and "Ignored" not in told, told)
    told, looked = import_file(folder("skipped", *[new_instance(f"n{i}", ("keep", 70 + i)) for i in range(9)]), "Ignore")
    record("...and with nine such values, the first three and how many more there are",
           told.count("was not kept") == 3 and "(and 6 more)" in told and "Good" not in told, told)
    record("...both messages are shown whole at 1366x640 and 1920x1080 with nothing scrolling that should not",
           all(not faults and shown for each in (seen, looked) for faults, shown in each.values()), [seen, looked])
    delete(FP + "/skipped")
    drop_bound("two")

    # Keep both, for ten numbered instances that are there; one has a null where its definition has 5
    name = UDT + "_page"
    create(TYPES, {"name": name, "tagType": "UdtType", "tags": [atomic("m", value=5, documentation="ours")]})

    def motors(first, last=0):
        return [{"name": f"Motor{n}", "tagType": "UdtInstance", "typeId": name,
                 "tags": [{"name": "m", "tagType": "AtomicTag", "value": last if n == 10 else first + n}]} for n in range(1, 11)]

    create(FP, folder("motors", *motors(0)))
    page.get_by_role("button", name="Refresh", exact=True).click()
    expand(FP)
    until(lambda: row(FP + "/motors").count() == 1, 6)
    told, _ = import_file({"tags": motors(100, None)}, "Rename", into=FP + "/motors")
    reads = [v["value"] for v in read_values(*[f"{FP}/motors/Motor{n}/m" for n in range(1, 21)])]
    record("Keep both on the page, for ten numbered instances that are there, makes ten more, each with its own value and one with none",
           told.startswith("Imported new.json") and reads == [*range(1, 10), 0, *range(101, 110), None], [told, reads])

    # A definition's Document that becomes a DataSet, under an instance's own value
    create(TYPES, {"name": name + "2", "tagType": "UdtType", "tags": [atomic("m", "Document")]})
    create(FP, {"name": "tabled", "tagType": "UdtInstance", "typeId": name + "2", "tags": [{"name": "m", "tagType": "AtomicTag", "value": {"a": 1}}]})
    now = edit(f"{TYPES}/{name}2/m")
    save(f"{TYPES}/{name}2/m", {**now["local_obj"], "dataType": "DataSet", "value": None}, now["signature"])
    page.get_by_role("button", name="Refresh", exact=True).click()
    expand(FP)
    expand(FP + "/tabled")
    done = None
    if edit(FP + "/tabled/m"):  # without it the tab never opens
        open_tag(FP + "/tabled/m")
        field("Documentation", "Metadata").fill("typed beside a table")
        page.locator(".workspace-save").click()
        done = wait_saved(FP + "/tabled/m", lambda e: e["local_obj"].get("documentation") == "typed beside a table")
    record("a member whose definition went from Document to DataSet opens on the page and is saved there, its value kept in the table",
           bool(done) and '{\\"a\\":1}' in edit(FP + "/tabled/m")["local_obj"].get("value", "") and notice() == "Saved m.", [notice(), edit(FP + "/tabled/m")])

    # A backup with a scaled tag, which somebody switched off and on and wrote to since
    scale = {"scaleMode": "Linear", "rawLow": 0, "rawHigh": 100, "scaledLow": 0, "scaledHigh": 10}
    create(FP, folder("saved", atomic("scaled", "Float8", 60.0, **scale), atomic("level", value=5, alarms=[{"name": "Hi", "mode": "AboveValue", "setpointA": 80.0}]),
                      atomic("table", "DataSet", {"columns": [{"name": "a", "type": "java.lang.Integer"}], "rows": [[1]]})))
    backup = json.loads(call("GET", "/api/tags/export?path=" + q(FP + "/saved/scaled"))["json"]["json"])
    page.get_by_role("button", name="Refresh", exact=True).click()
    expand(FP)
    open_tag(FP + "/saved/scaled")
    for on in (False, True):
        now = edit(FP + "/saved/scaled")
        field("Enabled", "Basic").set_checked(on)
        page.locator(".workspace-save").click()
        wait_saved(FP + "/saved/scaled", lambda e, on=on, was=now["signature"]: e["local_obj"].get("enabled") is on and e["signature"] != was)
        until(lambda: notice().startswith("Saved"), 8)
    close_all_tabs()
    ctx(FP + "/saved/scaled", "Write Value…")
    fill_dialog("2")
    until(dialog_gone, 5)
    written = wait_saved(FP + "/saved/scaled", lambda e: e["local_obj"].get("value") == 20)
    told, _ = import_file({"tags": [backup]}, "Overwrite", into=FP + "/saved")
    record("Replace on the page with the backup of a scaled tag that was switched off and on, and written to, puts its value back",
           bool(written) and told.startswith("Imported new.json") and edit(FP + "/saved/scaled")["local_obj"].get("value") == 60, [told, edit(FP + "/saved/scaled")["local_obj"]])
    told, _ = import_file({"tags": [{"name": "level", "tagType": "AtomicTag", "alarms": [{"name": "Lo", "mode": "BelowValue", "setpointA": 1.0}]}]}, "MergeOverwrite", into=FP + "/saved")
    record("Merge on the page with a file that has one more alarm for a tag says Imported, and the tag has both",
           told.startswith("Imported new.json") and sorted(each["name"] for each in edit(FP + "/saved/level")["local_obj"]["alarms"]) == ["Hi", "Lo"], told)
    open_tag(FP + "/saved/table")
    field("Value", "Value").fill("")
    page.locator(".workspace-save").click()
    done = wait_saved(FP + "/saved/table", lambda e: e["local_obj"].get("value") is None, 6)
    record("a DataSet's Value emptied in the form is saved as no value", bool(done) and until(lambda: notice() == "Saved table.", 4) is True, [notice(), edit(FP + "/saved/table")["local_obj"]])
    seen = []
    for turn in ("once", "after a script"):
        if turn == "after a script":  # wrote another table, and the field is emptied again
            close_all_tabs()
            project = call("GET", "/api/projects")["json"]["projects"][0]["name"]
            page.evaluate(RUN_SCRIPT, [project, f"system.tag.writeBlocking(['{FP}/saved/table'], [system.dataset.toDataSet(['b'], [[2]])])", C.csrf])
            seen.append([edit(FP + "/saved/table")["local_obj"].get("value") is not None, "the script's table"])
            open_tag(FP + "/saved/table")
            field("Value", "Value").fill("")
        for n in (2, 3):
            until(lambda: not dirty_tab(), 6) if turn == "once" or n == 3 else None
            field("Documentation", "Metadata").fill(f"{turn} {n}")
            page.locator(".workspace-save").click()
            done = wait_saved(FP + "/saved/table", lambda e, text=f"{turn} {n}": e["local_obj"].get("documentation") == text)
            seen.append([bool(done) and done["local_obj"].get("value") is None and field("Value", "Value").input_value() == "", turn, n, notice(), done and done["local_obj"]])
    record("...and stays so with the second and the third save in that tab, also after a script wrote another table", len(seen) == 5 and all(each[0] for each in seen), [each for each in seen if not each[0]])
    close_all_tabs()
    delete(FP + "/saved")

    # A file with text for a date and a Boolean, over tags with other values
    create(FP, folder("words", atomic("d", "DateTime", 1), atomic("on", "Boolean", False), atomic("level", value=12)))
    page.get_by_role("button", name="Refresh", exact=True).click()
    expand(FP)
    until(lambda: row(FP + "/words").count() == 1, 6)
    told, _ = import_file({"tags": [atomic("d", "DateTime", "2026-01-01 00:00:00"), atomic("on", "Boolean", "True")]}, "Overwrite", into=FP + "/words")
    record("Replace on the page with a file that has text for a date and a Boolean says Imported", told.startswith("Imported new.json"), told)
    # A memory tag, made an expression, and one with another value again in the form
    create(FP + "/words", {"name": "level", "tagType": "AtomicTag", "valueSource": "expr", "dataType": "Int4", "expression": "3+1"})
    expand(FP + "/words")
    open_tag(FP + "/words/level")
    field("Value Source", "Value").select_option("memory")
    field("Value", "Value").fill("2")
    page.locator(".workspace-save").click()
    until(lambda: notice(), 8)
    record("a tag set back to Memory in the form with another value than it once had is saved with that value",
           notice() == "Saved level." and edit(FP + "/words/level")["local_obj"].get("value") == 2, [notice(), edit(FP + "/words/level")["local_obj"]])
    open_tag(FP + "/words/on")
    set_json(json.dumps({**json.loads(json_buffer()), "value": 0}, indent=2))
    page.locator(".workspace-save").click()
    wait_saved(FP + "/words/on", lambda e: e["local_obj"].get("value") is False)
    first = read_values(FP + "/words/on")[0]["value"]
    until(lambda: not dirty_tab(), 6)
    set_json(json.dumps({**json.loads(json_buffer()), "value": 1}, indent=2))
    page.locator(".workspace-save").click()
    wait_saved(FP + "/words/on", lambda e: e["local_obj"].get("value") is True)
    record("0 and 1 for a Boolean in the JSON tab are saved as false and true", [first, read_values(FP + "/words/on")[0]["value"]] == [False, True], [first, notice()])
    # A definition's member with another data type, under an instance's own value
    create(TYPES, {"name": name + "3", "tagType": "UdtType", "tags": [atomic("m", value=5)]})
    create(FP, {"name": "typed", "tagType": "UdtInstance", "typeId": name + "3", "tags": [{"name": "m", "tagType": "AtomicTag", "value": 70000}]})
    page.get_by_role("button", name="Refresh", exact=True).click()
    open_tag(f"{TYPES}/{name}3/m")
    field("Data Type", "Value").select_option("Int2")
    page.locator(".workspace-save").click()
    until(lambda: "typed/m" in notice() or notice().startswith("Saved"), 8)
    seen = at_each_size(page, lambda: in_view(page.locator(".workspace-notice").first), SCROLL_WHITELIST)
    record("a definition's Data Type changed in the form names the instance whose own value is another one now, whole at 1366x640 and 1920x1080",
           "typed/m' had 70000 of its own, which Int2 does not hold, and has 0 now" in notice() and "Saved" not in notice() and all(not faults and shown for faults, shown in seen.values()),
           [notice(), seen])
    close_all_tabs()
    delete(FP + "/words", FP + "/typed", f"{TYPES}/{name}3")

    # An instance's member with the definition's value, and another data type
    create(TYPES, {"name": name + "4", "tagType": "UdtType", "tags": [atomic("m", value=70000)]})
    create(FP, {"name": "has", "tagType": "UdtInstance", "typeId": name + "4"})
    page.get_by_role("button", name="Refresh", exact=True).click()
    expand(FP)
    until(lambda: row(FP + "/has").count() == 1, 6)
    expand(FP + "/has")
    member = FP + "/has/m"
    open_tag(member)
    seen = []
    field("Data Type", "Value").select_option("Int2")
    page.locator(".workspace-save").click()
    until(lambda: "does not fit" in notice() or notice().startswith("Saved"), 8)
    seen.append(["from its UDT definition does not fit the new data type" in notice() and dirty_tab(), notice()])
    shown = at_each_size(page, lambda: in_view(page.locator(".workspace-notice").first), SCROLL_WHITELIST)
    seen.append([all(not faults and is_shown for faults, is_shown in shown.values()), shown])
    set_json(json.dumps({**json.loads(json_buffer()), "dataType": "Int2", "documentation": "by hand"}, indent=2))
    page.locator(".workspace-notice-dismiss").first.click()
    page.locator(".workspace-save").click()
    until(lambda: notice(), 8)
    seen.append(["from its UDT definition does not fit the new data type" in notice(), notice()])
    seen.append([not {"dataType", "value", "documentation"} & set(edit(member)["local_obj"]) and read_values(member)[0]["value"] == 70000, edit(member)["local_obj"]])
    record("a member's Data Type without room for its definition's value is refused on the page, in the form and in the JSON tab, with the reason whole at 1366x640 and 1920x1080, and nothing is written",
           all(each[0] for each in seen), [each for each in seen if not each[0]])
    close_all_tabs()
    if page.locator("[role=alertdialog],[role=dialog]").count():
        page.keyboard.press("Escape")
    open_tag(member)
    seen = []
    for step, act, holds in (("type", lambda: field("Data Type", "Value").select_option("Int8"), lambda e: e["local_obj"].get("dataType") == "Int8"),
                             ("next save", lambda: field("Documentation", "Metadata").fill("the next one"), lambda e: e["local_obj"].get("documentation") == "the next one"),
                             ("Reset", lambda: page.get_by_role("button", name="Reset Data Type to inherited/default").click(), lambda e: "dataType" not in e["local_obj"])):
        act()
        page.locator(".workspace-save").click()
        done = wait_saved(member, holds)
        clean = until(lambda: not dirty_tab(), 6)
        seen.append([bool(done) and bool(clean) and page.locator("[role=alertdialog],[role=dialog]").count() == 0 and field("Value", "Value").input_value() == "70000"
                     and read_values(member)[0]["value"] == 70000, step, notice(), field("Value", "Value").input_value(), edit(member)["local_obj"]])
        if page.locator("[role=alertdialog],[role=dialog]").count():
            page.keyboard.press("Escape")
            break
    record("...one with room for it is saved, the field shows the value that is stored, and neither the next save nor the Reset of the Data Type in that tab meets a conflict",
           len(seen) == 3 and all(each[0] for each in seen), [each for each in seen if not each[0]])
    close_all_tabs()
    create(FP, {"name": "has", "tagType": "UdtInstance", "typeId": name + "4"}, "Overwrite")  # the value is the definition's again
    told, _ = import_file({"tags": [{"name": "has", "tagType": "UdtInstance", "typeId": name + "4", "tags": [{"name": "m", "tagType": "AtomicTag", "dataType": "Int2"}]}]}, "MergeOverwrite")
    record("Merge on the page with a file that gives such a member a data type and no value names the value that was lost, and does not say Imported",
           "has/m' had 70000 from its UDT definition, which Int2 does not hold, and has 0 now" in told and "Imported" not in told, told)
    delete(FP + "/has", f"{TYPES}/{name}4")

    # Two definitions with a member of one name, and a member whose saved value is spelled in another way
    create(TYPES, {"name": name + "5", "tagType": "UdtType", "tags": [atomic("status", value=3), atomic("gain", "Float4", 0.1), atomic("table", "DataSet", {"columns": [{"name": "a", "type": "java.lang.Integer"}], "rows": [[1]]})]})
    create(TYPES, {"name": name + "6", "tagType": "UdtType", "tags": [atomic("status", "String", "Stopped")]})
    create(FP, {"name": "two", "tagType": "UdtInstance", "typeId": name + "5"})
    page.get_by_role("button", name="Refresh", exact=True).click()
    told, _ = import_file({"tags": [{"name": name + "6", "tagType": "UdtType", "tags": [{"name": "status", "tagType": "AtomicTag", "dataType": "Boolean", "valueSource": "opc", "opcServer": "Ignition OPC UA Server", "opcItemPath": "x"}]}]}, "MergeOverwrite", into=TYPES)
    open_tag(f"{TYPES}/{name}5/status")
    field("Data Type", "Value").select_option("Int8")
    page.locator(".workspace-save").click()
    wait_saved(f"{TYPES}/{name}5/status", lambda e: e["local_obj"].get("dataType") == "Int8")
    said = until(lambda: notice(), 8) and notice()
    record("Merge on the page that makes a definition's member an OPC tag of another type says Imported, and a save of another definition's member of that name says Saved",
           told.startswith("Imported new.json") and said == "Saved status." and not dirty_tab(), [told, said])
    close_all_tabs()
    expand(FP)
    expand(FP + "/two")
    seen = []
    for at, act, holds in (("gain", lambda: field("Data Type", "Value").select_option("Float8"), lambda e: e["local_obj"].get("dataType") == "Float8"),
                           ("table", lambda: field("Value", "Value").fill(""), lambda e: "value" in e["local_obj"])):
        open_tag(f"{FP}/two/{at}")
        for step, do, done in (("first", act, holds), ("next", lambda: field("Documentation", "Metadata").fill("the next one"), lambda e: e["local_obj"].get("documentation") == "the next one")):
            do()
            page.locator(".workspace-save").click()
            there = wait_saved(f"{FP}/two/{at}", done)
            clean = until(lambda: not dirty_tab(), 6)
            seen.append([bool(there) and bool(clean) and page.locator("[role=alertdialog],[role=dialog]").count() == 0, at, step, notice()])
            if page.locator("[role=alertdialog],[role=dialog]").count():
                page.keyboard.press("Escape")
                break
        close_all_tabs()
        if page.locator("[role=alertdialog],[role=dialog]").count():
            page.keyboard.press("Escape")
    record("a member made a Float8 with its definition's Float4, and a DataSet member that is emptied, are saved on the page and saved again in that tab, with no question about somebody else",
           len(seen) == 4 and all(each[0] for each in seen), [each for each in seen if not each[0]])
    delete(FP + "/two", f"{TYPES}/{name}5", f"{TYPES}/{name}6")

    # A save beside a null, and one of a value together with an explicit enabled: true
    member = FP + "/motors/Motor20/m"
    page.get_by_role("button", name="Refresh", exact=True).click()
    expand(FP + "/motors")
    expand(FP + "/motors/Motor20")
    open_tag(member)
    field("Documentation", "Metadata").fill("typed beside a null")
    page.locator(".workspace-save").click()
    done = wait_saved(member, lambda e: e["local_obj"].get("documentation") == "typed beside a null")
    record("a Documentation typed and saved on the page leaves the tag's null, where its definition has 5",
           bool(done) and edit(member)["local_obj"].get("value", "none") is None and read_values(member)[0]["value"] is None, [notice(), edit(member)["local_obj"]])
    until(lambda: not dirty_tab(), 6)
    json_tab()
    set_json(json.dumps({**json.loads(json_buffer()), "value": 77, "enabled": True}, indent=2))
    page.locator(".workspace-save").click()
    done = wait_saved(member, lambda e: e["local_obj"].get("enabled") is True)
    set_json(json.dumps({key: each for key, each in {**json.loads(json_buffer()), "value": 78}.items() if key != "enabled"}, indent=2))
    first = edit(member)["local_obj"].get("value")
    page.locator(".workspace-save").click()
    wait_saved(member, lambda e: "enabled" not in e["local_obj"])
    record("a value saved on the page together with enabled: true, and one with it taken out, are both stored",
           [first, edit(member)["local_obj"].get("value")] == [77, 78] and not dirty_tab() and page.locator("[role=dialog]").count() == 0,
           [first, notice(), edit(member)["local_obj"]])
    close_all_tabs()
    delete(FP + "/motors", f"{TYPES}/{name}")

    # a whole number no double holds, in an instance's member
    big = 9007199254740993
    create(TYPES, {"name": UDT + "_big", "tagType": "UdtType", "tags": [atomic("m", "Int8", 5)]})
    create(FP, {"name": "big", "tagType": "UdtInstance", "typeId": UDT + "_big"})
    page.get_by_role("button", name="Refresh", exact=True).click()
    until(lambda: row(FP + "/big").count() == 1, 6)
    expand(FP + "/big")
    member = FP + "/big/m"
    open_tag(member)
    seen = []
    for value in (big, -big - 2):
        field("Value", "Value").fill(str(value))
        page.locator(".workspace-save").click()
        done = wait_saved(member, lambda e, value=value: e["local_obj"].get("value") == value)
        seen.append([bool(done), dirty_tab(), page.locator("[role=dialog]").count(), notice(), edit(member)["local_obj"]])
    record("9007199254740993 typed in the Value box of a UDT instance's Int8 member is saved digit for digit, and the next save meets no conflict",
           all(each[:3] == [True, False, 0] for each in seen), seen)
    close_all_tabs()
    delete(FP + "/big", f"{TYPES}/{UDT}_big")


def save_ctrl_s_in_form():
    pg().locator(".tag-doc").focus() if False else None
    pg().locator(".tag-form-label").first.click()
    pg().keyboard.press("Control+s")


# ======================================================================
# D. layout
# ======================================================================

def audit(label):
    r = pg().evaluate(JS_SCROLL_AUDIT)
    stray = [i for i in r["items"] if not any(w in i["el"] for w in SCROLL_WHITELIST)]
    page_ok = r["page"]["y"] <= 0 and r["page"]["x"] <= 0 and r["page"]["by"] <= 0
    record(f"{label}: no page scroll", page_ok, r["page"])
    record(f"{label}: no scroll bar except the intended surfaces", not stray, stray)
    allowed = [i["el"] for i in r["items"] if any(w in i["el"] for w in SCROLL_WHITELIST)]
    if allowed:
        print(f"      whitelisted scroll surfaces present: {allowed}")


def scrolled_refresh_check(tag):
    """Scrolled mid-way, the tree's toolbar is a solid header that no row reaches into."""
    page = pg()
    page.evaluate("() => { const r = document.querySelector('.tag-tree-rows'); r.scrollTop = Math.min(r.scrollHeight - r.clientHeight, 213); }")
    page.wait_for_timeout(250)
    g = page.evaluate("""() => {
      const tb = document.querySelector('.tag-tree-toolbar'), rows = document.querySelector('.tag-tree-rows');
      const t = tb.getBoundingClientRect(), r = rows.getBoundingClientRect();
      const probe = (x, y) => { const e = document.elementFromPoint(x, y); return !!e && tb.contains(e); };
      return {scrolled: rows.scrollTop, tbBottom: t.bottom, rowsTop: r.top, bg: getComputedStyle(tb).backgroundColor,
              hits: [t.left + 4, t.left + t.width / 2, t.right - 4].map((x) => probe(x, t.top + t.height / 2)).concat(
                    [t.left + t.width / 2].map((x) => probe(x, t.bottom - 2)))};
    }""")
    record(f"{tag} scrolled tree: toolbar sits above the rows, has a solid background, and nothing shows through it",
           (g["scrolled"] > 0 or not tag.startswith("1366")) and g["tbBottom"] <= g["rowsTop"] + 0.5 and g["bg"] not in ("rgba(0, 0, 0, 0)", "transparent") and all(g["hits"]), g)
    page.evaluate("() => { document.querySelector('.tag-tree-rows').scrollTop = 0; }")


def layout_checks():
    print("D. LAYOUT")
    page = pg()
    delete(FP)
    create(ROOT, {"name": F, "tagType": "Folder", "tags": [
        atomic("e1", "Int4", 10, documentation="x" * 400),
        {"name": "m1", "tagType": "UdtInstance", "typeId": UDT, "tags": [{"name": "Speed", "value": 7.5}]},
    ] + [atomic(f"filler{n:02d}", "Int4", n) for n in range(40)]}, "Abort")
    call("POST", "/api/tags/save", {"path": FP + "/e1", "json": json.dumps({
        **edit(FP + "/e1")["local_obj"],
        "alarms": [{"name": "HighTemp", "mode": "AboveValue", "setpointA": 50, "priority": "High"}]}),
        "signature": edit(FP + "/e1")["signature"]})
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar", timeout=20000)

    for (w, h) in [(1366, 640), (1920, 1080)]:
        page.set_viewport_size({"width": w, "height": h})
        page.wait_for_timeout(400)
        tag = f"{w}x{h}"
        open_tags_view()
        expand(FP)
        expand(FP + "/m1")
        close_all_tabs()
        page.wait_for_timeout(300)
        audit(f"{tag} tree with no tab open")
        scrolled_refresh_check(tag)
        open_tag(FP + "/e1")
        page.wait_for_timeout(300)
        audit(f"{tag} tree + memory tag (Properties)")
        if (w, h) == (1366, 640):
            page.screenshot(path=str(SHOTS / "01-tree-and-memory-tag.png"))
        # a second tab so the tab strip has two tabs to lay out
        row(FP + "/m1/Speed").click()
        page.wait_for_selector(f'section.tag-doc[aria-label="Tag {FP}/m1/Speed"]')
        page.wait_for_selector(".tag-form-section")
        page.wait_for_timeout(300)
        audit(f"{tag} UDT member with inherited values")
        if (w, h) == (1366, 640):
            page.screenshot(path=str(SHOTS / "02-udt-member-form.png"))
        strip = page.evaluate("""() => { const s = document.querySelector('.tab-strip'); const c = getComputedStyle(s);
            return {oy: c.overflowY, ox: c.overflowX, bar: s.offsetWidth - s.clientWidth, sh: s.scrollHeight, ch: s.clientHeight}; }""")
        record(f"{tag} the tab strip has overflow-y hidden, reserves no scroll bar and its content fits vertically",
               strip["oy"] == "hidden" and strip["bar"] == 0 and strip["sh"] <= strip["ch"] + 1, strip)
        open_tag(FP + "/e1")
        section("Alarms").scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        audit(f"{tag} alarms section")
        if (w, h) == (1366, 640):
            record("the alarm editor is shown with its alarm selected", section("Alarms").locator(".tag-form-alarm-item").count() == 1)
        json_tab()
        page.wait_for_timeout(300)
        audit(f"{tag} JSON tab")
        props_tab()
        # Every place a refused number is told: under its field, in an alarm, and in the gateway's own notice.
        field("Value", "Value").fill("3000000000")
        section("Alarms").get_by_label("Setpoint", exact=True).fill("abc")
        page.wait_for_timeout(300)
        said = [page.locator(".tag-form-error").count(), section("Alarms").get_by_label("Setpoint", exact=True).get_attribute("aria-invalid")]
        audit(f"{tag} refused numbers in the form")
        json_tab()
        set_json(json.dumps({**json.loads(json_buffer()), "historyMaxAge": 3000000000}, indent=2))
        page.locator(".workspace-save").click()
        until(lambda: "historyMaxAge" in notice(), 8)
        audit(f"{tag} the gateway's refusal of a property's number")
        fits = page.locator(".workspace-notice").evaluate(
            "e => { const b = e.getBoundingClientRect(); return b.height > 0 && b.top >= 0 && b.right <= innerWidth"
            " && e.scrollHeight <= e.clientHeight && e.scrollWidth <= e.clientWidth; }") if notice() else None
        record(f"{tag} both fields are marked as refused, and the gateway's refusal is shown whole",
               said == [1, "true"] and "historyMaxAge" in notice() and fits is True, [said, fits, notice()])
        if (w, h) == (1366, 640):
            page.screenshot(path=str(SHOTS / "06-refused-property.png"))
        close_all_tabs()
        expand(TYPES)
        open_tag(UDT_PATH)
        json_tab()
        typed = json.loads(json_buffer())
        typed["parameters"]["count"] = {"dataType": "Double", "value": 1}
        set_json(json.dumps(typed, indent=2))
        props_tab()
        section("Parameters").get_by_label("count value", exact=True).fill("4.7")
        section("Parameters").scroll_into_view_if_needed()
        page.wait_for_timeout(300)
        audit(f"{tag} UDT parameters with a type the gateway lacks and a refused number")
        if (w, h) == (1366, 640):
            page.screenshot(path=str(SHOTS / "07-udt-parameters.png"))
        close_all_tabs()

    # Prove the check catches the tab-strip bug and that the shipped CSS fixes it.
    # The original bug is a sub-pixel overflow (a tab a pixel taller than the
    # strip under its bottom rule), which depends on fractional line heights; so
    # force exactly that 1px here, then compare the shipped CSS with the old one.
    page.set_viewport_size({"width": 1366, "height": 640})
    open_tag(FP + "/e1")
    page.wait_for_timeout(300)
    page.evaluate("""() => { const s = document.querySelector('.tab-strip'); s.style.height = s.clientHeight + 'px';
        for (const t of s.querySelectorAll('.tab')) t.style.height = (s.clientHeight + 1) + 'px'; }""")
    strip_hits = lambda: [i for i in page.evaluate(JS_SCROLL_AUDIT)["items"]  # noqa: E731
                          if i["el"].startswith("div.tab-strip") and "tab-strip-row" not in i["el"]]
    record("self-test A: with a tab forced 1px taller than the strip, the shipped CSS (overflow-y: hidden) shows no scroll bar there",
           not strip_hits(), strip_hits())
    page.evaluate("document.querySelector('.tab-strip').style.overflowY = 'auto'")
    hits = strip_hits()
    record("self-test B: ...and with the pre-fix CSS (overflow-y: auto) the same audit flags a vertical scroll bar on the strip",
           bool(hits) and any(i["overY"] or i["barY"] for i in hits), hits)
    page.evaluate("""() => { const s = document.querySelector('.tab-strip'); s.style.height = ''; s.style.overflowY = '';
        for (const t of s.querySelectorAll('.tab')) t.style.height = ''; }""")
    close_all_tabs()


def screenshot_checks():
    """Only the screenshots of sections that ran: D writes 01-02 and 06-07, C writes 03-05."""
    expected = (["01-tree-and-memory-tag.png", "02-udt-member-form.png", "06-refused-property.png", "07-udt-parameters.png"] if want("D") else []) \
        + (["03-udt-member-inherited.png", "04-alarms.png", "05-json-tab.png"] if want("C") else [])
    if not expected:
        return
    missing = [n for n in expected if not (SHOTS / n).exists() or (SHOTS / n).stat().st_mtime < RUN_START - 1]
    record(f"the {len(expected)} screenshots of the sections that ran were written this run", not missing, missing)


# ======================================================================
# E. Console and Query as editor-area tabs
# ======================================================================

def activity_btn(label):
    return pg().locator(f'.activity-item[aria-label="{label}"]')


def pane(n):
    return pg().locator(".workspace-pane").nth(n)


def pressed(label):
    return activity_btn(label).get_attribute("aria-pressed")


def outline_count():
    return pg().locator("aside.outline").count()


def secondary_toggle():
    return pg().locator('button[aria-label^="Toggle secondary side bar"]')


def tool_geometry():
    """The tool body against its pane: it should fill what is left under the strip."""
    return pg().evaluate("""() => {
      const b = document.querySelector('.tool-tab-body'); if (!b) return null;
      const pane = b.closest('.workspace-pane'), strip = pane.querySelector('.tab-strip-row');
      const r = b.getBoundingClientRect(), p = pane.getBoundingClientRect(), s = strip.getBoundingClientRect();
      return {top: r.top, bottom: r.bottom, h: r.height, w: r.width, paneBottom: p.bottom, paneH: p.height,
              stripBottom: s.bottom, gapTop: r.top - s.bottom, gapBottom: p.bottom - r.bottom,
              vh: window.innerHeight};
    }""")


def tool_tab_checks():
    print("E. CONSOLE + QUERY TABS")
    page = pg()
    delete(FP)
    create(ROOT, {"name": F, "tagType": "Folder", "tags": [atomic("a1", "Int4", 1)]}, "Abort")
    page.set_viewport_size({"width": 1366, "height": 640})
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar", timeout=20000)
    close_all_tabs()
    panel_was_open = page.locator("section.panel").count() == 1

    # ---- they open as editor tabs, not in the bottom panel
    activity_btn("Script Console").click()
    page.wait_for_selector(".console-editor .cm-content", timeout=15000)
    record("Script Console opens as an editor-area tab (not in the bottom panel)",
           tabs() == ["Script Console"] and page.locator("section.panel .console").count() == 0
           and page.locator(".workspace-pane .console").count() == 1, tabs())
    activity_btn("Query").click()
    page.wait_for_selector(".qb-editor .cm-content", timeout=15000)
    record("Query opens as a second editor-area tab beside the console tab",
           tabs() == ["Script Console", "Query"] and page.locator("section.panel .qb").count() == 0, tabs())

    # ---- full editor height at 1366x640
    g = tool_geometry()
    print("      query tab geometry:", g)
    record("Query's body fills the pane under the tab strip at 1366x640 (flush top and bottom, over 300px tall)",
           g and g["gapTop"] <= 3 and g["gapBottom"] <= 3 and g["h"] > 300, g)
    activity_btn("Script Console").click()
    page.wait_for_selector(".console-editor .cm-content", timeout=10000)
    g = tool_geometry()
    record("Script Console's body fills the pane under the tab strip at 1366x640",
           g and g["gapTop"] <= 3 and g["gapBottom"] <= 3 and g["h"] > 300, g)
    r = page.evaluate("""() => { const c = document.querySelector('.console'), b = document.querySelector('.tool-tab-body');
        const r = c.getBoundingClientRect(), p = b.getBoundingClientRect();
        return {ch: r.height, bh: p.height}; }""")
    record("...and the console component itself fills that body", abs(r["ch"] - r["bh"]) <= 2, r)

    # ---- the bottom panel still offers Problems / Terminal / Tests, and only those
    if not panel_was_open:
        page.locator('button[aria-label="Toggle panel"]').click()
    page.wait_for_selector("section.panel .panel-tab", timeout=5000)
    ptabs = [t.inner_text().strip().lower() for t in page.locator("section.panel .panel-tab").all()]
    record("the bottom panel offers Problems, Terminal and Tests and no Console, Query or Tags",
           all(any(n in t for t in ptabs) for n in ("problems", "terminal", "tests"))
           and not any(w in t for t in ptabs for w in ("console", "query", "tags")), ptabs)
    if not panel_was_open:
        page.locator('button[aria-label="Toggle panel"]').click()
        page.wait_for_selector("section.panel", state="detached", timeout=5000)

    # ---- running print 1+1 gives 2
    page.locator(".console-editor .cm-content").click()
    page.keyboard.press("Control+A")
    page.keyboard.insert_text("print 1+1")
    page.locator(".console-toolbar button.primary").click()
    got = until(lambda: any(ln.strip() == "2" for ln in page.locator(".console-output").inner_text().splitlines()), 30)
    record("running `print 1+1` in the console tab prints 2", bool(got), page.locator(".console-output").inner_text()[:300])

    # ---- state survives a trip to another tab
    page.locator(".console-run, .console-block").first.wait_for(state="attached", timeout=5000)
    out_before = page.locator(".console-output").inner_text()
    activity_btn("Query").click()
    page.wait_for_selector(".qb-editor .cm-content", timeout=10000)
    page.locator(".qb-editor .cm-content").click()
    page.keyboard.press("Control+A")
    page.keyboard.insert_text("select 1 as zz_e2e_marker")
    record("the console is hidden (not in the DOM) while the Query tab is active",
           page.locator(".console").count() == 0)
    record("aria-pressed on the activity button follows the active tab (Query pressed, Console not)",
           pressed("Query") == "true" and pressed("Script Console") == "false", (pressed("Query"), pressed("Script Console")))

    # a tag tab, then a script tab, in between
    open_tags_view()
    open_tag(FP + "/a1")
    record("with a tag tab active neither tool button is pressed and the outline is gone",
           pressed("Query") == "false" and pressed("Script Console") == "false" and outline_count() == 0,
           (pressed("Query"), pressed("Script Console"), outline_count()))
    st = secondary_toggle()
    record("...and the secondary side bar toggle reads not pressed, aria-disabled, with the reason in its name",
           st.get_attribute("aria-pressed") == "false" and st.get_attribute("aria-disabled") == "true"
           and "unavailable" in (st.get_attribute("aria-label") or ""),
           (st.get_attribute("aria-pressed"), st.get_attribute("aria-disabled"), st.get_attribute("aria-label")))
    activity_btn("Script Console").click()
    record("returning to the console tab: its output is exactly as it was",
           page.locator(".console-output").inner_text() == out_before, page.locator(".console-output").inner_text()[:200])
    record("...and Script Console is pressed again, Query not",
           pressed("Script Console") == "true" and pressed("Query") == "false")
    activity_btn("Query").click()
    page.wait_for_selector(".qb-editor .cm-content", timeout=10000)
    record("returning to the Query tab: the SQL buffer is intact",
           "zz_e2e_marker" in page.locator(".qb-editor .cm-content").inner_text(), page.locator(".qb-editor .cm-content").inner_text())

    # ---- outline back for a script
    activity_btn("Scripting").click()
    page.wait_for_selector(".file-tree-header", timeout=10000)
    for _ in range(6):
        shut = page.locator('.file-tree [aria-expanded="false"]')
        n = shut.count()
        if n == 0:
            break
        for i in range(n):
            try:
                shut.nth(i).click(timeout=2000)
            except Exception:  # noqa: BLE001
                pass
        page.wait_for_timeout(120)
    items = page.locator(".file-tree-item")
    if items.count() == 0:
        print("      NOTE: no script on the gateway to open; outline-for-a-script check skipped")
    else:
        items.first.click()
        got = until(lambda: outline_count() == 1, 10)
        record("with a script tab active the outline is back", bool(got), outline_count())
        st = secondary_toggle()
        record("...and the secondary side bar toggle is pressed and enabled again",
               st.get_attribute("aria-pressed") == "true" and st.get_attribute("aria-disabled") is None,
               (st.get_attribute("aria-pressed"), st.get_attribute("aria-disabled")))
        activity_btn("Query").click()
        page.wait_for_selector(".qb-editor .cm-content", timeout=10000)
        record("outline hidden again on the Query tab", outline_count() == 0, outline_count())

    # ---- move a tool tab to the split pane, state intact
    activity_btn("Script Console").click()
    page.wait_for_selector(".console-editor .cm-content", timeout=10000)
    pane(0).locator(".tab-strip-action").click()
    got = until(lambda: page.locator(".workspace-pane").count() == 2, 6)
    record("Split on the console tab opens a second pane", bool(got))
    record("the console moved to the right pane with its output intact",
           got and pane(1).locator(".console").count() == 1 and pane(1).locator(".console-output").inner_text() == out_before,
           pane(1).locator(".console-output").inner_text()[:200] if got else "")
    g = pg().evaluate("""() => { const b = document.querySelectorAll('.workspace-pane')[1].querySelector('.tool-tab-body');
        const p = b.closest('.workspace-pane').getBoundingClientRect(), r = b.getBoundingClientRect();
        return {h: r.height, gapBottom: p.bottom - r.bottom}; }""") if got else None
    record("...and fills the right pane's height", g and g["gapBottom"] <= 3 and g["h"] > 300, g)
    record("the Query tab (and its SQL) stayed in the left pane",
           pane(0).locator(".qb").count() == 0 or "zz_e2e_marker" in pane(0).locator(".qb-editor .cm-content").inner_text())
    activity_btn("Query").click()
    page.wait_for_selector(".qb-editor .cm-content", timeout=10000)
    record("the SQL buffer is still intact after the other tool moved",
           "zz_e2e_marker" in page.locator(".qb-editor .cm-content").inner_text())
    if got:
        pane(1).locator(".tab-strip-action").click()
        until(lambda: page.locator(".workspace-pane").count() == 1, 6)
        activity_btn("Script Console").click()
        record("moving it back keeps the output too",
               page.locator(".console-output").inner_text() == out_before)

    # ---- pop-out
    for label, view in (("Script Console", "console"), ("Query", "query")):
        activity_btn(label).click()
        page.wait_for_selector(".tab-strip-popout", timeout=5000)
        try:
            with C.context.expect_page(timeout=30000) as info:
                page.locator(".tab-strip-popout").click()
            newp = info.value
            url = newp.url
            record(f"New browser tab on {label} opens ?view={view} in a new page", f"view={view}" in url, url)
            newp.close()
        except Exception as e:  # noqa: BLE001
            record(f"New browser tab on {label} opens ?view={view} in a new page", False, e)
        record(f"...and the {label} tab closes in this page", label not in tabs(), tabs())
    close_all_tabs()


# ======================================================================
# F. split-pane tag editing
# ======================================================================

def pane_field(n, label, sect):
    return pane(n).locator(f'section.tag-form-section[aria-label="{sect}"]').get_by_label(label, exact=True)


def split_tag_checks():
    print("F. SPLIT-PANE TAG EDITING")
    page = pg()
    page.set_viewport_size({"width": 1366, "height": 640})
    delete(FP)
    create(ROOT, {"name": F, "tagType": "Folder", "tags": [atomic("s1", "Int4", 1), atomic("s2", "Int4", 2)]}, "Abort")
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar", timeout=20000)
    close_all_tabs()
    S1, S2 = FP + "/s1", FP + "/s2"
    open_tags_view()
    open_tag(S1)
    pane(0).locator(".tab-strip-action").click()
    got = until(lambda: page.locator(".workspace-pane").count() == 2, 6)
    record("splitting a tag tab opens a second pane", bool(got))
    if not got:
        return
    record("the tag moved to the right pane", pane(1).locator(f'section.tag-doc[aria-label="Tag {S1}"]').count() == 1)
    open_tag(S2)
    page.wait_for_timeout(500)
    record("a second tag opens in the left pane", pane(0).locator(f'section.tag-doc[aria-label="Tag {S2}"]').count() == 1)
    for n, path in ((0, S2), (1, S1)):
        form = pane(n).locator(f'section.tag-doc[aria-label="Tag {path}"]')
        box = form.bounding_box() if form.count() else None
        nsec = pane(n).locator(".tag-form-section").count()
        vis = pane(n).locator(".tag-form-section").first.is_visible() if nsec else False
        record(f"pane {n} ({'left' if n == 0 else 'right'}) renders the form for {path.rsplit('/', 1)[1]}: sections present, visible, not blank",
               nsec >= 5 and vis and box and box["width"] > 100 and box["height"] > 100, (nsec, vis, box))
        record(f"pane {n}'s Value field shows the tag's own value",
               pane_field(n, "Value", "Value").input_value() == ("2" if path == S2 else "1"), pane_field(n, "Value", "Value").input_value())
    # edit both, save each with Ctrl+S in its own pane
    pane_field(0, "Documentation", "Metadata").fill("left-pane edit")
    pane_field(0, "Documentation", "Metadata").press("Control+s")
    ok = wait_saved(S2, lambda e: e["local_obj"].get("documentation") == "left-pane edit")
    record("Ctrl+S in the left pane saves the left tag (verified through the API)", bool(ok), ok and ok["local_obj"])
    pane_field(1, "Documentation", "Metadata").fill("right-pane edit")
    pane_field(1, "Value", "Value").fill("11")
    pane_field(1, "Value", "Value").press("Control+s")
    ok = wait_saved(S1, lambda e: e["local_obj"].get("documentation") == "right-pane edit" and e["local_obj"].get("value") == 11)
    record("Ctrl+S in the right pane saves the right tag (documentation and value 11, via the API)", bool(ok), ok and ok["local_obj"])
    record("...and neither save leaked into the other tag",
           edit(S2)["local_obj"].get("documentation") == "left-pane edit" and edit(S2)["local_obj"].get("value") == 2
           and edit(S1)["local_obj"].get("documentation") == "right-pane edit")
    until(lambda: page.locator(".tab-strip .tab .tab-dirty").count() == 0, 5)
    record("both panes' tabs are clean after saving", page.locator(".tab-strip .tab .tab-dirty").count() == 0)
    # a tag parked in the unfocused pane is not blank: focus the left pane and look at the right again
    pane(0).locator(".tag-form-label").first.click()
    page.wait_for_timeout(300)
    nsec = pane(1).locator(".tag-form-section").count()
    record("with focus in the left pane the right pane's tag form is still rendered (not blank)",
           nsec >= 5 and pane(1).locator(".tag-form-section").first.is_visible(), nsec)
    # Every header control must be inside its header and pane - a narrow pane
    # once wrapped Reload/Save tag onto a second line the header was squeezed
    # back over, so they rendered behind the form.
    for i in (0, 1):
        clipped = pane(i).locator(".tag-doc-header").evaluate("""h => {
          const hr = h.getBoundingClientRect(), pr = h.parentElement.getBoundingClientRect();
          return [...h.querySelectorAll('button')].filter(b => {
            const r = b.getBoundingClientRect();
            return r.top < hr.top - 0.5 || r.bottom > hr.bottom + 0.5 || r.left < pr.left - 0.5 || r.right > pr.right + 0.5;
          }).map(b => b.textContent.trim()); }""")
        record(f"pane {i}: every tag header button (Properties, JSON, Reload, Save tag) is fully visible", clipped == [], clipped)
    page.screenshot(path=str(SHOTS / "06-split-pane-tags.png"))
    audit("1366x640 split-pane tag editing")
    close_all_tabs()
    until(lambda: page.locator(".workspace-pane").count() == 1, 5)


# ======================================================================
# G. theme sweep
# ======================================================================

JS_CONTRAST = """() => {
  const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const parse = (s) => { const m = s.match(/rgba?\\(([^)]+)\\)/); if (!m) return null;
    const p = m[1].split(/[ ,\\/]+/).filter(Boolean).map(Number); return p.length >= 3 ? {rgb: p.slice(0, 3), a: p.length >= 4 ? p[3] : 1} : null; };
  const mix = (top, a, bottom) => [0, 1, 2].map((k) => top[k] * a + bottom[k] * (1 - a));
  const bgOf = (el) => {
    const layers = [];
    for (let n = el; n; n = n.parentElement) {
      const c = parse(getComputedStyle(n).backgroundColor);
      if (c && c.a > 0) { layers.push(c); if (c.a >= 0.999) break; }
    }
    let out = layers.length && layers[layers.length - 1].a >= 0.999 ? layers[layers.length - 1].rgb : [255, 255, 255];
    for (let i = layers.length - 1; i >= 0; i--) { if (layers[i].a < 0.999 || i < layers.length - 1) out = mix(layers[i].rgb, layers[i].a, out); }
    return out;
  };
  const ratio = (a, b) => { const la = lum(a), lb = lum(b); return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05); };
  const out = [];
  const seen = new Set();
  const measure = (el, text, kind) => {
    if (seen.has(el)) return; seen.add(el);
    const r = el.getBoundingClientRect(); if (r.width < 3 || r.height < 3) return;
    const cs = getComputedStyle(el); if (cs.visibility === 'hidden' || cs.display === 'none') return;
    if (el.closest('.visually-hidden, .tag-form-sr') || el.disabled) return;
    const fg = parse(cs.color); if (!fg) return;
    const bg = bgOf(el);
    const ink = fg.a < 0.999 ? mix(fg.rgb, fg.a, bg) : fg.rgb;
    out.push({kind, text: String(text).trim().slice(0, 30), cls: (typeof el.className === 'string' ? el.className : '').slice(0, 36),
              ratio: Math.round(ratio(ink, bg) * 100) / 100});
  };
  for (const root of document.querySelectorAll('.tag-tree-rows, .tag-form')) {
    const kind = root.classList.contains('tag-form') ? 'form' : 'tree';
    for (const el of root.querySelectorAll('*')) {
      if (['INPUT', 'SELECT', 'TEXTAREA'].includes(el.tagName)) {
        if (el.type === 'checkbox' || el.type === 'radio' || el.type === 'hidden') continue;
        const t = el.tagName === 'SELECT' ? (el.selectedOptions[0] ? el.selectedOptions[0].text : '') : el.value;
        if (String(t).trim()) measure(el, t, kind + '-input');
        continue;
      }
      const own = [...el.childNodes].filter((n) => n.nodeType === 3 && n.textContent.trim()).map((n) => n.textContent).join(' ');
      if (own.trim()) measure(el, own, kind);
    }
  }
  return out;
}"""


def theme_checks():
    print("G. THEME SWEEP")
    page = pg()
    page.set_viewport_size({"width": 1366, "height": 640})
    delete(FP)
    create(ROOT, {"name": F, "tagType": "Folder", "tags": [
        {"name": "m1", "tagType": "UdtInstance", "typeId": UDT, "tags": [{"name": "Speed", "value": 7.5}]},
        atomic("a1", "Int4", 1), atomic("a2", "Float8", 2.5),
        {"name": "sub", "tagType": "Folder", "tags": [atomic("leaf", "Int4", 9)]},
    ]}, "Abort")
    page.reload(wait_until="load")
    page.wait_for_selector(".activity-bar", timeout=20000)
    close_all_tabs()
    shots_dir = SHOTS / "themes"
    shots_dir.mkdir(parents=True, exist_ok=True)
    sel = page.locator('select[aria-label="Theme"]')
    original = sel.input_value()
    ids = sel.locator("option").evaluate_all("e => e.map(x => x.value)")
    print(f"      {len(ids)} themes; original is {original}")
    record("the theme picker lists every theme in themes.ts (10)", len(ids) == 10, ids)
    open_tags_view()
    expand(FP + "/m1")
    expand(FP + "/sub")
    open_tag(FP + "/m1/Speed")
    props_tab()
    summary = []
    try:
        for tid in ids:
            sel.select_option(tid)
            page.wait_for_timeout(500)
            tag = f"theme {tid}"
            record(f"{tag}: Properties tab of the UDT member is showing with the tree expanded",
                   page.locator(".tag-form-section").count() >= 5 and page.locator(".tag-tree-row").count() >= 6)
            audit(tag)
            rows = page.evaluate(JS_CONTRAST)
            bad = [r for r in rows if r["ratio"] < 4.5]
            worst = min(rows, key=lambda r: r["ratio"]) if rows else None
            kinds = {k: sum(1 for r in rows if r["kind"].startswith(k)) for k in ("form", "tree")}
            record(f"{tag}: tag-form and tree-row text all >= 4.5:1 ({len(rows)} elements measured; worst "
                   f"{worst['ratio'] if worst else 'n/a'})",
                   rows and kinds["form"] >= 8 and kinds["tree"] >= 4 and not bad,
                   {"measured": kinds, "below": sorted(bad, key=lambda r: r["ratio"])[:5]})
            summary.append((tid, worst["ratio"] if worst else None, len(bad), worst))
            page.screenshot(path=str(shots_dir / f"{tid}.png"))
    finally:
        sel.select_option(original)
        page.wait_for_timeout(400)
    record("the original theme is restored", sel.input_value() == original, sel.input_value())
    print("      theme            worst-contrast  below-4.5  worst element")
    for tid, w, nbad, el in summary:
        print(f"      {tid:26} {w}  {nbad}  {el and (el['cls'], el['text'])}")
    close_all_tabs()


if __name__ == "__main__":
    sys.exit(main())
