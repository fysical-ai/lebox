"""``lebox-record``: record demonstrations with the box resetting itself and ending each episode.

This is LeRobot's own ``lerobot-record`` with its control loop wrapped. Per
episode:

1. the operator takes the arm clear of the modules (a few seconds, not recorded);
2. the box drives its modules to the start state and lets go;
3. the instruction is read out and recording starts;
4. the moment the box's encoders see the task done, recording stops.

A demonstration that did not complete the task is thrown away and asked for
again, so the dataset holds successful episodes only (``--keep_failed=true``
keeps them all). By default the plan is every single move between two
standard states: the training set for the LeBox Standard Test.

    lebox-record --robot.type=so101_follower --robot.port=/dev/ttyACM0 --robot.id=follower \\
        --teleop.type=so101_leader --teleop.port=/dev/ttyACM2 --teleop.id=leader \\
        --dataset.repo_id=$HF_USER/lebox_moves --box.port=/dev/ttyACM1

Every ``lerobot-record`` flag works. ``--dataset.num_episodes``,
``--dataset.episode_time_s``, ``--dataset.reset_time_s`` and
``--dataset.single_task`` are set by the plan and the tasks, so any value
given for them is ignored.

Box state is not written into the dataset; it is in the traces next to
``results.jsonl`` in ``--box.out``.

Written against LeRobot 0.7. Not yet run with a real arm and box.
"""

import importlib.metadata
import logging
import threading
from dataclasses import dataclass, field

from lebox import BoxOptions, BoxSession, MotionError
from lerobot.configs import parser
from lerobot.scripts import lerobot_record
from lerobot.scripts.lerobot_record import RecordConfig
from lerobot.utils.utils import log_say

logger = logging.getLogger(__name__)

MAX_FAILED_RESETS = 3


@dataclass
class LeboxRecordConfig(RecordConfig):
    box: BoxOptions = field(default_factory=BoxOptions)
    """The box and what to record: ``--box.port``, ``--box.task``, ``--box.episodes``, ``--box.out``, ..."""
    clear_time_s: float = 3.0
    """Time for the operator to take the arm clear of the modules before the box resets."""
    keep_failed: bool = False
    """Keep demonstrations that did not complete the task."""

    def __post_init__(self):
        super().__post_init__()
        if self.box.task is None and self.box.suite is None:
            self.box.moves = True  # the default plan: every single move between standard states


def _check_lerobot() -> None:
    """LeRobot's record function is wrapped from outside, so this only works with the version it was written for."""
    version = importlib.metadata.version("lerobot")
    if not version.startswith("0.7.") or not hasattr(lerobot_record.record, "__wrapped__"):
        raise RuntimeError(
            f"lebox-record was written for LeRobot 0.7 and wraps its record loop; LeRobot {version} is installed. "
            "Install lerobot 0.7, or check for a newer lerobot_strategy_lebox."
        )


def box_loop(original, session: BoxSession, cfg: LeboxRecordConfig):
    """LeRobot's record loop, with the box around it. Returns the function ``record`` should call instead."""
    state = {"first": True, "failed_resets": 0}

    def loop(*, events, dataset=None, control_time_s=None, single_task=None, **rest):
        if dataset is None:
            return  # LeRobot's own reset phase: the box resets itself at the start of the next episode
        if events["stop_recording"]:
            return

        if not state["first"] and cfg.clear_time_s > 0:
            log_say("Move the arm clear", cfg.play_sounds)
            original(events=events, dataset=None, control_time_s=cfg.clear_time_s, single_task=None, **rest)
            events["exit_early"] = False
            if events["stop_recording"]:
                return
        state["first"] = False

        try:
            planned = session.begin()
        except MotionError as exc:
            state["failed_resets"] += 1
            logger.warning("LeBox: reset failed (%s). Is the arm clear of the modules?", exc)
            log_say("Reset failed. Move the arm clear.", cfg.play_sounds)
            events["rerecord_episode"] = True  # nothing was recorded; LeRobot comes round again
            if state["failed_resets"] >= MAX_FAILED_RESETS:
                logger.error("LeBox: the box could not be reset %d times in a row; stopping.", MAX_FAILED_RESETS)
                events["stop_recording"] = True
            return
        state["failed_resets"] = 0
        if planned is None:
            events["rerecord_episode"] = True
            events["stop_recording"] = True
            return

        logger.info("LeBox: %s (%d to go): %s", planned.code, session.remaining, session.instruction)
        log_say(session.instruction, cfg.play_sounds)
        session.go()

        over = threading.Event()

        def watch() -> None:
            while not over.wait(0.02):
                if session.done:
                    events["exit_early"] = True  # ends LeRobot's loop on its next tick
                    return

        watcher = threading.Thread(target=watch, name="lebox-record-watch", daemon=True)
        watcher.start()
        try:
            original(
                events=events,
                dataset=dataset,
                control_time_s=planned.task.timeout_s + 5.0,
                single_task=session.instruction,
                **rest,
            )
        finally:
            over.set()
            watcher.join(timeout=1.0)
        events["exit_early"] = False

        if events["rerecord_episode"] or events["stop_recording"]:
            session.discard()
            events["rerecord_episode"] = True  # an unfinished demonstration is not saved
            return
        result = session.result()
        if result.success or cfg.keep_failed:
            record = session.end(extra={"dataset": dataset.repo_id, "dataset_episode": dataset.num_episodes})
            logger.info("LeBox: %s in %.1f s", record["result"]["outcome"], record["result"]["duration_s"])
            return
        logger.info("LeBox: not completed (%s); asking for it again", result.outcome)
        log_say("Not completed. Again.", cfg.play_sounds)
        session.discard()
        events["rerecord_episode"] = True

    return loop


@parser.wrap()
def record(cfg: LeboxRecordConfig):
    _check_lerobot()
    session = cfg.box.open()  # before the robot is touched: a missing calibration should stop here
    if not session.remaining:
        session.close()
        raise SystemExit(f"Nothing to record: every planned episode is already in {session.out}.")
    cfg.dataset.num_episodes = session.remaining
    cfg.dataset.reset_time_s = 0
    logger.info("LeBox: %d demonstrations to record, results in %s", session.remaining, session.out)

    original = lerobot_record.record_loop
    lerobot_record.record_loop = box_loop(original, session, cfg)
    try:
        return lerobot_record.record.__wrapped__(cfg)
    finally:
        lerobot_record.record_loop = original
        session.close()


def main() -> None:
    from lerobot.utils.import_utils import register_third_party_plugins

    register_third_party_plugins()
    record()


if __name__ == "__main__":
    main()
