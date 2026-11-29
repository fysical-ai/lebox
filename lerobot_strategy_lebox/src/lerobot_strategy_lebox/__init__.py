"""LeBox for LeRobot.

Importing this package registers the ``lebox`` rollout strategy, so
``lerobot-rollout --strategy.type=lebox`` works. LeRobot imports it on its
own, because the distribution is named ``lerobot_strategy_lebox``.
"""

from .strategy import LeboxStrategy, LeboxStrategyConfig

__all__ = ["LeboxStrategy", "LeboxStrategyConfig"]
