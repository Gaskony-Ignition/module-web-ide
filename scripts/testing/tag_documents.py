"""Random tag documents, imported with every choice, for validate_tag_editor.py.

Each round makes a file of definitions, definitions that build on them, folders, instances and tags, puts part of it on
the gateway first (some of it with other values, or as another kind of tag), and imports the file. What is stored then is
compared with what the choice promises, and with what the answer says. The model of the five choices is written from
their words, not from the module's code. The same seed always makes the same round.
"""
import copy
import json
import random
import re

BIG = 9007199254740993   # 2^53 + 1: no double holds it
CHOICES = ("Abort", "Overwrite", "Rename", "Ignore", "MergeOverwrite")
KINDS = ["Int2", "Int4", "Int8", "Float8", "Boolean", "String", "Int8Array", "Int4Array", "StringArray", "Document", "DateTime", "DataSet"]
SETTINGS = {"enabled": True, "documentation": "", "engUnit": "", "historyMaxAge": 0}   # and what the platform has by default


# ---- documents ----------------------------------------------------------------------------------------------------

def text(value):
    return {"dataType": "String", "value": value}


def value(r, kind):
    if r.random() < .18:
        return None
    near = lambda low, high: r.choice([r.randint(low, high), 0, low, high, r.randint(-9, 9)])  # noqa: E731
    table = {"columns": [{"name": "a", "type": "java.lang.Integer"}, {"name": "s", "type": "java.lang.String"}],
             "rows": [[r.randint(0, 9), r.choice(["x", None, "y z"])] for _ in range(r.randint(1, 2))]}
    return {"Int2": lambda: near(-2**15, 2**15 - 1), "Int4": lambda: near(-2**31, 2**31 - 1),
            "Int8": lambda: r.choice([BIG + 2 * r.randint(0, 99), -BIG - 2 * r.randint(0, 99), near(-2**63, 2**63 - 1)]),
            "Float8": lambda: r.choice([.1, 1.5, -2.25, 3.0, 1e300]), "Boolean": lambda: r.random() < .5,
            "String": lambda: r.choice(["", "a", "007", "4.7", " x ", "é", "null", "<&>", "line\nline", "true"]),
            "Int8Array": lambda: [r.choice([BIG, -BIG, 1, 0]) for _ in range(r.randint(0, 3))],
            "Int4Array": lambda: [r.randint(-9, 9) for _ in range(r.randint(0, 3))],
            "StringArray": lambda: [r.choice(["a", "", "5"]) for _ in range(r.randint(1, 3))],
            "Document": lambda: r.choice([{"a": None, "b": 1}, {"a": {"c": None, "d": [1, None, "x"]}}, {"n": BIG}, [1, 2],
                                          [[BIG, 1], [1, 2]], {"e": []}, [None, 1]]),
            "DateTime": lambda: 1767225600000 + r.randint(0, 9) * 86400000,
            "DataSet": lambda: json.dumps(table, separators=(",", ":"))}[kind]()


def settings(r, parameters=()):
    out = {}
    if r.random() < .35:
        out["documentation"] = r.choice(["d1", "d2", "", "a <b> & c", None])
    if r.random() < .3:
        out["engUnit"] = r.choice(["kW", "bar", None] + [{"bindType": "parameter", "binding": "{" + p + "}"} for p in parameters])
    if r.random() < .2:
        out["enabled"] = r.choice([True, False, None])
    if r.random() < .15:
        out["historyMaxAge"] = r.choice([3, 7, None])
    if r.random() < .15:
        out["alarms"] = [{"mode": "AboveValue", "name": "Hi", "setpointA": float(r.randint(1, 99)), "label": r.choice(["x", "y"])}]
    return out


def tag(r, name, parameters=()):
    kind = r.choice(KINDS)
    return {"name": name, "tagType": "AtomicTag", "valueSource": "memory", "dataType": kind, "value": value(r, kind),
            **settings(r, parameters)}


class File:
    """One file: `definitions`, for _types_, and `tags`; `types` are the paths of the definitions."""

    def __init__(self, seed, prefix):
        r = self.r = random.Random(seed)
        self.by_path, self.types, self.definitions = {}, [], []
        for name in r.sample([prefix + x for x in ("K1", "K2", "K3", "L")], r.randint(1, 3)):
            self.definitions.append(self.definition(name, name))
        if r.random() < .6:
            group = {"name": prefix + "G", "tagType": "Folder", "tags": []}
            for name in r.sample(["D1", "D2", "E"], r.randint(1, 2)):
                group["tags"].append(self.definition(name, f"{prefix}G/{name}"))
            self.definitions.append(group)
        names = [prefix + x for x in ("P1", "P2", "P3", "P4", "Pump 1", "Pump 2", "A", "B", "C07", "C08")]
        self.tags = [self.any_tag(name, 0) for name in r.sample(names, r.randint(2, 6))]

    def members(self, path):
        made = self.by_path[path]
        out = dict(self.members(made["typeId"])) if made.get("typeId") else {}
        out.update({t["name"]: t["dataType"] for t in made["tags"] if "dataType" in t})
        return out

    def parameters(self, path):
        made = self.by_path[path]
        return {**(self.parameters(made["typeId"]) if made.get("typeId") else {}), **made.get("parameters", {})}

    def overrides(self, path, parameters=()):
        out = []
        for name, kind in self.members(path).items():
            if self.r.random() < .6:
                member = {"name": name, "tagType": "AtomicTag"}
                if self.r.random() < .8:
                    member["value"] = value(self.r, "Int8" if isinstance(kind, dict) else kind)
                member.update(settings(self.r, parameters))
                if len(member) > 2:
                    out.append(member)
        return out

    def definition(self, name, path):
        r, out = self.r, {"name": name, "tagType": "UdtType"}
        if self.types and r.random() < .35:
            out["typeId"] = r.choice(self.types)
            out["tags"] = self.overrides(out["typeId"]) + [tag(r, f"x{len(self.by_path)}{r.randint(1, 9)}")]
        else:
            out["parameters"] = {"p": text(r.choice(["a", "b"])), "q": {"dataType": "Integer", "value": r.choice([1, BIG])}}
            out["tags"] = [tag(r, member, ("p",)) for member in r.sample(["m", "n", "o", "m1", "m2"], r.randint(1, 3))]
            if r.random() < .3:
                out["parameters"]["k"] = text("Int8")
                out["tags"].append({"name": "bound", "tagType": "AtomicTag", "valueSource": "memory", "value": None,
                                    "dataType": {"bindType": "parameter", "binding": "{k}"}})
            if self.types and r.random() < .2:
                base = r.choice(self.types)
                out["tags"].append({"name": "in", "tagType": "UdtInstance", "typeId": base, "tags": self.overrides(base)})
        self.by_path[path] = out
        self.types.append(path)
        return out

    def instance(self, name, types=None):
        r = self.r
        path = r.choice(types or self.types)
        out, has = {"name": name, "tagType": "UdtInstance", "typeId": path}, self.parameters(path)
        given = {key: {"dataType": each["dataType"], "value": r.choice([None, "c", "d"] if each["dataType"] == "String" else [BIG, -3, None])}
                 for key, each in has.items() if key != "k" and r.random() < .4}
        if given:
            out["parameters"] = given
        if r.random() < .3:
            out["documentation"] = r.choice(["di", None])
        members = self.overrides(path, ("p",) if "p" in has else ())
        return {**out, "tags": members} if members else out

    def any_tag(self, name, depth):
        chance = self.r.random()
        if chance < .3 and depth < 3:
            inside = self.r.sample(["a", "b", "T1", "T2", "sub", "c"], self.r.randint(0, 4))
            return {"name": name, "tagType": "Folder", "tags": [self.any_tag(each, depth + 1) for each in inside]}
        return self.instance(name) if chance < .65 else tag(self.r, name)

    # ---- what is there before ----

    def needs(self, path):
        made = self.by_path[path]
        return [each for t in [made] + made["tags"] if t.get("typeId") for each in [t["typeId"]] + self.needs(t["typeId"])]

    def before(self):
        """(definitions, tags): part of the file, some of it other."""
        r = self.r
        there = {path for path in self.types if r.random() < .5}
        usable = [path for path in self.types if path in there and all(each in there for each in self.needs(path))]
        definitions = []
        for each in self.definitions:
            if each["tagType"] == "Folder":
                inside = [self.older(t) for t in each["tags"] if f"{each['name']}/{t['name']}" in usable]
                definitions += [{**each, "tags": inside}] if inside else []
            elif each["name"] in usable:
                definitions.append(self.older(each))
        tags = [self.other(t, usable) for t in self.tags if r.random() < .55]
        return definitions, [t for t in tags if self.uses_only(t, usable)]

    def older(self, definition):
        out = copy.deepcopy(definition)
        if not out.get("typeId"):
            for t in out["tags"]:
                if isinstance(t.get("dataType"), str) and self.r.random() < .5:
                    t["value"] = value(self.r, t["dataType"])
        return out

    def other(self, t, usable):
        r, chance = self.r, self.r.random()
        if t["tagType"] == "Folder":
            if chance < .12:
                return tag(r, t["name"])
            more = [tag(r, "old")] if r.random() < .4 else []
            return {**t, "tags": [self.other(each, usable) for each in t["tags"] if r.random() < .7] + more}
        if chance < .25:
            return copy.deepcopy(t)
        if t["tagType"] == "AtomicTag" and chance < .35:
            return {"name": t["name"], "tagType": "Folder", "tags": [tag(r, "old")]}
        return self.instance(t["name"], usable) if usable and (chance > .9) == (t["tagType"] == "AtomicTag") else tag(r, t["name"])

    def uses_only(self, t, usable):
        return t.get("typeId") in (None, *usable) and all(self.uses_only(each, usable) for each in t.get("tags", []))


# ---- what is stored -----------------------------------------------------------------------------------------------

def tree(t):
    """A tag as {kind, name, has, tags}, without the members of a UDT that have nothing of their own."""
    out = {"kind": t["tagType"], "name": t["name"], "tags": {each["name"].lower(): tree(each) for each in t.get("tags", [])},
           "has": {key: each for key, each in t.items() if key not in ("name", "tagType", "tags", "defaultValue") and (key, each) != ("parameters", {})}}
    if out["kind"] in ("UdtInstance", "UdtType"):
        out["tags"] = {key: each for key, each in out["tags"].items() if each["has"] or each["tags"]}
    return out


def same(mine, theirs, outer=True):
    if isinstance(mine, bool) or isinstance(theirs, bool) or mine is None or theirs is None:
        return mine is theirs
    if isinstance(mine, list) and isinstance(theirs, list):
        return len(mine) == len(theirs) and all(same(a, b, outer and not isinstance(a, (list, dict))) for a, b in zip(mine, theirs))
    if isinstance(mine, dict) and isinstance(theirs, dict):
        return mine.keys() == theirs.keys() and all(same(mine[key], theirs[key], False) for key in mine)
    # A member whose data type is bound to a parameter has a large number as text; in a Document that would be another kind.
    return mine == theirs or outer and isinstance(mine, int) and str(mine) == theirs


def same_setting(key, mine, theirs):
    if key == "alarms" and isinstance(theirs, list) and len(mine) == len(theirs):
        return all(b.get(each) == a[each] for a, b in zip(mine, theirs) for each in a)
    return same(mine, theirs, key in ("value", "parameters")) if key != "parameters" else mine.keys() == theirs.keys() and all(
        same(mine[each]["value"], theirs[each].get("value")) for each in mine)


def differences(want, got, at):
    """[(path, what, wanted, stored)]"""
    if want is None or got is None or want["kind"] != got["kind"]:
        return [] if want is got else [(at, "kind", want and want["kind"], got and got["kind"])]
    out = []
    for key in sorted({*want["has"], *got["has"]}):
        mine, theirs = want["has"].get(key, "-"), got["has"].get(key, "-")
        if mine == "-" and key == "value" and "valueSource" in want["has"] or want.get("retyped") and mine == "-":
            continue   # a memory tag goes on with the value it has when the file gives none
        if mine != theirs and (mine == "-" or theirs == "-" or not same_setting(key, mine, theirs)):
            out.append((at, key, mine, theirs))
    for key in sorted({*want["tags"], *got["tags"]}):
        if key in want["tags"] or not want.get("retyped"):
            out += differences(want["tags"].get(key), got["tags"].get(key), f"{at}/{key}")
    return out


# ---- what each choice promises ------------------------------------------------------------------------------------

def merged(before, sent, choice, retyped):
    """The tag the gateway should have after the import."""
    if before is None:
        return copy.deepcopy(sent)
    out = copy.deepcopy(before)
    if before["kind"] == sent["kind"] == "Folder" or choice == "Ignore" and before["kind"] == sent["kind"] == "UdtType":
        for key, each in sent["tags"].items():
            if before["kind"] == "Folder" or key not in out["tags"]:
                out["tags"][key] = merged(before["tags"].get(key), each, choice, retyped)
        return out
    if choice in ("Abort", "Ignore"):
        return out
    if choice == "Overwrite" or before["kind"] != sent["kind"]:
        return copy.deepcopy(sent)
    parameters = {**out["has"].get("parameters", {}), **sent["has"].get("parameters", {})}
    changed = before["has"].get("typeId", "").lower() != sent["has"].get("typeId", "").lower()
    out["has"].update(copy.deepcopy(sent["has"]))
    if parameters:
        out["has"]["parameters"] = parameters
    if changed:   # its members are another definition's
        out.update(tags={}, retyped=True)
        if before["tags"]:
            retyped.append(out["name"])
    for key, each in sent["tags"].items():
        out["tags"][key] = merged(None if changed else before["tags"].get(key), each, choice, retyped)
        out["tags"][key]["retyped"] = changed
    return out


def next_name(name):
    numbered = re.fullmatch(r"(.*?)(\d+)", name)
    return numbered[1] + str(int(numbered[2]) + 1).zfill(len(numbered[2])) if numbered else name + " 1"


def new_names(names, taken):
    wanted, out = {name.lower() for name in names}, {}
    for name in names:
        if name.lower() in taken:
            free = next_name(name)
            while free.lower() in wanted or free.lower() in taken:
                free = next_name(free)
            wanted.add(free.lower())
            out[name] = free
    return out


def promised(before, definitions, tags, choice):
    definitions, tags, retyped = copy.deepcopy(definitions), copy.deepcopy(tags), []
    if choice == "Rename":
        moved, renamed = {}, [new_names([t["name"] for t in each], before[key]) for key, each in (("types", definitions), ("tags", tags))]
        for each in definitions:
            free = renamed[0].get(each["name"])
            if free:
                inside = [f"/{t['name']}" for t in each["tags"]] if each["tagType"] == "Folder" else [""]
                moved.update({each["name"] + path: free + path for path in inside})

        def follow(t):
            if t.get("typeId") in moved:
                t["typeId"] = moved[t["typeId"]]
            for each in t.get("tags", []):
                follow(each)

        for each in definitions + tags:
            follow(each)
        for free, listed in zip(renamed, (definitions, tags)):
            for each in listed:
                each["name"] = free.get(each["name"], each["name"])
    out = copy.deepcopy(before)
    for key, listed in (("types", definitions), ("tags", tags)):
        for each in listed:
            name = each["name"].lower()
            out[key][name] = merged(before[key].get(name), tree(each), choice, retyped)
    return out, retyped


def clashes(before, sent):
    """Whether a tag of the file is there already and is no folder."""
    if before is None:
        return False
    if before["kind"] == sent["kind"] == "Folder":
        return any(clashes(before["tags"].get(key), each) for key, each in sent["tags"].items())
    return True


# ---- what Skip leaves out -----------------------------------------------------------------------------------------

def at_path(state, path):
    names = path.lower().split("/")
    out = state.get(names[0])
    for each in names[1:]:
        out = out and out["tags"].get(each)
    return out


def inherited(types, path, member):
    """What a definition gives its member, from what is stored."""
    made = at_path(types, path)
    if made is None:
        return {}
    out = inherited(types, made["has"]["typeId"], member) if made["has"].get("typeId") else {}
    own = made["tags"].get(member[0])
    if own and len(member) > 1:
        if own["has"].get("typeId"):
            out = {**inherited(types, own["has"]["typeId"], member[1:]), **out}
        own = own["tags"].get(member[1])
    return {**out, **(own["has"] if own else {})}


def lost_with_skip(want, types):
    """(path, setting) for each override of a new UDT that is not what its definition has anyway."""
    def walk(each, at, path, member):
        for key, mine in each["has"].items():
            has = inherited(types, path, member).get(key, SETTINGS.get(key))
            if key not in ("typeId", "parameters") and not (mine in ([], {}) or same_setting(key, mine, has)):
                if mine is not None or key == "value":
                    yield at, key
                elif key in inherited(types, path, member):
                    yield at, key
        for key, inside in each["tags"].items():
            yield from walk(inside, f"{at}/{key}", path, member + [key])

    for key, each in want["tags"].items():
        yield from walk(each, key, want["has"]["typeId"], [key])


# ---- a round ------------------------------------------------------------------------------------------------------

class Rounds:
    """`suite` is validate_tag_editor: its calls, and what it cleans up."""

    def __init__(self, suite):
        self.suite = suite

    def put(self, definitions, tags, choice):
        document = {"tags": [{"name": "_types_", "tagType": "Folder", "tags": definitions}, *tags]}
        return self.suite.call("POST", "/api/tags/import", {"basePath": self.suite.ROOT, "format": "json", "collision": choice,
                                                            "content": json.dumps(document)})

    def state(self, prefix):
        out = {}
        for key, base in (("types", self.suite.TYPES + "/"), ("tags", self.suite.ROOT)):
            out[key] = {}
            for name in self.suite.names(base.rstrip("/")):
                if name.startswith(prefix):
                    r = self.suite.call("GET", "/api/tags/config?path=" + self.suite.q(base + name))
                    out[key][name.lower()] = tree(json.loads(r["json"]["json"]))
        return out

    def run(self, seed, choice):
        """What is wrong with this round, or None."""
        letters = "".join("abcdefghij"[int(each)] for each in str(seed))
        prefix = f"{self.suite.PFX}rnd_{letters}{choice[0]}_"
        file = File(seed, prefix)
        before_file = file.before()
        self.put(*before_file, "Overwrite")
        before = self.state(prefix)
        answer = self.put(file.definitions, file.tags, choice)
        after = self.state(prefix)
        want, retyped = promised(before, file.definitions, file.tags, choice)
        found = [each for key in ("types", "tags") for name in sorted({*want[key], *after[key]})
                 for each in differences(want[key].get(name), after[key].get(name), name)]
        if choice == "Ignore":
            found = [each for each in found if not self.is_the_definitions(each, want, after)]
        clash = choice == "Abort" and any(clashes(before[key].get(t["name"].lower()), tree(t))
                                          for key, listed in (("types", file.definitions), ("tags", file.tags)) for t in listed)
        self.suite.delete(*[self.suite.ROOT + each["name"] for each in after["tags"].values()],
                          *[f"{self.suite.TYPES}/{each['name']}" for each in after["types"].values()])
        return self.judge(answer, found, clash, retyped)

    @staticmethod
    def is_the_definitions(difference, want, after):
        """Whether what Skip left out there is what the definition has in the same way."""
        names = difference[0].split("/")
        for key in ("tags", "types"):
            for n in range(len(names) - 1, 0, -1):
                udt = at_path(want[key], "/".join(names[:n]))
                if udt and udt["has"].get("typeId"):
                    lost = {f"{'/'.join(names[:n])}/{at}" for at, _ in lost_with_skip(udt, after["types"])}
                    return not any(at == difference[0] or at.startswith(difference[0] + "/") for at in lost)
        return False

    @staticmethod
    def judge(answer, found, clash, retyped):
        said, is_ok = answer["text"], (answer["json"] or {}).get("ok")
        problem = None
        if answer["status"] != 200:
            problem = "not answered"
        elif is_ok and (found or clash):
            problem = "a loss, or a tag that was there, is not said"
        elif retyped and "goes by another definition now" not in said:
            problem = "an instance changed its definition, and that is not said"
        elif found and "everything else in the file was made" in said:
            problem = "says the rest was made, and it was not"
        elif not is_ok and not (found or clash or retyped or "cannot accept children" in said or "which holds whole numbers" in said):
            problem = "says something was lost, and nothing was"
        return problem and [problem, found[:4], [each for each in answer["json"].get("results", []) if not each.startswith("Good")][:4]]
