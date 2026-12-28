"""Ask a Gemini vision model what is in each frame and save the answer as JSON.

Run:  python src/analyse_frames.py          (skips clips already analysed)
      python src/analyse_frames.py --redo C4 C5                  (only these clips again)
      python src/analyse_frames.py --redo --model gemini-3.6-flash   (all clips, one model)
Output: data/observations.json

All frames of a clip go in ONE request. This lets the model see movement
(is the car stopped or passing?) and needs 5 API calls instead of 50.
"""
import argparse
import json
import os
import sys
import time
import tomllib
from pathlib import Path
from typing import Literal

import pandas as pd
from google import genai
from google.genai import errors, types
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUTPUT = DATA / "observations.json"
# Tried in this order. If one is busy or over its limit, the next one is used.
MODELS = ["gemini-3.8-flash", "gemini-3.6-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]

PROBLEMS = {404: "not available for this key", 429: "limit reached",
            500: "server error", 503: "server busy", 504: "timed out"}

PROMPT = """You are the vision system of a security drone hovering over a fenced warehouse.
You get {n} frames in time order, one second apart. Describe what is visible in each frame.

Zones:
- outside_gate: the driveway and grass outside the front gate (lower left)
- guard_post: the small booth and the paved area just inside the gate
- parking: the yard and parking bays inside the fence
- loading_bay: the concrete ramp and the warehouse door
- perimeter_road: the public road and land beyond the back fence (top of the image)

Rules:
- Report only what you can see. If nothing is there, return an empty list. Do not guess.
- List every person and vehicle, including parked cars.
- track_id: give the same person or vehicle the same id in every frame, e.g. person_1.
- activity: compare with the frames before and after. Use "stopped" for a vehicle that was
  moving and has halted, and "parked" for one that never moves in any frame.
- role: "guard" only for a person standing at the booth inside the gate, otherwise "unknown".
  Use "none" for vehicles.
- hazards: list fire, smoke or person_down only if clearly visible.
- summary: one short sentence about this frame.
Return exactly {n} items, with frame_number from 1 to {n}."""

Zone = Literal["outside_gate", "guard_post", "parking", "loading_bay", "perimeter_road"]


class DetectedObject(BaseModel):
    track_id: str
    type: Literal["person", "car", "pickup_truck", "van", "truck", "other"]
    colour: str
    zone: Zone
    activity: Literal["standing", "walking", "running", "lying_down",
                      "moving", "stopped", "parked", "other"]
    role: Literal["guard", "unknown", "none"]


class Hazard(BaseModel):
    type: Literal["fire", "smoke", "person_down"]
    zone: Zone


class FrameObservation(BaseModel):
    frame_number: int
    summary: str
    objects: list[DetectedObject]
    hazards: list[Hazard]


def load_api_key():
    key = os.environ.get("GEMINI_API_KEY", "")
    secrets = ROOT / ".streamlit" / "secrets.toml"
    if not key and secrets.exists():
        key = tomllib.loads(secrets.read_text(encoding="utf-8-sig")).get("GEMINI_API_KEY", "")
    if not key or key == "paste-your-key-here":
        sys.exit("No API key found. Add GEMINI_API_KEY to .streamlit/secrets.toml")
    return key


def analyse_clip(client, image_paths, rounds=3, models=MODELS):
    """Send all frames of one clip. Returns (one observation per frame, model used)."""
    n = len(image_paths)
    parts = [PROMPT.format(n=n)]
    for i, path in enumerate(image_paths, 1):
        parts.append(f"Frame {i}:")
        parts.append(types.Part.from_bytes(data=path.read_bytes(), mime_type="image/jpeg"))
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=list[FrameObservation],
    )
    for round_no in range(rounds):
        if round_no:
            print(f"  All models failed. Waiting {30 * round_no}s")
            time.sleep(30 * round_no)
        for model in models:
            try:
                found = client.models.generate_content(
                    model=model, contents=parts, config=config).parsed
            except errors.APIError as e:
                if e.code not in PROBLEMS:  # e.g. wrong key: another model won't help
                    raise
                print(f"  {model}: {PROBLEMS[e.code]} ({e.code}), trying the next model")
                continue
            if found and [f.frame_number for f in found] == list(range(1, n + 1)):
                return found, model
            print(f"  {model}: incomplete answer, trying the next model")
    raise SystemExit("No model could answer. Finished clips are saved; run this again later.")


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--redo", nargs="*", metavar="CLIP", help="clips to analyse again (none = all)")
    args.add_argument("--model", help="use only this model")
    args = args.parse_args()

    frames = pd.read_csv(DATA / "frames.csv")
    redo = args.redo if args.redo is None or args.redo else list(frames["clip_id"].unique())
    # Old answers stay in place until a new answer has arrived
    done = json.loads(OUTPUT.read_text(encoding="utf-8")) if OUTPUT.exists() else {}
    client = genai.Client(api_key=load_api_key())

    for clip_id, group in frames.groupby("clip_id"):
        if clip_id not in (redo or []) and all(f in done for f in group["frame_id"]):
            print(f"{clip_id}: already analysed, skipped")
            continue
        print(f"{clip_id}: analysing {len(group)} frames...")
        found, model = analyse_clip(client, [DATA / p for p in group["image"]],
                                    models=[args.model] if args.model else MODELS)
        for frame_id, observation in zip(group["frame_id"], found):
            done[frame_id] = {**observation.model_dump(exclude={"frame_number"}), "model": model}
        # Save after every clip, so an error later does not lose finished work
        OUTPUT.write_text(json.dumps(done, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"  answered by: {model}")
        print(f"  first frame: {found[0].summary}\n  last frame:  {found[-1].summary}")
    print(f"Done: {len(done)} frames in data/observations.json")


if __name__ == "__main__":
    main()
