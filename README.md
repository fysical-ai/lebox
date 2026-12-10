# LeBox

[![CI](https://github.com/fysical-ai/lebox/actions/workflows/ci.yml/badge.svg)](https://github.com/fysical-ai/lebox/actions/workflows/ci.yml)
[![arXiv](https://img.shields.io/badge/arXiv-2612.02474-b31b1b.svg)](https://arxiv.org/abs/2612.02474)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

An open-source, self-resetting, self-scoring test bench for robot manipulation policies.

<p align="center">
  <img src="docs/images/lebox-stage.gif" width="760" alt="Animation of the CAD model of LeBox on its XY-R stage: the box slides sideways beside the SO-101 arm, turns on its turntable seen from above, and the stacked sheets lift apart to show the racks, gears and turntable">
</p>
<p align="center"><em>LeBox on its XY-R stage, animated from the CAD model.</em></p>

Evaluating a policy on a real robot usually needs a person to put the scene back after every episode and to judge whether the episode worked. LeBox removes both jobs. It is a 2 x 2 board of four modules: a knife switch, a valve handle, a push-pull plunger and a slider. Each module is coupled to one Feetech STS3215 bus servo that does three things:

- **torque off:** a passive, back-drivable joint the robot operates
- **encoder:** ground-truth state for scoring, with no camera or classifier
- **torque on:** resets the module to any commanded or randomised start state

LeBox is built for [LeRobot](https://github.com/huggingface/lerobot) and the SO-101 arm. The design paper is on arXiv: [2612.02474](https://arxiv.org/abs/2612.02474).

<p align="center">
  <img src="docs/images/photo-box.jpg" width="760" alt="Photo of the built LeBox: a grey 3D-printed 2 x 2 board with a black knife switch, a blue valve handle, a red plunger and a white slider, beside an SO-101 arm">
</p>
<p align="center"><em>The first LeBox, built in November 2026, beside its SO-101 arm.</em></p>

| From above | The bench |
|---|---|
| ![The LeBox from above: switch with I, O and II at rear left, valve with CLOSED to OPEN at rear right, red plunger at front left, slider with marks 1 to 5 at front right](docs/images/photo-top.jpg) | ![The LeBox on a desk with the SO-101 follower and leader arms and a laptop](docs/images/photo-bench.jpg) |

The backgrounds of these two photos were removed; the box and the arms are as photographed.

<p align="center">
  <img src="docs/images/photo-underside.jpg" width="640" alt="The box from below with the base trays removed: four servos in their cassettes, two sector gears, the bus adapter and the bus cable">
</p>
<p align="center"><em>From below, base trays removed: one servo in a cassette under each module, on one bus cable. The adapter board stands behind the valve servo.</em></p>

## The design

<p align="center">
  <img src="docs/images/lebox-overview.png" width="720" alt="CAD render of LeBox with the base of an SO-101 arm fixed in front of it by a tie bar">
</p>
<p align="center"><em>LeBox v0.2, the design that was built (CAD render). The white part is the base of an SO-101 arm on the tie bar that fixes the arm to the box.</em></p>

<p align="center">
  <img src="docs/images/lebox-mechanisms.png" width="720" alt="CAD render of LeBox with the tiles removed, showing one servo in an orange cassette under each module">
</p>
<p align="center"><em>Tiles removed: the plunger and slider run on sector gears; the switch and valve are direct drive.</em></p>

| With tiles | Without tiles |
|---|---|
| ![LeBox from the valve side: markings CLOSED to OPEN around the valve, I, O and II beside the switch, 1 to 5 along the slider](docs/images/lebox-tiles-on.png) | ![The same view with the tiles removed, showing the four servos](docs/images/lebox-tiles-off.png) |

The print files for v0.2 are in [hardware/v0.2/](hardware/v0.2/): 26 STL files with a print list.

An XY-R stage that carries the box and moves it sideways, towards and away from the arm, and round its vertical axis is designed and not yet built. It will let a policy be tested with the board in places it never saw in training. This software does not drive it yet.

## Status

The whole loop has run on real hardware: the box calibrates itself, sets up and labels teleoperated demonstrations, and resets and scores a trained policy with nobody touching it between episodes. One box, one arm and one site so far.

| Piece | State |
|---|---|
| Feetech bus driver (`lebox ports`, `ping`, `setup-motors`) | runs on the real box |
| `lebox calibrate`: finds each module's hard stops at the lowest torque that works | runs on the real box; worked first time on all four modules |
| Safe motion: `lebox move`, `reset`, `selftest` | runs on the real box |
| Task files, step codes, scorer and trace files | done |
| `lebox task run`: reset, then score an episode live | runs on the real box, with a hand playing the robot |
| `lebox-record` (LeRobot 0.7) | runs with a real SO-101 arm, camera and box |
| `lerobot-rollout --strategy.type=lebox` (LeRobot 0.7) | has run one task with a trained ACT policy on the real arm and box |
| LeBox-42, the standard test (42 tasks) | draft; runs on the simulator, not yet run on the box or with a policy |
| XY-R stage (board pose) | designed; not built, not driven by this software |
| `lebox calibrate --bench` (loose servos, no stops) | done on the simulator; not run on hardware, because the box was assembled first |

### First results (29 November to 1 December 2026)

| Module | Travel found between stops (counts) | Design | Lowest torque limit that worked | Worst reset error, 20 random targets |
|---|---|---|---|---|
| switch | 957 | 956 | 12.5 % | 0.6 degrees |
| valve | 3128 | 3118 | 7.5 % | 0.1 % of scale |
| plunger | 394 | 378 | 10 % | about 0.4 mm |
| slider | 734 | 735 | 10 % | about 0.2 mm |

- Every reset took under 2 seconds. The reset errors are read from the servo's own encoder, so they show that the position loop converges, not where the part really is; a check against an outside measurement is still to do.
- Recording: 36 of 40 demonstrations (each module from its middle to each end, five times) were completed in about ten minutes, with the box doing every reset, instruction and success check. Three of the four misses were on the valve. A second session, pushing the plunger in, gave 25 of 25.
- Policy: an ACT policy trained on those 25 demonstrations pushed the plunger in 5 times out of 5, each attempt set up and scored by the box. Five attempts only say that the true rate is probably above about 57 %.
- The servo's stored torque cap is not a hard ceiling: a higher limit written later is accepted. Protection of the printed parts rests on this software's own checks.

The first box's results are in [docs/results](docs/results/2026-11-29-first-box.md); the software design record is [docs/design/software-spec.md](docs/design/software-spec.md). All documentation: [docs/](docs/README.md).

## Install

Python 3.10 or newer; the only dependencies are PyYAML and pyserial.

```bash
pip install lebox                     # the box on its own
pip install lebox lerobot_strategy_lebox   # with LeRobot 0.7 (Python 3.12+)
```

Until the first release is on PyPI, install from GitHub: `pip install "lebox @ git+https://github.com/fysical-ai/lebox"`. To set up a computer with a box, an arm and cameras, follow [docs/guides/deployment.md](docs/guides/deployment.md).

## Try it

No hardware needed: every command that touches a board also runs on a simulated one.

```bash
lebox monitor --sim
```

```text
LeBox monitor: simulated board, design-value calibration
module    id    raw       value  at      low stop to high stop
switch     1   2442   +34.6 deg  -       |----------------------o--|
dial       2   3083      83.7 %  -       |--------------------o----|
plunger    3   2145        3.03  3       |------------------o------|
slider     4   2211        3.90  4       |-----------------o-------|
```

`--once` prints a single reading; `--frames N` prints N. Every command that touches a board takes `--sim` for the simulated board or `--port` for a real one.

The whole loop on the simulator, with a simulated hand playing the robot:

```bash
lebox task run --sim slider_to_3 --seed 1
```

```text
slider_to_3: start state in place (slider at 2). Board passive.
Instruction: "Move the slider to 3"
slider_to_3: success
  duration       1.9 s
  time to goal   0.9 s
  progress       100% (best 100%)
  final error    slider 0
  moved          slider
  disturbed      -
```

## Scales

Each module reads in the units printed on its tile.

| Module | Servo ID | Scale | Markings |
|---|---|---|---|
| switch | 1 | degrees, -40 to +40 | I, O, II |
| dial | 2 | percent open, 0 to 100 | CLOSED, 25, 50, 75, OPEN |
| plunger | 3 | ring number, 0 to 4 | 0 to 4 |
| slider | 4 | mark number, 1 to 5 | 1 to 5 |

The scale is linear between the two hard stops. The software commands and scores in a working range slightly inside the stops.

## Tasks and scoring

A task says what the robot is asked to do and what counts as done. [docs/guides/tasks.md](docs/guides/tasks.md) is the full reference. A one-step task is a short YAML file:

```yaml
name: slider_to_3
instruction: "Move the slider to 3"
start:
  slider: {sample: [1, 2, 4, 5]}   # where the slider is put before each episode
goal:
  slider: {target: 3, tol: 0.15}
others: unchanged                  # touching any other module is a side effect
hold_s: 1.0                        # the goal must hold this long
timeout_s: 30
```

```bash
lebox task list                  # the 13 built-in tasks
lebox board                      # modules, servo ids, names and scales
lebox task show slider_to_3      # what a task asks for
lebox task check my_task.yaml    # check your own task file for mistakes
```

A longer task is a list of steps. A step either reaches a goal or holds still for a time, and the robot gets the whole instruction up front:

```yaml
name: valve_wait_slider
start:
  dial: {range: [0, 30]}
  slider: {sample: [1, 2]}
steps:
  - say: ["Turn the blue valve to 50", "Set the blue valve half open"]
    reach: {dial: 50}
    within_s: 20
  - say: "Wait 30 seconds"
    hold_s: 30
    early_s: 5
  - say: "Slide the slider to 5"
    reach: {slider: 5}
    within_s: 20
```

The steps are the definition of the task; `say` is only the wording, and one of the alternatives is picked per episode. A fixed description is generated from the steps (`dial=50±3 within 20s | hold 30s (-5s) | slider=5±0.15 within 20s`), so results can be grouped whatever the wording. Tasks can also be written as a table and imported with `lebox task import`.

Every standard step also has a short code, the tile letter and the number printed on the tile, so a whole task fits on one line:

```bash
lebox codes                                             # the 16 standard steps and their wordings
lebox task run --sim "A1 B100 C4 D1 > C0 A2 D4 AS B0"   # start state > steps
```

LeBox-42 is the standard test for comparing policies: 42 numbered tasks in three levels (one action, two or three, five or more) and a control. Every task has a defined start for all four tiles, and each starts where the one before it ends, so the test runs as one tour that the box can also restart from any point. It is a draft; [docs/guides/tasks.md](docs/guides/tasks.md#the-standard-test-lebox-42) has the full table and the rules for training data.

```bash
lebox suite list
lebox suite run --sim --out runs/demo --episodes 1    # one round: tasks 1 to 42
```

An episode is recorded as a trace: the position of every module over time, straight from the encoders. The outcome is computed from the task and the trace, never labelled by hand, so the same trace always scores the same and can be scored again later under a different definition.

```bash
lebox score slider_to_3 episode.jsonl
```

```text
slider_to_3: side_effect
  duration       30.0 s
  progress       100% (best 100%)
  final error    slider 0
  moved          dial, slider
  disturbed      dial
```

| Outcome | Meaning |
|---|---|
| `success` | goal reached and held, nothing else disturbed |
| `late` | in the goal when the episode ended, but not yet held long enough |
| `side_effect` | goal reached, but another module was moved and left displaced |
| `overshoot` | the goal was reached at some point but not held |
| `partial` | a goal module was moved, the goal was never reached |
| `wrong_module` | only modules that are not part of the goal were moved |
| `wrong_order` | a later step was carried out before the present one |
| `too_early` | the robot moved on before a wait was over |
| `no_contact` | nothing moved |
| `aborted` | the episode was stopped from outside |

## With LeRobot

The package `lerobot_strategy_lebox` in this repository connects LeBox to LeRobot 0.7. A policy's only inputs stay the robot's own cameras and joints; the box resets and scores from outside.

```bash
pip install lebox lerobot_strategy_lebox     # in LeRobot's environment (Python 3.12+)

# record demonstrations: the box sets up each one and stops the recording when the task is done
lebox-record --robot.type=so101_follower --robot.port=/dev/ttyACM0 --robot.id=follower \
    --teleop.type=so101_leader --teleop.port=/dev/ttyACM2 --teleop.id=leader \
    --dataset.repo_id=$HF_USER/lebox_moves --box.port=/dev/ttyACM1

# run LeBox-42 with a trained policy
lerobot-rollout --strategy.type=lebox --strategy.port=/dev/ttyACM1 --strategy.out=runs/my_policy \
    --policy.path=$HF_USER/my_policy --robot.type=so101_follower --robot.port=/dev/ttyACM0 --robot.id=follower
lebox suite report runs/my_policy
```

[docs/guides/lerobot.md](docs/guides/lerobot.md) is the guide. Both have run with a real arm and box: recording on 30 November 2026, and a trained policy on 1 December.

## On real servos

[docs/hardware/commissioning.md](docs/hardware/commissioning.md) is the procedure for bringing up an assembled box. [docs/hardware/bench-test.md](docs/hardware/bench-test.md) is the one for loose servos before assembly; it starts with read-only checks. With `LEBOX_PORT` set (see [deployment](docs/guides/deployment.md)), `--port` can be left out.

```bash
lebox ports                                  # find the servo adapter
lebox ping --port /dev/ttyACM0               # read only: who is on the bus
lebox setup-motors --port /dev/ttyACM0       # ids 1-4 and a stored torque cap, one servo at a time
lebox calibrate --bench --port /dev/ttyACM0  # loose servos: present position becomes mid-travel
lebox calibrate --port /dev/ttyACM0          # assembled box: find every module's hard stops
lebox monitor --port /dev/ttyACM0
lebox move --port /dev/ttyACM0 slider=3
lebox task run --port /dev/ttyACM0 slider_to_3
```

Every move follows the same safety rules: it refuses to start unless the servo has a stored torque cap, sets and reads back a low torque limit, creeps a few degrees at a time, releases at once if the servo stalls, and always ends with torque off.

## Using it from Python

```python
from lebox import Board, Calibration, SimBus

calibration = Calibration.from_design()  # design values, for simulation only
bus = SimBus.for_board(calibration, start={"slider": 2.0})
board = Board(bus, calibration)

board.passive()  # torque off: modules can be moved
values = {name: round(value, 2) for name, value in board.values().items()}
print(values)  # {'switch': 0.0, 'dial': 50.0, 'plunger': 2.0, 'slider': 2.0}
print(board.read()["slider"].label)  # 2
```

## Development

```bash
git clone https://github.com/fysical-ai/lebox && cd lebox
make install        # editable install with the dev tools
make check          # ruff and the tests
```

[CONTRIBUTING.md](CONTRIBUTING.md) has the layout and the rules for changes, [CHANGELOG.md](CHANGELOG.md) what changed, and [RELEASING.md](RELEASING.md) how a release is made.

## Citing

If you use LeBox, please cite [the paper](https://arxiv.org/abs/2612.02474); [CITATION.cff](CITATION.cff) has the details, and GitHub's "Cite this repository" button gives BibTeX.

## Licence

MIT. The LeBox hardware builds on Microsoft's BusyBox (MIT) and on the SO-ARM100 (Apache-2.0); the print files in [hardware/](hardware/) come with the BusyBox licence text.
