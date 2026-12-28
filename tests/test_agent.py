import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import database
from agent import SecurityAgent
from build_index import build
from text_frames import load_text_frames

MIDNIGHT = datetime(2026, 12, 29, 0, 0)
NOON = datetime(2026, 12, 29, 12, 0)


def thing(kind="person", zone="outside_gate", role="unknown", colour="red"):
    return {"track_id": "a", "type": kind, "colour": colour, "zone": zone,
            "activity": "standing", "role": role}


def run(steps, battery=80):
    """steps: list of (time, objects, hazards). Returns all alerts."""
    agent = SecurityAgent()
    for i, (t, objects, hazards) in enumerate(steps):
        agent.process({"frame_id": str(i), "source": "video", "clip_id": "X", "timestamp": t,
                       "battery_pct": battery, "objects": objects, "hazards": hazards})
    return agent.alerts


def stay(obj, start, seconds):
    return [(start + timedelta(seconds=s), [obj], []) for s in range(0, seconds + 1, 10)]


def rules(alerts):
    return [a["rule"] for a in alerts]


def test_loitering_at_midnight_raises_one_alert():
    alerts = run(stay(thing(), MIDNIGHT, 120))
    assert rules(alerts) == ["R1"]
    assert alerts[0]["timestamp"] == MIDNIGHT + timedelta(seconds=60)


@pytest.mark.parametrize("obj, start, seconds", [
    (thing(), NOON, 120),                                     # daytime visitor
    (thing(), MIDNIGHT, 50),                                  # too short
    (thing(zone="guard_post", role="guard"), MIDNIGHT, 120),  # the guard
    (thing("car", "perimeter_road"), MIDNIGHT, 20),           # car just passing
    (thing("car", "parking"), MIDNIGHT, 120),                 # parked inside
])
def test_normal_activity_raises_no_alert(obj, start, seconds):
    assert run(stay(obj, start, seconds)) == []


def test_guard_is_still_a_guard_after_leaving_the_booth():
    steps = [(MIDNIGHT - timedelta(seconds=10), [thing(zone="guard_post", role="guard")], [])]
    assert run(steps + stay(thing(), MIDNIGHT, 120)) == []


def test_person_who_leaves_and_returns_is_timed_again():
    steps = stay(thing(), MIDNIGHT, 40) + stay(thing(), MIDNIGHT + timedelta(minutes=10), 40)
    assert run(steps) == []


def test_vehicle_lingering_on_perimeter_road():
    assert rules(run(stay(thing("car", "perimeter_road"), MIDNIGHT, 60))) == ["R2"]


def test_fire_is_one_alert_and_low_battery_changes_action():
    fire = [{"type": "fire", "zone": "guard_post"}, {"type": "smoke", "zone": "guard_post"}]
    alerts = run([(NOON + timedelta(seconds=s), [], fire) for s in range(5)], battery=24)
    assert rules(alerts) == ["R4"]
    assert alerts[0]["action"].startswith("Return to dock")


def test_later_alert_remembers_earlier_one():
    fire = [{"type": "fire", "zone": "guard_post"}]
    alerts = run(stay(thing(), MIDNIGHT, 60) + [(MIDNIGHT + timedelta(minutes=40), [], fire)])
    assert "loitering" in alerts[-1]["context"]


def test_empty_frame():
    assert run([(NOON, [], [])]) == []


@pytest.fixture
def db():
    db = database.connect(":memory:")
    build(db, load_text_frames(ROOT / "data" / "text_frames.csv"))
    return db


def test_text_scenario_alerts(db):
    found = [(a["timestamp"][11:16], a["rule"]) for a in database.list_rows(db, "alerts")]
    assert found == [("00:01", "R1"), ("15:10", "R3"), ("18:00", "R4")]


def test_truck_logged_correctly(db):
    texts = [e["text"] for e in database.list_rows(db, "events")]
    assert "Blue pickup truck entered the site (visit 1 today)" in texts
    assert any(t.startswith("Blue pickup truck left the site (entered at 09:00") for t in texts)


def test_search_by_object_and_time(db):
    assert len(database.search_frames(db, obj="truck")) == 5
    assert len(database.search_frames(db, obj="blue pickup", end="2026-12-30 12:00:00")) == 2
    assert database.search_frames(db, obj="helicopter") == []
