"""Run the compatibility evaluator over the hand-written matrix and write what it decided (run in dev).

Writes tests/compatibility-matrix/evaluated.json: per row, the decision, the structural findings
[path, code, witness or null] and the metadata findings [path, code]. The isolated oracle reads this
file (it never sees the evaluator's code) and checks it against payloads it generates itself.
tests/compatibility/test_matrix.py fails when the committed file differs from a fresh run.
Usage: python scripts/evaluate_matrix.py [OUT]   (default: the committed file)
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import compatibility, jsonout, parser  # noqa: E402

MATRIX = REPO / "tests" / "compatibility-matrix" / "matrix.json"
EVALUATED = REPO / "tests" / "compatibility-matrix" / "evaluated.json"


def evaluate(row):
    samples = row.get("samples", [])
    if row["level"] == "envelope":
        comparison = compatibility.compare(row["old"], row["new"], samples)
        structural, metadata = comparison.structural, [[f.path, f.code] for f in comparison.metadata]
        decision = comparison.decision
    else:
        structural = compatibility.compare_schemas(row["old"], row["new"], samples)
        metadata, decision = [], structural.decision
    return {"decision": decision, "findings": [[f.path, f.code, f.witness] for f in structural.findings],
            "metadata": metadata}


def render(matrix):
    return jsonout.dumps({"evaluated_version": 1, "rows": {row["id"]: evaluate(row) for row in matrix["rows"]}},
                         indent=1) + "\n"


def main(argv):
    out = Path(argv[0]) if argv else EVALUATED
    out.write_bytes(render(parser.load(MATRIX)[0]).encode("ascii"))
    print(f"evaluated {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
