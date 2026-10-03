"""U8: metadata and semantic findings, separate from the structural result (R4, R11; AE3)."""

import copy
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import compatibility, parser, policies  # noqa: E402


@pytest.fixture(scope="module")
def v1():
    return parser.load(REPO / "examples" / "booking-v1.yaml")[0]


def changed(base, change):
    value = copy.deepcopy(base)
    change(value)
    return value


def rows(found):
    return [(f.path, f.code, f.severity) for f in found]


def test_an_unchanged_envelope_gives_no_findings(v1):
    assert policies.compare_metadata(v1, copy.deepcopy(v1)) == ()


@pytest.mark.parametrize(("change", "expected"), [
    (lambda v: v["semantics"]["money"]["/amount_minor"].update(unit="major"),
     [("/semantics/money/~1amount_minor", "semantics_changed", "review_required")]),
    (lambda v: v["semantics"]["keys"].update({"/booking_version": "event_identity"}),
     [("/semantics/keys/~1booking_version", "semantics_changed", "review_required")]),
    (lambda v: v["semantics"]["keys"].pop("/booking_version"),
     [("/semantics/keys/~1booking_version", "semantics_changed", "review_required")]),
    (lambda v: v["semantics"]["timestamps"]["/event_time"].update(meaning="ingestion time"),
     [("/semantics/timestamps/~1event_time", "semantics_changed", "review_required")]),
    (lambda v: v["semantics"]["timestamps"].update({"/booked_at": {"meaning": "x", "timezone": "Europe/Paris"}}),
     [("/semantics/timestamps/~1booked_at", "semantics_changed", "review_required")]),
    (lambda v: v.pop("semantics"),
     [("/semantics/keys/~1booking_id", "semantics_changed", "review_required"),
      ("/semantics/keys/~1booking_version", "semantics_changed", "review_required"),
      ("/semantics/keys/~1event_id", "semantics_changed", "review_required"),
      ("/semantics/money/~1amount_minor", "semantics_changed", "review_required"),
      ("/semantics/timestamps/~1booked_at", "semantics_changed", "review_required"),
      ("/semantics/timestamps/~1emitted_at", "semantics_changed", "review_required"),
      ("/semantics/timestamps/~1event_time", "semantics_changed", "review_required")]),
    (lambda v: v["classifications"].update({"/customer_id": "internal"}),
     [("/classifications/~1customer_id", "classification_changed", "metadata")]),
    (lambda v: v["retention"].update(days=30), [("/retention/days", "retention_changed", "metadata")]),
    (lambda v: v["quality"].update(indicators=["completeness"]), [("/quality/indicators", "indicators_changed", "metadata")]),
    (lambda v: v["owner"].update(team="payments"), [("/owner/team", "owner_changed", "metadata")]),
    (lambda v: v.update(name="booking_event_v2"), [("/name", "name_changed", "review_required")]),
], ids=["ae3-money-unit", "key-role", "key-removed", "timestamp-meaning", "timestamp-added", "semantics-removed",
        "classification", "retention", "indicators", "owner", "name"])
def test_each_metadata_change_is_reported(v1, change, expected):
    assert rows(policies.compare_metadata(v1, changed(v1, change))) == expected


def test_ae3_a_money_unit_change_alone_is_review_required_overall(v1):
    new = changed(v1, lambda v: v["semantics"]["money"]["/amount_minor"].update(unit="major"))
    result = compatibility.compare(v1, new)
    assert result.structural.decision == "compatible"
    assert (result.decision, result.exit_code) == ("review_required", 2)


def test_metadata_findings_stay_separate_and_do_not_change_the_decision(v1):
    new = changed(v1, lambda v: v["retention"].update(days=30))
    result = compatibility.compare(v1, new)
    assert result.structural.findings == () and len(result.metadata) == 1
    assert (result.decision, result.exit_code) == ("compatible", 0)


def test_a_structural_break_outranks_a_semantic_review(v1):
    def change(value):
        value["semantics"]["money"]["/amount_minor"]["unit"] = "major"
        value["schema"]["properties"]["currency"]["enum"] = ["EUR"]
    result = compatibility.compare(v1, changed(v1, change))
    assert (result.decision, result.exit_code) == ("incompatible", 1)
    # no samples, and the booking ids are patterned: the break stands without a witness (KTD7)
    assert [f.code for f in result.structural.findings] == ["enum_contracted", "witness_unavailable"]
    assert [f.code for f in result.metadata] == ["semantics_changed"]


def test_no_metadata_finding_echoes_a_value(v1):
    canary = "canary-7d1e02"
    new = changed(v1, lambda v: (v["semantics"]["timestamps"]["/event_time"].update(meaning=canary),
                                 v["owner"].update(team=canary), v["classifications"].update({"/customer_id": canary})))
    found = policies.compare_metadata(v1, new)
    assert len(found) == 3 and all(canary not in str(f) + repr(f) for f in found)
