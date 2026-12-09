"""The ``lebox`` rollout strategy: a policy plays LeBox tasks; the box resets and scores.

Each episode:

1. the arm goes back to the pose it had at start-up, clear of the box;
2. the box drives its modules to the task's start state and lets go;
3. the policy gets the whole instruction and acts, exactly as in LeRobot's own
   episodic strategy;
4. the box's encoders decide when the episode is over and how it went.

Nothing about the box reaches the policy: its inputs are the robot's own
observations. Box state is written to the results folder, and, when a dataset
is recorded, to a column of its own (``lebox.state``) that is not an
observation.

Written against LeRobot 0.7. Not yet run with a real arm and box.
"""

from __future__ import annotations

import contextlib
import json
import logging
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import numpy as np
from lerobot.datasets import VideoEncodingManager
from lerobot.processor import transition_to_robot_action
from lerobot.rollout import RolloutContext, RolloutStrategy, RolloutStrategyConfig
from lerobot.rollout.strategies import send_next_action
from lerobot.utils.constants import ACTION, OBS_STR
from lerobot.utils.cycle_timer import CycleTimer
from lerobot.utils.feature_utils import build_dataset_frame
from lerobot.utils.keyboard_input import init_keyboard_listener

from lebox import DEFAULT_MODULES, BoxOptions, BoxSession, MotionError, summarise

logger = logging.getLogger(__name__)

STATE_COLUMN = "lebox.state"
MODULE_NAMES = [spec.name for spec in DEFAULT_MODULES]
MAX_FAILED_RESETS = 3


@RolloutStrategyConfig.register_subclass("lebox")
@dataclass
class LeboxStrategyConfig(RolloutStrategyConfig, BoxOptions):
    """Run LeBox tasks with a policy: ``--strategy.type=lebox --strategy.port=/dev/ttyACM1``.

    The fields of ``lebox.BoxOptions`` are flags too: ``--strategy.task``,
    ``--strategy.levels``, ``--strategy.episodes``, ``--strategy.out``, ...
    With no task given, the LeBox Standard Test is run.

    Keys: right arrow (or n) ends the episode as aborted, left arrow (or r)
    runs it again, Esc (or q) stops the run.
    """

    # A dataset is recorded when --dataset.* flags are given; the results folder is written either way.
    dataset_mode: ClassVar[str] = "optional"

    park: bool = True
    """Before each box reset, move the arm back to the pose it had at start-up.
    Start the run with the arm clear of the box."""
    park_s: float = 2.0
    """How long that move takes."""
    start_pose: str | None = None
    """A JSON file of joint positions, as ``python -m lerobot_strategy_lebox.start_pose`` writes it.
    With it, the arm goes to that pose before every box reset instead of to the pose it had at
    start-up, so every episode begins where the demonstrations began. The first move there takes
    ``start_pose_s``; at the end of the run the arm goes back to where it was at start-up."""
    start_pose_s: float = 4.0
    """How long the first move to ``start_pose`` takes: it may be a long way from where the arm rests."""

    def extra_dataset_features(self) -> dict[str, dict]:
        return {STATE_COLUMN: {"dtype": "float32", "shape": (len(MODULE_NAMES),), "names": list(MODULE_NAMES)}}


def load_start_pose(path: str | Path, joints: dict[str, float]) -> dict[str, float]:
    """The joint positions in a start-pose file, checked against the arm's own joints."""
    try:
        pose = json.loads(Path(path).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read the start pose {path}: {exc}") from None
    pose = pose.get("pose", pose) if isinstance(pose, dict) else pose
    if not isinstance(pose, dict) or set(pose) != set(joints):
        raise ValueError(
            f"the start pose in {path} must give exactly the arm's joints ({', '.join(sorted(joints))}); "
            f"it gives {', '.join(sorted(pose)) if isinstance(pose, dict) else type(pose).__name__}"
        )
    values = {name: float(value) for name, value in pose.items()}
    if not all(math.isfinite(value) for value in values.values()):
        raise ValueError(f"the start pose in {path} holds a value that is not a number")
    return values


class LeboxStrategy(RolloutStrategy):
    config: LeboxStrategyConfig

    def __init__(self, config: LeboxStrategyConfig) -> None:
        super().__init__(config)
        self._session: BoxSession | None = None
        self._listener = None
        self._events: dict[str, bool] | None = None
        self._rest_pose: dict[str, float] | None = None
        self._at_start_pose = False

    def setup(self, ctx: RolloutContext) -> None:
        # The box first: a missing calibration should stop the run before the policy is loaded onto the robot.
        self._session = self.config.open()
        logger.info(
            "LeBox: %d episodes planned (%d already done), results in %s",
            self._session.remaining,
            self._session.skipped,
            self._session.out,
        )
        self._rest_pose = None
        self._at_start_pose = False
        if self.config.start_pose:
            at_connect = ctx.hardware.initial_position
            if not at_connect:
                raise RuntimeError("start_pose needs the arm's joint positions, and none were read at connect time")
            self._rest_pose = dict(at_connect)
            ctx.hardware.initial_position = load_start_pose(self.config.start_pose, at_connect)
            logger.info("LeBox: every episode starts from the pose in %s", self.config.start_pose)
        self._init_engine(ctx)
        self._listener, self._events = init_keyboard_listener()
        logger.info("LeBox strategy ready")

    def run(self, ctx: RolloutContext) -> None:
        session, events = self._session, self._events
        if session is None or events is None:
            raise RuntimeError(f"{type(self).__name__}: call setup() first")
        engine = self._require_engine()
        interpolator = self._require_interpolator()
        cfg = ctx.runtime.cfg
        robot = ctx.hardware.robot_wrapper
        dataset = ctx.data.dataset
        timer = CycleTimer(cfg.fps, interpolator.multiplier, records_data=dataset is not None)
        policy = getattr(getattr(cfg, "policy", None), "pretrained_path", None)
        failed_resets = 0

        with VideoEncodingManager(dataset) if dataset is not None else contextlib.nullcontext():
            try:
                while session.remaining and not events["stop_recording"] and not ctx.runtime.shutdown_event.is_set():
                    if self.config.park:
                        first = self._rest_pose is not None and not self._at_start_pose
                        duration = max(self.config.park_s, self.config.start_pose_s) if first else self.config.park_s
                        self.return_to_initial_position(hw=ctx.hardware, duration_s=duration)
                        self._at_start_pose = True
                    try:
                        planned = session.begin()
                    except MotionError as exc:
                        # Most likely the arm is still on a module. Record it and carry on, but not for ever.
                        record = session.skip(f"reset failed: {exc}")
                        logger.warning("LeBox: %s episode %d not run: %s", record["code"], record["episode"], exc)
                        failed_resets += 1
                        if failed_resets >= MAX_FAILED_RESETS:
                            raise RuntimeError(
                                f"the box could not be reset {MAX_FAILED_RESETS} times in a row; stopping. "
                                f"Last error: {exc}"
                            ) from exc
                        continue
                    failed_resets = 0
                    if planned is None:
                        break

                    logger.info("LeBox: %s episode %d: %s", planned.code, planned.number, session.instruction)
                    engine.set_task(session.instruction)
                    self._start_episode(robot, timer)
                    session.go()
                    stopped = self._policy_loop(ctx, session, events, timer)

                    if events["rerecord_episode"]:
                        events["rerecord_episode"] = False
                        events["exit_early"] = False
                        session.discard()
                        if dataset is not None:
                            dataset.clear_episode_buffer()
                        timer.log_episode_summary("discarded episode")
                        continue

                    extra = {"policy": None if policy is None else str(policy)}
                    if dataset is not None:
                        extra["dataset"] = dataset.repo_id
                        extra["dataset_episode"] = dataset.num_episodes
                    record = session.end(abort_reason="operator stop" if stopped else None, extra=extra)
                    result = record["result"]
                    logger.info(
                        "LeBox: %s (%d of %d steps, %.1f s)",
                        result["outcome"],
                        result["steps_completed"],
                        result["steps_total"],
                        result["duration_s"],
                    )
                    if dataset is not None:
                        dataset.save_episode()
                    timer.log_episode_summary(f"{planned.code} episode {planned.number}")
            finally:
                if self._rest_pose is not None:
                    # LeRobot's own shutdown returns the arm to "its initial position": make that where it rested.
                    ctx.hardware.initial_position = self._rest_pose
                timer.log_run_summary()
                if dataset is not None:
                    # Keep whatever was buffered if the loop ended on an exception; raises when there is nothing.
                    with contextlib.suppress(Exception):
                        dataset.save_episode()

    def _policy_loop(
        self, ctx: RolloutContext, session: BoxSession, events: dict[str, bool], timer: CycleTimer
    ) -> bool:
        """Let the policy act until the box says the episode is over. Returns True if a person stopped it."""
        engine = self._require_engine()
        interpolator = self._require_interpolator()
        robot = ctx.hardware.robot_wrapper
        dataset = ctx.data.dataset
        features = ctx.data.dataset_features
        planned = session.current
        # The box ends the episode at the task's time limit. This is only a backstop in case it cannot.
        give_up = time.perf_counter() + (planned.task.timeout_s if planned else 60.0) + 15.0

        while not session.done:
            self._tick(timer, new_cycle=interpolator.needs_new_action())
            if events["exit_early"] or events["rerecord_episode"] or events["stop_recording"]:
                stopped = events["exit_early"] or events["stop_recording"]
                events["exit_early"] = False
                return stopped
            if ctx.runtime.shutdown_event.is_set() or time.perf_counter() > give_up:
                return True

            with timer.section("observe"):
                obs = robot.get_observation()
            with timer.section("process_obs"):
                obs_processed = self._process_observation_and_notify(ctx.processors, obs)

            if self._handle_warmup(ctx.runtime.cfg.use_torch_compile, timer):
                continue

            step = send_next_action(obs_processed, obs, ctx, interpolator, timer)

            if step is not None:
                with timer.section("telemetry"):
                    self._log_telemetry(obs_processed, step, ctx.runtime)
                if dataset is not None and interpolator.emitted_policy_action:
                    with timer.section("record"):
                        snapshot = session.snapshot
                        values = snapshot.values if snapshot else {}
                        frame = {
                            **build_dataset_frame(features, obs_processed, prefix=OBS_STR),
                            **build_dataset_frame(features, transition_to_robot_action(step), prefix=ACTION),
                            STATE_COLUMN: np.array(
                                [values.get(name, np.nan) for name in MODULE_NAMES], dtype=np.float32
                            ),
                            "task": engine.dispatched_task,
                        }
                        dataset.add_frame(frame)

            engine.pump_query(obs_processed)
            timer.wait()
        return False

    def teardown(self, ctx: RolloutContext) -> None:
        cfg = ctx.runtime.cfg
        if self._listener is not None:
            self._listener.stop()
        if self._session is not None:
            records, out = self._session.records, self._session.out
            self._session.close()
            if records:
                for row in summarise(records):
                    if row.group == "all":
                        logger.info(
                            "LeBox %s: %d of %d episodes succeeded (%.0f %%)",
                            row.level or "task",
                            row.successes,
                            row.episodes,
                            100 * row.rate,
                        )
                logger.info("LeBox: full report with: lebox suite report %s", out)
        if ctx.data.dataset is not None:
            ctx.data.dataset.finalize()
        self._teardown_hardware(ctx.hardware, return_to_initial_position=cfg.return_to_initial_position)
        logger.info("LeBox strategy teardown complete")
