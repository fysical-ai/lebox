"""``lebox-record``: record demonstrations with the box resetting itself and ending each episode.

This is LeRobot's own ``lerobot-record`` with its control loop wrapped. Per
episode:

1. the operator takes the arm clear of the modules (a few seconds, not recorded);
2. the box drives its modules to the start state and lets go;
3. the instruction is read out and recording starts;
4. the moment the box's encoders see the task done, recording stops.

A demonstration that did not complete the task is left out of the dataset and
the session moves on to the next one, so the dataset holds successful
episodes only. ``--attempts=3`` gives each one three tries first, and
``--keep_failed=true`` keeps the failed ones too. ``--tail_s=2`` keeps
recording for two seconds after the task is done, for the way back to the
start pose. By default the plan is
every single move between two standard states, the training set for the
LeBox Standard Test; ``--box.moves=mid_to_end`` is a smaller, easier first
round.

    lebox-record --robot.type=so101_follower --robot.port=/dev/ttyACM0 --robot.id=follower \\
        --teleop.type=so101_leader --teleop.port=/dev/ttyACM2 --teleop.id=leader \\
        --dataset.repo_id=$HF_USER/lebox_moves --box.port=/dev/ttyACM1

Every ``lerobot-record`` flag works. ``--dataset.num_episodes``,
``--dataset.episode_time_s``, ``--dataset.reset_time_s`` and
``--dataset.single_task`` are set by the plan and the tasks, so any value
given for them is ignored.

Box state is not written into the dataset; it is in the traces next to
``results.jsonl`` in ``--box.out``.

Written against LeRobot 0.7.
"""

import importlib.metadata
import logging
import threading
from dataclasses import dataclass, field

from lerobot.configs import parser
from lerobot.scripts import lerobot_record
from lerobot.scripts.lerobot_record import RecordConfig
from lerobot.utils.utils import log_say

from lebox import BoxOptions, BoxSession, MotionError

logger = logging.getLogger(__name__)

MAX_FAILED_RESETS = 3
_SILENCED = ("Recording episode", "Reset the environment", "Re-record episode")


@dataclass
class LeboxRecordConfig(RecordConfig):
    box: BoxOptions = field(default_factory=BoxOptions)
    """The box and what to record: ``--box.port``, ``--box.task``, ``--box.episodes``, ``--box.out``, ..."""
    clear_time_s: float = 3.0
    """Time for the operator to take the arm clear of the modules before the box resets."""
    attempts: int = 1
    """How many tries each demonstration gets. After the last failed try the session moves on to the next one."""
    keep_failed: bool = False
    """Keep demonstrations that did not complete the task in the dataset."""
    tail_s: float = 0.0
    """Keep recording this long after the box sees the task done, so that the demonstration
    includes the arm letting go and going back to its start pose. The score is fixed at the
    moment the task is done; what happens in the tail does not change it."""

    def __post_init__(self):
        super().__post_init__()
        if self.box.task is None and self.box.suite is None and self.box.moves is None:
            self.box.moves = "all"  # the default plan: every single move between standard states
        if self.attempts < 1:
            raise ValueError("attempts must be at least 1")
        if self.tail_s < 0:
            raise ValueError("tail_s cannot be negative")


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
    state = {"first": True, "failed_resets": 0, "attempts": 0}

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
                    snapshot = session.snapshot
                    solved = snapshot is not None and snapshot.t < planned.task.timeout_s
                    if cfg.tail_s > 0 and solved:
                        log_say("Done. Back to the start.", cfg.play_sounds)
                        if over.wait(cfg.tail_s):
                            return
                    events["exit_early"] = True  # ends LeRobot's loop on its next tick
                    return

        watcher = threading.Thread(target=watch, name="lebox-record-watch", daemon=True)
        watcher.start()
        try:
            original(
                events=events,
                dataset=dataset,
                control_time_s=planned.task.timeout_s + 5.0 + cfg.tail_s,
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
            state["attempts"] = 0
            record = session.end(extra={"dataset": dataset.repo_id, "dataset_episode": dataset.num_episodes})
            logger.info("LeBox: %s in %.1f s", record["result"]["outcome"], record["result"]["duration_s"])
            return
        events["rerecord_episode"] = True  # either way the dataset does not keep this demonstration
        state["attempts"] += 1
        if state["attempts"] < cfg.attempts:
            logger.info("LeBox: not completed (%s); asking for it again", result.outcome)
            log_say("Not completed. Again.", cfg.play_sounds)
            session.discard()
            return
        # Out of tries: note how it went in the results and move on to the next one.
        state["attempts"] = 0
        record = session.end(extra={"dataset": dataset.repo_id, "dataset_episode": None})
        logger.info("LeBox: %s not completed (%s); moving on", record["code"], result.outcome)
        log_say("Not completed. Next.", cfg.play_sounds)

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
    original_say = lerobot_record.log_say

    def say(text, *args, **kwargs):
        # LeRobot announces its own episode count, reset phase and re-records. Here the box runs
        # those, and the only thing the operator should hear before a move is its instruction.
        if text.startswith(_SILENCED):
            logger.debug("LeRobot: %s", text)
            return
        original_say(text, *args, **kwargs)

    lerobot_record.record_loop = box_loop(original, session, cfg)
    lerobot_record.log_say = say
    try:
        return lerobot_record.record.__wrapped__(cfg)
    finally:
        lerobot_record.record_loop = original
        lerobot_record.log_say = original_say
        _report(session)
        session.close()


def _report(session: BoxSession) -> None:
    """Say at the end what was saved and what was not completed."""
    records = session.records[session.skipped :]
    if not records:
        return
    missed = [record["code"] for record in records if not record["result"]["success"]]
    logger.info(
        "LeBox: %d of %d demonstrations completed. Results in %s", len(records) - len(missed), len(records), session.out
    )
    if missed:
        logger.info("LeBox: not completed: %s", ", ".join(missed))


def main() -> None:
    from lerobot.utils.import_utils import register_third_party_plugins

    register_third_party_plugins()
    record()


if __name__ == "__main__":
    main()
