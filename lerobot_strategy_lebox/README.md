# lerobot_strategy_lebox

LeBox for [LeRobot](https://github.com/huggingface/lerobot) 0.7: a policy plays LeBox tasks while the box resets itself and scores every episode.

- `lerobot-rollout --strategy.type=lebox`: run a task, or the whole LeBox Standard Test, with a trained policy.
- `lebox-record`: record demonstrations by teleoperation, with the box resetting itself and ending each episode when the task is done.

Install both packages from the repository root (Python 3.12 or newer, as LeRobot needs):

```bash
pip install -e . -e ./lerobot_strategy_lebox
```

The guide is in [docs/lerobot.md](../docs/lerobot.md).

Written against LeRobot 0.7.0. `lebox-record` has run with a real SO-101 arm and box; the rollout strategy is so far tested with stand-ins for the robot and the policy only.
