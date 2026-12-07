# Tasks

How a task is defined, worded and scored.

## The idea

A task is an ordered list of steps over the board's state. One step makes a short task; many make a long-horizon one. The format is the same.

Each step is one of two kinds:

| Kind | Meaning | Example |
|---|---|---|
| reach | bring modules into a goal region: a target and a tolerance | "turn the blue valve to 50" |
| hold | leave everything as it is for a set time | "wait 30 seconds" |

The robot always gets the whole instruction up front. Nothing tells it when a step is done, so in a hold step it is the robot that has to keep time.

## Terms

| Term | Meaning |
|---|---|
| Task | The specification: start positions, steps, rules. Written once. |
| Episode | One attempt at a task, from reset to outcome. Also called a rollout or trial. |
| Step | One subgoal of the task. Also called a subtask or stage. |
| State | The position of every module, read from the encoders. Ground truth: used to score, never shown to the policy. |
| Goal region | A target position with a tolerance either side. |
| Time window | How long a reach may take, or how long a hold lasts. |
| Instruction | The words the policy is given. |
| Standard description | The task written in a fixed notation generated from its steps. |
| Board | The modules and their servo ids, names and scales. Run `lebox board` to see it. |

Tasks name modules (`dial`), not servos. The board maps each module to its servo id, so a task stays valid on another box whose ids differ.

## The steps are the definition

"Turn the blue dial to 0%" and "close the blue valve" are the same task, because they come down to the same step: dial at 0, within tolerance. So a task has two layers.

- **Steps** say what must happen. They are exact and machine-checkable.
- **Wording** is what the policy is told. A step can carry several wordings, and one is picked per episode.

From the steps, LeBox generates two things, so nobody has to write them:

- the **standard description**, e.g. `dial=50±3 within 20s | hold 30s (-5s) | slider=5±0.15 within 20s`. It is the same whatever the wording, so results from differently worded episodes of one task can be grouped.
- a **plain sentence** for any step that has no wording, e.g. "Set the blue valve to 50".

## Writing a task

```yaml
name: valve_wait_slider
start:
  dial: {range: [0, 30]}
  slider: {sample: [1, 2]}
steps:
  - say: ["Turn the blue valve to 50", "Set the blue valve half open"]
    reach: {dial: 50}
    within_s: 20
  - say: ["Wait 30 seconds", "Pause for half a minute"]
    hold_s: 30
    early_s: 5
  - say: ["Slide the slider to 5", "Move the white slider all the way to 5"]
    reach: {slider: 5}
    within_s: 20
```

A one-step task can use the short form, with `goal` in place of `steps`:

```yaml
name: slider_to_3
instruction: "Move the slider to 3"
start:
  slider: {sample: [1, 2, 4, 5]}
goal:
  slider: {target: 3, tol: 0.15}
```

### Start

Where modules are put before each episode. Modules left out stay where they are.

| Form | Meaning |
|---|---|
| `dial: 50` or `switch: II` | this position or marking |
| `slider: {sample: [1, 2, 4, 5]}` | one of these, picked per episode |
| `dial: {range: [0, 30]}` | anywhere in between |
| `dial: random` | anywhere in the working range |

Every module that a step names needs a start, and the start is kept clear of that module's first goal, so no episode begins already solved.

### Goals in a reach step

| Form | Meaning |
|---|---|
| `dial: 50` or `switch: II` | this position, with the module's usual tolerance |
| `slider: {target: 3, tol: 0.15}` | this position, with this tolerance |
| `dial: {min: 75}`, `dial: {max: 25}`, `dial: {min: 40, max: 60}` | anywhere in this band |
| `switch: start` | wherever the module was when the episode began ("put it back") |

Several modules in one step mean all of them at once. The usual tolerances are 5 degrees for the switch, 3 % for the dial, 0.15 of a mark (1.5 mm) for the slider and half a ring (2.5 mm) for the plunger.

### Times

All times are relative.

| Setting | On | Meaning |
|---|---|---|
| `within_s` | reach | time allowed, counted from the moment the step before was reached |
| `hold_s` | hold | how long nothing may move |
| `early_s` | hold | how much early the robot may move on (default 0) |
| `timeout_s` | task | the whole episode; by default the sum of the steps plus time to confirm them |
| `hold_s` | task | how long the final goal must hold (default 1 s) |
| `settle_s` | task | how long an earlier step's goal must hold before the next step counts as begun (default 0.5 s) |

A step with no `within_s` has 30 s in the default timeout and no deadline of its own.

How late the robot may act after a wait is set by the next step's `within_s`.

### Wording

- `say` on a step: one sentence or a list of alternatives.
- `instruction` on the task: one or more wordings of the whole task. If given, it is used as it stands.
- Otherwise the instruction is composed from the steps in order: "Turn the blue valve to 50, then wait 30 seconds, then slide the slider to 5."

### Other rules

- `others: unchanged` (the default): a module that no step has named yet must stay where it started. `others: ignore` lifts that.
- `others_tol: {dial: 10}` sets how far such a module may drift.

## Writing a task as a table

A task can also be a table with one row per step, which suits spreadsheets and machine-generated tasks.

| kind | say | switch | dial | plunger | slider | within_s | hold_s | early_s |
|---|---|---|---|---|---|---|---|---|
| start | | | 0..30 | | 1\|2 | | | |
| reach | Turn the blue valve to 50 | | 50 | | | 20 | | |
| hold | Wait 30 seconds | | | | | | 30 | 5 |
| reach | Slide the slider to 5 | | | | 5 | 20 | | |

An empty module cell means "leave it as it is". In a `start` row, `0..30` is a range and `1|2` a choice. In a `reach` row a cell is a position, a marking, `start`, `>=75` or `<=25`; a `tol_<module>` column sets a tolerance. Several wordings go in one `say` cell separated by `|`.

```bash
lebox task import my_task.csv -o my_task.yaml
```

## Step codes: a task on one line

Every standard step has a short code: the tile letter and the number printed on the tile.

| Tile | Module | Codes | Meaning |
|---|---|---|---|
| A | switch | `A0` `A1` `A2` | O, I, II (the printed symbols read as 0, 1, 2) |
| B | valve | `B0` `B25` `B50` `B75` `B100` | CLOSED, 25, 50, 75, OPEN |
| C | plunger | `C0` `C2` `C4` | pushed in, half way, pulled out (rings 0, 2 and 4) |
| D | slider | `D1` to `D5` | marks 1 to 5 |

These sixteen are the standard states. The valve, plunger and slider also take values in between (`B37`, `C1`, `D2.5`); those are legal but not standard.

The plunger has five rings but three standard states, of which LeBox-42 uses only in and out. The rings are 5 mm apart, which is too fine to ask an arm to pick one out, so the standard steps are in, half way and out, and a plunger goal allows half a ring either side.

| Code | Meaning |
|---|---|
| `W30` | wait 30 seconds |
| `AS` | put tile A back where it started |
| `B50+D5` | both in the same step |

A task is its steps in order, with an optional start state before a `>`:

```text
A1 B100 C4 D1 > C0 A2 D4 AS B0
```

A tile that the steps use but the start does not mention begins at one of its other standard states, picked per episode.

What a code does not say is fixed by the library, so the same line always makes the same task:

- the tile's usual tolerance;
- 20 s for each action;
- a wait may be left up to 10 % early (`W30` from 27 s on);
- one plain sentence and two alternatives for every standard step. `lebox codes` lists them.

A line of codes works wherever a task name does:

```bash
lebox task show "B50 W30 D5"
lebox task run --sim "A1 B100 C4 D1 > C0 A2 D4 AS B0"
lebox task build "B50 W30 D5" -o my_task.yaml     # write it out as a task file to edit
```

Letters name the kind of tile, not its place on the board: A is the knife switch wherever it sits. A new kind of tile gets the next letter.

## The standard test: LeBox-42

LeBox-42 is a fixed set of 42 numbered tasks for comparing policies. It is a **draft** (version `2.0-draft`): the tasks and starts below are agreed, the board poses are provisional and the number of rounds is not settled. Changing a task, a start or a pose makes a new version. It lives in `src/lebox/library/lebox42.yaml`.

| Tasks | Level | What it is | Sub-scores |
|---|---|---|---|
| 1 to 20 | `single` | one action | to an end stop (6), to a middle mark (9), full travel (5) |
| 21 to 30 | `short` | two or three actions | pairs (5), triples (5) |
| 31 to 41 | `long` | five or more steps | a tile used twice or put back (6), with waits (5) |
| 42 | `control` | touch nothing for 10 s | |

The rules it is built on:

- **Every task has a defined start.** The start names all four tiles, so nothing is left where the last episode put it, and a task is the same on every box.
- **A tour.** Each task starts where the one before it ends, and task 42 ends where task 1 starts (`A0 B50 C4 D3`: switch at O, valve at 50, plunger out, slider at 3). The box still sets the start before every task, so a failed task does not spoil the next one, and the test can be entered at any task.
- **Rounds.** A round is tasks 1 to 42 in order. The test is 10 rounds, 420 episodes (the number of rounds is provisional). The report adds the longest run of successes in a row.
- **The plunger is only ever all the way in or all the way out.** Half way is too hard to hit to be a fair goal.
- **No step turns the valve more than half its travel.** All five marks are used.
- **The single actions** are all six moves of the switch, six of the valve that reach every mark, both of the plunger, and six of the slider that reach every mark.
- **Wording.** The plain sentences name the tiles by their standard colours (black switch, blue valve, red plunger, white slider), give valve marks as printed (`50`, not `50%`) and say `position I`, `position II` and `the middle position (O)` for the switch.

### Board pose

Each task has a pose for the XY-R stage: X sideways and Y away from the arm in millimetres from the home position, R in degrees. With the board always in one place, a policy can pass by repeating a motion without looking for the element; the poses are there to stop that.

- The stage is designed and not built, and **this software does not drive it yet**. A run writes each task's pose into the results and leaves the board where it is.
- Until then LeBox-42 is run on the **fixed** track, the board at home for every task. With the stage it is the **pose** track. A score should say which.
- The poses are provisional. They were drawn once with seed 42 from poses in which every tile the task uses is 120 to 260 mm from the arm's pan axis, taking each element to be at the centre of its tile and allowing rotation only at Y of 40 mm or more (15 degrees at the home position). They are to be checked against the stage's own reach model and rotation limits.
- A task that uses all four tiles can only be done with the board near home and nearly square to the arm.

### Training data

LeBox-42 is meant as a held-out test: the data a policy is trained on should not contain the test's exact configurations.

- Allowed in training: every single move on every tile, from any start.
- Excluded: the 42 test poses and poses close to them, and the exact step sequences of tasks 21 to 41.

A single-action task is then new to the policy because of where the board is and how the other tiles stand; a longer one because of the pose and the combination of steps. Nothing enforces this yet: `lebox-record` does not refuse a test configuration and there is no tool that checks a dataset.

### The tasks

| ID | Instruction | Start | Steps | End | Pose X, Y, R |
|---|---|---|---|---|---|
| 1 | Push the red plunger all the way in | `A0 B50 C4 D3` | `C0` | `A0 B50 C0 D3` | -60, 40, -30 |
| 2 | Set the black switch to position I | `A0 B50 C0 D3` | `A1` | `A1 B50 C0 D3` | 20, 40, 30 |
| 3 | Set the white slider to 5 | `A1 B50 C0 D3` | `D5` | `A1 B50 C0 D5` | -40, 40, -60 |
| 4 | Set the blue valve to 75 | `A1 B50 C0 D5` | `B75` | `A1 B75 C0 D5` | 40, 50, -120 |
| 5 | Set the black switch to position II | `A1 B75 C0 D5` | `A2` | `A2 B75 C0 D5` | -60, 60, 165 |
| 6 | Set the white slider to 1 | `A2 B75 C0 D5` | `D1` | `A2 B75 C0 D1` | -60, 50, 30 |
| 7 | Set the blue valve to OPEN | `A2 B75 C0 D1` | `B100` | `A2 B100 C0 D1` | -60, 60, -165 |
| 8 | Set the black switch to the middle position (O) | `A2 B100 C0 D1` | `A0` | `A0 B100 C0 D1` | 0, 20, 0 |
| 9 | Set the white slider to 2 | `A0 B100 C0 D1` | `D2` | `A0 B100 C0 D2` | -20, 40, 75 |
| 10 | Set the blue valve to 50 | `A0 B100 C0 D2` | `B50` | `A0 B50 C0 D2` | 20, 50, -165 |
| 11 | Pull the red plunger all the way out | `A0 B50 C0 D2` | `C4` | `A0 B50 C4 D2` | 40, 50, 15 |
| 12 | Set the black switch to position II | `A0 B50 C4 D2` | `A2` | `A2 B50 C4 D2` | 0, 50, 165 |
| 13 | Set the white slider to 4 | `A2 B50 C4 D2` | `D4` | `A2 B50 C4 D4` | 0, 60, -60 |
| 14 | Set the blue valve to 25 | `A2 B50 C4 D4` | `B25` | `A2 B25 C4 D4` | -60, 40, -45 |
| 15 | Set the black switch to position I | `A2 B25 C4 D4` | `A1` | `A1 B25 C4 D4` | 0, 0, -15 |
| 16 | Set the white slider to 5 | `A1 B25 C4 D4` | `D5` | `A1 B25 C4 D5` | -20, 40, -15 |
| 17 | Set the blue valve to CLOSED | `A1 B25 C4 D5` | `B0` | `A1 B0 C4 D5` | -40, 60, -105 |
| 18 | Set the black switch to the middle position (O) | `A1 B0 C4 D5` | `A0` | `A0 B0 C4 D5` | -40, 40, 60 |
| 19 | Set the white slider to 3 | `A0 B0 C4 D5` | `D3` | `A0 B0 C4 D3` | 20, 70, -135 |
| 20 | Set the blue valve to 50 | `A0 B0 C4 D3` | `B50` | `A0 B50 C4 D3` | -20, 70, -120 |
| 21 | Push the red plunger all the way in, then set the blue valve to 25 | `A0 B50 C4 D3` | `C0 B25` | `A0 B25 C0 D3` | -20, 20, 0 |
| 22 | Set the white slider to 5, then set the black switch to position I | `A0 B25 C0 D3` | `D5 A1` | `A1 B25 C0 D5` | 60, 40, -165 |
| 23 | Set the black switch to position II, then pull the red plunger all the way out | `A1 B25 C0 D5` | `A2 C4` | `A2 B25 C4 D5` | 20, 50, 90 |
| 24 | Set the blue valve to 75, then set the white slider to 2 | `A2 B25 C4 D5` | `B75 D2` | `A2 B75 C4 D2` | 40, 50, -150 |
| 25 | Set the white slider to 4, then push the red plunger all the way in | `A2 B75 C4 D2` | `D4 C0` | `A2 B75 C0 D4` | 60, 50, -60 |
| 26 | Set the black switch to the middle position (O), then set the blue valve to OPEN, then set the white slider to 1 | `A2 B75 C0 D4` | `A0 B100 D1` | `A0 B100 C0 D1` | -20, 40, -105 |
| 27 | Pull the red plunger all the way out, then set the white slider to 3, then set the black switch to position I | `A0 B100 C0 D1` | `C4 D3 A1` | `A1 B100 C4 D3` | 60, 40, 45 |
| 28 | Set the blue valve to 50, then set the black switch to position II, then push the red plunger all the way in | `A1 B100 C4 D3` | `B50 A2 C0` | `A2 B50 C0 D3` | 20, 40, 135 |
| 29 | Set the white slider to 5, then pull the red plunger all the way out, then set the blue valve to CLOSED | `A2 B50 C0 D3` | `D5 C4 B0` | `A2 B0 C4 D5` | 0, 40, -60 |
| 30 | Set the blue valve to 50, then set the black switch to the middle position (O), then set the white slider to 2 | `A2 B0 C4 D5` | `B50 A0 D2` | `A0 B50 C4 D2` | 60, 40, -165 |
| 31 | Push the red plunger all the way in, then set the black switch to position I, then set the white slider to 4, then put the black switch back where it started, then set the blue valve to OPEN | `A0 B50 C4 D2` | `C0 A1 D4 AS B100` | `A0 B100 C0 D4` | 0, 0, -15 |
| 32 | Set the white slider to 1, then set the blue valve to 75, then set the white slider to 5, then put the blue valve back where it started, then set the black switch to position II | `A0 B100 C0 D4` | `D1 B75 D5 BS A2` | `A2 B100 C0 D5` | 20, 40, -150 |
| 33 | Set the blue valve to 50, then set the black switch to the middle position (O), then pull the red plunger all the way out, then put the blue valve back where it started, then set the white slider to 3 | `A2 B100 C0 D5` | `B50 A0 C4 BS D3` | `A0 B100 C4 D3` | 0, 0, -15 |
| 34 | Set the black switch to position II, then push the red plunger all the way in, then set the black switch to position I, then pull the red plunger all the way out, then set the blue valve to 75, then push the red plunger all the way in | `A0 B100 C4 D3` | `A2 C0 A1 C4 B75 C0` | `A1 B75 C0 D3` | 60, 40, 120 |
| 35 | Pull the red plunger all the way out, then set the white slider to 2, then set the blue valve to 25, then put the red plunger back where it started, then set the black switch to the middle position (O) | `A1 B75 C0 D3` | `C4 D2 B25 CS A0` | `A0 B25 C0 D2` | 0, 0, 15 |
| 36 | Set the white slider to 5, then pull the red plunger all the way out, then set the black switch to position II, then set the blue valve to 50, then put the white slider back where it started, then push the red plunger all the way in | `A0 B25 C0 D2` | `D5 C4 A2 B50 DS C0` | `A2 B50 C0 D2` | 0, 0, -15 |
| 37 | Set the blue valve to OPEN, then wait 30 seconds, then set the white slider to 4, then wait 10 seconds, then set the blue valve to 50 | `A2 B50 C0 D2` | `B100 W30 D4 W10 B50` | `A2 B50 C0 D4` | -40, 60, -90 |
| 38 | Pull the red plunger all the way out, then wait 10 seconds, then push the red plunger all the way in, then wait 10 seconds, then pull the red plunger all the way out | `A2 B50 C0 D4` | `C4 W10 C0 W10 C4` | `A2 B50 C4 D4` | 40, 60, 45 |
| 39 | Set the black switch to position I, then wait 20 seconds, then set the white slider to 1, then wait 10 seconds, then put the black switch back where it started | `A2 B50 C4 D4` | `A1 W20 D1 W10 AS` | `A2 B50 C4 D1` | -60, 50, 60 |
| 40 | Set the white slider to 5, then wait 15 seconds, then set the blue valve to CLOSED, then push the red plunger all the way in, then wait 15 seconds, then set the white slider to 3 | `A2 B50 C4 D1` | `D5 W15 B0 C0 W15 D3` | `A2 B0 C0 D3` | -40, 40, -15 |
| 41 | Pull the red plunger all the way out, then wait 10 seconds, then set the black switch to the middle position (O), then wait 20 seconds, then set the blue valve to 50 | `A2 B0 C0 D3` | `C4 W10 A0 W20 B50` | `A0 B50 C4 D3` | 20, 40, 105 |
| 42 | Wait 10 seconds | `A0 B50 C4 D3` | `W10` | `A0 B50 C4 D3` | 0, 40, 45 |

```bash
lebox suite list                                   # the levels and tasks, with ids and poses
lebox suite run --sim --out runs/demo              # the whole test on the simulator
lebox suite run --port /dev/ttyACM0 --out runs/1   # on a real box
lebox suite run --sim --out runs/q --episodes 1    # a quick pass: one round
lebox suite report runs/1                          # print the summary of an earlier run
```

Options: `--level single` runs one level; `--wording varied` gives each episode one of the alternative wordings instead of the plain sentence; `--suite v1` runs the older test below.

The report gives, per level and sub-score: episodes, successes, the success rate with its 95 % interval, and for longer tasks the average number of steps completed; then the longest run of successes in a row. Every episode is saved to `results.jsonl` with its trace, its task id and its pose, so a run can be re-scored or re-reported later.

At the time limits one round takes at most about 35 minutes plus the resets; a policy that works finishes much sooner, because an episode ends as soon as the task is done.

LeBox-42 has not yet been run on the box or with a trained policy, and the order of difficulty between the levels is a design assumption.

### The older test, v1.0

The LeBox Standard Test v1.0 (`standard_test_v1.yaml`, `--suite v1`) is kept so that earlier runs can be repeated. It has 37 tasks, runs each one 10 times in turn, and draws each episode's start state from a seed. It includes plunger half-way goals and full valve turns, which the real box showed to be poor goals for the SO-101.

## How steps are scored

The scorer works through the steps in order, from the encoder readings alone.

- **A reach step is done** when its goal has been reached and has held for `settle_s` (or the task's `hold_s` for the last step). At the moment the goal is reached, everything else must be in place: what earlier steps set must still be set, and modules that only later steps name must not have been moved yet. That keeps the steps in order.
- **The robot may start on the next step straight away.** It does not have to wait for the scorer to confirm the last one.
- **A hold step is done** when nothing has moved for `hold_s`, counted from the moment the step before was reached. Moving on up to `early_s` before the end is accepted. Moving on sooner ends the episode.
- **Finished steps must stay finished** until a later step names the same module again.
- **The episode ends** on success, when a reach step misses its `within_s`, when a wait is broken, or at `timeout_s`.

| Outcome | Meaning |
|---|---|
| `success` | every step done, the last goal held, nothing else disturbed |
| `late` | in the goal when the episode ended, but not yet held long enough |
| `side_effect` | goal reached, but another module was moved and left displaced |
| `overshoot` | the goal was reached at some point but not held |
| `partial` | a goal module was moved, the goal was never reached |
| `wrong_module` | only modules that are not part of the goal were moved |
| `wrong_order` | a later step was carried out before the present one |
| `too_early` | the robot moved on before a wait was over |
| `no_contact` | nothing moved |
| `aborted` | the episode was stopped from outside |

For a task with several steps, the outcome describes the step the episode stopped at. The result also gives the number of steps completed, the time each was reached, and progress from 0 to 1 with every step counting equally.

## Limits

- The box sees its own modules, not the arm. During a wait it can tell that nothing on the board moved; it cannot tell whether the arm stood still.
- Steps are strictly ordered. A checklist that may be done in any order is not supported.
- A goal cannot yet vary per episode ("move the slider to {n}" with a different n each time). Start positions can.
- The step codes assume the plunger's ring 0 shows when it is pushed fully in. That is still to be confirmed on the printed part.
