# Changelog

All notable changes to `lebox` and `lerobot_strategy_lebox`. The two packages are released together with the same version number. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and versions follow [Semantic Versioning](https://semver.org/); while the version is 0.x, a minor release may break things and says so here.

A change to a frozen standard test, to scoring, or to the step codes makes new results incomparable with old ones. Such changes are marked **results** below.

## [Unreleased]

### Added
- `--box.moves=first_round`: the eight middle-to-end moves with the whole board set to `A0 B50 C2 D2.5` before every episode, so that only the instruction tells the episodes apart.
- `--box.wording=train` and `held_out`: keep the last alternative wording of every step out of training and test on it later. Results record which was used.
- `--box.limit=N`: stop after N episodes of the plan.
- `lebox-record --tail_s`: keep recording after the task is done, for the way back to the start pose.
- `--strategy.start_pose`: a rollout starts every episode from a pose file instead of from wherever the arm was at start-up; `python -m lerobot_strategy_lebox.start_pose` writes that file from the first frames of a recorded dataset.

### Changed
- The moves plans are shuffled round by round: every round holds each move once. The order for a given seed differs from 0.1.0.

## [0.1.0] - 2026-12-07

The first release: everything the first box has run on, packaged for rigs.

### Added
- Feetech STS bus driver and `lebox ports`, `ping`, `setup-motors`.
- `lebox calibrate`: finds every module's hard stops at the lowest torque that works; `--bench` for loose servos.
- Safe motion with `lebox move`, `reset` and `selftest`: stored torque cap required, read-back limits, creeping moves, release on stall, torque off at the end.
- Tasks as YAML or step codes, a scorer computed from encoder traces, and trace files; `lebox task`, `codes`, `score`, `board`, `monitor`.
- The standard tests: LeBox-42 (`2.0-draft`) and the frozen v1.0.
- `lerobot_strategy_lebox` for LeRobot 0.7: `lebox-record` and `lerobot-rollout --strategy.type=lebox`.
- `LEBOX_PORT`: the box's port when `--port` is not given.
- Rig deployment kit in `deploy/`: udev rules for stable adapter names, an environment file, and a deployment guide.
- CI on GitHub Actions (lint, tests on Python 3.10 to 3.13, the LeRobot plugin against LeRobot 0.7, package build) and tag-driven releases to PyPI.

### Fixed
- The plugin test that counted LeBox-42's tasks by hand now counts them from the suite.
- Session tests no longer leave results files open.

### Hardware
- Run on the first box (29 November to 1 December 2026): calibration, reset, scoring by hand, recording with an SO-101, and a trained ACT policy (5 of 5 on one task). LeBox-42 and `calibrate --bench` have not yet run on hardware.

[Unreleased]: https://github.com/fysical-ai/lebox/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/fysical-ai/lebox/releases/tag/v0.1.0
