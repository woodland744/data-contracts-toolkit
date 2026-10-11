"""U11: the benchmark's fixtures are seeded and valid, and its statistics are computed as documented (R19)."""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO / "src"))
import bench  # noqa: E402
from data_contracts import cli  # noqa: E402


def test_the_same_seed_gives_the_same_inputs_and_another_seed_does_not(tmp_path):
    first = bench.generate(tmp_path / "a", 7, 12, 20)
    again = bench.generate(tmp_path / "b", 7, 12, 20)
    other = bench.generate(tmp_path / "c", 8, 12, 20)
    assert first == again and first["inputs_sha256"] != other["inputs_sha256"]
    assert (first["fields"], first["samples"], first["invalid_samples"]) == (13, 20, 4)


def test_the_generated_set_gives_the_expected_decisions(tmp_path, capsys):
    bench.generate(tmp_path / "set", 7, 12, 20)
    directory = tmp_path / "set"
    assert cli.main(["validate", str(directory / "v1.json")]) == 0
    assert cli.main(["compatibility", str(directory / "v1.json"), str(directory / "v2.json")]) == 0
    assert cli.main(["check-samples", str(directory / "v1.json"), str(directory / "samples")]) == 1
    out = capsys.readouterr().out
    assert out.count("sample_invalid") == 4


@pytest.mark.parametrize(("values", "fraction", "expected"), [
    ([1, 2, 3, 4, 5, 6, 7, 8, 9, 10], 0.9, 9), ([1, 2, 3, 4, 5], 0.9, 5), ([5], 0.9, 5),
    ([3, 1, 2], 0.5, 2), ([1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11], 0.9, 10),
])
def test_p90_is_the_inclusive_nearest_rank(values, fraction, expected):
    assert bench.percentile(values, fraction) == expected


def test_the_summary_reports_min_median_p90_and_max():
    assert bench.summary([4.0, 1.0, 3.0, 2.0]) == {"runs": 4, "min_s": 1.0, "median_s": 2.5, "p90_s": 4.0,
                                                   "max_s": 4.0}
