"""Turn text frames such as "Blue pickup truck arrives at the gate" into the same format as video frames."""
import pandas as pd

TYPES = {"pickup": "pickup_truck", "truck": "truck", "van": "van", "car": "car",
         "person": "person", "guard": "person"}
COLOURS = ["blue", "white", "black", "red", "silver", "grey", "green"]
ACTIVITIES = {"lying": "lying_down", "standing": "standing", "walk": "walking",
              "drives": "moving", "arrives": "moving", "parked": "parked"}


def first_match(words, options, default):
    return next((value for key, value in options.items() if any(w.startswith(key) for w in words)), default)


def parse(description, zone):
    words = description.lower().split()
    hazards = [{"type": h, "zone": zone} for h in ("fire", "smoke") if h in words]
    kind = first_match(words, TYPES, None)
    if kind is None:
        return [], hazards
    colour = next((c for c in COLOURS if c in words), "")
    role = "none" if kind != "person" else "guard" if "guard" in words else "unknown"
    activity = first_match(words, ACTIVITIES, "other")
    obj = {"track_id": f"{colour}_{kind}_{role}".strip("_"), "type": kind, "colour": colour,
           "zone": zone, "activity": activity, "role": role}
    if activity == "lying_down" and kind == "person":
        hazards.append({"type": "person_down", "zone": zone})
    return [obj], hazards


def load_text_frames(path):
    rows = pd.read_csv(path, parse_dates=["timestamp"])
    frames = []
    for i, r in enumerate(rows.itertuples()):
        objects, hazards = parse(r.description, r.zone)
        frames.append({"frame_id": f"T_{i:02d}", "source": "text", "clip_id": "T",
                       "timestamp": r.timestamp.to_pydatetime(), "summary": r.description,
                       "battery_pct": float(r.battery_pct), "objects": objects, "hazards": hazards})
    return frames
