"""Create simulated drone telemetry (one reading every 2 seconds) for each clip.

Run:  python src/make_telemetry.py
"""
import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
CLIP_SECONDS = 10
STEP_SECONDS = 2

# Battery % at the start of each clip. C3, C4 and C5 are one long night flight,
# so the battery is already below 25% when the fire starts.
START_BATTERY = {"C1": 92.0, "C2": 90.0, "C3": 78.0, "C4": 51.0, "C5": 24.0}
DRAIN_PER_SECOND = 0.02


def main():
    random.seed(7)  # same telemetry on every run
    rows = []
    with open(DATA / "clips.csv", newline="") as f:
        for clip in csv.DictReader(f):
            start = datetime.fromisoformat(clip["start_time"])
            length = int(CLIP_SECONDS * float(clip["time_scale"]))
            for t in range(0, length + 1, STEP_SECONDS):
                rows.append({
                    "timestamp": start + timedelta(seconds=t),
                    "flight": clip["flight"],
                    # metres from the dock; small changes = hover drift
                    "x_m": round(-20 + random.uniform(-0.3, 0.3), 2),
                    "y_m": round(-35 + random.uniform(-0.3, 0.3), 2),
                    "altitude_m": round(25 + random.uniform(-0.2, 0.2), 2),
                    "battery_pct": round(START_BATTERY[clip["clip_id"]] - t * DRAIN_PER_SECOND, 1),
                })
    with open(DATA / "telemetry.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} telemetry readings to data/telemetry.csv")


if __name__ == "__main__":
    main()
