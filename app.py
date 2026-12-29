"""Streamlit dashboard. Run:  streamlit run app.py"""
import json
import os
import sys
from datetime import datetime, time, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
sys.path.insert(0, str(ROOT / "src"))
import assistant
import build_index
import database
import live_checks
from agent import ACTION, SEVERITY, ZONE_TEXT, SecurityAgent
from text_frames import parse

MAX_QUESTIONS = 15  # per visitor, because the app is public and shares one API key
COLOURS = {"Critical": "red", "High": "orange", "Low": "blue"}
ZONES = {z: z.replace("_", " ").capitalize() for z in ZONE_TEXT}

st.set_page_config(page_title="Drone Security Analyst", page_icon="🛰️", layout="wide")


@st.cache_resource
def prepare_database():
    """Build the index from the saved results if it is not there yet."""
    if not database.DB_PATH.exists():
        with database.connect() as new_db:
            build_index.build(new_db, build_index.load_video_frames()
                              + build_index.load_text_frames(DATA / "text_frames.csv"))


def get_client():
    try:
        key = st.secrets.get("GEMINI_API_KEY", "")
    except FileNotFoundError:
        key = os.environ.get("GEMINI_API_KEY", "")
    if key and key != "paste-your-key-here":
        return assistant.genai.Client(api_key=key)
    return None


def nice_time(text):
    return datetime.fromisoformat(text).strftime("%d %b, %H:%M:%S")


def show_alert(a, frames):
    frame = frames[a["frame_id"]]
    with st.container(border=True):
        left, right = st.columns([1, 2])
        if frame["image"]:
            left.image(str(DATA / frame["image"]))
        else:
            left.caption("Text frame")
            left.write(f"“{frame['summary']}”")
        right.markdown(f":{COLOURS[a['severity']]}-badge[{a['severity']}] **{a['text']}**")
        right.caption(f"{nice_time(a['timestamp'])} · Rule {a['rule']} · {a['reason']}")
        right.markdown(f"**Recommended action:** {a['action']}")
        if a["context"]:
            right.markdown("**Earlier in the last hour:** " + a["context"])


prepare_database()
db = database.connect()
summaries = json.loads(assistant.SUMMARIES.read_text(encoding="utf-8")) if assistant.SUMMARIES.exists() else {}

st.title("Drone Security Analyst")
source = st.segmented_control(
    "Data", ["video", "text"], default="video", required=True,
    format_func={"video": "Video clips", "text": "Text-frame scenario"}.get)
if source == "video":
    st.caption("AI-generated clips with simulated telemetry. One frame per second, described by Gemini.")
    if summaries:
        st.info(summaries["overall"], icon="📝")
else:
    st.caption("Frames written as text, for cases the clips do not show. No vision model is used.")

frames = {f["frame_id"]: f for f in database.search_frames(db, source=source)}
events = database.list_rows(db, "events", source)
alerts = database.list_rows(db, "alerts", source)

for column, (label, value) in zip(st.columns(4), [
        ("Frames indexed", len(frames)), ("Events logged", len(events)), ("Alerts", len(alerts)),
        ("Critical alerts", sum(a["severity"] == "Critical" for a in alerts))]):
    column.metric(label, value, border=True)

names = ["Alerts", "Event log", "Search frames", "Ask the agent", "Try it live", "How it works"]
names.insert(1, "Watch clips" if source == "video" else "Input frames")
tabs = dict(zip(names, st.tabs(names)))

with tabs["Alerts"]:
    order = st.segmented_control("Order", ["Newest first", "Oldest first"], default="Newest first", required=True)
    for alert in (reversed(alerts) if order == "Newest first" else alerts):
        show_alert(alert, frames)

if source == "video":
    with tabs["Watch clips"]:
        clips = pd.read_csv(DATA / "clips.csv").set_index("clip_id")
        clip_id = st.selectbox("Clip", clips.index, format_func=lambda c: (
            f"{c}: {clips.loc[c, 'title']} ({nice_time(clips.loc[c, 'start_time'])})"))
        in_clip = [f for f in frames.values() if f["clip_id"] == clip_id]
        left, right = st.columns([3, 2])
        left.video(str(DATA / clips.loc[clip_id, "file"]))
        if summaries.get("clips", {}).get(clip_id):
            left.markdown(f"**Summary:** {summaries['clips'][clip_id]}")
        left.caption(f"1 video second = {clips.loc[clip_id, 'time_scale']} simulated second(s)")
        right.dataframe(pd.DataFrame([{
            "Second": int(f["video_second"]), "What the agent saw": f["summary"],
            "Altitude (m)": f["altitude_m"], "Battery (%)": f["battery_pct"]} for f in in_clip]),
            hide_index=True, height=420)
        right.caption(f"Described by {in_clip[0]['model']}")

else:
    with tabs["Input frames"]:
        st.write("The text descriptions and telemetry the agent receives, one frame at a time.")
        st.dataframe(pd.DataFrame([{
            "Frame": f"Frame {i}", "Description": f["summary"],
            "Telemetry": f"Time {f['timestamp'][11:16]}, location: {ZONES[zone].lower()}, battery {f['battery_pct']:.0f}%"}
            for i, (f, zone) in enumerate(zip(frames.values(), pd.read_csv(DATA / "text_frames.csv")["zone"]), 1)]),
            hide_index=True)

with tabs["Event log"]:
    st.dataframe(pd.DataFrame([{"Time": nice_time(e["timestamp"]), "Event": e["text"],
                                "Zone": ZONES[e["zone"]], "Frame": e["frame_id"]} for e in events]),
                 hide_index=True)

with tabs["Search frames"]:
    a, b, c = st.columns(3)
    words = a.text_input("Object", placeholder="truck, blue pickup, person, fire")
    zone = b.selectbox("Zone", [None, *ZONES], format_func=lambda z: ZONES.get(z, "Any zone"))
    stamps = [datetime.fromisoformat(f["timestamp"]) for f in frames.values()]
    moments = sorted({t.replace(second=0) for t in stamps} | {max(stamps) + timedelta(seconds=1)})
    start, end = c.select_slider("Time", moments, value=(moments[0], moments[-1]),
                                 format_func=lambda t: t.strftime("%d %b %H:%M"), key=f"time_{source}")
    found = database.search_frames(db, words, zone, start, end, source)
    st.write(f"**{len(found)}** of {len(frames)} frames match")
    columns = st.columns(3)
    for i, f in enumerate(found):
        with columns[i % 3].container(border=True):
            if f["image"]:
                st.image(str(DATA / f["image"]))
            st.caption(f"{f['frame_id']} · {nice_time(f['timestamp'])}")
            st.write(f["summary"])

with tabs["Ask the agent"]:
    chats = st.session_state.setdefault("chats", {"video": [], "text": []})
    chat = chats[source]
    st.caption("Try: What objects were in the video? · Did the blue truck leave? · What happened before the fire?")
    for message in chat:
        with st.chat_message(message["role"]):
            st.write(message["text"])
            if message.get("note"):
                st.caption(message["note"])
    asked = sum(m["role"] == "user" for c in chats.values() for m in c)
    if question := st.chat_input("Ask about the recording", max_chars=300, disabled=asked >= MAX_QUESTIONS):
        st.chat_message("user").write(question)
        with st.chat_message("assistant"), st.spinner("Checking the records"):
            try:
                client = get_client()
                if client is None:
                    raise RuntimeError("No API key is set")
                answer, used = assistant.ask(client, db, question, source, chat)
                note = "Looked up: " + ", ".join(used) if used else "Used the alert and event log"
            except Exception as e:  # keep the demo usable whatever happens to the API
                answer = assistant.answer_without_ai(db, question, source)
                note = f"{e if isinstance(e, RuntimeError) else 'Gemini could not be reached'}. Direct database answer."
        chat += [{"role": "user", "text": question}, {"role": "assistant", "text": answer, "note": note}]
        st.rerun()
    if asked >= MAX_QUESTIONS:
        st.caption(f"Limit of {MAX_QUESTIONS} questions reached. Reload the page to start again.")

with tabs["Try it live"]:
    st.write("Describe what the drone sees and the alert rules run on it straight away.")
    with st.form("live"):
        text = st.text_input("Frame description", "Person standing near the gate", max_chars=200)
        a, b, c, d = st.columns(4)
        live_zone = a.selectbox("Zone", list(ZONES), format_func=ZONES.get)
        live_time = b.time_input("Time", time(0, 0))
        seconds = c.slider("Stays for (seconds)", 0, 180, 90, step=10)
        battery = d.slider("Drone battery (%)", 5, 100, 80)
        run = st.form_submit_button("Run the agent", type="primary")
    if run:
        objects, hazards = parse(text, live_zone)
        agent, log = SecurityAgent(), []
        begin = datetime.combine(datetime(2026, 12, 31), live_time)
        for s in range(0, seconds + 1, 10):
            new_events, _ = agent.process({
                "frame_id": f"L_{s}", "source": "live", "clip_id": "L", "timestamp": begin + timedelta(seconds=s),
                "battery_pct": battery, "objects": objects, "hazards": hazards})
            log += new_events
        if not objects and not hazards:
            st.warning("Nothing recognised. Use words like person, guard, car, van, truck, fire or lying.")
        for e in log:
            st.write(f"{e['timestamp']:%H:%M:%S} · {e['text']}")
        for al in agent.alerts:
            st.error(f"**{al['severity']}: {al['text']}** at {al['timestamp']:%H:%M:%S}. {al['reason']}.  \n"
                     f"Recommended action: {al['action']}")
        if log and not agent.alerts:
            st.success("Logged. No alert needed.")

with tabs["How it works"]:
    st.subheader("Feature spec")
    st.write("A warehouse owner cannot watch a drone feed all day. This agent watches it for them, records what "
             "happens, and tells them when something needs attention.")
    st.markdown("""
1. **Understand and remember:** match each frame to its telemetry and use earlier events as context.
2. **Alert straight away:** give the time, place, reason, severity and a recommended drone action.
3. **Make the video searchable:** find any frame by time or by object.
""")
    st.subheader("Architecture")
    st.image(str(ROOT / "architecture.png"))
    st.caption("The AI model describes what it sees. Fixed rules decide what is an alert, so every alert can be explained.")
    st.subheader("Alert rules")
    st.table(pd.DataFrame([
        {"Rule": rule, "Raised when": when, "Severity": SEVERITY[rule], "Recommended action": ACTION[rule]}
        for rule, when in {
            "R1": "A person stays outside the gate for 60 seconds or more at night",
            "R2": "A vehicle stays on the perimeter road for 30 seconds or more at night",
            "R3": "The same vehicle enters twice in one day",
            "R4": "Fire, smoke or a person lying on the ground is visible"}.items()]).set_index("Rule"))
    st.caption("Night is 22:00 to 05:00. Below 25% battery, the action becomes: return to dock.")
    st.subheader("Behaviour checks")
    st.write("Runs the real agent on the text frames and compares the result with what should happen.")
    if st.button("Run the checks", type="primary"):
        checks = live_checks.run_checks()
        passed = sum(c[3] for c in checks)
        (st.success if passed == len(checks) else st.error)(f"{passed} of {len(checks)} checks passed")
        st.table(pd.DataFrame([{"Check": c, "Expected": e, "Observed": o, "Result": "Pass" if ok else "Fail"}
                               for c, e, o, ok in checks]).set_index("Check"))

db.close()
