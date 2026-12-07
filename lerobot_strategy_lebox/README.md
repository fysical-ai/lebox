# lerobot_strategy_lebox

LeBox for [LeRobot](https://github.com/huggingface/lerobot) 0.7: a policy plays LeBox tasks while the box resets itself and scores every episode.

- `lerobot-rollout --strategy.type=lebox`: run a task, or the whole standard test (LeBox-42), with a trained policy.
- `lebox-record`: record demonstrations by teleoperation, with the box resetting itself and ending each episode when the task is done.

Install (Python 3.12 or newer, as LeRobot needs):

```bash
pip install lerobot_strategy_lebox                       # a release; pulls in lebox
pip install -e . -e ./lerobot_strategy_lebox             # or a checkout, from the repository root
```

The guide is in [docs/guides/lerobot.md](../docs/guides/lerobot.md).

Written against LeRobot 0.7.0. `lebox-record` has run with a real SO-101 arm and box; the rollout strategy has run a trained ACT policy on the real arm and box. Its tests run in CI against LeRobot 0.7 with stand-ins for the robot and the policy.
