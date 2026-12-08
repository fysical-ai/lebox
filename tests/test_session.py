"""BoxSession: LeBox episodes inside a control loop that belongs to someone else."""

import contextlib
import json
import random
import time

import pytest

from lebox import Calibration, CalibrationError, MotionError, load_suite, load_trace, summarise
from lebox.bus import BusError
from lebox.session import BoxOptions, BoxSession, SessionError, plan_moves, plan_suite, plan_task
from lebox.suite import load_results
from lebox.task import find_task


@pytest.fixture(autouse=True)
def close_sessions(monkeypatch):
    """Close every session a test opened, so no results file is left open."""
    opened = []
    original = BoxOptions.open

    def tracking(self, *args, **kwargs):
        session = original(self, *args, **kwargs)
        opened.append(session)
        return session

    monkeypatch.setattr(BoxOptions, "open", tracking)
    yield
    for session in opened:
        with contextlib.suppress(Exception):
            session.close()


def open_sim(tmp_path, **options):
    session = BoxOptions(sim=True, out=str(tmp_path / "run"), **options).open()
    session._score_clock = session._clock  # these tests play episodes in simulated time
    return session


def play(session, moves=(), seconds=30.0, dt=0.05):
    """Advance simulated time, placing modules as a robot would: (at time, module, value)."""
    board, clock = session.board, session._clock
    pending = sorted(moves)
    elapsed = 0.0
    while elapsed < seconds:
        while pending and pending[0][0] <= elapsed:
            _, module, value = pending.pop(0)
            spec = board.spec(module)
            cal = board.calibration.modules[module]
            board.bus.place(spec.servo_id, spec.raw_from_value(value, cal.raw_lo, cal.raw_hi))
        clock.sleep(dt)
        elapsed += dt
        if session.sample():
            return True
    return False


def test_plans():
    suite = load_suite("v1")
    plan = plan_suite(suite)
    assert (
        len(plan) == 370
        and plan[0].code == "A1"
        and plan[0].level == "single"
        and plan[0].suite == "LeBox Standard Test"
    )
    assert [planned.number for planned in plan[:10]] == list(range(10))
    assert len(plan_suite(suite, episodes=2, levels=["long"])) == 20
    with pytest.raises(SessionError, match="no level hard"):
        plan_suite(suite, levels=["hard"])
    assert plan_suite(suite)[3].seed == plan[3].seed  # the same test every time
    # LeBox-42, the default, runs in rounds: tasks 1 to 42, then again.
    rounds = plan_suite(load_suite())
    assert len(rounds) == 420 and [planned.id for planned in rounds[:43]] == list(range(1, 43)) + [1]
    assert rounds[0].number == 0 and rounds[42].number == 1 and rounds[0].pose == (-60.0, 40.0, -30.0)

    one = plan_task(find_task("C0 A2 D4 AS B0"), episodes=3, seed=5)
    assert [planned.number for planned in one] == [0, 1, 2] and len({planned.seed for planned in one}) == 3


def test_the_moves_plan_is_every_single_move_between_standard_states():
    moves = plan_moves()
    codes = [planned.code for planned in moves]
    assert len(codes) == 52 == len(set(codes))  # 6 switch, 20 valve, 6 plunger, 20 slider
    assert "A0 > A2" in codes and "C0 > C4" in codes and "B25 > B0" in codes and "C1 > C0" not in codes
    assert all(len(planned.task.steps) == 1 and planned.level == "moves" for planned in moves)
    assert [planned.code for planned in plan_moves()] == codes and codes != sorted(
        codes
    )  # shuffled, the same way each time
    assert [planned.code for planned in plan_moves(seed=1)] != codes
    twice = plan_moves(repeats=2)
    assert len(twice) == 104 and sorted(planned.number for planned in twice) == [0] * 52 + [1] * 52


def test_smaller_sets_of_moves_for_a_first_round():
    from lebox.session import move_codes

    # From the middle to each end: every move finishes against a stop, so it is the easiest to do by hand.
    assert move_codes("mid_to_end") == [
        "A0 > A1",
        "A0 > A2",
        "B50 > B0",
        "B50 > B100",
        "C2 > C0",
        "C2 > C4",
        "D3 > D1",
        "D3 > D5",
    ]
    assert move_codes("end_to_end") == [
        "A1 > A2",
        "A2 > A1",
        "B0 > B100",
        "B100 > B0",
        "C0 > C4",
        "C4 > C0",
        "D1 > D5",
        "D5 > D1",
    ]
    assert move_codes("end_to_mid") == [
        "A1 > A0",
        "A2 > A0",
        "B0 > B50",
        "B100 > B50",
        "C0 > C2",
        "C4 > C2",
        "D1 > D3",
        "D5 > D3",
    ]
    assert set(move_codes("mid_to_end") + move_codes("end_to_end") + move_codes("end_to_mid")) < set(move_codes("all"))
    plan = plan_moves(repeats=3, which="mid_to_end")
    assert len(plan) == 24 and sorted({planned.code for planned in plan}) == sorted(move_codes("mid_to_end"))
    assert plan[0].task.instruction and [planned.code for planned in plan] != sorted(planned.code for planned in plan)
    assert len(BoxOptions(sim=True, moves="mid_to_end", episodes=5).plan()) == 40


def test_one_episode_from_reset_to_record(tmp_path):
    session = open_sim(tmp_path, task="C4 > C0 D5")
    assert session.remaining == 1 and session.current is None and not session.done
    planned = session.begin()
    assert (
        planned.code == "C4 > C0 D5"
        and session.instruction == "Push the red plunger all the way in, then set the white slider to 5."
    )
    assert session.start["plunger"] == 3.9 and session.board.values()["plunger"] == pytest.approx(3.9, abs=0.1)
    assert not any(session.board.bus.torque_enabled(servo_id) for servo_id in (1, 2, 3, 4))  # released for the robot
    session.go(threaded=False)
    assert session.snapshot.step == 0 and not session.done
    assert play(session, [(1.0, "plunger", 0.0), (3.0, "slider", 5.0)])
    assert session.done and session.snapshot.step == 1  # ended on the last step
    record = session.end(extra={"policy": "user/act_lebox"})
    assert record["result"]["outcome"] == "success" and record["result"]["steps_completed"] == 2
    assert record["code"] == "C4 > C0 D5" and record["policy"] == "user/act_lebox" and record["wording"] == "plain"
    assert session.current is None and session.begin() is None

    session.close()
    assert load_results(tmp_path / "run") == [json.loads(json.dumps(record))]
    trace = load_trace(tmp_path / "run" / record["trace"])
    assert trace[0].t == 0.0 and trace[-1].values["slider"] == pytest.approx(5.0, abs=0.05)


def test_a_suite_run_through_a_session_reads_like_any_other(tmp_path):
    session = open_sim(tmp_path, levels=["control", "single"], episodes=1)
    assert session.remaining == 21
    solved = 0
    while (planned := session.begin()) is not None:
        session.go(threaded=False)
        goal = planned.task.steps[0].goals[0] if planned.task.steps[0].goals else None
        moves = [(0.5, goal.module, goal.target)] if goal and solved % 2 == 0 else []  # every other one is left alone
        play(session, moves, seconds=40)
        session.end()
        solved += 1
    session.close()
    rows = {(row.level, row.group): row for row in summarise(load_results(tmp_path / "run"))}
    assert rows[("single", "all")].episodes == 20 and rows[("single", "all")].successes == 10
    assert rows[("control", "all")].successes == 1


def test_calls_out_of_order_are_refused(tmp_path):
    session = open_sim(tmp_path, task="D1 > D3")
    for call in (session.go, session.sample, session.end, session.discard):
        with pytest.raises(SessionError):
            call()
    session.begin()
    with pytest.raises(SessionError, match="has not been ended"):
        session.begin()
    session.go(threaded=False)
    with pytest.raises(SessionError, match="already being scored"):
        session.go(threaded=False)
    session.close()


def test_an_episode_ended_before_it_was_scored_is_still_recorded(tmp_path):
    session = open_sim(tmp_path, task="D1 > D3")
    session.begin()
    record = session.end(abort_reason="policy crashed")
    assert record["result"]["outcome"] == "aborted" and record["result"]["abort_reason"] == "policy crashed"
    session.close()


def test_a_discarded_episode_is_run_again_the_same_way(tmp_path):
    session = open_sim(tmp_path, task="B50", episodes=2, wording="varied")
    first = session.begin()
    start, instruction = dict(session.start), session.instruction
    session.go(threaded=False)
    session.discard()
    assert session.remaining == 2 and session.records == []
    again = session.begin()
    assert again == first and session.start == start and session.instruction == instruction
    session.go(threaded=False)
    assert session.end()["episode"] == 0 and session.begin().number == 1
    session.close()


def test_a_failed_reset_is_recorded_as_aborted_and_the_run_goes_on(tmp_path):
    session = open_sim(tmp_path, task="D1 > D3", episodes=2)
    session.board.bus.hold(4)  # the gripper is still holding the slider
    with pytest.raises(MotionError):
        session.begin()
    assert session.remaining == 2
    record = session.skip("reset failed: slider stalled")
    assert record["result"]["outcome"] == "aborted" and record["episode"] == 0 and session.remaining == 1
    session.board.bus.hold(4, False)
    assert session.begin().number == 1
    session.close()


def test_results_are_not_overwritten_and_a_run_can_be_resumed(tmp_path):
    session = open_sim(tmp_path, task="D1 > D3", episodes=3)
    session.begin()
    session.go(threaded=False)
    session.end()
    session.close()
    with pytest.raises(SessionError, match="already holds results"):
        open_sim(tmp_path, task="D1 > D3", episodes=3)
    resumed = open_sim(tmp_path, task="D1 > D3", episodes=3, resume_results=True)
    assert resumed.skipped == 1 and resumed.remaining == 2 and resumed.begin().number == 1
    resumed.go(threaded=False)
    resumed.end()
    resumed.close()
    assert [record["episode"] for record in load_results(tmp_path / "run")] == [0, 1]


def test_the_box_is_read_in_the_background_while_the_robot_loop_runs(tmp_path):
    from lebox import Board, SimBus
    from lebox.modules import DEFAULT_MODULES

    calibration = Calibration.from_design()
    bus = SimBus.for_board(calibration, start={"slider": 1.0})
    for spec in DEFAULT_MODULES:
        bus.write_torque_cap(spec.servo_id, 300)
    task = find_task("slider_to_3")
    plan = plan_task(task)

    class NoReset(Board):  # the simulated bus only moves in simulated time; this test runs on the wall clock
        def reset(self, start, *args, **kwargs):
            self.passive()

    session = BoxSession(NoReset(bus, calibration), plan, tmp_path / "live", hz=200.0)
    session.begin()
    session.go()
    time.sleep(0.05)
    assert not session.done and session.snapshot.values["slider"] == pytest.approx(1.0, abs=0.02)
    bus.place(
        4,
        calibration.modules["slider"].raw_lo
        + (calibration.modules["slider"].raw_hi - calibration.modules["slider"].raw_lo) * (3 - 0.97) / 4.06,
    )
    deadline = time.monotonic() + 5.0
    while not session.done and time.monotonic() < deadline:
        time.sleep(0.02)
    assert session.done
    record = session.end()
    assert record["result"]["outcome"] == "success" and 0.9 < record["result"]["duration_s"] < 3.0
    session.close()
    assert bus.closed


def test_a_box_that_goes_quiet_ends_the_episode_as_aborted(tmp_path):
    session = open_sim(tmp_path, task="D1 > D3")
    session.begin()

    def dead(*args, **kwargs):
        raise BusError("no servo with id 1 answered")

    session._score_clock = type("Wall", (), {"now": staticmethod(time.monotonic), "sleep": staticmethod(time.sleep)})()
    session._hz = 500.0
    session.go()
    session.board.values = dead
    deadline = time.monotonic() + 5.0
    while not session.done and time.monotonic() < deadline:
        time.sleep(0.01)
    assert session.done
    record = session.end()
    assert record["result"]["outcome"] == "aborted" and "lost contact with the box" in record["result"]["abort_reason"]


def test_a_simulated_box_in_a_real_loop_is_timed_on_the_wall_clock(tmp_path):
    # A dry run: no box connected, the robot's loop runs in real time. Resets still happen in simulated time.
    session = BoxOptions(sim=True, out=str(tmp_path / "dry"), task="W2").open()
    session.begin()
    session.go()
    assert session.result().outcome != "success"  # looked at before the wait is over
    session.discard()
    session.begin()
    session.go()
    deadline = time.monotonic() + 5.0
    while not session.done and time.monotonic() < deadline:
        time.sleep(0.02)
    assert session.result().success  # nothing moved for the whole two seconds
    assert session.end()["result"]["duration_s"] == pytest.approx(2.0, abs=0.4)
    session.close()


def test_options_say_what_is_wrong(tmp_path, monkeypatch):
    monkeypatch.setenv("LEBOX_HOME", str(tmp_path))
    with pytest.raises(SessionError, match="one of task, moves or suite"):
        BoxOptions(sim=True, task="D3", moves="all").plan()
    with pytest.raises(SessionError, match="wording"):
        BoxOptions(sim=True, wording="fancy").plan()
    with pytest.raises(SessionError, match="serial port of the LeBox servo adapter"):
        BoxOptions(out=str(tmp_path / "r")).open()
    with pytest.raises(CalibrationError, match="lebox calibrate --port /dev/ttyACM1"):
        BoxOptions(port="/dev/ttyACM1", out=str(tmp_path / "r")).open()
    Calibration.from_bench({"switch": 2048, "dial": 2048, "plunger": 2048, "slider": 2048}, board_id="box").save()
    with pytest.raises(CalibrationError, match="not for a whole assembled box"):
        BoxOptions(port="/dev/ttyACM1", out=str(tmp_path / "r")).open()
    assert len(BoxOptions(sim=True, moves="all", episodes=2).plan()) == 104
    with pytest.raises(SessionError, match="moves must be one of all, mid_to_end, end_to_end, end_to_mid, first_round"):
        BoxOptions(sim=True, moves="true").plan()
    assert len(BoxOptions(sim=True).plan()) == 420 and len(BoxOptions(sim=True, suite="v1").plan()) == 370


def test_the_first_round_starts_every_episode_from_the_same_scene(tmp_path):
    from lebox.session import FIRST_ROUND_START, move_codes

    codes = move_codes("first_round")
    assert codes == [f"{FIRST_ROUND_START} > {goal}" for goal in ("A1", "A2", "B0", "B100", "C0", "C4", "D1", "D5")]
    plan = plan_moves(repeats=2, which="first_round")
    assert sorted(planned.group for planned in plan) == sorted("AABBCCDD" * 2)  # grouped by the tile that moves
    # Every round holds each move once, so a plan cut short still covers the moves evenly.
    assert {planned.code for planned in plan[:8]} == set(codes) and {planned.number for planned in plan[:8]} == {0}
    batch = BoxOptions(sim=True, moves="first_round", episodes=2, limit=10).plan()
    assert len(batch) == 10 and len({planned.code for planned in batch}) == 8
    with pytest.raises(SessionError, match="limit"):
        BoxOptions(sim=True, moves="first_round", limit=0).plan()

    # None of them is a copy of a LeBox-42 task: no test task starts with the plunger half way.
    for planned in plan_suite(load_suite(None), 1):
        start = planned.task.sample_start(random.Random(0))
        assert start.get("plunger") != 2 and start.get("slider") != 2.5, planned.code

    session = open_sim(tmp_path, moves="first_round")
    starts = []
    while session.begin():
        starts.append(dict(session.start))
        session.go(threaded=False)
        session.end()
    session.close()
    assert len(starts) == 8 and all(start == starts[0] for start in starts)
    assert starts[0] == {"switch": 0, "dial": 50, "plunger": 2, "slider": 2.5}


def test_one_wording_can_be_kept_out_of_training(tmp_path):
    from lebox.codes import task_from_codes

    task = task_from_codes("B50 > B100")
    train = {task.sample_instruction(random.Random(seed), "train") for seed in range(40)}
    assert train == {"Set the blue valve to OPEN", "Open the blue valve fully"}
    assert task.sample_instruction(part="held_out") == "Turn the blue valve all the way open"
    assert len({task.sample_instruction(random.Random(seed)) for seed in range(40)}) == 3
    session = open_sim(tmp_path, task="B50 > B100", episodes=6, wording="train")
    said = set()
    while session.begin():
        said.add(session.instruction)
        session.go(threaded=False)
        record = session.end()
    session.close()
    assert said <= train and record["wording"] == "train"
    with pytest.raises(SessionError, match="plain, varied, train, held_out"):
        BoxOptions(sim=True, wording="fancy").plan()
