import json
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
from pathlib import Path

import pytest
from google import genai

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import assistant
import database
from build_index import build
from text_frames import load_text_frames


@pytest.fixture
def db():
    db = database.connect(":memory:")
    build(db, load_text_frames(ROOT / "data" / "text_frames.csv"))
    return db


@pytest.fixture
def fake_gemini():
    """A local server that plays Gemini: busy once, then asks for a lookup, then answers."""
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            n = len(requests)
            if n == 1:
                status, body = 503, {"error": {"code": 503, "message": "overloaded", "status": "UNAVAILABLE"}}
            else:
                part = ({"functionCall": {"name": "find_frames", "args": {"object_name": "truck"}}}
                        if n == 2 else {"text": "The truck came twice."})
                status, body = 200, {"candidates": [{"content": {"role": "model", "parts": [part]}}]}
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps(body).encode())

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = genai.Client(api_key="test", http_options={"base_url": f"http://127.0.0.1:{server.server_port}"})
    yield client, requests
    server.shutdown()


def test_agent_looks_up_the_database_before_answering(db, fake_gemini):
    client, requests = fake_gemini
    answer, used = assistant.ask(client, db, "How often did the truck come?", source="text")
    assert answer == "The truck came twice."
    assert used == ["find_frames(truck)"]
    assert '"total_found": 5' in json.dumps(requests[-1])


def test_model_always_sees_the_alerts(db, fake_gemini):
    client, requests = fake_gemini
    assistant.ask(client, db, "What happened?", source="text")
    assert "Person lying on the ground" in json.dumps(requests[-1]["systemInstruction"])


@pytest.fixture
def find_frames():
    """Search over a tiny video record with one fire frame."""
    db = database.connect(":memory:")
    build(db, [{"frame_id": "V", "source": "video", "clip_id": "V", "timestamp": datetime(2026, 12, 29, 0, 40, 2),
                "summary": "An explosion erupts", "battery_pct": 24, "objects": [],
                "hazards": [{"type": "fire", "zone": "guard_post"}]}])
    return assistant.make_tools(db, "video", [])[0]


@pytest.mark.parametrize("search", [
    {"object_name": "fire"}, {"object_name": "the fire"}, {"object_name": "before fire"},
    {"object_name": "explosion"}, {"object_name": "fire", "zone": "guard post"},
    {"object_name": "fire", "start_time": "2026-12-29T00:00:00"},
])
def test_fire_is_found_however_it_is_asked(find_frames, search):
    assert find_frames(**search)["total_found"] == 1


def test_bad_or_narrow_search_is_explained(find_frames):
    assert "error" in find_frames(object_name="fire", end_time="00:40")
    assert "1 frames match without" in find_frames(object_name="fire", end_time="2026-12-29 00:30:00")["note"]


def test_slow_gemini_does_not_hang(db, monkeypatch):
    class SlowHandler(BaseHTTPRequestHandler):
        def do_POST(self):
            time.sleep(1)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), SlowHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    client = genai.Client(api_key="test", http_options={"base_url": f"http://127.0.0.1:{server.server_port}"})
    monkeypatch.setattr(assistant, "REQUEST_SECONDS", 0.2)
    began = time.monotonic()
    with pytest.raises(RuntimeError):
        assistant.ask(client, db, "Any alerts?", source="text")
    assert time.monotonic() - began < 5
    server.shutdown()


def test_answers_without_ai(db):
    assert "loitering" in assistant.answer_without_ai(db, "any alerts?", "text")
    assert "5 frames" in assistant.answer_without_ai(db, "was there a truck?", "text")
    assert "blue pickup truck" in assistant.answer_without_ai(db, "what objects were there?", "text")
