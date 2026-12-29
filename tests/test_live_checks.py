import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import live_checks


def test_dashboard_checks_all_pass():
    assert [c[0] for c in live_checks.run_checks() if not c[3]] == []


def test_dashboard_checks_can_fail(tmp_path, monkeypatch):
    """Without the midnight visitor, that check must fail instead of always showing a pass."""
    lines = live_checks.TEXT_FRAMES.read_text().splitlines()
    changed = tmp_path / "frames.csv"
    changed.write_text("\n".join(line for line in lines if "00:01:00,outside_gate" not in line))
    monkeypatch.setattr(live_checks, "TEXT_FRAMES", changed)
    failed = [c[0] for c in live_checks.run_checks() if not c[3]]
    assert failed == ["Alert raised at midnight, for the visitor and not the guard"]
