"""Rewrite the rendered tables of the docs from the code (run in dev; `make doc-tables`):

  docs/supported-subset.md  the keyword table      data_contracts.subset.render_table()
  docs/format.md            the error-code table   data_contracts.envelope.render_codes()

tests/test_feature_inventory.py and tests/envelopes/test_envelope.py fail when a committed table
differs from the rendered one.
"""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import envelope, subset  # noqa: E402

TABLES = [
    (REPO / "docs" / "supported-subset.md", subset.TABLE_START, subset.TABLE_END, subset.render_table),
    (REPO / "docs" / "format.md", envelope.CODES_START, envelope.CODES_END, envelope.render_codes),
]


def main():
    for doc, start_marker, end_marker, render in TABLES:
        text = doc.read_bytes().decode("utf-8")
        start, end = text.index(start_marker), text.index(end_marker) + len(end_marker)
        new = text[:start] + render() + text[end:]
        if new != text:
            doc.write_bytes(new.encode("utf-8"))
        print(f"{'rendered' if new != text else 'unchanged'} {doc.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
