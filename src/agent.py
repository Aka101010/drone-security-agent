"""The agent's memory and alert rules. No AI model is used here, so every alert can be explained.

Frames go in one at a time, in time order, as they would from a live drone:
    agent = SecurityAgent()
    events, alerts = agent.process(frame)
"""
from datetime import timedelta

NIGHT_START, NIGHT_END = 22, 5
LOITER_SECONDS = 60          # R1
VEHICLE_WAIT_SECONDS = 30    # R2
LOW_BATTERY = 25
CONTEXT_WINDOW = timedelta(hours=1)
MAX_GAP = timedelta(seconds=90)      # unseen for longer than this = a new stay
HAZARD_GAP = timedelta(minutes=5)    # unseen for longer than this = a new incident

VEHICLES = {"car", "pickup_truck", "van", "truck"}
INSIDE = {"guard_post", "parking", "loading_bay"}
ZONE_TEXT = {"outside_gate": "outside the gate", "guard_post": "at the guard post",
             "parking": "in the parking area", "loading_bay": "at the loading bay",
             "perimeter_road": "on the perimeter road"}
SEVERITY = {"R1": "High", "R2": "High", "R3": "Low", "R4": "Critical"}
ACTION = {"R1": "Hold position and keep the person in view",
          "R2": "Move closer and capture the vehicle",
          "R3": "Continue patrol and flag for review",
          "R4": "Hold position and notify the owner"}


def is_night(t):
    return t.hour >= NIGHT_START or t.hour < NIGHT_END


def identity(obj):
    """Name used to recognise the same object later: "dark blue" and "blue" both count as blue."""
    if obj["type"] == "person":  # the colour describes clothing
        return f"person in {obj['colour'].lower()} clothing" if obj["colour"] else "person"
    colour = obj["colour"].lower().split()[-1] if obj["colour"] else ""
    return f"{colour} {obj['type'].replace('_', ' ')}".strip()


class SecurityAgent:
    def __init__(self):
        self.tracks = {}       # (clip, track id) -> where it is and since when
        self.parked = set()    # parked vehicles already logged
        self.entries = {}      # (source, day, identity) -> entry times
        self.hazards = {}      # (source, kind) -> last time seen
        self.alerts = []       # everything raised so far, used as context

    def process(self, frame):
        """frame: frame_id, source, clip_id, timestamp, battery_pct, objects, hazards"""
        self.frame, self.new_events, self.new_alerts = frame, [], []
        for obj in frame["objects"]:
            self._update_track(obj)
        for hazard in frame["hazards"]:
            self._check_hazard(hazard)
        self.alerts += self.new_alerts
        return self.new_events, self.new_alerts

    # ---------- memory ----------
    def _update_track(self, obj):
        now, zone, name = self.frame["timestamp"], obj["zone"], identity(obj)
        key = (self.frame["clip_id"], obj["track_id"])
        track = self.tracks.get(key)
        if track and obj["type"] == "person" and now - track["last_seen"] > MAX_GAP:
            track = None  # too long ago to assume it is the same person
        if track and track["role"] == "guard":
            obj = {**obj, "role": "guard"}  # a guard stays a guard after leaving the booth
        who = "Guard" if obj["role"] == "guard" else name.capitalize()

        if track is None:
            parked = (self.frame["source"], name, zone)
            if obj["activity"] != "parked" or parked not in self.parked:
                self._event("seen", obj, f"{who} spotted {ZONE_TEXT[zone]}")
            if obj["activity"] == "parked":
                self.parked.add(parked)
        elif track["zone"] != zone:
            if obj["type"] in VEHICLES and track["zone"] == "outside_gate" and zone in INSIDE:
                self._vehicle_entered(obj, name, now)
            elif obj["type"] in VEHICLES and track["zone"] in INSIDE and zone == "outside_gate":
                self._vehicle_left(obj, name, now)
            else:
                self._event("moved", obj, f"{who} is now {ZONE_TEXT[zone]}")

        if track is None or track["zone"] != zone or now - track["last_seen"] > MAX_GAP:
            track = {"zone": zone, "since": now, "alerted": False}
        track["role"] = obj["role"]
        track["last_seen"] = now
        self.tracks[key] = track
        self._check_waiting(obj, name, track, now)

    def _vehicle_entered(self, obj, name, now):
        visits = self.entries.setdefault((self.frame["source"], now.date(), name), [])
        visits.append(now)
        self._event("entered", obj, f"{name.capitalize()} entered the site (visit {len(visits)} today)")
        if len(visits) == 2:  # R3
            self._alert("R3", obj["zone"], f"{name.capitalize()} entered twice today",
                        f"Entries at {visits[0]:%H:%M} and {visits[1]:%H:%M}")

    def _vehicle_left(self, obj, name, now):
        visits = self.entries.get((self.frame["source"], now.date(), name))
        text = f"{name.capitalize()} left the site"
        if visits:
            minutes = int((now - visits[-1]).total_seconds() // 60)
            text += f" (entered at {visits[-1]:%H:%M}, stayed {minutes // 60}h {minutes % 60}m)"
        self._event("left", obj, text)

    # ---------- alert rules ----------
    def _check_waiting(self, obj, name, track, now):
        waited = (now - track["since"]).total_seconds()
        if track["alerted"] or not is_night(now):
            return
        if (obj["type"] == "person" and obj["role"] != "guard"
                and obj["zone"] == "outside_gate" and waited >= LOITER_SECONDS):
            track["alerted"] = True
            self._alert("R1", obj["zone"], "Person loitering outside the gate",
                        f"{name.capitalize()} there for {waited:.0f}s at night")
        elif (obj["type"] in VEHICLES and obj["zone"] == "perimeter_road"
                and waited >= VEHICLE_WAIT_SECONDS):
            track["alerted"] = True
            self._alert("R2", obj["zone"], "Vehicle lingering on the perimeter road",
                        f"{name.capitalize()} there for {waited:.0f}s at night")

    def _check_hazard(self, hazard):
        now = self.frame["timestamp"]
        kind = "person_down" if hazard["type"] == "person_down" else "fire"  # fire + smoke = one incident
        key = (self.frame["source"], kind)
        last = self.hazards.get(key)
        self.hazards[key] = now
        if last is None or now - last > HAZARD_GAP:
            what = {"person_down": "Person lying on the ground"}.get(
                hazard["type"], f"{hazard['type'].capitalize()} detected")
            where = ZONE_TEXT[hazard["zone"]]
            self._event("hazard", {"track_id": kind, "zone": hazard["zone"]}, f"{what} {where}")
            self._alert("R4", hazard["zone"], f"{what} {where}", "Visible in the frame")

    # ---------- output ----------
    def _event(self, kind, obj, text):
        f = self.frame
        self.new_events.append({"frame_id": f["frame_id"], "source": f["source"],
                                "timestamp": f["timestamp"], "kind": kind,
                                "track_id": obj["track_id"], "zone": obj["zone"], "text": text})

    def _alert(self, rule, zone, text, reason):
        f, now = self.frame, self.frame["timestamp"]
        battery = f.get("battery_pct")
        action = ACTION[rule]
        if battery is not None and battery < LOW_BATTERY:
            action = f"Return to dock (battery {battery:.0f}%)"
            if rule == "R4":
                action += " and notify the owner"
        earlier = [a for a in self.alerts + self.new_alerts
                   if a["source"] == f["source"] and now - a["timestamp"] <= CONTEXT_WINDOW]
        lines = [f"{a['timestamp']:%H:%M} {a['text']}" for a in earlier]
        context = "; ".join(dict.fromkeys(lines))  # two cars at 00:20 are listed once
        self.new_alerts.append({"frame_id": f["frame_id"], "source": f["source"], "timestamp": now,
                                "rule": rule, "severity": SEVERITY[rule], "zone": zone, "text": text,
                                "reason": reason, "action": action, "context": context})
