#!/usr/bin/env python3
"""Check docs/TESTING.md against the code and the live suites. Needs only Python.

    python scripts/testing/check_inventory.py            # exit 1 on any problem
    python scripts/testing/check_inventory.py --write    # regenerate scripts/testing/checks.lock

Three gates, each of which fails the run:

  1. CONTROLS. Every static `aria-label` and `title` in web/src (a name a person or a test finds a control
     by) must appear in docs/TESTING.md. A new control cannot ship without a row or a line in the
     "Controls by label" table, where it is either tied to a suite or marked `uncovered`.
  2. CLAIMS. Every "Controls by label" line must be true: a suite credit means that suite's source still
     contains the label; `via <control> (suite)` means the label is a tooltip or group name of a control that
     suite does exercise, and still mentions it; `uncovered` must say why (`uncovered: <reason>`). A renamed control leaves a line that claims coverage nothing provides.
  3. CHECKS. scripts/testing/checks.lock lists every check each live suite records. Adding, renaming or
     removing a check changes the lock, so it cannot happen without the change being in the diff.

Inventory rows that paraphrase a check rather than quoting it are counted and listed with `--verbose`;
they are not failures, because several describe a Jython test inside a fixture rather than a record() call.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SUITES = ROOT / "scripts" / "testing"
DOC_PATH = ROOT / "docs" / "TESTING.md"
LOCK = SUITES / "checks.lock"
WEB = ROOT / "web" / "src"

CALL = re.compile(r'\b(?:record|expect|expect_true|check)\(\s*f?(["\'])(.+?)\1', re.S)
LABEL = re.compile(r'(?:aria-label|title)=(?:"([^"{}]+)"|\{`([^`$]+)`\})')
TABLE_ROW = re.compile(r"^\| (.+?) \| (.+?) \|$")


def suite_files():
    return sorted(SUITES.glob("validate_*.py")) + [SUITES / "deploy_gate.py"]


def suite_checks(path: Path) -> list:
    return [" ".join(m.group(2).split()) for m in CALL.finditer(path.read_text(encoding="utf-8"))]


def code_labels() -> set:
    labels = set()
    for path in WEB.rglob("*.tsx"):
        if ".test." in path.name:
            continue
        for m in LABEL.finditer(path.read_text(encoding="utf-8")):
            labels.add((m.group(1) or m.group(2)).strip())
    return labels


def lock_text() -> str:
    lines = []
    for path in suite_files():
        for name in sorted(set(suite_checks(path))):
            lines.append(f"{path.name}\t{name}")
    return "\n".join(lines) + "\n"


def controls_table(doc: str) -> dict:
    """label -> suite name or 'uncovered', from the 'Controls by label' table."""
    out = {}
    in_table = False
    for line in doc.splitlines():
        if line.startswith("### Controls by label"):
            in_table = True
            continue
        if in_table and line.startswith("#"):
            break
        if in_table:
            m = TABLE_ROW.match(line)
            if m and m.group(1) not in ("Label", "---"):
                out[m.group(1).strip("` ")] = m.group(2).strip("` ")
    return out


def main() -> int:
    doc = DOC_PATH.read_text(encoding="utf-8")
    if "--write" in sys.argv:
        LOCK.write_text(lock_text(), encoding="utf-8")
        print(f"wrote {LOCK.relative_to(ROOT)}")
        return 0
    problems = []

    labels = code_labels()
    lowered = doc.lower()
    for label in sorted(labels):
        if label.lower() not in lowered:
            problems.append(f"CONTROLS: '{label}' is a control in web/src and is not in docs/TESTING.md")

    sources = {p.name: p.read_text(encoding="utf-8") for p in suite_files()}
    table = controls_table(doc)
    uncovered = 0
    for label, where in table.items():
        via = re.fullmatch(r"via (.+) \((\w+\.py)\)", where)
        if where.lower().startswith("uncovered"):
            uncovered += 1
            if where.lower() == "uncovered":
                problems.append(f"CLAIMS: '{label}' is uncovered with no reason given: say why it cannot be tested")
        elif via:
            control, suite = via.groups()
            if suite not in sources:
                problems.append(f"CLAIMS: '{label}' names a suite that does not exist: {suite}")
            elif control not in sources[suite]:
                problems.append(f"CLAIMS: '{label}' is covered via '{control}', which {suite} never mentions")
        elif where not in sources:
            problems.append(f"CLAIMS: '{label}' names a suite that does not exist: {where}")
        elif label not in sources[where]:
            problems.append(f"CLAIMS: '{label}' is credited to {where}, whose source never mentions it")
        if label not in labels:
            problems.append(f"CLAIMS: '{label}' is in the controls table but no longer in web/src")

    current = lock_text()
    if not LOCK.exists() or LOCK.read_text(encoding="utf-8") != current:
        problems.append("CHECKS: scripts/testing/checks.lock is out of date; run check_inventory.py --write "
                        "and review the diff")

    rows = [l for l in doc.splitlines() if l.startswith("| ") and "scripts/testing/" in l]
    print(f"{len(labels)} controls in web/src; {len(table)} in the controls table ({uncovered} uncovered); "
          f"{len(rows)} inventory rows; {sum(len(set(suite_checks(p))) for p in suite_files())} distinct checks locked")
    for p in problems:
        print("  PROBLEM:", p)
    print("inventory check:", "FAIL" if problems else "PASS")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
