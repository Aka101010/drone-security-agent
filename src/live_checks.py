"""Behaviour checks a visitor can run from the dashboard. They run the real agent on the text frames."""
from pathlib import Path

import build_index
import database
from text_frames import load_text_frames

TEXT_FRAMES = Path(__file__).resolve().parent.parent / "data" / "text_frames.csv"


def run_checks():
    """Returns a list of (check, expected, observed, passed)."""
    db = database.connect(":memory:")
    build_index.build(db, load_text_frames(TEXT_FRAMES))
    events = [f"{e['timestamp'][11:16]} {e['text']}" for e in database.list_rows(db, "events")]
    alerts = [(a["timestamp"][11:16], a["rule"], a["text"], a["severity"]) for a in database.list_rows(db, "alerts")]

    def alerts_between(start, end):
        return [f"{t} {text}" for t, _, text, _ in alerts if start <= t <= end]

    truck_in = [e for e in events if "pickup truck entered" in e]
    midnight = alerts_between("00:00", "00:10")
    noon = alerts_between("12:00", "12:10")
    repeat = [f"{t} {text}" for t, rule, text, _ in alerts if rule == "R3"]
    down = [f"{t} {text}" for t, _, text, severity in alerts if severity == "Critical"]
    trucks = len(database.search_frames(db, obj="truck"))
    late = len(database.search_frames(db, start="2026-12-30 15:00:00"))
    db.close()

    def row(check, expected, observed, passed):
        shown = "; ".join(observed) if isinstance(observed, list) else str(observed)
        return check, expected, shown or "No alert", passed

    return [
        row("Truck logged correctly", "Entries at 09:00 and 15:10", truck_in,
            [e[:5] for e in truck_in] == ["09:00", "15:10"]),
        row("Alert raised at midnight, for the visitor and not the guard", "One loitering alert at 00:01", midnight,
            len(midnight) == 1 and midnight[0].startswith("00:01 Person loitering")),
        row("Same behaviour at noon stays quiet", "No alert", noon, noon == []),
        row("Same truck entering twice is flagged", "One alert at 15:10", repeat,
            len(repeat) == 1 and repeat[0].startswith("15:10")),
        row("Person lying on the ground is an emergency", "One critical alert at 18:00", down,
            len(down) == 1 and down[0].startswith("18:00")),
        row("Search by object: truck", "5 frames", f"{trucks} frames", trucks == 5),
        row("Search by time: after 15:00", "4 frames", f"{late} frames", late == 4),
    ]
