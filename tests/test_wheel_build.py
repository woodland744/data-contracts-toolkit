"""U11: the wheel build's comparison and mode normalisation (scripts/wheel_build.py; KTD11, KTD41)."""

import json
import stat
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import wheel_build  # noqa: E402

WHEEL = "data_contracts_toolkit-0.1.0-py3-none-any.whl"


def builds(tmp_path, first, second, second_name=WHEEL):
    scratch = tmp_path / "scratch"
    for source, data, name in (("archive", first, WHEEL), ("clone", second, second_name)):
        (scratch / f"out-{source}").mkdir(parents=True)
        (scratch / f"out-{source}" / name).write_bytes(data)
        (scratch / f"report-{source}.json").write_text(json.dumps({"wheel": name, "sha256": "x"}))
    return scratch


def combine(tmp_path, monkeypatch, scratch):
    monkeypatch.chdir(tmp_path)
    code = wheel_build.combine([str(scratch), "abc", "1700000000", str(tmp_path / "report.json")])
    return code, json.loads((tmp_path / "report.json").read_bytes())


def test_identical_builds_are_copied_to_dist(tmp_path, monkeypatch):
    code, report = combine(tmp_path, monkeypatch, builds(tmp_path, b"wheel", b"wheel"))
    assert (code, report["identical"]) == (0, True)
    assert (tmp_path / "dist" / WHEEL).read_bytes() == b"wheel"


def test_differing_builds_fail_and_nothing_reaches_dist(tmp_path, monkeypatch):
    code, report = combine(tmp_path, monkeypatch, builds(tmp_path, b"wheel", b"wheel2"))
    assert (code, report["identical"]) == (1, False)
    assert not (tmp_path / "dist").exists()


def test_a_differently_named_second_build_fails(tmp_path, monkeypatch):
    scratch = builds(tmp_path, b"wheel", b"wheel", "data_contracts_toolkit-0.1.1-py3-none-any.whl")
    (scratch / "out-clone" / WHEEL).write_bytes(b"wheel")
    code, report = combine(tmp_path, monkeypatch, scratch)
    assert (code, report["identical"]) == (1, False)


def test_modes_are_normalised(tmp_path):
    (tmp_path / "pkg").mkdir()
    script = tmp_path / "pkg" / "run.sh"
    script.write_bytes(b"x")
    script.chmod(0o775)
    (tmp_path / "pkg").chmod(0o700)
    wheel_build.normalise(tmp_path / "pkg")
    assert stat.S_IMODE(script.stat().st_mode) == 0o644
    assert stat.S_IMODE((tmp_path / "pkg").stat().st_mode) == 0o755
