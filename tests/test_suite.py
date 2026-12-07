"""The standard test: its contents, its repeatability and its report."""

import io
import json

import pytest

from lebox import Board, Calibration, SimBus, SimClock, load_suite, run_suite, summarise
from lebox.cli import main
from lebox.modules import DEFAULT_MODULES
from lebox.suite import SuiteError, episode_seed, load_results, longest_run, wilson_interval


def run(*argv):
    out = io.StringIO()
    return main(list(argv), out=out), out.getvalue()


def sim_board():
    calibration = Calibration.from_design()
    bus = SimBus.for_board(calibration)
    for spec in DEFAULT_MODULES:
        bus.write_torque_cap(spec.servo_id, 300)
    bus.power_cycle()
    return Board(bus, calibration), SimClock(bus)


def test_the_standard_test_is_what_was_agreed():
    suite = load_suite("v1")
    assert (suite.name, suite.version, suite.episodes) == ("LeBox Standard Test", "1.0", 10)
    assert suite.levels == ("single", "short", "long", "control")
    assert suite.groups("single") == ("stops", "marks", "turns")
    assert suite.groups("long") == ("revisit", "timed")
    count = {level: sum(1 for item in suite.tasks if item.level == level) for level in suite.levels}
    assert count == {"single": 18, "short": 8, "long": 10, "control": 1}
    steps = {level: [len(item.task.steps) for item in suite.tasks if item.level == level] for level in suite.levels}
    assert set(steps["single"]) == {1} and set(steps["short"]) == {2, 3}
    assert min(steps["long"]) >= 3 and max(steps["long"]) == 6
    assert "C0 A2 D4 AS B0" in [item.code for item in suite.tasks]


def test_single_actions_cover_every_standard_state():
    suite = load_suite("v1")
    targets = set()
    for item in suite.tasks:
        if item.level == "single":
            goal = item.task.steps[0].goals[0]
            targets.add(item.task.specs[goal.module].code_for_value(goal.target))
    assert len(targets) == 16


def test_every_long_revisit_task_uses_a_tile_twice():
    for item in load_suite("v1").tasks:
        if (item.level, item.group) == ("long", "revisit"):
            modules = [goal.module for step in item.task.steps for goal in step.goals]
            assert len(modules) > len(set(modules)), item.code
        if (item.level, item.group) == ("long", "timed"):
            assert any(step.kind == "hold" for step in item.task.steps), item.code


def test_episode_seeds_depend_only_on_the_suite_the_task_and_the_number():
    assert episode_seed(2026, "D3", 0) == episode_seed(2026, "D3", 0)
    assert len({episode_seed(2026, code, n) for code in ("D3", "D4") for n in range(10)}) == 20
    assert episode_seed(2026, "D3", 0) != episode_seed(2027, "D3", 0)


def test_a_run_is_repeatable_and_a_perfect_hand_passes_everything(tmp_path):
    suite = load_suite("v1")
    first = run_suite(suite, sim_board, tmp_path / "a", episodes=2, sim_play="solve")
    second = run_suite(suite, sim_board, tmp_path / "b", episodes=2, sim_play="solve")
    assert len(first) == 74
    assert [(r["code"], r["seed"], r["start"], r["instruction"]) for r in first] == [
        (r["code"], r["seed"], r["start"], r["instruction"]) for r in second
    ]
    assert all(record["result"]["success"] for record in first)
    # Two episodes of one task do not all begin in the same place.
    starts = [record["start"] for record in first if record["code"] == "D3"]
    assert len(starts) == 2
    assert (tmp_path / "a" / "results.jsonl").read_text().count("\n") == 74
    traces = sorted(path.name for path in (tmp_path / "a" / "traces").iterdir())
    assert len(traces) == 74  # one per episode: tasks that differ only in their start do not collide
    assert "single-turns-b0__b100-00.jsonl" in traces and "single-stops-b75__b100-00.jsonl" in traces
    assert "long-revisit-c0_a2_d4_as_b0-01.jsonl" in traces
    assert load_results(tmp_path / "a") == json.loads(json.dumps(first))


def test_plain_and_varied_wording(tmp_path):
    suite = load_suite("v1")
    plain = run_suite(
        suite, sim_board, tmp_path / "p", episodes=4, levels=["single"], sim_play="solve", save_traces=False
    )
    varied = run_suite(
        suite,
        sim_board,
        tmp_path / "v",
        episodes=4,
        levels=["single"],
        sim_play="solve",
        varied_wording=True,
        save_traces=False,
    )
    b0 = lambda records: {r["instruction"] for r in records if r["code"] == "B25 > B0"}
    assert b0(plain) == {"Set the blue valve to CLOSED"}
    assert len(b0(varied)) > 1 and b0(varied) <= {
        "Set the blue valve to CLOSED",
        "Close the blue valve",
        "Turn the blue valve all the way closed",
    }
    assert not (tmp_path / "p" / "traces").exists()
    # The wording changes; the task, the start state and the outcome do not.
    assert [(r["standard"], r["start"]) for r in plain] == [(r["standard"], r["start"]) for r in varied]


def test_an_idle_robot_fails_everything_except_the_restraint_task(tmp_path):
    records = run_suite(load_suite("v1"), sim_board, tmp_path, episodes=1, sim_play="idle", save_traces=False)
    by_level = {row.level: row for row in summarise(records) if row.group == "all"}
    assert by_level["single"].successes == 0 and by_level["single"].outcomes == {"no_contact": 18}
    assert by_level["control"].successes == 1  # touching nothing is what that task asks for
    assert by_level["long"].steps_done == 0.0


def test_summary_counts_and_intervals(tmp_path):
    records = run_suite(
        load_suite("v1"), sim_board, tmp_path, episodes=3, sim_play="solve", sim_skill=0.8, save_traces=False
    )
    rows = summarise(records)
    assert [(row.level, row.group) for row in rows] == [
        ("single", "stops"),
        ("single", "marks"),
        ("single", "turns"),
        ("single", "all"),
        ("short", "pairs"),
        ("short", "triples"),
        ("short", "all"),
        ("long", "revisit"),
        ("long", "timed"),
        ("long", "all"),
        ("control", "all"),
    ]
    single = rows[3]
    assert (single.tasks, single.episodes) == (18, 54)
    assert single.successes == sum(row.successes for row in rows[:3])
    assert single.low <= single.rate <= single.high
    assert sum(single.outcomes.values()) == 54
    long_all = rows[9]
    assert long_all.steps_total == pytest.approx(4.9) and long_all.steps_done < long_all.steps_total
    # An imperfect hand does worse the longer the task.
    assert rows[3].rate > rows[9].rate


def test_wilson_interval():
    assert wilson_interval(0, 0) == (0.0, 1.0)
    low, high = wilson_interval(8, 10)
    assert (low, high) == (pytest.approx(0.490, abs=0.005), pytest.approx(0.943, abs=0.005))
    assert wilson_interval(10, 10)[1] == 1.0 and wilson_interval(10, 10)[0] == pytest.approx(0.722, abs=0.005)
    assert wilson_interval(0, 10)[0] == 0.0


def test_suite_commands(tmp_path, capsys):
    code, text = run("suite", "list", "--suite", "v1")
    assert code == 0 and text.startswith("LeBox Standard Test v1.0: 37 tasks, 10 episodes each\n")
    assert "single: one action" in text and "    C0 A2 D4 AS B0" in text

    out = tmp_path / "run"
    code, text = run("suite", "run", "--sim", "--suite", "v1", "--out", str(out), "--episodes", "1", "--level", "short")
    assert code == 0
    lines = text.splitlines()
    assert lines[0] == "   1/8  short   C0 B50                  success"
    assert "LeBox Standard Test v1.0: 1 episode(s) per task, plain wording" in lines
    assert lines[-4].split() == ["short", "all", "8", "8", "8", "(100%)", "68%", "to", "100%", "2.5", "of", "2.5"]
    assert lines[-3] == "Outcomes: success 8" and lines[-2] == "Longest run of successes in a row: 8 of 8"
    assert lines[-1] == f"Results saved to {out / 'results.jsonl'}"

    code, text = run("suite", "report", str(out))
    assert code == 0 and "LeBox Standard Test v1.0: 8 episodes, plain wording" in text and "Outcomes: success 8" in text

    assert run("suite", "run", "--sim", "--out", str(out), "--level", "medium")[0] == 2
    assert "no level named medium" in capsys.readouterr().err
    assert run("suite", "report", str(tmp_path / "nothing"))[0] == 1
    assert "cannot read results" in capsys.readouterr().err


def test_codes_and_build_commands(tmp_path):
    code, text = run("codes")
    assert (
        code == 0
        and text.splitlines()[4]
        == "B0    Set the blue valve to CLOSED      Close the blue valve; Turn the blue valve all the way closed"
    )
    code, text = run("task", "show", "B50 W30 D5")
    assert code == 0 and text.splitlines()[:2] == ["b50_w30_d5", "  code         B50 W30 D5"]
    output = tmp_path / "t.yaml"
    code, text = run("task", "build", "A1 > A2 D3 AS", "--name", "there_and_back", "-o", str(output))
    assert code == 0 and text.startswith(f"Wrote {output}: 3 step(s)\n")
    assert run("task", "check", str(output)) == (0, f"ok    {output}: there_and_back\n")
    code, text = run("task", "run", "--sim", "A1 > A2 D3 AS", "--seed", "1")
    assert code == 0 and "a2_d3_as: success" in text and "steps          3 of 3" in text


def test_a_broken_suite_file_is_reported(tmp_path):
    path = tmp_path / "suite.yaml"
    path.write_text(
        "name: x\nversion: '1'\nepisodes: 1\nseed: 1\nlevels:\n  - id: a\n    groups:\n      - id: g\n        tasks: ['Z9']\n"
    )
    with pytest.raises(SuiteError, match="task 'Z9' in a/g: 'Z9': there is no tile Z"):
        load_suite(path)
    path.write_text("name: x\n")
    with pytest.raises(SuiteError, match="is not a valid suite"):
        load_suite(path)
    with pytest.raises(SuiteError, match="cannot read suite file"):
        load_suite(tmp_path / "missing.yaml")


# LeBox-42, the default suite.


def _walk(suite):
    """Each task's start and end as {tile letter: value}, following its steps."""
    out = []
    for item in suite.tasks:
        start_text, steps_text = item.code.split(" > ")
        start = {token[0]: float(token[1:]) for token in start_text.split()}
        state = dict(start)
        moves = []
        for token in steps_text.split():
            if token[0] == "W":
                continue
            value = start[token[0]] if token[1:] == "S" else float(token[1:])
            moves.append((token[0], state[token[0]], value))
            state[token[0]] = value
        out.append((item, start, state, moves))
    return out


def test_lebox_42_is_what_was_agreed():
    suite = load_suite()
    assert (suite.name, suite.version, suite.episodes, suite.order) == ("LeBox-42", "2.0-draft", 10, "rounds")
    assert load_suite("v2").tasks == suite.tasks and load_suite("lebox42").tasks == suite.tasks
    assert [item.id for item in suite.tasks] == list(range(1, 43))
    count = {level: sum(1 for item in suite.tasks if item.level == level) for level in suite.levels}
    assert count == {"single": 20, "short": 10, "long": 11, "control": 1}
    assert suite.tasks[41].code == "A0 B50 C4 D3 > W10"
    assert len({item.code for item in suite.tasks}) == 42
    walked = _walk(suite)
    for item, start, end, moves in walked:
        assert set(start) == set("ABCD"), item.code  # every task says where all four tiles start
        for tile, before, after in moves:
            assert before != after, item.code  # no step is already done
            if tile == "B":
                assert abs(after - before) <= 50, item.code  # the valve never turns more than half way in one step
            if tile == "C":
                assert after in (0.0, 4.0), item.code  # the plunger is all the way in or all the way out
    # A tour: each task starts where the one before ended, and the last ends where the first starts.
    for (_, _, end, _), (item, start, _, _) in zip(walked, walked[1:] + walked[:1]):
        assert start == end, item.code
    goals = {tile: {after for _, _, _, moves in walked[:20] for t, _, after in moves if t == tile} for tile in "ABCD"}
    assert goals == {
        "A": {0.0, 1.0, 2.0},
        "B": {0.0, 25.0, 50.0, 75.0, 100.0},
        "C": {0.0, 4.0},
        "D": {1.0, 2.0, 3.0, 4.0, 5.0},
    }


def test_lebox_42_poses_are_inside_the_stage_travel():
    for item in load_suite().tasks:
        x, y, r = item.pose
        assert -75 <= x <= 75 and 0 <= y <= 75 and -175 <= r <= 175, item.code
        if y < 36:
            assert abs(r) <= 15, item.code  # close to the arm the board may hardly turn


def test_lebox_42_runs_in_rounds_from_its_defined_starts(tmp_path):
    suite = load_suite()
    records = run_suite(suite, sim_board, tmp_path, episodes=2, sim_play="solve", save_traces=False)
    assert len(records) == 84 and [record["id"] for record in records] == list(range(1, 43)) * 2
    assert all(record["result"]["success"] for record in records) and longest_run(records) == 84
    first, again = records[0], records[42]
    assert first["instruction"] == "Push the red plunger all the way in" and first["pose"] == [-60.0, 40.0, -30.0]
    # The same task starts in the same place every round, with all four tiles set.
    assert first["start"] == again["start"] and set(first["start"]) == {"switch", "dial", "plunger", "slider"}
    assert first["start"]["dial"] == 50 and first["start"]["slider"] == 3 and first["start"]["switch"] == 0
    assert records[1]["instruction"] == "Set the black switch to position I"
    assert records[3]["instruction"] == "Set the blue valve to 75"
    assert longest_run(records[:5] + [{"result": {"success": False}}] + records[:3]) == 5
