"""docs/format.md lists every code the toolkit reports, rendered from the code (scripts/render_doc_tables.py)."""

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import codes  # noqa: E402


def test_the_format_doc_lists_every_code_from_the_code():
    text = (REPO / "docs" / "format.md").read_bytes().decode("utf-8")
    start, end = text.index(codes.CODES_START), text.index(codes.CODES_END)
    assert text[start:end + len(codes.CODES_END)] == codes.render_codes()


def test_no_code_is_defined_twice():
    names = [code for _, rules, _ in codes.CODE_KINDS for code in rules]
    assert len(names) == len(set(names))
