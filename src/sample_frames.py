"""Take 1 frame per second from each clip and match it to telemetry by time.

Run:  python src/sample_frames.py
Output: data/frames/*.jpg and data/frames.csv
"""
from pathlib import Path

import cv2
import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data"
FRAMES_PER_SECOND = 1
MAX_GAP_SECONDS = 2  # a frame with no telemetry this close is left unmatched


def sample_clip(path, clip_id):
    """Save one frame per second. Returns a list of (video_second, file name)."""
    video = cv2.VideoCapture(str(path))
    if not video.isOpened():
        raise FileNotFoundError(f"Cannot open video: {path}")
    every = max(1, round(video.get(cv2.CAP_PROP_FPS) / FRAMES_PER_SECOND))
    saved, i = [], 0
    while True:
        ok, frame = video.read()
        if not ok:
            break
        if i % every == 0:
            second = len(saved) / FRAMES_PER_SECOND
            name = f"{clip_id}_{len(saved):02d}.jpg"
            # imencode + write_bytes also works in folders with special characters
            (DATA / "frames" / name).write_bytes(cv2.imencode(".jpg", frame)[1].tobytes())
            saved.append((second, name))
        i += 1
    video.release()
    return saved


def match_telemetry(frames, telemetry):
    """Give each frame the telemetry reading nearest to it in time."""
    frames = frames.sort_values("timestamp")
    readings = telemetry.sort_values("timestamp")
    return pd.merge_asof(frames, readings, on="timestamp", direction="nearest",
                         tolerance=pd.Timedelta(seconds=MAX_GAP_SECONDS))


def main():
    (DATA / "frames").mkdir(exist_ok=True)
    clips = pd.read_csv(DATA / "clips.csv", parse_dates=["start_time"])
    telemetry = pd.read_csv(DATA / "telemetry.csv", parse_dates=["timestamp"])
    rows = []
    for clip in clips.itertuples():
        for second, name in sample_clip(DATA / clip.file, clip.clip_id):
            rows.append({
                "frame_id": name[:-4],
                "clip_id": clip.clip_id,
                "video_second": second,
                # time_scale 10 means 1 video second = 10 simulated seconds
                "timestamp": clip.start_time + pd.Timedelta(seconds=second * clip.time_scale),
                "image": f"frames/{name}",
            })
    matched = match_telemetry(pd.DataFrame(rows), telemetry)
    matched.to_csv(DATA / "frames.csv", index=False)
    print(f"Saved {len(matched)} frames, {matched['battery_pct'].notna().sum()} matched to telemetry")


if __name__ == "__main__":
    main()
