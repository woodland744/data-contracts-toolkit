"""U3: the safe parser (KTD3, R2), against an adversarial corpus.

Every failure is an InputError with a stable code, a JSON Pointer and exit code 3, and its message
never contains the offending value (the canary tests). Characters that editors and agent tools
silently convert are built from pieces (chr(), BS + "u2028"), never typed as escapes.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import parser  # noqa: E402
from data_contracts.parser import InputError, Limits  # noqa: E402

BS = chr(92)  # a backslash, for escapes inside YAML double-quoted and JSON strings
LS, PS, NEL = chr(0x2028), chr(0x2029), chr(0x85)
CANARY = "canary-7f3a9e"


def yaml(text):
    return parser.parse(text.encode("utf-8") if isinstance(text, str) else text, "yaml")


def js(text):
    return parser.parse(text.encode("utf-8") if isinstance(text, str) else text, "json")


def error(func, text):
    with pytest.raises(InputError) as info:
        func(text)
    return info.value


def code_and_pointer(func, text):
    err = error(func, text)
    return err.code, err.pointer


# --- values per YAML 1.2 (core schema), the same as JSON ---

@pytest.mark.parametrize(("text", "value"), [
    ("a: 17", {"a": 17}),
    ("a: -3", {"a": -3}),
    ("a: 0", {"a": 0}),
    ("a: -0.5", {"a": Decimal("-0.5")}),
    ("a: 1e3", {"a": Decimal("1E+3")}),
    ("a: true\nb: False\nc: TRUE", {"a": True, "b": False, "c": True}),
    ("a: null\nb: ~\nc:", {"a": None, "b": None, "c": None}),
    ("a: '2026-10-13'\nb: \"yes\"\nc: '0o17'", {"a": "2026-10-13", "b": "yes", "c": "0o17"}),
    ("a: plain text\nb: x-y_z", {"a": "plain text", "b": "x-y_z"}),
    ("a: |\n  line one\n  line two\n", {"a": "line one\nline two\n"}),
    ("a: [1, two, {c: 3}]", {"a": [1, "two", {"c": 3}]}),
    ("a: 1\r\nb: 2\r\n", {"a": 1, "b": 2}),
    ("'1': x\n\"null\": z", {"1": "x", "null": "z"}),
])
def test_yaml_values_follow_yaml_1_2_and_json(text, value):
    assert yaml(text) == value


def test_types_are_exact_never_float():
    value = yaml("a: 1\nb: 1.5\nc: 1e-2")
    assert type(value["a"]) is int and type(value["b"]) is Decimal and type(value["c"]) is Decimal


def test_a_long_fraction_bound_survives_exactly():
    text = "0.1000000000000000055511151231257827"
    for value in (yaml(f"b: {text}")["b"], js(f'{{"b": {text}}}')["b"]):
        assert type(value) is Decimal and str(value) == text and value == Decimal(text)
    assert value != Decimal(0.1)  # what a float would have become


@pytest.mark.parametrize("text", ["a: yes", "a: No", "a: on", "a: OFF", "a: y", "a: 2026-10-13",
                                  "a: 2026-10-13T09:00:00Z", "a: 0o17", "a: 0x1F", "a: 0b101", "a: 1_000",
                                  "a: 1:20", "a: 017", "a: +1", "a: .5", "a: 1.", "a: 1.2.3", "a: ="])
def test_yaml_1_1_forms_are_rejected_never_coerced(text):
    assert code_and_pointer(yaml, text) == ("ambiguous_scalar", "/a")


@pytest.mark.parametrize("text", ["a: .nan", "a: .NaN", "a: .inf", "a: -.inf", "a: +.INF", "a: .Inf"])
def test_yaml_nan_and_infinities_are_rejected(text):
    assert code_and_pointer(yaml, text) == ("nan_or_infinity", "/a")


@pytest.mark.parametrize("text", ['{"a": NaN}', '{"a": Infinity}', '{"a": -Infinity}'])
def test_json_nan_and_infinities_are_rejected(text):
    assert code_and_pointer(js, text) == ("nan_or_infinity", "")


@pytest.mark.parametrize(("func", "text"), [
    (yaml, "a: " + "1" * 65), (js, '{"a": ' + "1" * 65 + "}"),
    (yaml, "a: 0." + "1" * 63), (js, '{"a": 0.' + "1" * 63 + "}"),
])
def test_numbers_longer_than_64_characters_are_rejected(func, text):
    assert error(func, text).code == "number_too_long"


@pytest.mark.parametrize("text", ["a: " + "1" * 300_000 + "x", "a: " + "1_" * 150_000 + "x", "a: " + "." * 300_000 + "1x"],
                         ids=["digits", "underscores", "dots"])
def test_long_numeric_looking_plain_scalars_are_resolved_in_linear_time(text):
    """A regex with two adjacent overlapping classes backtracks quadratically: about 140 s at 100,000
    characters, hours at 300,000, before the fix (simplify review, M2). The fixed resolver takes
    milliseconds. The parse runs in a child with a 10 s timeout, so a regression fails instead of hanging."""
    child = parse_in_child(text.encode("utf-8"), timeout=10)
    assert child is not None and child.returncode == 0 and child.stdout.strip() == str(len(text) - 3).encode()


CHILD = ("import sys; sys.path.insert(0, sys.argv[1]); from data_contracts import parser\n"
         "print(len(parser.parse(sys.stdin.buffer.read(), 'yaml')['a']))")


def parse_in_child(data, timeout):
    """The child's CompletedProcess, or None when it did not finish within timeout seconds."""
    try:
        return subprocess.run([sys.executable, "-c", CHILD, str(REPO / "src")], input=data, capture_output=True,
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return None


@pytest.mark.parametrize(("func", "text"), [
    (yaml, "a: 1e1001"), (yaml, "a: 1e-1001"), (yaml, "a: 0.1e1002"), (yaml, "a: 1e" + "0" * 50 + "1001"),
    (js, '{"a": 1e1001}'), (js, '{"a": -1E-1001}'), (js, '{"a": 12345e999}'),
], ids=["yaml-big", "yaml-small", "yaml-adjusted", "yaml-padded", "json-big", "json-small", "json-adjusted"])
def test_exponents_beyond_1000_are_rejected(func, text):
    """A 64-character literal can still name 10**999999999; such a value is refused before anything computes with
    it. The bound is on the adjusted exponent (the position of the most significant digit)."""
    assert code_and_pointer(func, text) == ("number_out_of_range", "/a" if func is yaml else "")


@pytest.mark.parametrize("text", ["1e1000", "1e-1000", "9.99e1000", "123e998"])
def test_exponents_up_to_1000_are_accepted(text):
    assert yaml(f"a: {text}")["a"] == js(f'{{"a": {text}}}')["a"] == Decimal(text)


def test_a_64_character_number_is_accepted():
    assert yaml("a: " + "9" * 64)["a"] == int("9" * 64)


# --- keys ---

@pytest.mark.parametrize(("func", "text", "pointer"), [
    (yaml, "a: 1\na: 2\n", "/a"),
    (yaml, "o:\n  t: 1\n  t: 2\n", "/o/t"),
    (yaml, "o: {t: 1, t: 2}", "/o/t"),
    (js, '{"a": 1, "a": 2}', "/a"),
    (js, '{"o": {"t": 1, "t": 2}}', "/o/t"),
    (js, '{"l": [{"k": 1}, {"k": 1, "k": 2}]}', "/l/1/k"),
], ids=["yaml-top", "yaml-nested", "yaml-flow", "json-top", "json-nested", "json-in-list"])
def test_duplicate_keys_are_rejected_with_their_path(func, text, pointer):
    assert code_and_pointer(func, text) == ("duplicate_key", pointer)


@pytest.mark.parametrize("text", ["1: a", "null: a", "true: a", "? [a]\n: b", "? {a: 1}\n: b", "1.5: a"])
def test_yaml_keys_must_be_strings(text):
    assert code_and_pointer(yaml, text) == ("non_string_key", "")


def test_a_yaml_merge_key_is_rejected():
    assert code_and_pointer(yaml, "o:\n  <<: {a: 1}\n") == ("merge_key", "/o")


@pytest.mark.parametrize("char", [LS, PS, NEL, chr(1), chr(0x1F), chr(0x7F), chr(0x9F)])
def test_json_keys_with_control_or_line_separator_characters_are_rejected(char):
    escaped = BS + "u" + format(ord(char), "04x")
    assert code_and_pointer(js, '{"o": {"a' + escaped + 'b": 1}}') == ("key_character", "/o/<?1>")
    assert code_and_pointer(js, '{"o": {"x": 1, "a' + escaped + 'b": 1}}') == ("key_character", "/o/<?2>")
    if char in (LS, PS, NEL):  # raw (unescaped) in JSON source, which JSON allows inside strings
        assert code_and_pointer(js, '{"o": {"a' + char + 'b": 1}}') == ("key_character", "/o/<?1>")


@pytest.mark.parametrize("char", [LS, PS, NEL, chr(1), chr(0x9F)])
def test_yaml_keys_with_escaped_control_or_line_separator_characters_are_rejected(char):
    escaped = BS + "u" + format(ord(char), "04x")
    assert code_and_pointer(yaml, 'o:\n  "a' + escaped + 'b": 1\n') == ("key_character", "/o/<?1>")
    assert code_and_pointer(yaml, 'o:\n  x1: 1\n  x2: 2\n  "a' + escaped + 'b": 1\n') == ("key_character", "/o/<?3>")


# --- characters and encoding ---

@pytest.mark.parametrize(("char", "line"), [(LS, 2), (PS, 2), (NEL, 2)], ids=["U+2028", "U+2029", "U+0085"])
def test_raw_line_separators_are_rejected_anywhere_in_yaml(char, line):
    """ruamel.yaml folds a raw NEL in a plain scalar into a space; these must be escapes instead."""
    err = error(yaml, "a: 1\nb: x" + char + "y\n")
    assert (err.code, err.line) == ("line_separator", line)
    assert error(yaml, "a: 'x" + char + "y'\n").code == "line_separator"


def test_a_bare_carriage_return_is_rejected_in_yaml():
    err = error(yaml, b"a: 1\rb: 2\n")
    assert (err.code, err.line) == ("bare_carriage_return", 1)


def test_raw_line_separators_inside_json_strings_are_data():
    assert js('{"a": "x' + LS + "y" + PS + "z" + NEL + '"}') == {"a": "x" + LS + "y" + PS + "z" + NEL}


@pytest.mark.parametrize(("func", "text", "pointer"), [
    (yaml, 'a: "' + BS + 'ud800"', "/a"),
    (yaml, 'a: ["ok", "' + BS + 'udfff"]', "/a/1"),
    (js, '{"a": "' + BS + 'ud800"}', "/a"),
    (js, '{"a": {"b": "x' + BS + 'udc00y"}}', "/a/b"),
    (js, '{"' + BS + 'ud800": 1}', "/<?1>"),
])
def test_lone_surrogates_are_rejected(func, text, pointer):
    assert code_and_pointer(func, text) == ("lone_surrogate", pointer)


def test_a_surrogate_pair_escape_is_one_character():
    assert js('{"a": "' + BS + "ud83d" + BS + 'ude00"}') == {"a": chr(0x1F600)}


@pytest.mark.parametrize(("func", "data", "code"), [
    (yaml, b"a: \xff\n", "invalid_utf8"),
    (js, b'{"a": "\xed\xa0\x80"}', "invalid_utf8"),  # an encoded surrogate is not UTF-8
    (yaml, b"\xef\xbb\xbfa: 1\n", "bom"),
    (js, b'\xef\xbb\xbf{"a": 1}', "bom"),
    (yaml, b"a: \x01\n", "invalid_character"),
])
def test_encoding_errors(func, data, code):
    assert error(func, data).code == code


# --- tags, anchors, aliases, directives, documents ---

@pytest.mark.parametrize(("text", "pointer"), [
    ("a: !!python/object:os.system x", "/a"),
    ("a: !!python/object/apply:os.system [ls]", "/a"),
    ("a: !!binary aGk=", "/a"),
    ("a: !custom x", "/a"),
    ("a: !!str x", "/a"),
    ("a: !!map {}", "/a"),
    ("a: ! x", "/a"),
    ("a: ! 'x'", "/a"),
    ("a: ! [1]", "/a"),
    ("!!map\nb: 1", ""),
])
def test_every_tag_is_rejected(text, pointer):
    assert code_and_pointer(yaml, text) == ("tag_not_allowed", pointer)


def test_anchors_and_aliases_are_rejected():
    assert code_and_pointer(yaml, "a: &x 1\nb: 2") == ("anchor_not_allowed", "/a")
    assert code_and_pointer(yaml, "a: &x {c: 1}") == ("anchor_not_allowed", "/a")
    assert code_and_pointer(yaml, "b: *x") == ("alias_not_allowed", "/b")


@pytest.mark.parametrize(("data", "code"), [
    (b"a: 1\n---\nb: 2\n", "multiple_documents"),
    (b"%YAML 1.1\n---\na: 1\n", "directive_not_allowed"),
    (b"%TAG !e! tag:example.com,2000:\n---\na: 1\n", "directive_not_allowed"),
    (b"", "empty_document"),
    (b"# only a comment\n", "empty_document"),
    (b"a: [1, 2\n", "invalid_yaml"),
    (b"a: b: c\n", "invalid_yaml"),
])
def test_yaml_document_rules(data, code):
    assert error(yaml, data).code == code


@pytest.mark.parametrize("data", [b"", b'{"a": 1,}', b"{'a': 1}", b'{"a": 1} {"b": 2}', b'{"a": "x\x01"}'])
def test_malformed_json_is_rejected(data):
    assert error(js, data).code == "invalid_json"


def test_malformed_input_reports_its_line_and_column():
    err = error(js, b'{\n  "a": 1,\n  "b": ]\n}')
    assert (err.code, err.line, err.column) == ("invalid_json", 3, 8)
    err = error(yaml, b"a: 1\nb: [1, 2\n")
    assert err.code == "invalid_yaml" and err.line is not None


# --- depth, checked while parsing ---

def nested_json(depth):
    return "[" * depth + "]" * depth


def nested_yaml_block(depth):
    return "".join(f"{'  ' * i}k:\n" for i in range(depth - 1)) + f"{'  ' * (depth - 1)}k: 1\n"


@pytest.mark.parametrize(("func", "ok", "too_deep"), [
    (js, nested_json(32), nested_json(33)),
    (yaml, nested_json(32), nested_json(33)),  # flow sequences
    (yaml, nested_yaml_block(32), nested_yaml_block(33)),  # block mappings
], ids=["json", "yaml-flow", "yaml-block"])
def test_depth_32_parses_and_33_is_rejected(func, ok, too_deep):
    func(ok)
    assert error(func, too_deep).code == "too_deep"


@pytest.mark.parametrize("func", [js, yaml])
def test_depth_100000_is_rejected_without_recursion(func):
    err = error(func, nested_json(100_000))
    assert err.code == "too_deep" and err.line == 1


def test_the_depth_limit_comes_from_the_limits():
    assert parser.parse(nested_json(5).encode(), "json", Limits(max_bytes=100, max_depth=5)) == [[[[[]]]]]
    with pytest.raises(InputError) as info:
        parser.parse(nested_json(6).encode(), "json", Limits(max_bytes=100, max_depth=5))
    assert info.value.code == "too_deep"


# --- files ---

@pytest.fixture(params=["tmp", "repo"])
def root(request, tmp_path):
    """A temporary directory on the container's own filesystem, and one on the repo's (NTFS) mount.
    The repo one is a unique mkdtemp this test made, and only it is removed."""
    if request.param == "tmp":
        yield tmp_path
        return
    raw = REPO / "docs" / "evidence" / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    made = Path(tempfile.mkdtemp(prefix="parser-files.", dir=raw))
    try:
        yield made
    finally:
        shutil.rmtree(made)


def test_files_up_to_the_size_limit_load(root):
    path = root / "big.json"
    path.write_bytes(b'"' + b"a" * (1024 * 1024 - 2) + b'"')
    value, data = parser.load(path)
    assert len(value) == 1024 * 1024 - 2 and len(data) == 1024 * 1024


def test_one_byte_over_the_size_limit_is_rejected(root):
    path = root / "big.json"
    path.write_bytes(b'"' + b"a" * (1024 * 1024 - 1) + b'"')
    assert error(parser.load, path).code == "too_large"


def test_a_symlink_is_rejected(root):
    (root / "real.yaml").write_bytes(b"a: 1\n")
    os.symlink(root / "real.yaml", root / "link.yaml")
    assert error(parser.load, root / "link.yaml").code == "symlink"


def test_a_directory_is_rejected(root):
    (root / "dir.yaml").mkdir()
    assert error(parser.load, root / "dir.yaml").code == "not_regular_file"


def test_a_fifo_is_rejected_without_blocking(root):
    """Opening a FIFO with no writer blocks forever unless O_NONBLOCK is used; run it in a child
    with a timeout so a regression fails instead of hanging."""
    os.mkfifo(root / "pipe.yaml")
    child = subprocess.run(
        [sys.executable, "-c", "import sys; sys.path.insert(0, sys.argv[1]); from data_contracts import parser\n"
         "try:\n    parser.load(sys.argv[2])\nexcept parser.InputError as e:\n    print(e.code)",
         str(REPO / "src"), str(root / "pipe.yaml")],
        capture_output=True, text=True, timeout=10)
    assert child.stdout.strip() == "not_regular_file", child.stderr


def test_missing_files_and_unknown_extensions(root):
    assert error(parser.load, root / "absent.yaml").code == "not_found"
    (root / "c.txt").write_bytes(b"a: 1\n")
    assert error(parser.load, root / "c.txt").code == "unsupported_extension"


def test_the_extension_picks_the_parser(root):
    (root / "c.yml").write_bytes(b"a: 1\n")
    (root / "c.JSON").write_bytes(b'{"a": 1}')
    assert parser.load(root / "c.yml")[0] == parser.load(root / "c.JSON")[0] == {"a": 1}


# --- the contract examples ---

def test_booking_v1_parses_to_the_vendored_schema():
    value, _ = parser.load(REPO / "examples" / "booking-v1.yaml")
    vendored, _ = parser.load(REPO / "tests" / "vendor" / "streaming" / "booking-envelope.v1.schema.json")
    assert value["schema"] == vendored


# --- every error: exit 3, a fixed message, no value ---

# Values carry the canary; keys are field names and appear in paths when they look like one
# (anything else is shown as <?N>, N its 1-based position in its object).
CANARY_CASES = [
    (yaml, f"a: {CANARY}\na: {CANARY}\n"),
    (yaml, f"a: !{CANARY} x\n"),
    (yaml, f"a: !!python/object:{CANARY} x\n"),
    (yaml, f"a: &{CANARY} 1\n"),
    (yaml, f"a: *{CANARY}\n"),
    (yaml, f"a: {CANARY}-2026\nb: 2026-10-13 {CANARY}\nc: yes\n"),
    (yaml, f"a: [{CANARY}, 2\n"),
    (yaml, f"a: '{CANARY}" + LS + "'\n"),
    (yaml, f"%YAML 1.1 {CANARY}\n---\na: 1\n"),
    (yaml, f'a: "{CANARY}' + BS + 'ud800"\n'),
    (yaml, f'"{CANARY}' + BS + 'u2028": 1\n'),
    (yaml, f"a: 1\n---\nb: {CANARY}\n"),
    (yaml, "a: " + "1" * 70 + f"\nb: {CANARY}\n"),
    (yaml, f"a: {CANARY}\nb: .nan\n"),
    (yaml, nested_json(40) + f" # {CANARY}"),
    (js, f'{{"a": "{CANARY}", "a": 1}}'),
    (js, f'{{"a": "{CANARY}" "b"}}'),
    (js, f'{{"{CANARY}' + LS + '": 1}'),
    (js, f'{{"a": "{CANARY}' + BS + 'udc00"}'),
    (js, f'{{"a": "{CANARY}", "b": NaN}}'),
    (js, f'{{"a": "{CANARY}", "b": ' + "1" * 70 + "}"),
    (js, f'"{CANARY}"' + "\x01"),
]


@pytest.mark.parametrize(("func", "text"), CANARY_CASES,
                         ids=[f"{func.__name__}-{index}" for index, (func, _) in enumerate(CANARY_CASES)])
def test_no_error_echoes_the_offending_value(func, text):
    err = error(func, text)
    shown = str(err) + repr(err) + repr(err.args) + repr(vars(err))
    assert CANARY not in shown
    assert err.exit_code == 3
    assert str(err).startswith(f"{err.code}: ")
    assert err.code in parser.RULES


def test_every_code_has_a_fixed_rule_text():
    assert all(isinstance(text, str) and text for text in parser.RULES.values())
    assert set(parser.RULES) >= {"duplicate_key", "tag_not_allowed", "too_deep", "too_large", "lone_surrogate",
                                 "key_character", "nan_or_infinity", "ambiguous_scalar", "symlink",
                                 "not_regular_file"}
