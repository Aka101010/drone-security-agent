# Drone Security Analyst Agent: Feature Spec

## 1. Value to the property owner

A warehouse owner cannot watch a drone feed all day. This agent watches it for them. It records what happens on the site, alerts them when something needs attention, and answers questions such as "Did the blue truck leave today?" without anyone replaying the video.

## 2. The property

A small fenced warehouse monitored daily by one docked drone. The drone hovers where it can see the whole site, so one frame can cover several zones. Each detected object gets its own zone; telemetry gives the drone's position, altitude and battery.

| Zone | What it is | Who should be there |
|---|---|---|
| Outside gate | Driveway in front of the gate | Anyone, briefly |
| Guard post | Booth just inside the gate | The guard, day and night |
| Parking | Yard and parking bays | Staff and visitors |
| Loading bay | Ramp and warehouse door | Workers and delivery vehicles |
| Perimeter road | Public road along the back fence | Passing traffic |

Night hours are 22:00 to 05:00.

## 3. Key requirements

1. **Understand and remember.** Combine each video frame with the telemetry for the same time, identify people, vehicles and activity, and use earlier events as context.
2. **Alert straight away.** Check every frame against clear rules. Each alert gives the time, zone, reason, severity and a recommended drone action.
3. **Make the video searchable.** Store every frame with its timestamp so it can be found by time or by object.

## 4. Alert rules

| ID | Rule | Severity | Recommended drone action |
|---|---|---|---|
| R1 | A person stays outside the gate for 60 seconds or more at night | High | Hold position and keep the person in view |
| R2 | A vehicle stays on the perimeter road for 30 seconds or more at night | High | Move closer and capture the vehicle |
| R3 | The same vehicle enters the gate twice in one day | Low | Continue patrol and flag for review |
| R4 | Fire or smoke is visible, or a person is lying on the ground, in any zone | Critical | Hold position and notify the owner |

The guard at the guard post never triggers R1. If the battery is below 25%, the recommended action becomes "Return to dock" and the alert is still sent.

## 5. Video scenario

| Clip | Simulated start | Time scale | What happens | Expected result |
|---|---|---|---|---|
| C1 Car_enteringthe_gate | 28 Dec, 09:00 | 1x | Dark blue pickup enters and drives to the loading bay | Log, no alert |
| C2 Car_comingout_warehouse | 28 Dec, 14:30 | 1x | Dark blue pickup leaves the warehouse and the site | Log, no alert |
| C3 person_loetaring | 29 Dec, 00:00 | 10x | Person waits outside the gate while the guard stands inside | **R1** at 00:01 |
| C4 person_unknown_car | 29 Dec, 00:20 | 10x | Person outside the gate; dark cars stay on the perimeter road | **R1** and **R2** |
| C5 fire_sudden | 29 Dec, 00:40 | 1x | Explosion and fire at the guard post | **R4**, action "Return to dock" (battery under 25%) |

## 6. Text-frame scenario

A separate simulated day (30 Dec) in `data/text_frames.csv`. It covers cases the clips do not show.

| Time | Zone | Frame description | Expected result |
|---|---|---|---|
| 00:00 | Outside gate | Person standing near the gate, guard at the booth | Log |
| 00:01 | Outside gate | Person still standing there | **R1** for the person, nothing for the guard |
| 09:00 | Outside gate, then loading bay | Blue pickup arrives and drives in | Log, visit 1 |
| 12:05 and 12:06 | Outside gate | Person waiting | Log, no alert because it is daytime |
| 14:30 | Outside gate | Blue pickup drives away | Log, length of stay |
| 15:10 | Outside gate, then loading bay | Blue pickup arrives again | **R3** |
| 16:00 | Parking | Empty yard | Frame indexed, no objects |
| 18:00 | Parking | Person lying on the ground | **R4** |

## 7. Assumptions

- The video clips are AI-generated and the telemetry is simulated. Neither comes from a real drone.
- R2 uses how long a vehicle stays in view, not the word "stopped" from the vision model, because the models kept calling the stopped cars in C4 "moving".
- At 10x, one video second stands for 10 simulated seconds, so a 10-second clip can show loitering.
- Vehicles are matched by colour and type, not number plate, so two similar trucks could be confused.
- The agent recommends drone actions but does not fly the drone.

## 8. Out of scope

Live drone control, face recognition, number plate reading and multiple drones.
