"""No code under src/ splits or reads untrusted text by lines (workspace CLAUDE.md: line splitting).

str.splitlines() and readlines() split on CR, U+0085, U+2028 and U+2029 as well as LF, and text-mode
open() translates newlines; tools disagree on these characters. The package reads bytes and splits
on "\\n" only. This test walks the AST of every module, so a new call is caught wherever it appears.
"""

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
SOURCES = sorted((REPO / "src").rglob("*.py"))
FORBIDDEN_METHODS = {"splitlines", "readlines", "read_text", "write_text"}


def violations(tree):
    found = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Attribute) and func.attr in FORBIDDEN_METHODS:
            found.append((node.lineno, func.attr))
        if isinstance(func, ast.Name) and func.id == "open":
            mode = node.args[1] if len(node.args) > 1 else next((k.value for k in node.keywords if k.arg == "mode"), None)
            if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str) and "b" in mode.value):
                found.append((node.lineno, "open in text mode"))
    return found


@pytest.mark.parametrize("path", SOURCES, ids=[str(p.relative_to(REPO)) for p in SOURCES])
def test_no_line_splitting_or_text_mode_reads(path):
    assert violations(ast.parse(path.read_bytes(), str(path))) == []


@pytest.mark.parametrize(("source", "expected"), [
    ("text.splitlines()", [(1, "splitlines")]),
    ("f.readlines()", [(1, "readlines")]),
    ("p.read_text('utf-8')", [(1, "read_text")]),
    ("open(p)", [(1, "open in text mode")]),
    ("open(p, 'r')", [(1, "open in text mode")]),
    ("open(p, mode=m)", [(1, "open in text mode")]),
    ("open(p, 'rb')", []),
    ("data.split(b'\\n')", []),
])
def test_the_guard_finds_each_form(source, expected):
    assert violations(ast.parse(source)) == expected


def test_the_guard_covers_the_package():
    assert {p.name for p in SOURCES} >= {"parser.py", "envelope.py", "subset.py"}
