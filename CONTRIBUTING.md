# Contributing to LeBox

Thanks for helping. LeBox is open source and will stay that way (MIT).

## Set up

```bash
git clone https://github.com/fysical-ai/lebox && cd lebox
python3 -m venv .venv && source .venv/bin/activate
make install          # pip install -e ".[dev]"
pre-commit install    # ruff on every commit
make check            # lint and tests
```

Everything in the core package runs on the simulated board (`--sim`), so no hardware is needed for most work. For the LeRobot plugin, use Python 3.12 and `make install-lerobot`, then `make test-lerobot`.

## Layout

| Path | What |
|---|---|
| `src/lebox/` | the core package: driver, calibration, motion, tasks, scorer, suites, CLI |
| `src/lebox/builtin_tasks/`, `src/lebox/library/` | built-in tasks and the standard tests (shipped in the wheel) |
| `tests/` | core tests; `fake_serial.py` emulates servos on the bus |
| `lerobot_strategy_lebox/` | the LeRobot 0.7 plugin, a distribution of its own (LeRobot finds it by name) |
| `deploy/` | files for setting up a rig |
| `hardware/` | print files for the box, by design version |
| `docs/` | guides, hardware procedures, results and the design record |

## Rules for changes

- One change per branch and pull request; `main` is protected by CI.
- Add or update tests with every behaviour change. Hardware code is tested against `tests/fake_serial.py`.
- Add a line to `CHANGELOG.md` under "Unreleased". Mark changes to a frozen standard test, scoring or step codes as **results**, because they make new results incomparable with old ones.
- Do not edit a frozen suite in `src/lebox/library/`: a changed task, start, pose, seed or episode count is a new version.
- Code that drives servos keeps the safety rules in the README ("On real servos"): a stored torque cap, read-back limits, creeping moves, release on stall, torque off at the end. Do not add a way around them.
- Say in the pull request whether the change has run on a real box.

## Reporting

Use the issue templates: a bug report for the software, a build or hardware report for building and running a box.
