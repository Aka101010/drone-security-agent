"""Follow-up questions and one-sentence summaries.

The model does not get the whole database. It gets search tools and decides what to look up,
so this still works when there are millions of frames.

Run:  python src/assistant.py     (writes data/summaries.json)
"""
import json
import time
from datetime import datetime
from pathlib import Path

from google import genai
from google.genai import errors, types
from pydantic import BaseModel

import database
from agent import ZONE_TEXT
from analyse_frames import MODELS, PROBLEMS, load_api_key

SUMMARIES = Path(__file__).resolve().parent.parent / "data" / "summaries.json"
MAX_FRAMES = 40
RECENT = 30  # newest alerts and events the model always sees
FILLER = {"the", "a", "an", "any", "before", "after"}
# Chat needs quick answers, so the fast models go first
CHAT_MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.6-flash"]
REQUEST_SECONDS = 15  # give up on one request after this long
TOTAL_SECONDS = 30    # start no new model after this long

INSTRUCTIONS = """You are a drone security analyst answering the owner of a small warehouse.
Use only the alerts and events below and what the tools return. Use the tools for frame details,
counts and anything not listed below. If a search finds nothing, try a broader one before saying so. Give times as HH:MM. Answer in 1 to 4 short sentences.
Zones: outside_gate, guard_post, parking, loading_bay, perimeter_road.
You are looking at the {source} records, from {start} to {end}.

Latest alerts:
{alerts}

Latest events:
{events}"""


def make_tools(db, source, used):
    """Search functions the model may call. `used` collects the calls, to show them on screen."""

    def find_frames(object_name: str = "", zone: str = "", start_time: str = "", end_time: str = "") -> dict:
        """Find video frames by object, zone or time.

        Args:
            object_name: words such as "truck", "blue pickup", "person" or "fire". Empty for any.
            zone: one zone name, or empty for any.
            start_time: earliest time, as YYYY-MM-DD HH:MM:SS, or empty.
            end_time: latest time, as YYYY-MM-DD HH:MM:SS, or empty.
        """
        used.append("find_frames(" + (", ".join(
            v for v in (object_name, zone, start_time and f"from {start_time}", end_time and f"to {end_time}") if v)
            or "all") + ")")
        # Models phrase searches in many ways, so accept them or explain; never return a misleading zero
        words = " ".join(w for w in object_name.lower().replace("_", " ").split() if w not in FILLER)
        zone = zone.strip().lower().replace(" ", "_")
        if zone and zone not in ZONE_TEXT:
            return {"error": f"Unknown zone. Use one of: {', '.join(ZONE_TEXT)}"}
        try:
            start, end = [t and str(datetime.fromisoformat(t).replace(tzinfo=None)) for t in (start_time, end_time)]
        except ValueError:
            return {"error": "Times must include the date, as YYYY-MM-DD HH:MM:SS"}

        def search(**limits):
            rows = database.search_frames(db, words, source=source, **limits)
            if not rows and words:  # e.g. "explosion" is not an object type, but is in a description
                rows = [r for r in database.search_frames(db, source=source, **{k: v for k, v in limits.items()
                                                                                if k != "zone"})
                        if all(w in r["summary"].lower() for w in words.split())]
            return rows

        rows = search(zone=zone, start=start, end=end)
        result = {"total_found": len(rows),
                  "frames": [{k: r[k] for k in ("frame_id", "timestamp", "summary")} for r in rows[:MAX_FRAMES]]}
        if not rows and (zone or start or end):
            result["note"] = f"{len(search())} frames match without the zone and time limits"
        return result

    def list_events() -> list[dict]:
        """List everything logged: objects first seen, vehicles entering and leaving, movements, hazards."""
        used.append("list_events()")
        return [{k: r[k] for k in ("timestamp", "zone", "text")} for r in database.list_rows(db, "events", source)]

    def list_alerts() -> list[dict]:
        """List all alerts with severity, reason, recommended drone action and earlier related alerts."""
        used.append("list_alerts()")
        return [{k: r[k] for k in ("timestamp", "severity", "text", "reason", "action", "context")}
                for r in database.list_rows(db, "alerts", source)]

    return [find_frames, list_events, list_alerts]


def ask(client, db, question, source="video", history=()):
    """Returns (answer, list of lookups). Raises RuntimeError if no model is available."""
    start, end = db.execute("SELECT min(timestamp), max(timestamp) FROM frames WHERE source = ?",
                            [source]).fetchone()
    alerts, events = ["\n".join(f"- {r['timestamp']} {r['text']}" for r in
                                database.list_rows(db, table, source)[-RECENT:]) for table in ("alerts", "events")]
    instructions = INSTRUCTIONS.format(source=source, start=start, end=end, alerts=alerts, events=events)
    messages = [types.Content(role="user" if m["role"] == "user" else "model",
                              parts=[types.Part(text=m["text"])]) for m in history]
    messages.append(types.Content(role="user", parts=[types.Part(text=question)]))
    began = time.monotonic()
    for model in CHAT_MODELS:
        if time.monotonic() - began > TOTAL_SECONDS:
            break
        used = []
        config = types.GenerateContentConfig(
            http_options=types.HttpOptions(timeout=int(REQUEST_SECONDS * 1000)),
            system_instruction=instructions,
            tools=make_tools(db, source, used))
        try:
            answer = client.models.generate_content(model=model, contents=messages, config=config).text
        except errors.APIError as e:
            if e.code not in PROBLEMS:
                raise RuntimeError(f"Gemini refused the request ({e.code})") from e
            continue
        except Exception as e:  # too slow or connection lost; the error type depends on the SDK version
            print(f"{model}: {type(e).__name__}")
            continue
        if answer:
            return answer, used
    raise RuntimeError("Gemini is busy or too slow right now")


def answer_without_ai(db, question, source="video"):
    """Plain database answer, used when Gemini is unavailable."""
    q = question.lower()
    if "before" in q and "fire" in q:
        fire = next((a for a in database.list_rows(db, "alerts", source) if a["text"].startswith("Fire")), None)
        if fire:
            earlier = fire["context"] or "No alerts in the hour before it."
            return f"Fire started at {fire['timestamp'][11:16]}. Alerts in the hour before: {earlier}"
    if "alert" in q:
        rows = database.list_rows(db, "alerts", source)
        return "\n".join(f"- {r['timestamp'][11:16]} {r['text']}" for r in rows) or "No alerts."
    for word in ("truck", "car", "van", "person", "fire", "smoke"):
        if word in q:
            rows = database.search_frames(db, word, source=source)
            if not rows:
                return f"No frames show a {word}."
            return (f"{len(rows)} frames show: {word}. First at {rows[0]['timestamp'][5:16]}, "
                    f"last at {rows[-1]['timestamp'][5:16]}.")
    rows = db.execute("SELECT DISTINCT o.colour || ' ' || replace(o.type, '_', ' ') AS name FROM objects o "
                      "JOIN frames f USING (frame_id) WHERE f.source = ? ORDER BY name", [source])
    return "Objects seen: " + ", ".join(r["name"].strip() for r in rows)


class ClipSummary(BaseModel):
    clip_id: str
    sentence: str


class Summaries(BaseModel):
    overall: str
    clips: list[ClipSummary]


def write_summaries(client, db):
    record = {"frames": [{k: f[k] for k in ("clip_id", "timestamp", "summary")}
                         for f in database.search_frames(db, source="video")],
              "alerts": [{k: a[k] for k in ("timestamp", "text", "action")}
                         for a in database.list_rows(db, "alerts", "video")]}
    prompt = ("Summarise this drone security record for the warehouse owner. Write exactly one sentence "
              "for the whole record and one sentence per clip. Use only facts in the record.\n"
              + json.dumps(record))
    config = types.GenerateContentConfig(response_mime_type="application/json", response_schema=Summaries)
    for model in MODELS:
        try:
            result = client.models.generate_content(model=model, contents=prompt, config=config).parsed
        except errors.APIError as e:
            if e.code not in PROBLEMS:
                raise
            print(f"  {model}: {PROBLEMS[e.code]} ({e.code}), trying the next model")
            continue
        if result:
            data = {"model": model, "overall": result.overall,
                    "clips": {c.clip_id: c.sentence for c in result.clips}}
            SUMMARIES.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            return data
    raise SystemExit("No model could answer. Run this again later.")


if __name__ == "__main__":
    data = write_summaries(genai.Client(api_key=load_api_key()), database.connect())
    print(f"Saved data/summaries.json (by {data['model']})\n{data['overall']}")
