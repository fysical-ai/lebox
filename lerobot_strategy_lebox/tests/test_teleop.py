"""lebox-teleop: a recording session in one short command."""

import draccus
import pytest

import lerobot_strategy_lebox.teleop as teleop
from lerobot_strategy_lebox.record import LeboxRecordConfig

RIG = """
follower: {type: so101_follower, port: /dev/serial/by-id/usb-A, id: follower}
leader:   {type: so101_leader,   port: /dev/serial/by-id/usb-B, id: leader}
box:      {port: /dev/serial/by-id/usb-C}
cameras:
  front: {type: opencv, index_or_path: /dev/video4, width: 640, height: 480, fps: 30}
hub_user: fysical
"""


@pytest.fixture
def rig(tmp_path, monkeypatch):
    monkeypatch.setenv("LEBOX_HOME", str(tmp_path))
    (tmp_path / "rig.yaml").write_text(RIG)
    return tmp_path


def command(*flags):
    args = teleop.build_parser().parse_args(list(flags))
    return teleop.build_argv(teleop.load_rig(args.rig), args, "20261202_160000")


def parse(argv):
    import lerobot.robots.so_follower
    import lerobot.teleoperators.so_leader  # noqa: F401

    return draccus.parse(LeboxRecordConfig, args=argv)


def test_with_no_flags_it_is_five_minutes_of_the_easy_moves_with_voice_and_viewer(rig):
    argv = command()
    cfg = parse(argv)  # the real lebox-record accepts exactly what the short command builds
    assert cfg.robot.port == "/dev/serial/by-id/usb-A" and cfg.teleop.port == "/dev/serial/by-id/usb-B"
    assert cfg.robot.id == "follower" and cfg.teleop.id == "leader"
    assert list(cfg.robot.cameras) == ["front"] and cfg.robot.cameras["front"].width == 640
    assert (cfg.box.port, cfg.box.moves, cfg.box.minutes, cfg.box.step_time_s) == (
        "/dev/serial/by-id/usb-C",
        "mid_to_end",
        5.0,
        30.0,
    )
    assert cfg.box.out == "runs/lebox_teleop_20261202_160000"  # a fresh results folder every session
    assert cfg.display_data and cfg.play_sounds and cfg.attempts == 1  # a missed one is not asked for again
    assert cfg.dataset.repo_id == "fysical/lebox_teleop" and cfg.dataset.push_to_hub and cfg.dataset.private
    plan = cfg.box.plan()
    assert len({planned.code for planned in plan[:8]}) == 8 and plan[0].task.timeout_s == 30


def test_the_things_that_change_between_sessions_are_short_flags(rig):
    cfg = parse(
        command(
            "--minutes", "10", "--moves", "all", "--seconds", "20", "--name", "lebox_all", "--no-viewer", "--no-voice"
        )
    )
    assert (cfg.box.moves, cfg.box.minutes, cfg.box.step_time_s) == ("all", 10.0, 20.0)
    assert not cfg.display_data and not cfg.play_sounds and cfg.dataset.repo_id == "fysical/lebox_all"

    by_count = parse(command("--episodes", "3"))
    assert by_count.box.episodes == 3 and by_count.box.minutes is None and len(by_count.box.plan()) == 24

    one_task = parse(command("--task", "C4 > C0", "--episodes", "25"))
    assert one_task.box.task == "C4 > C0" and one_task.box.moves is None and len(one_task.box.plan()) == 25
    assert one_task.box.plan()[0].task.timeout_s == 30

    built_in = parse(command("--task", "slider_to_3"))
    assert built_in.box.step_time_s is None and len(built_in.box.plan()) == 1  # a named task keeps its own time limit

    local = parse(command("--local"))
    assert local.dataset.repo_id == "local/lebox_teleop" and not local.dataset.push_to_hub
    assert not parse(command("--public")).dataset.private


def test_without_a_hub_user_in_the_rig_file_nothing_is_uploaded(rig):
    (rig / "rig.yaml").write_text(RIG.replace("hub_user: fysical", ""))
    cfg = parse(command())
    assert cfg.dataset.repo_id == "local/lebox_teleop" and not cfg.dataset.push_to_hub


def test_dry_run_prints_the_full_command_and_starts_nothing(rig, capsys, monkeypatch):
    import lerobot_strategy_lebox.record as record

    monkeypatch.setattr(record, "main", lambda: pytest.fail("recording must not start on a dry run"))
    teleop.main(["--dry-run", "--minutes", "2"])
    printed = capsys.readouterr().out
    assert printed.startswith("lebox-record --robot.type=so101_follower ") and "--box.minutes=2" in printed
    assert "'--robot.cameras={ front: {type: opencv" in printed  # quoted, so it can be pasted into a shell


def test_it_runs_lebox_record_with_what_it_printed(rig, capsys, monkeypatch):
    import sys

    import lerobot_strategy_lebox.record as record

    seen = []
    monkeypatch.setattr(record, "main", lambda: seen.append(list(sys.argv)))
    monkeypatch.setattr(sys, "argv", ["lebox-teleop"])
    teleop.main([])
    assert seen and seen[0][0] == "lebox-record" and "--box.moves=mid_to_end" in seen[0]


def test_problems_are_said_plainly(rig, monkeypatch):
    with pytest.raises(SystemExit, match="give --moves or --task, not both"):
        teleop.main(["--moves", "all", "--task", "C4 > C0", "--dry-run"])
    (rig / "rig.yaml").unlink()
    with pytest.raises(SystemExit, match="lebox-teleop: no rig file at"):
        teleop.main(["--dry-run"])
