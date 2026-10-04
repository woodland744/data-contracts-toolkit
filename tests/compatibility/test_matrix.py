"""U9: the hand-written change-category matrix (KTD8, R17) against the evaluator, and the committed record of
what the evaluator decided (tests/compatibility-matrix/evaluated.json, read by the isolated oracle)."""

import copy
import sys
from collections import Counter
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "scripts"))
import evaluate_matrix  # noqa: E402
import matrix_report  # noqa: E402
from data_contracts import envelope, parser, payloads  # noqa: E402

MATRIX = parser.load(REPO / "tests" / "compatibility-matrix" / "matrix.json")[0]
ROWS = MATRIX["rows"]
DOC_CATEGORIES = {  # the requirement doc's change table, row by row
    "add optional property", "add constrained optional property to an open object", "add required property",
    "make an optional field required", "make a required field optional",
    "remove a property while the new schema rejects unknown fields", "add enum members", "remove enum members",
    "relax a supported bound", "tighten a supported bound", "change key identity, money units or timestamp meaning",
    "introduce an unsupported construct"}
RISK_CATEGORIES = {"type change", "nullability change", "pattern, format or extension change", "contradictory domain",
                   "unknown-field policy", "witness construction"}


def envelope_of(schema):
    return {"format_version": 1, "name": "matrix_event", "version": 1, "owner": {"team": "data"}, "schema": schema,
            "classifications": {}, "retention": {"days": 30}, "quality": {"indicators": []}}


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_each_row_is_a_valid_contract_pair(row):
    for side in ("old", "new"):
        value = row[side] if row["level"] == "envelope" else envelope_of(row[side])
        assert envelope.check(value).findings == (), (row["id"], side)


@pytest.mark.parametrize("row", ROWS, ids=[row["id"] for row in ROWS])
def test_the_evaluator_agrees_with_each_row(row):
    observed = evaluate_matrix.evaluate(row)
    expected = row["expected"]
    assert observed["decision"] == expected["decision"]
    assert sorted({(path, code) for path, code, _ in observed["findings"]}) == sorted(map(tuple, expected["findings"]))
    assert sorted(map(tuple, observed["metadata"])) == sorted(map(tuple, expected.get("metadata", [])))
    old = row["old"]["schema"] if row["level"] == "envelope" else row["old"]
    new = row["new"]["schema"] if row["level"] == "envelope" else row["new"]
    witnesses = [(path, witness) for path, _, witness in observed["findings"] if witness is not None]
    for _, witness in witnesses:  # an independent check of every witness
        assert payloads.validator_for(old).is_valid(witness) and not payloads.validator_for(new).is_valid(witness)
    if "witness_key" in expected:
        assert expected["witness_key"] in {path for path, _ in witnesses}


def test_the_committed_evaluation_is_current():
    """evaluated.json is what scripts/evaluate_matrix.py writes now, byte for byte."""
    committed = (REPO / "tests" / "compatibility-matrix" / "evaluated.json").read_bytes().decode("ascii")
    assert committed == evaluate_matrix.render(MATRIX)


def test_every_change_table_row_and_risk_has_fixtures():
    categories = Counter(row["category"] for row in ROWS)
    assert set(categories) == DOC_CATEGORIES | RISK_CATEGORIES
    decisions = {(row["category"], row["expected"]["decision"]) for row in ROWS}
    assert {decision for _, decision in decisions} == {"compatible", "incompatible", "review_required"}


def test_rows_have_unique_ids_and_known_levels():
    assert len({row["id"] for row in ROWS}) == len(ROWS)
    assert {row["level"] for row in ROWS} == {"schema", "envelope"}


def test_every_incompatible_row_but_the_unavailable_one_names_its_witness_key():
    missing = [row["id"] for row in ROWS if row["expected"]["decision"] == "incompatible"
               and "witness_key" not in row["expected"]]
    assert missing == ["w1"]  # no sample and a required patterned key: witness_unavailable


def test_the_matrix_report_counts_expected_against_observed():
    report = matrix_report.render(MATRIX, evaluate_matrix.evaluate)
    assert "| **total** | 58 | 58 | 0 | 17 | 24 | 17 |" in report
    assert "No row disagrees" in report


def test_a_planted_mismatch_shows_in_the_report():
    planted = copy.deepcopy(MATRIX)
    planted["rows"][0]["expected"]["decision"] = "incompatible"
    report = matrix_report.render(planted, evaluate_matrix.evaluate)
    assert "| **total** | 58 | 57 | 1 |" in report and "a1: expected incompatible, observed compatible" in report


def test_the_oracle_knows_the_evaluators_review_codes():
    """The oracle writes the review codes out itself (it never imports the toolkit); the two must agree, or
    a new review code would be taken for incompatible and its row skipped from the counterexample search."""
    import ast
    from data_contracts import compatibility
    tree = ast.parse((REPO / "oracle" / "differential.py").read_bytes())
    assigned = next(node.value for node in tree.body if isinstance(node, ast.Assign)
                    and [t.id for t in node.targets] == ["REVIEW_CODES"])
    assert set(ast.literal_eval(assigned.args[0])) == set(compatibility.REVIEW)
