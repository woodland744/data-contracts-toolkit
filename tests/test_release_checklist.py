"""U11: the release checklist covers exactly R1-R19 and X1-X4, each with its pinned status (X4 pending, the rest passed), and every row is backed."""

import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
CHECKLIST = REPO / "docs" / "evidence" / "release-checklist.md"
PLAN = REPO / "docs" / "plans" / "2026-10-13-2356-feat-data-contracts-toolkit-plan.md"
EXPECTED = [f"R{i}" for i in range(1, 20)] + [f"X{i}" for i in range(1, 5)]
ROW = re.compile(r"^\| ([RX][0-9]+) \| ([^|]+) \| ([^|]+) \|([^|]*)\|$")  # the evidence cell may be empty


def rows(text):
    return [match.groups() for line in text.split("\n") if (match := ROW.match(line))]


def problems(text, base):
    found = []
    parsed = rows(text)
    ids = [row[0] for row in parsed]
    found += [f"{i} is missing" for i in EXPECTED if i not in ids]
    found += [f"{i} is not a checklist item" for i in ids if i not in EXPECTED]
    found += [f"{i} appears twice" for i in sorted({i for i in ids if ids.count(i) > 1})]
    for item, _, status, evidence in parsed:
        status = status.strip()
        links = re.findall(r"\]\(([^)]+)\)", evidence)
        if status != "passed" and not re.fullmatch(r"pending: \S.*", status):
            found.append(f"{item} has the status {status!r}")
        if status == "passed" and not links:
            found.append(f"{item} passed without evidence")
        found += [f"{item} links {link}, which does not exist" for link in links if not (base / link).is_file()]
    statuses = {item: status.strip() for item, _, status, _ in parsed}
    if not statuses.get("X4", "").startswith("pending: "):
        found.append("X4 (hosted CI) must stay pending: there is no remote")
    found += [f"{i} must be passed" for i in EXPECTED if i != "X4" and statuses.get(i) != "passed"]
    return found


def test_the_checklist_is_complete_and_backed():
    assert problems(CHECKLIST.read_bytes().decode("utf-8"), CHECKLIST.parent) == []


def test_the_checklist_covers_the_plans_requirements():
    plan = PLAN.read_bytes().decode("utf-8")
    assert sorted(set(re.findall(r"^- (R[0-9]+)\. ", plan, re.M)), key=lambda r: int(r[1:])) == EXPECTED[:19]


@pytest.mark.parametrize(("change", "message"), [
    (lambda t: t.replace("| R7 |", "| R70 |"), "R7 is missing"),
    (lambda t: t.replace("| R7 |", "| R70 |"), "R70 is not a checklist item"),
    (lambda t: t + "\n| R1 | again | passed | [m1.md](m1.md) |\n", "R1 appears twice"),
    (lambda t: t.replace("| R5 | check-samples validates every sample with the pinned 2020-12 validator | passed |",
                         "| R5 | check-samples validates every sample with the pinned 2020-12 validator | done |"),
     "R5 has the status 'done'"),
    (lambda t: t.replace("| passed | [m3.md](m3.md) |", "| passed | |", 1), "passed without evidence"),
    (lambda t: t.replace("[m6.md](m6.md) |\n| R19", "[m9.md](m9.md) |\n| R19"), "R18 links m9.md, which does not exist"),
    (lambda t: t.replace("| pending: no git remote (DC BLOCKERS #7) |", "| passed |"), "X4 (hosted CI) must stay"),
    (lambda t: t.replace("| R5 | check-samples validates every sample with the pinned 2020-12 validator | passed |",
                         "| R5 | check-samples validates every sample with the pinned 2020-12 validator | pending: later |"),
     "R5 must be passed"),
], ids=["missing", "extra", "duplicate", "status", "no-evidence", "dead-link", "x4-passed", "r5-downgraded"])
def test_the_check_rejects_each_broken_row(change, message):
    text = CHECKLIST.read_bytes().decode("utf-8")
    assert any(message in problem for problem in problems(change(text), CHECKLIST.parent)), problems(
        change(text), CHECKLIST.parent)
