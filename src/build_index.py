"""Run the agent over every frame and save the results in SQLite.

Run:  python src/build_index.py
Output: data/index.db
"""
import json
from pathlib import Path

import pandas as pd

import database
from agent import SecurityAgent
from text_frames import load_text_frames

DATA = Path(__file__).resolve().parent.parent / "data"


def load_video_frames():
    """Join the frame list (time + telemetry) with what the vision model saw."""
    seen = json.loads((DATA / "observations.json").read_text(encoding="utf-8"))
    frames = []
    for r in pd.read_csv(DATA / "frames.csv", parse_dates=["timestamp"]).to_dict("records"):
        if r["frame_id"] not in seen:
            print(f"Warning: {r['frame_id']} has not been analysed yet")
            continue
        battery = None if pd.isna(r["battery_pct"]) else r["battery_pct"]
        frames.append({**r, **seen[r["frame_id"]], "source": "video", "battery_pct": battery,
                       "timestamp": r["timestamp"].to_pydatetime()})
    return frames


def build(db, frames):
    database.create_tables(db)
    agent = SecurityAgent()
    for frame in sorted(frames, key=lambda f: f["timestamp"]):
        database.insert(db, "frames", frame)
        hazards = [{**h, "track_id": h["type"], "colour": "", "activity": "hazard", "role": "none"}
                   for h in frame["hazards"]]
        for obj in frame["objects"] + hazards:
            database.insert(db, "objects", {**obj, "frame_id": frame["frame_id"]})
        events, alerts = agent.process(frame)
        for e in events:
            database.insert(db, "events", e)
        for a in alerts:
            database.insert(db, "alerts", a)
    db.commit()


def main():
    db = database.connect()
    build(db, load_video_frames() + load_text_frames(DATA / "text_frames.csv"))
    for source in ("video", "text"):
        print(f"\n===== {source.upper()} =====\nLOGS")
        for e in database.list_rows(db, "events", source):
            print(f"  {e['timestamp'][5:]}  {e['text']}")
        print("ALERTS")
        for a in database.list_rows(db, "alerts", source):
            print(f"  {a['timestamp'][5:]}  [{a['severity']}] {a['rule']} {a['text']}. {a['reason']}.")
            print(f"      Action: {a['action']}")
            if a["context"]:
                print(f"      Context: {a['context']}")
    print(f"\nFrames with a truck: {len(database.search_frames(db, obj='truck'))}")
    db.close()


if __name__ == "__main__":
    main()
