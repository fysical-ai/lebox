"""lebox-record: LeRobot's record loop with the box around it."""

import time
from unittest.mock import MagicMock

import draccus
import pytest
from lerobot.scripts import lerobot_record

import lerobot_strategy_lebox.record as module
from lebox import BoxOptions
from lebox.suite import load_results
from lerobot_strategy_lebox.record import LeboxRecordConfig, box_loop

ROBOT = [
    "--robot.type=so101_follower",
    "--robot.port=/dev/ttyACM0",
    "--robot.id=follower",
    "--teleop.type=so101_leader",
    "--teleop.port=/dev/ttyACM2",
    "--teleop.id=leader",
    "--dataset.repo_id=user/lebox_moves",
]


def parse(*flags):
    import lerobot.robots.so_follower
    import lerobot.teleoperators.so_leader  # noqa: F401

    return draccus.parse(LeboxRecordConfig, args=[*ROBOT, "--play_sounds=false", *flags])


def test_every_lerobot_record_flag_still_works_and_the_box_has_its_own(tmp_path):
    cfg = parse("--box.port=/dev/ttyACM1", "--box.episodes=3", "--dataset.fps=30", "--clear_time_s=2")
    assert cfg.robot.port == "/dev/ttyACM0" and cfg.teleop.port == "/dev/ttyACM2" and cfg.dataset.fps == 30
    assert cfg.box.port == "/dev/ttyACM1" and cfg.clear_time_s == 2 and not cfg.keep_failed
    assert cfg.box.moves == "all" and len(cfg.box.plan()) == 3 * 52  # by default: every single move, here three times
    assert parse("--box.task=C0 A2 D4 AS B0").box.moves is None
    first_round = parse("--box.moves=mid_to_end", "--box.episodes=5", "--attempts=2")
    assert len(first_round.box.plan()) == 40 and first_round.attempts == 2
    with pytest.raises(Exception):
        draccus.parse(LeboxRecordConfig, args=[a for a in ROBOT if "teleop" not in a])  # a teleoperator is required


def place(session, name, value):
    spec = session.board.spec(name)
    cal = session.board.calibration.modules[name]
    session.board.bus.place(spec.servo_id, spec.raw_from_value(value, cal.raw_lo, cal.raw_hi))


class Operator:
    """Stands in for LeRobot's record loop with a person on the leader arm."""

    def __init__(self, session):
        self.session = session
        self.calls = []
        self.script = []  # per recorded episode: what the person does
        self.tails = []  # how long each solved episode went on being recorded after the box saw it done

    def __call__(self, *, events, dataset=None, control_time_s=None, single_task=None, **rest):
        self.calls.append(("record" if dataset is not None else "clear", control_time_s, single_task))
        if dataset is None:
            return
        action = self.script.pop(0) if self.script else "solve"
        if action == "solve":
            goal = self.session.current.task.steps[0].goals[0]
            place(self.session, goal.module, goal.target)
        elif action == "left":
            events["rerecord_episode"] = True
            return
        elif action == "right":
            return  # LeRobot's loop ends at once when the right arrow sets exit_early
        elif action == "esc":
            events["stop_recording"] = True
            return
        deadline = time.monotonic() + (2.5 if action == "idle" else 10.0)
        began = done_at = time.monotonic()
        while not events["exit_early"] and time.monotonic() < deadline:
            dataset.add_frame({"task": single_task})
            if not self.session.done:
                done_at = time.monotonic()
            time.sleep(0.01)
        if action == "solve" and done_at > began:
            self.tails.append(time.monotonic() - done_at)


def lerobot_record_stand_in(session_holder, saved):
    """What LeRobot's record() does around its loop: count saved episodes, honour re-record and stop."""

    def record(cfg):
        events = {"exit_early": False, "rerecord_episode": False, "stop_recording": False}
        dataset = MagicMock()
        dataset.repo_id = cfg.dataset.repo_id
        dataset.num_episodes = 0
        recorded = 0
        while recorded < cfg.dataset.num_episodes and not events["stop_recording"]:
            lerobot_record.log_say(f"Recording episode {recorded}", True)
            lerobot_record.record_loop(
                events=events,
                dataset=dataset,
                control_time_s=cfg.dataset.episode_time_s,
                single_task=cfg.dataset.single_task,
                fps=30,
            )
            if not events["stop_recording"] and (recorded < cfg.dataset.num_episodes - 1 or events["rerecord_episode"]):
                lerobot_record.record_loop(
                    events=events, control_time_s=cfg.dataset.reset_time_s, single_task=cfg.dataset.single_task, fps=30
                )
            if events["rerecord_episode"]:
                events["rerecord_episode"] = False
                events["exit_early"] = False
                continue
            saved.append(dataset.add_frame.call_args.args[0]["task"])
            dataset.num_episodes += 1
            recorded += 1
        lerobot_record.log_say("Stop recording", True)
        return dataset

    return record


spoken = []  # what LeRobot's own record function got to say aloud


@pytest.fixture
def recording(tmp_path, monkeypatch):
    """Run lebox-record's own record() with stand-ins for LeRobot's record() and its loop."""

    def start(*flags, script=()):
        cfg = parse("--box.sim=true", f"--box.out={tmp_path / 'run'}", "--clear_time_s=0.5", *flags)
        saved = []
        operators = []
        spoken.clear()
        real_open = BoxOptions.open

        def open_and_keep(options):
            session = real_open(options)
            operator = Operator(session)
            operator.script = list(script)
            operators.append(operator)
            monkeypatch.setattr(lerobot_record, "record_loop", operator)
            return session

        monkeypatch.setattr(BoxOptions, "open", open_and_keep)
        monkeypatch.setattr(lerobot_record, "log_say", lambda text, *args, **kwargs: spoken.append(text))
        monkeypatch.setattr(lerobot_record.record, "__wrapped__", lerobot_record_stand_in(operators, saved))
        module.record.__wrapped__(cfg)
        return (
            cfg,
            operators[0],
            saved,
            load_results(tmp_path / "run") if (tmp_path / "run" / "results.jsonl").stat().st_size else [],
        )

    return start


def test_each_demonstration_is_reset_instructed_and_ended_by_the_box(recording):
    cfg, operator, saved, records = recording("--box.task=D1 > D3", "--box.episodes=2")
    assert cfg.dataset.num_episodes == 2 and cfg.dataset.reset_time_s == 0  # set from the plan
    # First episode straight away; before the second, time to take the arm clear. LeRobot's own reset phase is skipped.
    assert [call[0] for call in operator.calls] == ["record", "clear", "record"]
    assert operator.calls[1][1] == 0.5 and operator.calls[0][1] == 25.0  # the task's time limit plus a margin
    assert saved == ["Set the white slider to 3"] * 2  # the instruction recorded with every frame
    assert [(record["episode"], record["result"]["outcome"], record["dataset_episode"]) for record in records] == [
        (0, "success", 0),
        (1, "success", 1),
    ]
    assert all(record["result"]["duration_s"] < 5 for record in records)  # ended when done, not at the time limit
    assert lerobot_record.record_loop is operator  # LeRobot's loop is put back afterwards
    assert spoken == ["Stop recording"]  # LeRobot's own episode announcements are silenced; the box gives the cues


def test_a_demonstration_that_did_not_complete_the_task_is_left_out_and_the_session_moves_on(recording):
    # Of the eight first-round moves the person does not manage the second one.
    cfg, operator, saved, records = recording("--box.moves=mid_to_end", script=["solve", "idle"])
    assert cfg.dataset.num_episodes == 8
    assert [call[0] for call in operator.calls].count("record") == 8  # every move asked for once, none twice
    assert len(saved) == 7 and len(records) == 8
    outcomes = [record["result"]["success"] for record in records]
    assert outcomes == [True, False] + [True] * 6
    assert records[1]["dataset_episode"] is None  # in the results, not in the dataset
    assert [record["dataset_episode"] for record in records if record["result"]["success"]] == list(range(7))
    assert len({record["code"] for record in records}) == 8


def test_a_demonstration_can_be_given_more_tries(recording):
    # First the person does not manage it, then presses the left arrow part way (not a try), then does it.
    cfg, operator, saved, records = recording("--box.task=D1 > D3", "--attempts=2", script=["idle", "left", "solve"])
    assert [call[0] for call in operator.calls] == ["record", "clear", "record", "clear", "record"] and len(saved) == 1
    assert [(record["episode"], record["result"]["outcome"]) for record in records] == [(0, "success")]


def test_the_right_arrow_skips_a_demonstration(recording):
    # LeRobot's right arrow ends the episode early; with the task not done that counts as not completed.
    cfg, operator, saved, records = recording("--box.task=D1 > D3", "--box.episodes=2", script=["right", "solve"])
    assert len(saved) == 1 and [record["result"]["success"] for record in records] == [False, True]


def test_failed_demonstrations_can_be_kept(recording):
    cfg, operator, saved, records = recording("--box.task=D1 > D3", "--keep_failed=true", script=["idle"])
    assert len(saved) == 1 and [record["result"]["success"] for record in records] == [False]


def test_the_default_plan_is_the_moves_and_esc_stops_without_saving_a_half_episode(recording):
    cfg, operator, saved, records = recording(script=["solve", "solve", "esc"])
    assert cfg.dataset.num_episodes == 52
    assert len(saved) == 2 and len(records) == 2
    assert all(" > " in record["code"] and record["level"] == "moves" for record in records)
    assert saved[0] == records[0]["instruction"]


def test_reset_failures_stop_the_recording_after_three(tmp_path):
    cfg = parse("--box.sim=true", "--box.task=D1 > D3", f"--box.out={tmp_path / 'run'}")
    session = cfg.box.open()
    try:
        session.board.bus.hold(4)  # the gripper is still on the slider
        events = {"exit_early": False, "rerecord_episode": False, "stop_recording": False}
        loop = box_loop(lambda **kwargs: None, session, cfg)
        for attempt in range(3):
            events["rerecord_episode"] = False
            loop(events=events, dataset=MagicMock(), control_time_s=60, single_task="", fps=30)
            assert events["rerecord_episode"] and events["stop_recording"] == (attempt == 2)
        assert session.remaining == 1 and session.records == []
    finally:
        session.close()


def test_another_lerobot_version_is_refused(monkeypatch):
    monkeypatch.setattr(module.importlib.metadata, "version", lambda name: "0.8.0")
    with pytest.raises(RuntimeError, match="written for LeRobot 0.7"):
        module._check_lerobot()


def test_a_first_round_test_batch_with_the_way_back_recorded(recording):
    cfg, operator, saved, records = recording(
        "--box.moves=first_round", "--box.episodes=2", "--box.limit=10", "--box.wording=train", "--tail_s=0.6"
    )
    assert cfg.dataset.num_episodes == 10 and len(saved) == 10 and len({record["code"] for record in records}) == 8
    assert all(record["result"]["success"] and record["wording"] == "train" for record in records)
    assert all(record["start"] == records[0]["start"] for record in records)  # the same scene every time
    assert operator.calls[0][1] == 25.6  # the time limit, the margin and the tail
    assert operator.tails and min(operator.tails) >= 0.5  # recording went on after the task was done
    assert all(record["result"]["duration_s"] < 5 for record in records)  # the score is fixed when the task is done
    with pytest.raises(Exception):
        parse("--tail_s=-1")  # draccus wraps the ValueError
