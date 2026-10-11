"""M1 (U2): the hand-written examples and the default policy agree with each other and with streaming.

These tests read the files with ruamel.yaml's pure safe loader and jsonschema directly, not with
the toolkit (its parser and envelope checks arrive in M2), so they check the examples, not the code.
"""

import copy
import json
import re
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from ruamel.yaml import YAML

REPO = Path(__file__).resolve().parents[1]
EXAMPLES = REPO / "examples"
VENDORED = REPO / "tests" / "vendor" / "streaming" / "booking-envelope.v1.schema.json"
ENVELOPE_KEYS = {"format_version", "name", "version", "owner", "schema", "classifications", "retention", "quality",
                 "semantics"}
REQUIRED_KEYS = ENVELOPE_KEYS - {"semantics"}
POINTER = re.compile(r"/[a-z][a-z0-9_]{0,63}(?![\s\S])")


def load_yaml(path):
    return YAML(typ="safe", pure=True).load(path.read_bytes())


@pytest.fixture(scope="module")
def vendored():
    return json.loads(VENDORED.read_bytes())


@pytest.fixture(scope="module")
def policy():
    return load_yaml(REPO / "policy" / "default.policy.yaml")


@pytest.fixture(scope="module")
def v1():
    return load_yaml(EXAMPLES / "booking-v1.yaml")


@pytest.fixture(scope="module")
def v2():
    return load_yaml(EXAMPLES / "booking-v2.yaml")


def test_the_default_policy_is_the_documented_one(policy):
    assert policy == {
        "policy_version": 1,
        "classifications": ["public", "internal", "personal"],
        "retention_days": {"min": 1, "max": 3650},
        "limits": {"max_bytes": 1048576, "max_depth": 32},
        "validation": {"sample_deadline_ms": 2000, "total_deadline_ms": 600000, "worker_memory_mib": 512},
    }


def test_booking_v1_wraps_streamings_schema_unchanged(v1, vendored):
    """The envelope's schema is the vendored streaming schema, value for value."""
    assert v1["schema"] == vendored


def test_booking_v1_identity_and_owner(v1):
    assert set(v1) == ENVELOPE_KEYS
    assert (v1["format_version"], v1["name"], v1["version"], v1["owner"]) == (
        1, "booking_event", 1, {"team": "booking-data"})


@pytest.mark.parametrize("name", ["booking-v1.yaml", "booking-v2.yaml"])
def test_the_metadata_points_at_declared_fields_and_stays_in_the_policy(name, policy):
    envelope = load_yaml(EXAMPLES / name)
    assert REQUIRED_KEYS <= set(envelope) <= ENVELOPE_KEYS
    fields = {f"/{key}" for key in envelope["schema"]["properties"]}
    assert envelope["classifications"] and set(envelope["classifications"]) <= fields
    assert all(POINTER.match(p) for p in envelope["classifications"])
    assert set(envelope["classifications"].values()) <= set(policy["classifications"])
    assert set(envelope["retention"]) == {"days"}
    assert policy["retention_days"]["min"] <= envelope["retention"]["days"] <= policy["retention_days"]["max"]
    indicators = envelope["quality"]["indicators"]
    manifest = load_yaml(EXAMPLES / "indicators.yaml")
    assert len(indicators) == len(set(indicators))
    assert set(indicators) <= {entry["id"] for entry in manifest["indicators"]}
    semantics = envelope["semantics"]
    assert set(semantics) == {"keys", "money", "timestamps"}
    pointers = set(semantics["keys"]) | set(semantics["money"]) | set(semantics["timestamps"])
    pointers |= {m["currency_field"] for m in semantics["money"].values()}
    assert pointers <= fields


def test_the_indicator_manifest_has_unique_ids():
    manifest = load_yaml(EXAMPLES / "indicators.yaml")
    assert manifest["manifest_version"] == 1
    ids = [entry["id"] for entry in manifest["indicators"]]
    assert len(ids) == len(set(ids)) and ids
    assert all(set(entry) == {"id", "description"} and entry["description"] for entry in manifest["indicators"])


def test_booking_v2_adds_exactly_one_optional_property(v1, v2):
    """The compatible example change: v2 adds optional `channel`, a closed enum, and bumps the
    version. Everything else is identical (docs/compatibility-direction.md: compatible)."""
    assert v2["version"] == 2
    expected = copy.deepcopy(v1)
    expected["version"] = 2
    expected["schema"]["properties"]["channel"] = {"enum": ["web", "mobile", "agent"]}
    expected["classifications"]["/channel"] = "internal"
    assert v2 == expected
    assert "channel" not in v2["schema"]["required"] and v2["schema"]["additionalProperties"] is False


def payload_cases():
    # Raw jsonschema errors, kept beside (not in) the samples directory, which holds samples only.
    expected = json.loads((EXAMPLES / "payloads.expected-jsonschema.json").read_bytes())
    files = sorted(p.name for p in (EXAMPLES / "payloads").iterdir())
    assert files == sorted(expected), "every payload has an expectation, and every expectation a payload"
    return sorted(expected.items())


PAYLOAD_CASES = payload_cases()


@pytest.mark.parametrize(("name", "expected"), PAYLOAD_CASES, ids=[name for name, _ in PAYLOAD_CASES])
def test_each_example_payload_gives_its_expected_errors(name, expected, vendored):
    """jsonschema 2020-12 on the vendored schema: exact (path, rule) pairs, none for a valid sample.
    x-status-by-event-type is an extension the validator does not enforce (docs/supported-subset.md)."""
    validator = Draft202012Validator(vendored)
    payload = json.loads((EXAMPLES / "payloads" / name).read_bytes())
    errors = sorted(("".join(f"/{p}" for p in e.absolute_path), e.validator) for e in validator.iter_errors(payload))
    assert errors == sorted((e["path"], e["rule"]) for e in expected["errors"])
    assert expected["valid"] == (errors == [])
