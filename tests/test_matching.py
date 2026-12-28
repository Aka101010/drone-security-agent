import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from sample_frames import match_telemetry

TELEMETRY = pd.DataFrame({
    "timestamp": pd.to_datetime(["2026-12-29 00:00:00", "2026-12-29 00:00:10"]),
    "battery_pct": [78.0, 77.8],
})


def match(time):
    frames = pd.DataFrame({"frame_id": ["X"], "timestamp": pd.to_datetime([time])})
    return match_telemetry(frames, TELEMETRY).iloc[0]


def test_frame_gets_nearest_reading():
    assert match("2026-12-29 00:00:09")["battery_pct"] == 77.8


def test_frame_without_close_reading_is_unmatched():
    assert pd.isna(match("2026-12-29 00:00:05")["battery_pct"])
