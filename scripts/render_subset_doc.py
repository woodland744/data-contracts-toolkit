"""Rewrite the keyword table of docs/supported-subset.md from data_contracts.subset (run in dev).

tests/test_feature_inventory.py fails when the committed table differs from the rendered one.
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import subset  # noqa: E402

DOC = REPO / "docs" / "supported-subset.md"


def main():
    text = DOC.read_bytes().decode("utf-8")
    start, end = text.index(subset.TABLE_START), text.index(subset.TABLE_END) + len(subset.TABLE_END)
    DOC.write_bytes((text[:start] + subset.render_table() + text[end:]).encode("utf-8"))
    print(f"rendered {DOC.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
