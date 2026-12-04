# Box day: first run on the assembled box

The goal: the assembled box calibrated against its own hard stops, then one task and a quick pass of the standard test with a hand playing the robot.

This follows [bench-day.md](bench-day.md). Nothing here has been run on hardware yet; the calibration routine has only run on the simulator. The steps go from harmless to less harmless.

## Before you start

- Bench-day steps 1 to 4 are done on the loose servos: every servo has its id (1 switch, 2 valve, 3 plunger, 4 slider) and a stored torque cap of 30 %. A servo's id can only be set while it is alone on the bus, so this comes before assembly.
- The box is assembled and all four servos are on the bus.
- 5 V supply plugged into the adapter as well as USB. USB alone does not power the servos.
- The arm is parked clear of the box, or not there at all.

How the horn sits on the servo when you assemble does not matter. Calibration re-zeros each servo's encoder so that the middle of the module's travel reads half a turn.

## Rules for the day

- A hand near the power plug whenever torque may come on. Pulling the power makes every servo limp.
- One module first, then the rest.
- Do not raise `--max-torque` to get past a failure. Find out by hand, power off, why the module does not move freely.

## Step 1. By hand, power off

Move each module through its whole travel with your fingers.

- It should move freely and stop cleanly at both ends: no tight spot, no grinding.
- Valve: look at the lug under the pointer wing. It should be solid and at least about 3 x 3 mm. This is the one printed stop whose size the design spec does not record.
- Plunger: note which ring shows when it is pushed fully in. The software assumes ring 0.

Pass: all four move freely end to end.

## Step 2. Read only

```bash
export PORT=/dev/ttyACM0     # from: lebox ports
lebox ping --port $PORT
```

Pass: four rows, ids 1 to 4, about 5 V, torque off, limit 30 %, cap 30 %.

## Step 3. Calibrate one module

Start with the slider: it runs on a gear, so the servo pushes on its stops least.

```bash
lebox calibrate --port $PORT --only slider
```

What you should see:

1. The slider creeps slowly to one end, stops, and goes limp. Then to the other end, the same.
2. It does this twice: first to find where it is, then to measure. At the lowest torques it may not move at all; the printout says `did not move` and the next torque is tried.
3. A line like `slider: 7.5 %: stops at 1680 and 2415, travel 735 counts (design 735)`.
4. A question: which marking the slider is resting at. Look and answer `1` or `5`. This sets which way the scale runs.
5. The slider moves to the middle and goes limp.

Pull the power if it keeps pushing against a stop for more than about a second, or if anything creaks.

Pass: travel within 5 % of the design value, and `Saved to ~/.lebox/calibration/box.json`.

## Step 4. Calibrate the rest

```bash
lebox calibrate --port $PORT --only switch dial plunger
```

The same sequence for each, with a question after each. The valve takes longest: it turns three quarters of a turn, twice.

Pass: a table with four rows, each travel within 5 % of its design value.

Write down the torque column. It is the lowest torque that moved each module through its whole travel, a first measure of friction.

From now on `lebox calibrate --port $PORT` does all four in one go.

## Step 5. Check the scales by hand

```bash
lebox monitor --port $PORT
```

Move each module to every marking and compare with the screen: switch I / O / II, valve CLOSED to OPEN, plunger rings, slider 1 to 5.

Pass: every marking reads within the usual tolerance (switch 5 degrees, valve 3 %, plunger and slider 0.15).

If a scale reads backwards, the question in step 4 was answered the wrong way round for that module. Run `lebox calibrate --port $PORT --only <module>` and answer again.

## Step 6. Reset repeatability

```bash
lebox selftest --port $PORT --n 20 --json selftest-box.json
```

Pass: every module reaches every target; note the worst error per module.

## Step 7. One task, by hand

```bash
lebox task run --port $PORT "C4 > C0"
```

The box pulls the plunger out and lets go; you push it in. Pass: `success`.

Then the two things a robot gets wrong: run it again and do nothing (`no_contact`), and run `lebox task run --port $PORT "D1 > D3"` but move the valve instead (`wrong_module`).

## Step 8. A quick pass of the standard test, by hand

```bash
lebox suite run --port $PORT --out runs/hand --episodes 1 --level single
lebox suite report runs/hand
```

Twenty episodes, one action each. Pass: the report matches what you did.

## If something goes wrong

| What you see | What to do |
|---|---|
| `did not re-centre` | Nothing was driven. The servo did not apply the encoder offset the way the driver expects. Note the numbers in the message; this needs a fix in the driver. |
| `the stops are not where the design puts them` | Power off. Move that module by hand end to end. Tight or blocked: free it. Then calibrate again. |
| `travel is ... counts, design says ...` (too long) | A stop is missing or gave way, or that servo's id belongs to another module. Check the ids with one servo unplugged at a time. |
| `turned almost a whole turn without meeting a stop` | The horn is not coupled to the module (loose screw), or the id is wrong. |
| `the calibration no longer fits the servos` | Another tool re-zeroed a servo (LeRobot's own calibration does this). Run `lebox calibrate` again. |
| A module does not move at any torque up to 20 % | Power off and check by hand. Only if it moves freely by hand, try `--max-torque 250`. |

## Results

First run, 29 November 2026, on the first built box (Ubuntu host, 5 V supply).

| Step | Result | Notes |
|---|---|---|
| 1 by hand | all four modules move freely end to end | the plunger rod was printed without ring numbers |
| 2 ping | four servos, ids 1 to 4 | `setup-motors` set the ids and a 30 % cap |
| 3 calibrate slider | worked first time | |
| 4 calibrate: travel per module | switch 957, valve 3128, plunger 394, slider 734 counts | design 956, 3118, 378, 735; the plunger is 4 % long, cause unknown |
| 4 calibrate: torque per module | switch 12.5 %, valve 7.5 %, plunger 10 %, slider 10 % | the lowest limit that covered the design travel |
| 5 scales | checked by hand in the monitor, looked right | not checked against a ruler or caliper |
| 6 selftest: worst error per module | switch 0.6 deg, valve 0.1 %, plunger 0.08 of a ring (about 0.4 mm), slider 0.02 of a mark (about 0.2 mm) | 20 random targets each; every reset under 2 s |
| 7 task by hand | `C4 > C0`: `success` | the box pulled the plunger out, a hand pushed it in |
| 8 quick pass | not run | |

Also found: with a stored torque cap of 300, a working limit of 800 was accepted, so the stored cap is not a hard ceiling.
