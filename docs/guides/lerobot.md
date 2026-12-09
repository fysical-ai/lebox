# LeBox with LeRobot

Two commands connect LeBox to [LeRobot](https://github.com/huggingface/lerobot):

| Command | What it does |
|---|---|
| `lebox-record` | You teleoperate; the box sets up each demonstration, reads out the instruction and stops the recording when the task is done |
| `lerobot-rollout --strategy.type=lebox` | A trained policy plays LeBox tasks; the box resets itself and scores every episode |

Both are in the package `lerobot_strategy_lebox`, in this repository, written against LeRobot 0.7.0. `lebox-record` has run with a real SO-101 arm, a camera and the box (30 Nov 2026). The rollout strategy has run one task on the real arm and box with a trained ACT policy (1 Dec 2026, 5 of 5 episodes); the standard test has not yet been run with a policy.

## Install

LeRobot needs Python 3.12 or newer. In the environment where LeRobot is installed:

```bash
pip install lebox lerobot_strategy_lebox                    # a release
pip install -e . -e ./lerobot_strategy_lebox                # or a checkout, from the repository root
```

[deployment.md](deployment.md) sets up a whole rig, with stable port names.

LeRobot finds the strategy by the package's name; nothing else has to be configured. Check with:

```bash
lerobot-rollout --strategy.type=lebox --help | grep strategy.port
```

## Before the first run

- The box is calibrated: `lebox calibrate --port <box port>` (see [commissioning](../hardware/commissioning.md)).
- You know both serial ports. The arm and the box each have their own servo adapter. Find them with `lebox ports`, unplugging one at a time, or install stable names with [deployment.md](deployment.md). Below, the arm is on `/dev/ttyACM0`, the leader arm on `/dev/ttyACM2` and the box on `/dev/ttyACM1`.
- The arm starts each run in a pose that is clear of the box. The strategy takes the arm back to that pose before every reset.

## The policy never sees the box

A policy's inputs are the robot's own observations: cameras and joint positions. The box's encoder readings go to the results folder, and into a dataset column of their own (`lebox.state`) that is not an observation. That is what makes the score independent of the policy.

## The instruction decides the task

Every episode has its own instruction, for example "Set the white slider to 3" or "Push the red plunger all the way in, then set the black switch to position II". The standard test, LeBox-42, runs 42 different tasks on the same four modules, so the policy has to act on the instruction: it needs to be a language-conditioned policy (SmolVLA and similar). A policy without language input, such as ACT, can only be trained for one task; test that with `--strategy.task`.

## Recording demonstrations

```bash
lebox-record \
    --robot.type=so101_follower --robot.port=/dev/ttyACM0 --robot.id=follower \
    --teleop.type=so101_leader --teleop.port=/dev/ttyACM2 --teleop.id=leader \
    --dataset.repo_id=$HF_USER/lebox_moves \
    --box.port=/dev/ttyACM1 --box.out=runs/record-moves
```

Add the camera and other `--robot.*` and `--dataset.*` flags exactly as for `lerobot-record`; every one of its flags works.

Each demonstration goes like this:

1. "Move the arm clear": a few seconds to take the arm off the modules (`--clear_time_s`, default 3). Not recorded.
2. The box drives its modules to the start state and lets go.
3. The instruction is read out and recording starts.
4. The moment the box sees the task done, recording stops and the episode is saved with that instruction.

A demonstration that did not complete the task is left out of the dataset, noted in the results, and the session moves on to the next one. So the dataset holds successful episodes only, and nobody gets stuck on a hard move. `--attempts=3` gives each demonstration three tries before moving on; `--keep_failed=true` keeps the failed ones in the dataset too. At the end the command lists what was not completed.

The keys are LeRobot's: right arrow gives up on this demonstration and moves on, left arrow starts it again, Esc stops the session. LeRobot's own spoken announcements are silenced; what you hear is "Move the arm clear" and then the instruction.

What is recorded, by default: **every single move between two standard states of one tile**, 52 in all (6 for the switch, 20 for the valve, 6 for the plunger, 20 for the slider), in a shuffled order. These are the building blocks of the standard test's longer tasks. `--box.episodes=5` records each move five times (260 demonstrations).

Other plans:

```bash
--box.moves=mid_to_end --box.episodes=5           # from the middle to each end: 8 easy moves, a good first round
--box.moves=end_to_end                            # from one end to the other: 8 moves
--box.moves=end_to_mid                            # from each end to the middle: 8 moves that have to stop on a mark
--box.task="C0 A2 D4 AS B0" --box.episodes=20     # one task, twenty times
--box.task=slider_to_3 --box.episodes=50          # a built-in task or a task file
--box.wording=varied                              # a different wording of the instruction each time
--box.wording=train                               # the same, but the last alternative is never used: test it later with held_out
--box.limit=10                                    # stop after ten episodes of the plan: a test batch
```

### A first round for language-conditioned policies

```bash
--box.moves=first_round --box.episodes=50 --box.wording=train --tail_s=2
```

Eight moves, the same as `mid_to_end`, but the box sets **all four** modules before every episode: switch at O, valve at 50, plunger half way, slider at 2.5. Every episode then starts from the same scene, and only the instruction says which of the eight moves is wanted. No LeBox-42 task starts with the plunger half way or the slider at 2.5, so none of these episodes copies a test task. Each round holds every move once, in a shuffled order.

`--tail_s=2` keeps recording for two seconds after the box sees the task done ("Done. Back to the start." is read out), so the demonstration includes letting go and returning to the start pose. The score is fixed at the moment the task is done.

Start every episode from the same raised arm pose, one from which the camera sees the whole board; the "Move the arm clear" pause is the time to go there. The software does not check the pose. Not yet run on hardware.

`--box.resume_results=true` together with LeRobot's `--resume=true` is meant to carry on an interrupted session, skipping the moves already in `--box.out`. That combination has not been tested.

The flags `--dataset.num_episodes`, `--dataset.episode_time_s`, `--dataset.reset_time_s` and `--dataset.single_task` are set by the plan and the tasks; a value given for them is ignored.

Then train with `lerobot-train` as usual.

## Testing a policy

One task:

```bash
lerobot-rollout --strategy.type=lebox \
    --strategy.port=/dev/ttyACM1 --strategy.task="D1 > D3" --strategy.episodes=10 \
    --strategy.out=runs/my_policy-d3 \
    --policy.path=$HF_USER/my_policy \
    --robot.type=so101_follower --robot.port=/dev/ttyACM0 --robot.id=follower
```

LeBox-42, the standard test (leave `--strategy.task` out):

```bash
lerobot-rollout --strategy.type=lebox \
    --strategy.port=/dev/ttyACM1 --strategy.out=runs/my_policy-standard \
    --policy.path=$HF_USER/my_policy \
    --robot.type=so101_follower --robot.port=/dev/ttyACM0 --robot.id=follower

lebox suite report runs/my_policy-standard
```

Useful flags:

| Flag | Meaning |
|---|---|
| `--strategy.levels=[single]` | only these levels of the test |
| `--strategy.episodes=1` | episodes per task; one is a quick pass, a single round of 42 episodes |
| `--strategy.wording=varied` | alternative wordings instead of the plain sentence |
| `--strategy.resume_results=true` | carry on a run that stopped, skipping the episodes already in `--strategy.out` |
| `--strategy.park=false` | do not move the arm back to its start pose before each reset |
| `--strategy.start_pose=~/.lebox/start_pose.json` | start every episode from the pose in this file, not from where the arm was at start-up. `python -m lerobot_strategy_lebox.start_pose <dataset> ~/.lebox/start_pose.json` writes it from the first frame of every recorded episode. Not yet run on hardware |
| `--strategy.sim=true` | no box connected: a dry run of everything else. Every episode ends at its time limit |
| `--dataset.repo_id=$HF_USER/rollout_my_policy` | also record the episodes as a LeRobot dataset, with the `lebox.state` column |

Each episode:

1. The arm goes back to its start pose.
2. The box resets and lets go.
3. The policy gets the whole instruction and acts.
4. The box ends the episode: at success, or at the task's time limit (20 s per action for tasks written in step codes). The clock starts when the box lets go, so a slow first inference counts against the policy.

Keys: right arrow (or `n`) ends the episode as aborted, left arrow (or `r`) runs it again, Esc (or `q`) stops the run.

If a reset fails, most likely because the arm is still on a module, the episode is recorded as `aborted` and the run goes on. Three failed resets in a row stop the run.

## What ends up where

| Where | What |
|---|---|
| `<out>/results.jsonl` | one line per episode: task, instruction, start state, outcome, steps completed, times, which policy |
| `<out>/traces/` | the box's encoder readings for every episode, about 30 a second |
| the LeRobot dataset, if one is recorded | the robot's observations and actions; for rollouts also `lebox.state` |

`lebox suite report <out>` prints success by level with 95 % intervals. `lebox score` re-scores a single trace against a task.

## Not known until it runs on hardware

- Whether the arm's park move always clears the box in time for the reset.
- How long the box's readings take over your adapter. They are read on their own thread so that they cannot slow the robot's loop.
- Whether three seconds is enough to take the arm clear when recording.
- Anything about LeRobot's own behaviour with your cameras and policy; LeBox does not touch that.
