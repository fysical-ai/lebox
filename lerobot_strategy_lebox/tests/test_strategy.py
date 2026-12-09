"""The lebox rollout strategy, driven with LeRobot's real classes around a stand-in robot and policy."""

import threading
import time
from dataclasses import dataclass
from types import SimpleNamespace
from unittest.mock import MagicMock

import draccus
import numpy as np
import pytest
from lerobot.rollout.configs import RolloutStrategyConfig
from lerobot.rollout.strategies import create_strategy

import lerobot_strategy_lebox.strategy as module
from lebox.suite import load_results, load_suite
from lerobot_strategy_lebox import LeboxStrategy, LeboxStrategyConfig


@dataclass
class Wrapper:
    strategy: RolloutStrategyConfig


def parse(*flags):
    return draccus.parse(Wrapper, args=["--strategy.type=lebox", *flags]).strategy


def test_lerobot_finds_the_strategy_and_its_flags():
    assert "lebox" in RolloutStrategyConfig.get_known_choices()
    cfg = parse(
        "--strategy.port=/dev/ttyACM1",
        "--strategy.levels=[single,long]",
        "--strategy.episodes=2",
        "--strategy.park=false",
    )
    assert isinstance(cfg, LeboxStrategyConfig) and cfg.type == "lebox"
    assert (cfg.port, cfg.levels, cfg.episodes, cfg.park, cfg.out) == (
        "/dev/ttyACM1",
        ["single", "long"],
        2,
        False,
        "runs/lebox",
    )
    assert cfg.dataset_mode == "optional" and not cfg.supports_sim_robot
    assert isinstance(create_strategy(cfg), LeboxStrategy)
    # Two episodes of every LeBox-42 task in the two levels asked for.
    asked = [task for task in load_suite("lebox42").tasks if task.level in ("single", "long")]
    assert len(cfg.plan()) == 2 * len(asked)
    # The box state is a dataset column of its own, and not an observation, so no policy is fed it.
    assert cfg.extra_dataset_features() == {
        "lebox.state": {"dtype": "float32", "shape": (4,), "names": ["switch", "dial", "plunger", "slider"]}
    }


def test_the_distribution_name_is_the_one_lerobot_looks_for():
    import importlib.metadata

    assert importlib.metadata.version("lerobot_strategy_lebox")
    assert importlib.metadata.version("lerobot").startswith("0.7.")


class Rig:
    """Stands in for everything LeRobot hands a strategy: robot, policy engine, dataset."""

    def __init__(self, strategy, monkeypatch, with_dataset=False, fps=200):
        self.strategy = strategy
        self.events = {"exit_early": False, "rerecord_episode": False, "stop_recording": False}
        self.parked = []
        self.tasks = []
        self.frames = []
        self.saved = 0
        self.buffered = 0
        self.cleared = 0
        self.plays = {}
        self.ticks = 0

        engine = MagicMock()
        engine.set_task.side_effect = self.tasks.append
        engine.dispatched_task = "the instruction"
        dataset = None
        if with_dataset:
            dataset = MagicMock()
            dataset.repo_id = "user/rollout_lebox"
            dataset.num_episodes = 0
            dataset.add_frame.side_effect = self._frame
            dataset.save_episode.side_effect = self._save
            dataset.clear_episode_buffer.side_effect = self._clear
        self.dataset = dataset
        self.ctx = SimpleNamespace(
            runtime=SimpleNamespace(
                cfg=SimpleNamespace(
                    fps=fps,
                    interpolation_multiplier=1,
                    interactive=False,
                    status_interval_s=0.0,
                    device="cpu",
                    use_torch_compile=False,
                    return_to_initial_position=False,
                    policy=SimpleNamespace(pretrained_path="user/act_lebox"),
                ),
                shutdown_event=threading.Event(),
                cadence_report=None,
            ),
            hardware=SimpleNamespace(robot_wrapper=MagicMock(), teleop=None),
            policy=SimpleNamespace(inference=engine),
            processors=MagicMock(),
            data=SimpleNamespace(dataset=dataset, dataset_features={}, ordered_action_keys=[]),
        )
        from lerobot.utils.action_interpolator import ActionInterpolator

        # Every tick of the stand-in policy counts as a fresh policy action, so every tick is recorded.
        monkeypatch.setattr(ActionInterpolator, "emitted_policy_action", property(lambda interpolator: True))
        monkeypatch.setattr(module, "init_keyboard_listener", lambda: (None, self.events))
        monkeypatch.setattr(module, "send_next_action", self._act)
        monkeypatch.setattr(module, "transition_to_robot_action", lambda step: {"shoulder.pos": 1.0})
        monkeypatch.setattr(module, "build_dataset_frame", lambda features, values, prefix: {prefix: len(values)})
        monkeypatch.setattr(module, "VideoEncodingManager", lambda dataset: MagicMock())
        monkeypatch.setattr(LeboxStrategy, "return_to_initial_position", staticmethod(self._park))
        monkeypatch.setattr(LeboxStrategy, "_start_episode", lambda self, robot, timer: None)
        monkeypatch.setattr(LeboxStrategy, "_handle_warmup", lambda self, compile, timer: False)
        monkeypatch.setattr(LeboxStrategy, "_log_telemetry", lambda self, *args: None)
        monkeypatch.setattr(
            LeboxStrategy, "_process_observation_and_notify", lambda self, processors, obs: {"state": 1}
        )
        monkeypatch.setattr(LeboxStrategy, "_teardown_hardware", lambda self, hw, return_to_initial_position=True: None)

    def _frame(self, frame):
        self.frames.append(frame)
        self.buffered += 1

    def _save(self):
        if not self.buffered:
            raise ValueError("no frames to save")  # as the real dataset does
        self.buffered = 0
        self.saved += 1
        self.dataset.num_episodes += 1

    def _clear(self):
        self.buffered = 0
        self.cleared += 1

    def _park(self, hw, duration_s=3.0, fps=50):
        self.parked.append(duration_s)
        return True

    def _act(self, obs_processed, obs, ctx, interpolator, timer=None):
        """The stand-in policy: does to the simulated box whatever the test scripted for this episode."""
        session = self.strategy._session
        self.ticks += 1
        play = self.plays.get((session.current.code, session.current.number))
        if play:
            play(session)
        return {"action": 1}


def place(session, name, value):
    spec = session.board.spec(name)
    cal = session.board.calibration.modules[name]
    session.board.bus.place(spec.servo_id, spec.raw_from_value(value, cal.raw_lo, cal.raw_hi))


def run(strategy, rig):
    strategy.setup(rig.ctx)
    try:
        strategy.run(rig.ctx)
    finally:
        strategy.teardown(rig.ctx)


def test_a_policy_plays_tasks_and_the_box_resets_scores_and_records(tmp_path, monkeypatch):
    cfg = parse(
        "--strategy.sim=true", f"--strategy.out={tmp_path / 'run'}", "--strategy.task=D1 > D3", "--strategy.episodes=2"
    )
    strategy = create_strategy(cfg)
    rig = Rig(strategy, monkeypatch, with_dataset=True)
    rig.plays[("D1 > D3", 0)] = lambda session: place(session, "slider", 3.0)  # solves it at once
    # In the second episode the policy does nothing useful and a person stops it.
    rig.plays[("D1 > D3", 1)] = lambda session: rig.events.__setitem__("exit_early", rig.ticks > 30)

    started = time.perf_counter()
    run(strategy, rig)
    assert time.perf_counter() - started < 20

    records = load_results(tmp_path / "run")
    assert [record["result"]["outcome"] for record in records] == ["success", "aborted"]
    assert records[1]["result"]["abort_reason"] == "operator stop"
    assert records[0]["policy"] == "user/act_lebox" and records[0]["dataset"] == "user/rollout_lebox"
    assert [record["dataset_episode"] for record in records] == [0, 1]
    assert (tmp_path / "run" / records[0]["trace"]).is_file()

    # Each episode: the arm was parked, then the box was reset, then the policy got that episode's instruction.
    assert rig.parked == [2.0, 2.0]
    assert rig.tasks == ["Set the white slider to 3", "Set the white slider to 3"]
    assert records[0]["start"] == {"slider": 1} and rig.saved == 2

    # Every recorded frame carries the box state in its own column, next to observation and action.
    first = rig.frames[0]
    assert set(first) == {"observation", "action", "lebox.state", "task"}
    assert first["lebox.state"].dtype == np.float32 and first["lebox.state"].shape == (4,)
    assert rig.frames[-1]["lebox.state"][3] == pytest.approx(1.0, abs=0.05)  # the slider, untouched in episode two
    assert first["task"] == "the instruction"


def test_without_a_dataset_only_the_results_are_written(tmp_path, monkeypatch):
    cfg = parse(
        "--strategy.sim=true", f"--strategy.out={tmp_path / 'run'}", "--strategy.task=C4 > C0", "--strategy.park=false"
    )
    strategy = create_strategy(cfg)
    rig = Rig(strategy, monkeypatch)
    rig.plays[("C4 > C0", 0)] = lambda session: place(session, "plunger", 0.0)
    run(strategy, rig)
    records = load_results(tmp_path / "run")
    assert records[0]["result"]["outcome"] == "success" and "dataset" not in records[0]
    assert rig.parked == []


def test_an_episode_can_be_run_again_and_the_run_can_be_stopped(tmp_path, monkeypatch):
    cfg = parse(
        "--strategy.sim=true", f"--strategy.out={tmp_path / 'run'}", "--strategy.task=D1 > D3", "--strategy.episodes=3"
    )
    strategy = create_strategy(cfg)
    rig = Rig(strategy, monkeypatch, with_dataset=True)
    attempts = []

    def first(session):
        attempts.append(rig.ticks)
        if len(attempts) == 5:
            rig.events["rerecord_episode"] = True  # left arrow during the first try
        elif len(attempts) > 5:
            place(session, "slider", 3.0)

    rig.plays[("D1 > D3", 0)] = first
    rig.plays[("D1 > D3", 1)] = lambda session: rig.events.__setitem__("stop_recording", True)  # Esc
    run(strategy, rig)
    records = load_results(tmp_path / "run")
    assert [(record["episode"], record["result"]["outcome"]) for record in records] == [(0, "success"), (1, "aborted")]
    assert rig.cleared == 1 and rig.saved == 2


def test_a_reset_that_fails_is_recorded_and_three_in_a_row_stop_the_run(tmp_path, monkeypatch):
    cfg = parse(
        "--strategy.sim=true", f"--strategy.out={tmp_path / 'run'}", "--strategy.task=D1 > D3", "--strategy.episodes=5"
    )
    strategy = create_strategy(cfg)
    rig = Rig(strategy, monkeypatch)
    strategy.setup(rig.ctx)
    strategy._session.board.bus.hold(4)  # the gripper never let go of the slider
    with pytest.raises(RuntimeError, match="could not be reset 3 times in a row"):
        strategy.run(rig.ctx)
    strategy.teardown(rig.ctx)
    records = load_results(tmp_path / "run")
    assert len(records) == 3 and all(record["result"]["outcome"] == "aborted" for record in records)
    assert "reset failed" in records[0]["result"]["abort_reason"]


def test_a_missing_calibration_stops_the_run_before_the_policy_starts(tmp_path, monkeypatch):
    monkeypatch.setenv("LEBOX_HOME", str(tmp_path))
    strategy = create_strategy(parse("--strategy.port=/dev/ttyACM1", f"--strategy.out={tmp_path / 'run'}"))
    rig = Rig(strategy, monkeypatch)
    with pytest.raises(Exception, match="lebox calibrate --port /dev/ttyACM1"):
        strategy.setup(rig.ctx)
    rig.ctx.policy.inference.start.assert_not_called()


def test_every_episode_can_start_from_a_pose_read_from_the_demonstrations(tmp_path, monkeypatch):
    import json

    from lerobot_strategy_lebox.start_pose import pose_from_first_frames

    pose, spread = pose_from_first_frames(["a.pos", "b.pos"], [[10.0, -5.0], [12.0, -5.0], [50.0, -4.0]])
    assert pose == {"a.pos": 12.0, "b.pos": -5.0} and spread == {
        "a.pos": 40.0,
        "b.pos": 1.0,
    }  # the median, not the mean
    with pytest.raises(ValueError, match="one row"):
        pose_from_first_frames(["a.pos", "b.pos"], [[1.0, 2.0, 3.0]])

    file = tmp_path / "start_pose.json"
    file.write_text(json.dumps({"dataset": "user/demos", "episodes": 3, "pose": pose}))
    cfg = parse(
        "--strategy.sim=true", f"--strategy.out={tmp_path / 'run'}", "--strategy.task=D1 > D3", "--strategy.episodes=2",
        f"--strategy.start_pose={file}",
    )  # fmt: skip
    strategy = create_strategy(cfg)
    rig = Rig(strategy, monkeypatch)
    rest = {"a.pos": 0.0, "b.pos": 90.0}
    rig.ctx.hardware.initial_position = dict(rest)
    targets = []
    monkeypatch.setattr(
        LeboxStrategy,
        "return_to_initial_position",
        staticmethod(
            lambda hw, duration_s=3.0, fps=50: targets.append((dict(hw.initial_position), duration_s)) or True
        ),
    )
    run(strategy, rig)
    assert targets == [(pose, 4.0), (pose, 2.0)]  # the first move there is the slow one
    assert rig.ctx.hardware.initial_position == rest  # LeRobot's shutdown takes the arm back to where it rested

    file.write_text(json.dumps({"pose": {"a.pos": 1.0}}))
    cfg = parse("--strategy.sim=true", f"--strategy.out={tmp_path / 'other'}", f"--strategy.start_pose={file}")
    rig = Rig(create_strategy(cfg), monkeypatch)
    rig.ctx.hardware.initial_position = dict(rest)
    with pytest.raises(ValueError, match="exactly the arm's joints"):
        rig.strategy.setup(rig.ctx)
