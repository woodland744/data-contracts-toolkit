"""Metadata and semantic comparisons of two envelopes (R4, R11; U8).

compare_metadata(old, new) returns findings kept apart from the structural result:
  review_required  a change of semantics (key roles, money units, timestamp meaning) or of the
                   contract's name: the structure cannot show meaning, so a person decides (R11)
  metadata         a change of classifications, retention, quality indicators or owner: reported,
                   never a reason to fail, since these checks enforce nothing at runtime (R4)
Each finding names its JSON Pointer in the envelope and its code; no value is ever shown.
"""

from dataclasses import dataclass

from .parser import pointer

POLICY_RULES = {
    "semantics_changed": "a semantic declaration (key role, money unit or timestamp meaning) was added, removed or "
                         "changed; it needs review even when the structure is compatible",
    "name_changed": "the contract's name changed: the two files describe different contracts",
    "classification_changed": "a declared classification was added, removed or changed (metadata only)",
    "retention_changed": "the declared retention changed (metadata only)",
    "indicators_changed": "the declared quality indicators changed (metadata only)",
    "owner_changed": "the owning team changed (metadata only)",
}
SEVERITY = {"semantics_changed": "review_required", "name_changed": "review_required",
            "classification_changed": "metadata", "retention_changed": "metadata", "indicators_changed": "metadata",
            "owner_changed": "metadata"}
SEMANTIC_PARTS = ("keys", "money", "timestamps")


@dataclass(frozen=True, order=True)
class PolicyFinding:
    path: str
    code: str

    @property
    def severity(self):
        return SEVERITY[self.code]

    def __str__(self):
        return f"{self.code} at {self.path or '/'}: {POLICY_RULES[self.code]}"


def compare_metadata(old, new):
    found = []
    old_semantics, new_semantics = old.get("semantics") or {}, new.get("semantics") or {}
    for part in SEMANTIC_PARTS:
        found += _map_changes(old_semantics.get(part) or {}, new_semantics.get(part) or {}, ["semantics", part],
                              "semantics_changed")
    found += _map_changes(old.get("classifications") or {}, new.get("classifications") or {}, ["classifications"],
                          "classification_changed")
    for path, code in ((["name"], "name_changed"), (["retention", "days"], "retention_changed"),
                       (["quality", "indicators"], "indicators_changed"), (["owner", "team"], "owner_changed")):
        if _get(old, path) != _get(new, path):
            found.append(PolicyFinding(pointer(path), code))
    return tuple(sorted(found))


def _map_changes(old, new, path, code):
    """One finding per key added, removed or changed between two maps (keys are JSON Pointers)."""
    keys = sorted(set(old) | set(new))
    return [PolicyFinding(pointer(path + [(key, ordinal)]), code)
            for ordinal, key in enumerate(keys, 1) if old.get(key) != new.get(key)]


def _get(value, path):
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    return value
