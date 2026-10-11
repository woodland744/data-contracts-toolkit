"""The canonical JSON writer keeps each number's kind (KTD34): ints stay ints, Decimals stay decimals."""

import sys
from decimal import Decimal
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
from data_contracts import jsonout, parser  # noqa: E402


@pytest.mark.parametrize(("value", "text"), [
    (Decimal("2"), "2.0"), (Decimal("2.50"), "2.50"), (Decimal("1E+3"), "1E+3"), (Decimal("-0.5"), "-0.5"),
    (7, "7"), (True, "true"), (None, "null"), ("a" + chr(0x2028), '"a\\u2028"'),
    ({"b": 1, "a": [Decimal("1.0"), 1]}, '{"a":[1.0,1],"b":1}'),
])
def test_values_are_written_with_their_kind(value, text):
    assert jsonout.dumps(value) == text


def test_a_round_trip_through_the_parser_keeps_every_kind():
    value = {"d": Decimal("2"), "i": 2, "nested": [{"x": Decimal("0.5")}, []], "s": "t"}
    back = parser.parse(jsonout.dumps(value, indent=1).encode(), "json")
    assert back == value and type(back["d"]) is Decimal and type(back["i"]) is int


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity")])
def test_non_finite_decimals_are_refused(value):
    with pytest.raises(ValueError):
        jsonout.dumps(value)
