# LeBox repository: notes for coding agents

Software for LeBox, a self-resetting, self-scoring test bench for robot manipulation policies (SO-101 arm, LeRobot). Two Python packages: `lebox` (core, `src/lebox/`, Python 3.10+) and `lerobot_strategy_lebox` (LeRobot 0.7 plugin, `lerobot_strategy_lebox/`, Python 3.12+). Layout and contribution rules: `CONTRIBUTING.md`.

## Commands

- `make check`: ruff lint and format check, then the core tests. Run before every commit.
- `make fmt`: apply ruff fixes and formatting.
- `make test-lerobot`: the plugin tests; needs Python 3.12 and LeRobot 0.7 installed.
- Everything can be exercised without hardware: `lebox ... --sim`.

## Way of working

- Each piece of work on its own branch, opened as a pull request. The maintainer merges; do not push to `main`.
- Every behaviour change comes with tests and a `CHANGELOG.md` line under "Unreleased".
- Keep the README status table and the docs truthful about what has and has not run on real hardware.

## Safety: code that moves servos

The modules are 3D-printed and can be broken by the servos. Code under `src/lebox/` that drives servos must keep these rules, and no change may add a way around them:

- refuse to move a servo that has no stored torque cap, or whose cap is above the allowed maximum;
- set the working torque limit low and read it back before enabling torque;
- creep a few degrees at a time, release at once on a stall, and always end with torque off.

Never write code that runs `setup-motors` or `calibrate` against a port without the user choosing that port; never run LeRobot's motor setup or calibration on the box's port.

## Frozen data

`src/lebox/library/standard_test_v1.yaml` is frozen. LeBox-42 (`lebox42.yaml`) is a draft; a change to a task, start, pose, seed or episode count must bump its version. Mark such changes as **results** in the changelog.
