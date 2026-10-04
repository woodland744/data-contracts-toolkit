"""The matrix report (R17): per change category, the fixtures and how many the evaluator decided as
expected, with every mismatch listed (run in dev; `make matrix-report` writes it under docs/evidence/raw/m4/).

Usage: python scripts/matrix_report.py OUT.md
"""

import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))
from data_contracts import parser  # noqa: E402

DECISIONS = ("compatible", "incompatible", "review_required")


def render(matrix, evaluate):
    by_category = defaultdict(lambda: {"rows": 0, "agree": 0, "expected": defaultdict(int)})
    mismatches = []
    for row in matrix["rows"]:
        expected = row["expected"]
        observed = evaluate(row)
        same = (observed["decision"] == expected["decision"]
                and sorted({(p, c) for p, c, _ in observed["findings"]}) == sorted(map(tuple, expected["findings"]))
                and sorted(map(tuple, observed["metadata"])) == sorted(map(tuple, expected.get("metadata", []))))
        entry = by_category[row["category"]]
        entry["rows"] += 1
        entry["agree"] += same
        entry["expected"][expected["decision"]] += 1
        if not same:
            mismatches.append(f"{row['id']}: expected {expected['decision']}, observed {observed['decision']}")
    lines = ["| Category | Fixtures | Agree | Mismatches | Expected compatible | Expected incompatible | "
             "Expected review |", "|---|---|---|---|---|---|---|"]
    for category, entry in sorted(by_category.items()):
        counts = " | ".join(str(entry["expected"][d]) for d in DECISIONS)
        lines.append(f"| {category} | {entry['rows']} | {entry['agree']} | {entry['rows'] - entry['agree']} | {counts} |")
    total = sum(e["rows"] for e in by_category.values())
    agree = sum(e["agree"] for e in by_category.values())
    expected = {d: sum(e["expected"][d] for e in by_category.values()) for d in DECISIONS}
    lines.append(f"| **total** | {total} | {agree} | {total - agree} | "
                 + " | ".join(str(expected[d]) for d in DECISIONS) + " |")
    lines.append("")
    lines += [f"- {line}" for line in mismatches] or ["No row disagrees: every decision and finding is as expected."]
    return "\n".join(lines) + "\n"


def main(argv):
    import evaluate_matrix
    matrix = parser.load(REPO / "tests" / "compatibility-matrix" / "matrix.json")[0]
    Path(argv[0]).write_bytes(render(matrix, evaluate_matrix.evaluate).encode("utf-8"))
    print(f"matrix report {argv[0]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
