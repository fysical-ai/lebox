"""``lebox-teleop``: a recording session in one short command.

``lebox-record`` takes every LeRobot flag, which makes its command line long.
``lebox-teleop`` reads the hardware from the rig file (``~/.lebox/rig.yaml``)
and asks only what changes from session to session::

    lebox-teleop                  # five minutes cycling through the easy moves, 30 s each
    lebox-teleop --minutes 10
    lebox-teleop --moves all --minutes 15
    lebox-teleop --task "C4 > C0" --episodes 25

It prints the full ``lebox-record`` command it runs, so nothing is hidden.
"""

import argparse
import shlex
import sys
from datetime import datetime

from lebox.codes import looks_like_codes
from lebox.rig import Rig, RigError, load_rig
from lebox.session import MOVE_SETS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="lebox-teleop",
        description="Record demonstrations by teleoperation: the box sets up each one, the instruction is spoken, "
        "and recording stops when the task is done. A missed one is skipped, never repeated straight away.",
    )
    what = parser.add_argument_group("what to record")
    what.add_argument(
        "--moves",
        choices=MOVE_SETS,
        default=None,
        help="cycle through a set of single moves (default: mid_to_end, the easy ones)",
    )
    what.add_argument(
        "--task", metavar="CODES", help='one task instead of moves, as step codes or a task name, e.g. "C4 > C0"'
    )
    what.add_argument("--minutes", type=float, default=None, help="length of the session (default: 5 for moves)")
    what.add_argument(
        "--episodes",
        type=int,
        default=None,
        help="rounds of the moves, or repeats of the task, instead of a length in minutes",
    )
    what.add_argument("--seconds", type=float, default=30.0, help="time allowed per action (default: 30)")
    what.add_argument(
        "--wording", choices=("plain", "varied"), default="plain", help="how the instruction is worded (default: plain)"
    )
    where = parser.add_argument_group("where it goes")
    where.add_argument(
        "--name", default="lebox_teleop", help="dataset name; LeRobot adds the date and time (default: lebox_teleop)"
    )
    where.add_argument("--local", action="store_true", help="keep the dataset on this computer; do not upload it")
    where.add_argument("--public", action="store_true", help="upload the dataset as public (default: private)")
    how = parser.add_argument_group("how")
    how.add_argument("--no-viewer", action="store_true", help="do not open the live camera and joint viewer")
    how.add_argument("--no-voice", action="store_true", help="do not speak the instructions")
    how.add_argument("--rig", metavar="FILE", help="rig file to use (default: ~/.lebox/rig.yaml)")
    how.add_argument("--dry-run", action="store_true", help="print the lebox-record command and stop")
    return parser


def build_argv(rig: Rig, args: argparse.Namespace, stamp: str) -> list[str]:
    """The ``lebox-record`` arguments for this rig and these choices."""
    if args.task and args.moves:
        raise RigError("give --moves or --task, not both")
    upload = not args.local and rig.hub_user is not None
    owner = rig.hub_user if upload else "local"
    argv = [
        f"--robot.type={rig.follower['type']}",
        f"--robot.port={rig.follower['port']}",
        f"--robot.id={rig.follower['id']}",
        f"--teleop.type={rig.leader['type']}",
        f"--teleop.port={rig.leader['port']}",
        f"--teleop.id={rig.leader['id']}",
    ]
    if rig.cameras:
        argv.append(f"--robot.cameras={rig.cameras_flag}")
    argv += [
        f"--dataset.repo_id={owner}/{args.name}",
        f"--dataset.push_to_hub={'true' if upload else 'false'}",
        "--dataset.streaming_encoding=true",
    ]
    if upload:
        argv.append(f"--dataset.private={'false' if args.public else 'true'}")
    argv += [f"--box.port={rig.box_port}", f"--box.board_id={rig.board_id}", f"--box.out=runs/{args.name}_{stamp}"]
    if args.task:
        argv += [f"--box.task={args.task}", f"--box.episodes={args.episodes or 1}"]
        if args.minutes is not None:
            argv.append(f"--box.minutes={args.minutes:g}")
    else:
        argv.append(f"--box.moves={args.moves or 'mid_to_end'}")
        if args.episodes is not None:
            argv.append(f"--box.episodes={args.episodes}")
        if args.minutes is not None or args.episodes is None:
            argv.append(f"--box.minutes={5.0 if args.minutes is None else args.minutes:g}")
    if not args.task or looks_like_codes(args.task):
        # A task file or a built-in task carries its own time limits.
        argv.append(f"--box.step_time_s={args.seconds:g}")
    argv += [
        f"--box.wording={args.wording}",
        f"--display_data={'false' if args.no_viewer else 'true'}",
        f"--play_sounds={'false' if args.no_voice else 'true'}",
    ]
    return argv


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        rig = load_rig(args.rig)
        record_argv = build_argv(rig, args, datetime.now().strftime("%Y%m%d_%H%M%S"))
    except RigError as exc:
        raise SystemExit(f"lebox-teleop: {exc}") from None
    print("lebox-record " + " ".join(shlex.quote(part) for part in record_argv), flush=True)
    if args.dry_run:
        return
    from .record import main as record_main

    sys.argv = ["lebox-record", *record_argv]
    record_main()


if __name__ == "__main__":
    main()
