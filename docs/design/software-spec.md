# LeBox software spec v0.1 (21 Nov 2026)

> This is the design record: the software as agreed in November 2026, kept for the reasoning behind it. It is not updated as the code changes. For how things work now, see the [guides](../guides/); for what has run on hardware, see the README's status table and [results](../results/).

Status (4 Dec 2026): implemented, and run on the real box and arm: servo setup, stop-finding calibration, reset, scoring, `lebox-record` and the `lebox` rollout strategy. The standard test is now LeBox-42 (a draft, see [guides/tasks.md](../guides/tasks.md)); it has run on the simulator only.

## Decisions
- The policy never sees box state. Its only inputs are the sensors (cameras, arm state). Box encoder readings are logged alongside each frame for scoring, not as observations.
- Calibration is automatic by default: each servo finds its own hard stops by stall detection, with torque as low as possible so printed parts cannot be snapped. A manual sweep stays as fallback.
- LeRobot version to target: not chosen yet. `lerobot-rollout` and strategy plugins need v0.6.0 or later.

## Architecture
One small library with no knowledge of policies, plus two thin adapters into LeRobot.

| Piece | Job |
|---|---|
| `Board` | List of module descriptors (servo ID, scale, markings). Reads every module in real units; passive (torque off) and drive modes. Talks to hardware only through the `ServoBus` interface; own USB adapter, IDs 1-4. |
| Calibration | Finds stops, sets encoder offset, saves one JSON per board id. |
| Reset | Drives modules to a start state and verifies it. |
| Tasks | Declarative YAML: instruction, start, goal, tolerance, hold time, timeout. |
| Scorer | Pure function of task + encoder trace -> outcome and metrics. |
| `lerobot_strategy_lebox` | Rollout strategy plugin for `lerobot-rollout --strategy.type=lebox`. Episodic loop with the reset timer replaced by a box reset, plus scoring. Box state goes in strategy-owned dataset columns. |
| `lebox-record` | Own teleop recording script on LeRobot's robot, teleoperator and dataset classes (`lerobot-record` has no plugin hook). |
| Report | Success rate and failure breakdown per checkpoint; later an overnight sweep. |

Units shown to the user: switch I / O / II (degrees), dial 0-100 % (0 % at the clockwise stop, CLOSED), plunger 0-4, slider 1-5.

## Calibration routine and its safety rules
Servo: STS3215 C046, listed stall torque 14.4 kg.cm at 7.4 V and 9.2 kg.cm at 6 V. LeBox runs at 5 V; no listed figure, estimate 7 to 8 kg.cm. At full stall that is about 2 kg at the slider and plunger gears (36 and 34.5 mm radius), inside the 3 kg load the parts were sized against, and the dial and switch, which are direct drive, are covered in "Load on the printed stops" below.

Rules:
1. Hard cap in the servo itself: write `Max_Torque_Limit` (EEPROM) during `lebox setup-motors`, so no software fault or power cycle can exceed it. Level set after measuring, about twice the minimum moving torque. To verify on one loose servo: that the cap survives a power cycle and that the working limit starts from it.
2. Find the minimum torque: start near 5 %, raise in small steps until the element just moves; calibrate at that plus a small margin. Store per module as a friction baseline.
3. Creep, never jump: goal only 1 to 2 degrees ahead of the present position at low speed. Small arrival energy, and no long way round if the encoder wrap lies inside the travel.
4. Stop = position unchanged for about 0.2 s. Release torque at once and back off. Never sit in stall.
5. Read back every limit register before enabling torque; refuse to move on a mismatch.
6. Compare measured travel with the design travel (switch 84 deg, dial 274 deg, plunger 20 mm, slider 40.6 mm); reject if more than about 5 % off. Catches a false stop on a tight print.
7. Working range = stops minus a margin (switch +-40 of +-42 deg, dial +-135 of +-137 deg).
8. First runs: one bare servo on the desk, then one module at a time with a hand on the power plug.

As implemented in `stops.py` (`lebox calibrate`), simulator only so far:
- One module at a time. Torque limits are tried lowest first (5, 7.5, 10, 12.5, 15, 20 %); the first one that carries the module through its design travel is used and recorded. A short travel means a tight spot and the next torque; a travel more than 5 % long, or no stop where the design has one, ends the routine.
- The encoder is re-centred before measuring: the servo's stored encoder offset is set so that mid-travel reads half a turn. A servo reads one turn and cannot be driven across the point where the reading wraps, so without this the result would depend on how the horn happened to be fitted. The calibration file records the offset, and commands refuse to use a calibration whose servo has been re-zeroed since.
- Stored position limits left by another calibration tool are cleared (they would cut the travel short).
- A stop is read after the servo has let go and the module has come to rest, not while it is being pushed.
- Which end of the scale a module is resting at is asked of the person, not assumed; so the direction of every scale is set by what the person sees.
- Not done: approaching from the same side to cancel backlash; using the recorded minimum torque to set the torque of later resets.

## Load on the printed stops
Estimate, 29 Nov. Assumptions: 8 kg.cm stall torque at 5 V (the upper estimate), and that the torque limit scales the stall torque in proportion, which has not been measured.

| | Torque at the stop | Same as |
|---|---|---|
| Calibration, at most 20 % | 1.6 kg.cm | |
| Stored cap, 30 % | 2.4 kg.cm | |
| Valve in normal use: 0.7 kg pushed at the pointer tip (30 mm) | 2.1 kg.cm | 26 % |
| Switch in normal use: 0.3 kg on the 66 mm lever | 2.0 kg.cm | 25 % |
| Valve forced: 3 kg at the pointer tip | 9 kg.cm | more than the servo can give |

So the servo at its cap loads the valve and switch stops about as much as the robot does every time it turns them to the end, and calibration loads them less. The stops have to take the robot's push anyway; the servo adds nothing new.

- Switch: the two arms land flat on the sloped slot ends, so the load goes into the tile as pressure. At 30 % that is about 14 N at 17 mm from the axis (radius assumed from the axis sitting 22 mm below the tile top), well under 1 MPa on any plausible contact area.
- Valve: the lug under the pointer wing runs in the tile's groove, 2.2 mm of it engaged. At 30 % the force on it is 12 N if it sits 20 mm from the axis (16 N at 15 mm). The lug's cross-section is not in the design spec. For a lug as small as 3 x 3 mm that is about 6 MPa in bending at its root, against roughly 20 to 30 MPa for PLA across the layers. To check on the printed handle: the lug is at least about 3 x 3 mm and printed solid.
- Slider and plunger: about 0.7 kg at the gear at 30 %, inside the 3 kg they were sized against.

Not covered: fatigue over thousands of resets (a reset stops at the working range, 2 degrees short of the valve and switch stops, so only calibration and faults reach them).

## Tasks and success
The task format and the scoring rules are described in full in [guides/tasks.md](../guides/tasks.md). In short: a task is an ordered list of reach and hold steps with relative time windows; the robot gets the whole instruction up front; the steps are the definition and the wording is a separate layer; a standard description is generated from the steps. What follows in this section is the original one-step design, which is now the one-step case.

Three layers: state (raw encoders, logged every frame), task (written once), outcome (computed, never hand-labelled). Any episode can be re-scored later under a new definition.

Outcomes: `success`, `late`, `side_effect`, `overshoot`, `partial`, `wrong_module`, `no_contact`, `aborted`. Metrics: progress (0-1, at the end and best), final error per goal module, time to goal, duration, which modules moved and which were left disturbed.

Rules as implemented:
- Success needs every goal module inside its goal and, with `others: unchanged`, every other module within tolerance of where it started, continuously for `hold_s`. The live scorer ends the episode at that moment; otherwise the episode runs to `timeout_s` and is classified from its final state.
- `late` is new against the first draft of this spec: in the goal when the episode ended, but not held long enough.
- A module counts as moved beyond a quarter of its marking tolerance, and as disturbed beyond the full tolerance (switch 5 deg, dial 3 %, plunger and slider 0.15) unless `others_tol` says otherwise. A task goal on the plunger is wider than that: half a ring (2.5 mm) either side, because its standard states are only in, half way and out.
- The start state for scoring is the first sample of the trace, i.e. where the modules really were.
- Task files: `start` takes a value or marking, `{sample: [...]}`, `{range: [low, high]}` or `random`; `goal` takes a value or marking, `{target, tol}` or `{min, max}`. Every goal module must have a start, and a start may not lie in or next to the goal.
- Not yet supported: goals sampled per episode ("move the slider to {n}"), and ordered multi-step tasks.

Example task:
```yaml
name: slider_to_3
instruction: "Move the slider to 3"
start:
  slider: {sample: [1, 2, 4, 5]}
  dial: 50
goal:
  slider: {target: 3, tol: 0.15}
others: unchanged
hold_s: 1.0
timeout_s: 30
```

## Driver and motion, as implemented
- `feetech.py` speaks the Feetech serial protocol directly through pyserial at 1 Mbit/s, so it does not depend on a LeRobot version. Registers used: model (3), id (5), stored maximum torque (16), torque switch (40), goal position (42), working torque limit (48), lock (55), present position (56), voltage (62), temperature (63).
- The Feetech memory table says the stored maximum torque is copied to the working limit at power-on. Whether the servo also refuses a higher working limit afterwards is not documented; bench-test step 4 tests it; on the first box a higher working limit was accepted (see [results](../results/2026-11-29-first-box.md)).
- `motion.py` is the only code that enables torque. Per move: refuse unless the stored cap is at or below 40 %; write the working limit (default 15 %) and read it back; enable torque with the goal on the present position; advance the goal at 800 counts/s (about 70 deg/s), never more than 60 counts ahead of the servo; no progress for 0.25 s is a stall and releases at once, unless the servo is at rest within 25 counts of the target, which counts as arrived and is reported as the error; torque is always off at the end.
- `lebox setup-motors` assigns ids 1-4 one servo at a time and stores a 30 % cap.
- `lebox calibrate --bench` is for loose servos without stops: the present position becomes mid-travel and the design travel sets the ends.
- `lebox calibrate` finds the hard stops on the assembled box (see the calibration section). Further registers used: stored position limits (9, 11) and the stored encoder offset (31, sign in bit 11). The driver assumes the servo reports its true angle minus the offset, as LeRobot's does; the routine checks that the reading really lands on half a turn before it drives anything.
- Not yet done from the rules above: approaching from the same side.

## LeRobot link, as implemented (29 Nov)
Guide: [guides/lerobot.md](../guides/lerobot.md). Package: `lerobot_strategy_lebox/` in this repository, a distribution of its own because LeRobot discovers strategies by distribution name.

- `session.py` (core, no LeRobot needed): `BoxSession` gives a control loop that belongs to someone else the three things LeBox does around an episode: `begin()` resets the box, `go()` starts scoring, `end()` writes the record and the trace. The box is read on its own thread (30 a second) so a slow serial adapter cannot hold up the robot's loop. Records have the format of `lebox suite run`, so `lebox suite report` reads them. A run can be resumed. Plans: a suite, one task, or the 52 single moves between standard states.
- `lerobot-rollout --strategy.type=lebox`: modelled on LeRobot's episodic strategy. Per episode: arm back to its start-up pose, box reset, `engine.set_task(instruction)`, fresh policy state, policy loop until the box says the episode is over. A dataset is optional; when one is recorded every frame carries `lebox.state`. A failed reset is recorded as `aborted`; three in a row stop the run.
- `lebox-record`: LeRobot's own `record()` with its `record_loop` wrapped from outside, so every `lerobot-record` flag and all of its dataset handling are reused. The wrapper adds a short unrecorded phase to take the arm clear, the box reset, the per-episode instruction, and a watcher that ends the loop when the box sees the task done. Failed demonstrations are asked for again. Because it wraps a private function it refuses any LeRobot version other than 0.7.
- Scoring change made for real-time use: a wait or a hold that lasts right up to the time limit now counts. Readings never land exactly on the limit, so the last one before it stands until then. Without this the control task `W10` would have failed on a real box at any sampling rate.
- A policy has to be language-conditioned to take the standard test, since its tasks share four modules and only the instruction tells them apart.

## Reset
The start state belongs to the task (fixed or sampled); `lebox home set` captures a default base environment. Sequence: confirm arm parked clear -> torque on, capped -> drive each module to target, always approaching from the same side -> verify -> torque off -> confirm it stayed -> log actual start. A stall during reset stops and flags the episode.

## Commands
`lebox setup-motors`, `lebox calibrate`, `lebox monitor`, `lebox move`, `lebox reset`, `lebox home set`, `lebox selftest`, `lebox task list|check`, `lebox-record`, `lerobot-rollout --strategy.type=lebox`, `lebox report`.

## Build order
1. `Board` + `monitor`, plus a simulated board for development without hardware. **Done; runs on the real box.**
2. Feetech bus driver, then `calibrate`, `move`, `reset`, `selftest` (reset repeatability is a paper result). **Done; runs on the real box (29 Nov).** Stop-finding calibration ran on the assembled box; the bench version for loose servos has not run on hardware.
3. Tasks + scorer. **Done; run by hand on the real box (29 Nov).**
4. `lebox-record`. **Done; ran with a real arm, camera and box (30 Nov).**
5. Rollout strategy. **Done; ran a trained ACT policy on the real arm and box (1 Dec).**
6. `report` (**done**, `lebox suite report`), then the overnight sweep over checkpoints (not started).

Steps 1-3 need neither the arm nor a policy.

## Open items
1. LeRobot version: pinned to 0.7 (`lerobot>=0.7.0,<0.8`), which needs Python 3.12. The bus driver speaks the Feetech protocol itself and does not use LeRobot's motor bus.
2. Strategy-owned dataset columns: `lebox.state` is declared through `extra_dataset_features()` and is not an `observation.*` key; in LeRobot 0.7 such columns are merged into the dataset's features only, and the policy is fed from the robot's observation. Still to confirm on a recorded dataset.
3. Confirm the Feetech register behaviour in safety rule 1 on a loose servo.
4. Valve stop lug: confirm on the printed handle that it is at least about 3 x 3 mm and solid (see "Load on the printed stops"). Measure how the torque limit relates to real torque.
5. Whether success should also require the arm to have let go or returned to park.
6. Plunger scale: the code assumes ring 0 shows when fully pushed in and ring 4 when fully pulled out, on the stops. To confirm on the printed rod.
7. Which physical end of the switch and slider is the low end of the scale is set by calibration, not assumed.
