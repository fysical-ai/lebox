"""The ``lebox`` command."""

from __future__ import annotations

import argparse
import json
import os
import random
import statistics
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from . import __version__
from .board import Board, Reading
from .bus import BusError, ServoBus, SimBus, demo_positions
from .calibration import Calibration, CalibrationError, default_path
from .codes import codes_for, codes_to_dict, standard_steps
from .episode import SimHand, run_episode
from .modules import DEFAULT_MODULES, ModuleError, ModuleSpec
from .motion import Clock, MotionError, MotionSettings, SimClock
from .scorer import Result, ScoreError, Scorer, score
from .stops import StopSettings, calibrate_board
from .suite import SuiteError, load_results, load_suite, longest_run, run_suite, summarise
from .task import Start, Task, TaskError, builtin_names, find_task, load_builtin, table_to_dict
from .trace import TraceError, load_trace, save_trace

BAR_WIDTH = 25
SIM_CAP = 300

NO_BOARD = (
    "Which board? Give --port for a real one (for example --port /dev/ttyACM0; 'lebox ports' lists them),\n"
    "set LEBOX_PORT, or give --sim for the simulated board."
)


class UsageError(Exception):
    """The command line asks for something that cannot be done; exits with status 2."""


@dataclass
class Session:
    bus: ServoBus
    clock: Clock
    calibration: Calibration | None
    sim: bool
    label: str


@dataclass
class Hooks:
    """What the command line reaches the outside world through; tests replace these."""

    ask: Callable[[str], str] = input
    open_bus: Callable[[str], ServoBus] | None = None
    clock: Clock | None = None


def _open_real_bus(port: str) -> ServoBus:
    from .feetech import FeetechBus

    return FeetechBus(port)


def open_session(args: argparse.Namespace, hooks: Hooks, need_calibration: bool = True) -> Session:
    if getattr(args, "sim", False):
        calibration = Calibration.load(args.calibration) if args.calibration else Calibration.from_design()
        bus = SimBus.for_board(calibration)
        # The simulated board comes as 'lebox setup-motors' leaves a real one: torque caps stored.
        for spec in DEFAULT_MODULES:
            bus.write_torque_cap(spec.servo_id, SIM_CAP)
        bus.power_cycle()
        source = "design-value calibration" if calibration.nominal else f"calibration '{calibration.board_id}'"
        return Session(bus, SimClock(bus), calibration, True, f"simulated board, {source}")
    if not getattr(args, "port", None):
        raise UsageError(NO_BOARD)

    path = Path(args.calibration) if args.calibration else default_path(args.board_id)
    calibration = None
    if path.is_file():
        calibration = Calibration.load(path)
    elif need_calibration:
        raise CalibrationError(
            f"no calibration at {path}. Run 'lebox calibrate --port {args.port}' first "
            "(add --bench for loose servos that are not in the box yet)."
        )
    if calibration is not None and need_calibration:
        missing = [spec.name for spec in DEFAULT_MODULES if spec.name not in calibration.modules]
        if missing:
            raise CalibrationError(
                f"the calibration at {path} has no entry for: {', '.join(missing)}. "
                f"Run 'lebox calibrate --port {args.port} --only {' '.join(missing)}'."
            )
    bus = (hooks.open_bus or _open_real_bus)(args.port)
    if calibration is not None and need_calibration:
        stale = calibration.stale_offsets(bus)
        if stale:
            bus.close()
            raise CalibrationError(
                "the calibration no longer fits the servos: " + "; ".join(stale) + ". "
                f"Something re-zeroed them since. Run 'lebox calibrate --port {args.port}' again."
            )
    kind = " (bench)" if calibration is not None and calibration.bench else ""
    label = f"{args.port}, " + (f"calibration '{calibration.board_id}'{kind}" if calibration else "not calibrated")
    return Session(bus, hooks.clock or Clock(), calibration, False, label)


def motion_settings(args: argparse.Namespace) -> MotionSettings:
    return MotionSettings(torque=args.torque, max_cap=args.max_cap)


# Formatting


def format_value(value: float, unit: str) -> str:
    if unit == "deg":
        return f"{value:+.1f} deg"
    if unit == "%":
        return f"{value:.1f} %"
    return f"{value:.2f}"


def position_bar(spec: ModuleSpec, value: float, width: int = BAR_WIDTH) -> str:
    """A text gauge from one hard stop to the other, with ``o`` at the element."""
    low, high = spec.stops
    fraction = min(1.0, max(0.0, (value - low) / (high - low)))
    cells = ["-"] * width
    cells[round(fraction * (width - 1))] = "o"
    return "|" + "".join(cells) + "|"


def render(board: Board, readings: dict[str, Reading], title: str) -> list[str]:
    lines = [title, f"{'module':<9}{'id':>3}{'raw':>7}{'value':>12}  {'at':<7} low stop to high stop"]
    for name, reading in readings.items():
        spec = board.spec(name)
        note = "" if reading.in_work_range else "  beyond working range"
        lines.append(
            f"{name:<9}{reading.servo_id:>3}{reading.raw:>7}{format_value(reading.value, reading.unit):>12}  "
            f"{reading.label or '-':<7} {position_bar(spec, reading.value)}{note}"
        )
    return lines


def render_raw(bus: ServoBus, title: str) -> list[str]:
    lines = [title, f"{'module':<9}{'id':>3}{'raw':>7}"]
    for spec in DEFAULT_MODULES:
        raw = str(bus.read_position(spec.servo_id)) if bus.ping(spec.servo_id) else "no answer"
        lines.append(f"{spec.name:<9}{spec.servo_id:>3}{raw:>7}")
    return lines


class LiveView:
    """Redraws a block of lines in place on a terminal; prints plainly elsewhere."""

    def __init__(self, out: TextIO, live: bool):
        self.out = out
        self.live = live
        self._height = 0

    def show(self, lines: list[str], footer: str | None = None) -> None:
        if self.live and self._height:
            self.out.write(f"\x1b[{self._height}A")
        for line in lines:
            self.out.write(("\x1b[2K" if self.live else "") + line + "\n")
        self._height = len(lines)
        if self.live and footer:
            self.out.write("\x1b[2K" + footer + "\n")
            self._height += 1
        self.out.flush()


def _describe_start(start: Start) -> str:
    if start.kind == "fixed":
        return f"{start.values[0]:g}"
    if start.kind == "choice":
        return "one of " + ", ".join(f"{value:g}" for value in start.values)
    return f"anywhere from {start.values[0]:g} to {start.values[1]:g}"


def _describe_goal(goal) -> str:
    if goal.from_start:
        return f"{goal.module}: back where it started (within {goal.high:g})"
    target = f" (target {goal.target:g})" if goal.target is not None else ""
    return f"{goal.module}: {goal.low:g} to {goal.high:g}{target}"


def describe_task(task: Task) -> list[str]:
    lines = [task.name, f"  instruction  {task.instruction}", f"  {'standard':<11}  {task.signature}"]
    code = codes_for(task)
    if code:
        lines.insert(1, f"  {'code':<11}  {code}")
    label = "start"
    for module, start in task.start.items():
        lines.append(f"  {label:<11}  {module}: {_describe_start(start)}")
        label = ""
    if len(task.steps) == 1 and task.steps[0].kind == "reach":
        label = "goal"
        for goal in task.goals:
            lines.append(f"  {label:<11}  {_describe_goal(goal)}")
            label = ""
    else:
        for index, step in enumerate(task.steps):
            if step.kind == "hold":
                early = f" (may move on {step.early_s:g} s early)" if step.early_s else ""
                text = f"hold   {step.hold_s:g} s{early}"
            else:
                within = f", within {step.within_s:g} s" if step.within_s is not None else ""
                text = "reach  " + "; ".join(_describe_goal(goal) for goal in step.goals) + within
            lines.append(f"  {f'step {index}':<11}  {text}")
    variants = len(task.instructions) or max(1, _product(len(step.say) or 1 for step in task.steps))
    if variants > 1:
        lines.append(f"  {'wordings':<11}  {variants}")
    others = task.others
    if task.others == "unchanged" and task.others_tol:
        others += " (" + ", ".join(f"{name} within {tol:g}" for name, tol in task.others_tol.items()) + ")"
    lines.append(f"  {'others':<11}  {others}")
    lines.append(f"  {'hold':<11}  {task.hold_s:g} s")
    lines.append(f"  {'timeout':<11}  {task.timeout_s:g} s")
    return lines


def _product(numbers) -> int:
    total = 1
    for number in numbers:
        total *= number
    return total


def describe_result(result: Result) -> list[str]:
    def row(label: str, text: str) -> str:
        return f"  {label:<13}  {text}"

    lines = [f"{result.task}: {result.outcome}"]
    if result.abort_reason:
        lines.append(row("reason", result.abort_reason))
    if result.steps_total > 1:
        stopped = "" if result.failed_step is None else f" (stopped at step {result.failed_step})"
        lines.append(row("steps", f"{result.steps_completed} of {result.steps_total}{stopped}"))
    lines.append(row("duration", f"{result.duration_s:.1f} s"))
    if result.time_to_goal_s is not None:
        lines.append(row("time to goal", f"{result.time_to_goal_s:.1f} s"))
    lines.append(row("progress", f"{result.progress:.0%} (best {result.best_progress:.0%})"))
    lines.append(
        row("final error", ", ".join(f"{name} {error:.3g}" for name, error in result.final_error.items()) or "-")
    )
    lines.append(row("moved", ", ".join(result.moved) or "-"))
    lines.append(row("disturbed", ", ".join(result.disturbed) or "-"))
    return lines


def _describe_moves(board: Board, results: dict) -> list[str]:
    lines = [f"{'module':<9}{'target':>12}{'reached':>12}{'error':>9}{'counts':>8}{'time':>8}"]
    for name, result in results.items():
        unit = board.spec(name).unit
        lines.append(
            f"{name:<9}{format_value(result.target, unit):>12}{format_value(result.reached, unit):>12}"
            f"{result.error:>+9.3f}{result.error_ticks:>+8d}{result.seconds:>6.1f} s"
        )
    return lines


# Commands: looking


def _ports(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    from .feetech import list_ports

    ports = list_ports()
    if not ports:
        out.write("No serial ports found. Is the servo adapter plugged in?\n")
        return 1
    for device, description in ports:
        out.write(f"{device}  {description}\n")
    return 0


def _ping(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    session = open_session(args, hooks, need_calibration=False)
    try:
        ids = args.id or list(range(1, args.scan_to + 1))
        found = [servo_id for servo_id in ids if session.bus.ping(servo_id)]
        if not found:
            out.write(f"No servo answered (tried id {ids[0]} to {ids[-1]}). Check power, cable and port.\n")
            return 1
        out.write(
            f"{'id':>3}{'model':>7}{'position':>10}{'volts':>7}{'temp':>6}  {'torque':<7}{'limit':>7}{'cap':>7}\n"
        )
        uncapped = []
        for servo_id in found:
            status = session.bus.read_status(servo_id)
            out.write(
                f"{status.servo_id:>3}{status.model:>7}{status.position:>10}{status.voltage:>7.1f}"
                f"{status.temperature:>4} C  {'ON' if status.torque_enabled else 'off':<7}"
                f"{status.torque_limit / 10:>5.0f} %{status.torque_cap / 10:>5.0f} %\n"
            )
            if status.torque_cap > args.max_cap:
                uncapped.append(servo_id)
        if uncapped:
            ids_text = ", ".join(map(str, uncapped))
            out.write(
                f"No torque cap stored on id {ids_text}: 'lebox move' will refuse until 'lebox setup-motors' has run.\n"
            )
        return 0
    finally:
        session.bus.close()


def _monitor(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    if args.hz <= 0:
        raise UsageError("--hz must be greater than 0")
    if args.frames is not None and args.frames < 1:
        raise UsageError("--frames must be 1 or more")
    session = open_session(args, hooks, need_calibration=False)
    frames = 1 if args.once else args.frames
    view = LiveView(out, live=out.isatty() and frames != 1)
    title = f"LeBox monitor: {session.label}"
    board = Board(session.bus, session.calibration) if session.calibration else None
    try:
        if board:
            board.passive()
        start = time.monotonic()
        shown = 0
        try:
            while frames is None or shown < frames:
                if session.sim:
                    # --frames gives a repeatable sequence; a live view follows the clock.
                    t = shown / args.hz if frames is not None else time.monotonic() - start
                    for servo_id, raw in demo_positions(session.calibration, t).items():
                        session.bus.place(servo_id, raw)
                lines = render(board, board.read(), title) if board else render_raw(session.bus, title)
                view.show(lines, footer="Ctrl+C to stop")
                shown += 1
                if frames is None or shown < frames:
                    time.sleep(1.0 / args.hz)
        except KeyboardInterrupt:
            out.write("\n")
    finally:
        session.bus.close()
    return 0


# Commands: setting up


def _setup_motors(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    if not 0 < args.cap <= args.max_cap:
        raise UsageError(f"--cap must be above 0 and at most {args.max_cap} per mille")
    session = open_session(args, hooks, need_calibration=False)
    if session.sim:
        session.bus.close()
        raise UsageError("setup-motors gives real servos their ids; the simulated board is already set up.")
    bus = session.bus
    try:
        out.write(
            "Each servo gets its id and a stored torque cap. Connect them ONE AT A TIME:\n"
            "new servos all share the same id, so two on the bus would both answer.\n\n"
        )
        for spec in DEFAULT_MODULES:
            while True:
                answer = hooks.ask(
                    f"Connect only the servo for the {spec.name} (it becomes id {spec.servo_id}), "
                    "then press Enter (s to skip, q to quit): "
                )
                choice = answer.strip().lower()
                if choice in ("s", "q"):
                    break
                found = [servo_id for servo_id in range(0, args.scan_to + 1) if bus.ping(servo_id)]
                if len(found) == 1:
                    break
                seen = "none" if not found else "ids " + ", ".join(map(str, found))
                out.write(f"  Expected exactly one servo on the bus, found {seen}. Check the wiring and try again.\n")
            if choice == "q":
                out.write("Stopped.\n")
                return 1
            if choice == "s":
                out.write(f"  {spec.name}: skipped\n")
                continue
            current = found[0]
            if current != spec.servo_id:
                bus.write_id(current, spec.servo_id)
            bus.write_torque_cap(spec.servo_id, args.cap)
            status = bus.read_status(spec.servo_id)
            renamed = f"id {current} -> {spec.servo_id}" if current != spec.servo_id else f"id {spec.servo_id}"
            out.write(
                f"  {spec.name}: {renamed}, torque cap {status.torque_cap / 10:g} %, "
                f"{status.voltage:.1f} V, {status.temperature} C, position {status.position}\n"
            )
        out.write(
            "\nDone. Switch the servo power off and on, connect all the servos, and run 'lebox ping':\n"
            "the limit column must show the cap, which proves the cap is what the servo starts with.\n"
        )
        return 0
    finally:
        bus.close()


def _calibrate_bench(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    session = open_session(args, hooks, need_calibration=False)
    try:
        positions = {spec.name: session.bus.read_position(spec.servo_id) for spec in DEFAULT_MODULES}
        calibration = Calibration.from_bench(positions, board_id=args.board_id)
        if session.sim:
            path = "(not saved: simulated board)"
        else:
            path = calibration.save(args.calibration or None)
        out.write(f"Bench calibration for board '{args.board_id}': each horn's present position is mid-travel.\n")
        out.write(f"{'module':<9}{'id':>3}{'low end':>9}{'middle':>8}{'high end':>10}{'travel':>12}\n")
        for spec in DEFAULT_MODULES:
            entry = calibration.modules[spec.name]
            out.write(
                f"{spec.name:<9}{spec.servo_id:>3}{entry.raw_lo:>9}{positions[spec.name]:>8}{entry.raw_hi:>10}"
                f"{spec.servo_travel_deg:>8.1f} deg\n"
            )
        out.write(f"Saved to {path}\n")
        return 0
    finally:
        session.bus.close()


def _end_labels(spec: ModuleSpec) -> tuple[str, str]:
    """What the two ends of a module's scale are called: the markings nearest its stops."""
    return spec.nearest_marking(spec.stops[0]).label, spec.nearest_marking(spec.stops[1]).label


def _calibrate(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    if args.bench:
        return _calibrate_bench(args, out, hooks)
    by_name = {spec.name: spec for spec in DEFAULT_MODULES}
    unknown = [name for name in args.only or [] if name not in by_name]
    if unknown:
        raise UsageError(f"unknown module(s): {', '.join(unknown)}. The modules are {', '.join(by_name)}.")
    specs = [by_name[name] for name in args.only] if args.only else list(DEFAULT_MODULES)
    torques = tuple(torque for torque in StopSettings().torques if torque <= args.max_torque)
    if not torques:
        raise UsageError(f"--max-torque must be at least {StopSettings().torques[0]} per mille")
    settings = StopSettings(torques=torques, max_cap=args.max_cap)

    session = open_session(args, hooks, need_calibration=False)
    bus = session.bus
    try:
        # With --only, the other modules keep what an earlier 'lebox calibrate' found for them, if there was one.
        keep = session.calibration if args.only else None
        if keep is not None and (keep.bench or keep.nominal):
            keep = None
        out.write(
            f"Finding the hard stops of: {', '.join(spec.name for spec in specs)}.\n"
            f"One module at a time creeps to each end of its travel until it meets the stop, and lets go.\n"
            f"Torque starts at {torques[0] / 10:g} % and rises only if the module does not get through, to at most "
            f"{torques[-1] / 10:g} %.\n"
        )
        if not session.sim:
            out.write("Keep the arm and your fingers clear of the modules, and a hand near the power plug.\n")
            if hooks.ask("Press Enter to start (q to quit): ").strip().lower() == "q":
                out.write("Stopped. Nothing was driven.\n")
                return 1

        def report(spec: ModuleSpec, line: str) -> None:
            out.write(f"  {spec.name}: {line}\n")
            out.flush()

        def at_high_end(spec: ModuleSpec) -> bool:
            if session.sim:
                return True  # the simulated board is built with the high end at the higher reading
            low, high = _end_labels(spec)
            while True:
                answer = (
                    hooks.ask(
                        f"  {spec.phrase.capitalize()} now rests at one end of its travel. "
                        f"Which marking is that end, {low} or {high}? "
                    )
                    .strip()
                    .lower()
                )
                if answer in (low.lower(), high.lower()):
                    return answer == high.lower()
                out.write(f"  Please answer {low} or {high}.\n")

        calibration = calibrate_board(bus, at_high_end, specs, args.board_id, settings, session.clock, report, keep)
        problems = calibration.problems()
        if session.sim:
            path = "(not saved: simulated board)"
        else:
            path = calibration.save(args.calibration or None)
        out.write(f"\nCalibration for board '{args.board_id}':\n")
        out.write(f"{'module':<9}{'id':>3}{'low end':>9}{'high end':>10}{'travel':>8}{'design':>8}{'torque':>9}\n")
        for spec in DEFAULT_MODULES:
            entry = calibration.modules.get(spec.name)
            if entry is None:
                continue
            torque = "-" if entry.torque is None else f"{entry.torque / 10:g} %"
            out.write(
                f"{spec.name:<9}{spec.servo_id:>3}{entry.raw_lo:>9}{entry.raw_hi:>10}{entry.travel_ticks:>8}"
                f"{spec.expected_travel_ticks:>8.0f}{torque:>9}\n"
            )
        missing = [spec.name for spec in DEFAULT_MODULES if spec.name not in calibration.modules]
        for problem in problems:
            if not any(problem.startswith(f"{name}: not calibrated") for name in missing):
                out.write(f"Check: {problem}\n")
        out.write(f"Saved to {path}\n")
        if missing:
            out.write(f"Still to calibrate: {', '.join(missing)}. Run 'lebox calibrate --only {' '.join(missing)}'.\n")
        else:
            out.write("Every module is parked mid-travel with torque off. Check the scales with 'lebox monitor'.\n")
        return 0
    finally:
        bus.close()


# Commands: moving


def _parse_targets(pairs: list[str]) -> dict[str, str]:
    targets = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep or not name or not value:
            raise UsageError(f"'{pair}' is not a target; write module=position, for example slider=3 or switch=II")
        targets[name] = value
    return targets


def _known_modules(board: Board, names) -> None:
    known = [spec.name for spec in board.specs]
    unknown = [name for name in names if name not in known]
    if unknown:
        raise UsageError(f"no module named {', '.join(unknown)} (have: {', '.join(known)})")


def _move(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    targets = _parse_targets(args.targets)
    session = open_session(args, hooks)
    with Board(session.bus, session.calibration) as board:
        _known_modules(board, targets)
        results = board.move(targets, motion_settings(args), session.clock)
        out.write("\n".join(_describe_moves(board, results)) + "\n")
    return 0


def _reset(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    task = find_task(args.task)
    start = task.sample_start(random.Random(args.seed))
    session = open_session(args, hooks)
    with Board(session.bus, session.calibration) as board:
        results = board.reset(start, motion_settings(args), session.clock)
        out.write(f"{task.name}: start state in place, board passive.\n")
        out.write("\n".join(_describe_moves(board, results)) + "\n")
    return 0


def _selftest(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    if args.n < 1:
        raise UsageError("--n must be 1 or more")
    rng = random.Random(args.seed)
    session = open_session(args, hooks)
    settings = motion_settings(args)
    records = []
    with Board(session.bus, session.calibration) as board:
        modules = args.module or [spec.name for spec in board.specs]
        _known_modules(board, modules)
        for name in modules:
            spec = board.spec(name)
            for index in range(args.n):
                target = rng.uniform(*spec.work)
                result = board.move({name: target}, settings, session.clock)[name]
                records.append(
                    {
                        "module": name,
                        "target": target,
                        "reached": result.reached,
                        "error": result.error,
                        "error_ticks": result.error_ticks,
                        "seconds": result.seconds,
                    }
                )
                if out.isatty():
                    out.write(f"\r{name} {index + 1}/{args.n}   ")
                    out.flush()
        if out.isatty():
            out.write("\r" + " " * 30 + "\r")
        out.write(f"Reset repeatability, {args.n} random targets per module (error after torque is released)\n")
        out.write(
            f"{'module':<9}{'mean |error|':>14}{'max |error|':>13}{'mean counts':>13}{'max counts':>12}{'mean time':>11}\n"
        )
        for name in modules:
            rows = [record for record in records if record["module"] == name]
            errors = [abs(row["error"]) for row in rows]
            ticks = [abs(row["error_ticks"]) for row in rows]
            unit = board.spec(name).unit
            out.write(
                f"{name:<9}{format_value(statistics.mean(errors), unit).lstrip('+'):>14}"
                f"{format_value(max(errors), unit).lstrip('+'):>13}{statistics.mean(ticks):>13.1f}{max(ticks):>12d}"
                f"{statistics.mean(row['seconds'] for row in rows):>9.1f} s\n"
            )
    if args.json:
        Path(args.json).write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
        out.write(f"Every move saved to {args.json}\n")
    return 0


# Commands: tasks


def _task_list(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    names = builtin_names()
    width = max(len(name) for name in names)
    for name in names:
        out.write(f"{name:<{width}}  {load_builtin(name).instruction}\n")
    return 0


def _task_show(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    out.write("\n".join(describe_task(find_task(args.task))) + "\n")
    return 0


def _task_check(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    failures = 0
    for path in args.files:
        try:
            task = Task.load(path)
        except TaskError as exc:
            failures += 1
            out.write(f"FAIL  {exc}\n")
        else:
            out.write(f"ok    {path}: {task.name}\n")
    return 1 if failures else 0


def _task_run(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    if args.hz <= 0:
        raise UsageError("--hz must be greater than 0")
    task = find_task(args.task)
    session = open_session(args, hooks)
    with Board(session.bus, session.calibration) as board:
        scorer = Scorer(task)
        hand = None
        if session.sim:
            hand = SimHand(board, scorer, args.sim_play)
            session.clock = SimClock(session.bus, on_tick=hand)
        view = LiveView(out, live=out.isatty())

        def ready(start, instruction) -> None:
            if args.no_reset:
                out.write(f"{task.name}: scoring from where the modules are now.\n")
            else:
                placed = ", ".join(f"{name} at {value:.3g}" for name, value in start.items())
                out.write(f"{task.name}: start state in place ({placed}). Board passive.\n")
            out.write(f'Instruction: "{instruction}"\n')
            if hand:
                hand.start(session.clock.now())

        def sample(t, values, live_scorer) -> None:
            if not view.live:
                return
            step = live_scorer.steps[live_scorer.current_step]
            state = (
                ", ".join(
                    f"{goal.module} {format_value(values[goal.module], board.spec(goal.module).unit)}"
                    for goal in step.goals
                )
                or f"waiting, {max(0.0, step.hold_s - (t - live_scorer.step_clock)):.0f} s left"
            )
            where = (
                f"step {live_scorer.current_step + 1} of {len(live_scorer.steps)}   "
                if len(live_scorer.steps) > 1
                else ""
            )
            view.show([f"  {t:5.1f} s of {task.timeout_s:g} s   {where}{state}   (Ctrl+C to stop)"])

        episode = run_episode(
            board,
            task,
            session.clock,
            motion_settings(args),
            random.Random(args.seed),
            reset=not args.no_reset,
            hz=args.hz,
            scorer=scorer,
            on_ready=ready,
            on_sample=sample,
        )
        out.write("\n".join(describe_result(episode.result)) + "\n")
        if args.trace:
            path = save_trace(args.trace, episode.samples)
            out.write(f"Trace saved to {path}\n")
            if episode.interrupted:
                out.write(f"Score it again later with: lebox score {args.task} {path} --aborted 'operator stop'\n")
    return 0


def _task_build(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    import yaml

    data = codes_to_dict(args.codes, args.name)
    document = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=None, width=100)
    if args.output:
        Path(args.output).write_text(document, encoding="utf-8")
        task = Task.from_dict(data)
        out.write(f"Wrote {args.output}: {len(task.steps)} step(s)\n  {task.signature}\n")
    else:
        out.write(document)
    return 0


def _codes(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    out.write(f"{'code':<6}{'plain sentence':<34}other wordings\n")
    for code, plain, others in standard_steps():
        out.write(f"{code:<6}{plain:<34}{'; '.join(others)}\n")
    out.write(
        "\nAlso: W30 waits 30 seconds, AS puts tile A back where it started, B50+D5 does both in one step.\n"
        "A whole task is one line, with an optional start state before '>':  A1 B100 C4 D1 > C0 A2 D4 AS B0\n"
    )
    return 0


def _suite_list(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    suite = load_suite(args.suite)
    each = "rounds" if suite.order == "rounds" else "episodes each"
    out.write(f"{suite.name} v{suite.version}: {len(suite.tasks)} tasks, {suite.episodes} {each}\n")
    for level in suite.levels:
        out.write(f"\n{level}: {suite.titles[level]}\n")
        for group in suite.groups(level):
            out.write(f"  {group}: {suite.titles[f'{level}/{group}']}\n")
            for item in suite.tasks:
                if (item.level, item.group) == (level, group):
                    number = f"{item.id:>3}  " if item.id is not None else ""
                    pose = "   pose X {:g} Y {:g} R {:g}".format(*item.pose) if item.pose else ""
                    out.write(f"    {number}{item.code}{pose}\n")
    return 0


def describe_summary(rows, title: str) -> list[str]:
    lines = [
        title,
        f"{'level':<9}{'group':<10}{'tasks':>6}{'episodes':>10}{'success':>12}{'95% interval':>16}{'steps done':>14}",
    ]
    for row in rows:
        steps = f"{row.steps_done:.1f} of {row.steps_total:.1f}" if row.steps_total > 1 else "-"
        lines.append(
            f"{row.level:<9}{row.group:<10}{row.tasks:>6}{row.episodes:>10}"
            f"{f'{row.successes} ({row.rate:.0%})':>12}{f'{row.low:.0%} to {row.high:.0%}':>16}{steps:>14}"
        )
    totals: dict[str, int] = {}
    for row in rows:
        if row.group == "all":
            for outcome, count in row.outcomes.items():
                totals[outcome] = totals.get(outcome, 0) + count
    ordered = sorted(totals.items(), key=lambda pair: (-pair[1], pair[0]))
    lines.append("Outcomes: " + ", ".join(f"{outcome} {count}" for outcome, count in ordered))
    return lines


def _suite_run(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    suite = load_suite(args.suite)
    if args.episodes is not None and args.episodes < 1:
        raise UsageError("--episodes must be 1 or more")
    unknown = [level for level in (args.level or []) if level not in suite.levels]
    if unknown:
        raise UsageError(f"no level named {', '.join(unknown)} (have: {', '.join(suite.levels)})")
    session = open_session(args, hooks)
    skill = {"solve": 1.0, "mixed": 0.8, "idle": 1.0}[args.sim_play]
    total = (args.episodes or suite.episodes) * sum(
        1 for item in suite.tasks if not args.level or item.level in args.level
    )
    if any(item.pose for item in suite.tasks):
        out.write("Board poses are written to the results but not carried out: the XY-R stage is not driven yet.\n")
    done = {"n": 0}

    def progress(record: dict) -> None:
        done["n"] += 1
        result = record["result"]
        number = f"{record['id']:>3} " if "id" in record else ""
        out.write(f"{done['n']:>4}/{total}  {record['level']:<8}{number}{record['code']:<24}{result['outcome']}\n")
        out.flush()

    records = run_suite(
        suite,
        lambda: (Board(session.bus, session.calibration), session.clock),
        args.out,
        episodes=args.episodes,
        levels=args.level,
        varied_wording=args.wording == "varied",
        settings=motion_settings(args),
        sim_play=("idle" if args.sim_play == "idle" else "solve") if session.sim else None,
        sim_skill=skill,
        progress=None if args.quiet else progress,
    )
    title = (
        f"{suite.name} v{suite.version}: {args.episodes or suite.episodes} episode(s) per task, {args.wording} wording"
    )
    out.write("\n".join(describe_summary(summarise(records), title)) + "\n")
    out.write(f"Longest run of successes in a row: {longest_run(records)} of {len(records)}\n")
    out.write(f"Results saved to {Path(args.out) / 'results.jsonl'}\n")
    return 0


def _suite_report(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    records = load_results(args.results)
    first = records[0]
    if first["suite"]:
        name = f"{first['suite']} v{first['version']}"
    else:
        # A run of one task or of single moves has no suite; name it by what was run.
        codes = list(dict.fromkeys(record["code"] for record in records))
        name = ", ".join(codes[:3]) + (f" and {len(codes) - 3} more" if len(codes) > 3 else "")
    title = f"{name}: {len(records)} episodes, {first['wording']} wording"
    out.write("\n".join(describe_summary(summarise(records), title)) + "\n")
    out.write(f"Longest run of successes in a row: {longest_run(records)} of {len(records)}\n")
    return 0


def _task_import(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    import yaml

    source = Path(args.table)
    try:
        text = source.read_text(encoding="utf-8-sig")
    except OSError as exc:
        raise TaskError(f"cannot read table {source}: {exc.strerror or exc}") from None
    name = args.name or source.stem.lower().replace(" ", "_")
    try:
        data = table_to_dict(text, name)
    except TaskError as exc:
        raise TaskError(f"{source}: {exc}") from None
    document = yaml.safe_dump(data, sort_keys=False, allow_unicode=True, default_flow_style=None, width=100)
    if args.output:
        Path(args.output).write_text(document, encoding="utf-8")
        task = Task.from_dict(data)
        out.write(f"Wrote {args.output}: {len(task.steps)} step(s)\n  {task.signature}\n")
    else:
        out.write(document)
    return 0


def _board(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    out.write(f"{'tile':<5}{'module':<9}{'servo id':>9}  {'called':<18}{'scale':<18}{'markings':<26}codes\n")
    for spec in DEFAULT_MODULES:
        unit = f" {spec.unit}" if spec.unit else ""
        scale = f"{spec.work[0]:g} to {spec.work[1]:g}{unit}"
        markings = ", ".join(marking.label for marking in spec.markings)
        codes = " ".join(f"{spec.letter}{number:g}" for number in spec.standard_codes)
        out.write(
            f"{spec.letter:<5}{spec.name:<9}{spec.servo_id:>9}  {spec.phrase:<18}{scale:<18}{markings:<26}{codes}\n"
        )
    return 0


def _score(args: argparse.Namespace, out: TextIO, hooks: Hooks) -> int:
    task = find_task(args.task)
    result = score(task, load_trace(args.trace), abort_reason=args.aborted)
    if args.json:
        out.write(json.dumps(result.to_dict(), indent=2) + "\n")
    else:
        out.write("\n".join(describe_result(result)) + "\n")
    return 0


# The parser


def _board_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("board")
    group.add_argument(
        "--port",
        metavar="PORT",
        default=os.environ.get("LEBOX_PORT") or None,
        help="serial port of the servo adapter, e.g. /dev/ttyACM0 (default: $LEBOX_PORT)",
    )
    group.add_argument("--sim", action="store_true", help="use the simulated board")
    group.add_argument("--board-id", default="box", metavar="NAME", help="which calibration to use (default: box)")
    group.add_argument("--calibration", metavar="FILE", help="calibration file, instead of the one for --board-id")


def _motion_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("motion")
    group.add_argument(
        "--torque", type=int, default=150, metavar="N", help="torque limit for moves, per mille (default: 150 = 15 %%)"
    )
    group.add_argument("--max-cap", type=int, default=400, metavar="N", help=argparse.SUPPRESS)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="lebox", description="Tools for the LeBox test bench.")
    parser.add_argument("--version", action="version", version=f"lebox {__version__}")
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    ports = commands.add_parser("ports", help="list serial ports")
    ports.set_defaults(run=_ports)

    board = commands.add_parser("board", help="show the modules: servo ids, names, scales and markings")
    board.set_defaults(run=_board)

    ping = commands.add_parser("ping", help="find servos and show their state (read only)")
    _board_options(ping)
    ping.add_argument("--id", type=int, action="append", metavar="N", help="ask this id only (repeatable)")
    ping.add_argument("--scan-to", type=int, default=8, metavar="N", help="highest id to try (default: 8)")
    ping.add_argument("--max-cap", type=int, default=400, help=argparse.SUPPRESS)
    ping.set_defaults(run=_ping)

    monitor = commands.add_parser(
        "monitor",
        help="show every module's position in real units",
        description="Show every module's position: encoder counts, scale value, marking and a gauge.",
    )
    _board_options(monitor)
    monitor.add_argument("--hz", type=float, default=10.0, help="refresh rate (default: 10)")
    count = monitor.add_mutually_exclusive_group()
    count.add_argument("--once", action="store_true", help="print one reading and exit")
    count.add_argument("--frames", type=int, metavar="N", help="print N readings and exit")
    monitor.set_defaults(run=_monitor)

    setup = commands.add_parser("setup-motors", help="give each servo its id and a stored torque cap")
    _board_options(setup)
    setup.add_argument(
        "--cap", type=int, default=300, metavar="N", help="torque cap to store, per mille (default: 300 = 30 %%)"
    )
    setup.add_argument("--scan-to", type=int, default=8, metavar="N", help="highest id to look for (default: 8)")
    setup.add_argument("--max-cap", type=int, default=400, help=argparse.SUPPRESS)
    setup.set_defaults(run=_setup_motors)

    calibrate = commands.add_parser("calibrate", help="find each module's hard stops")
    _board_options(calibrate)
    calibrate.add_argument(
        "--bench", action="store_true", help="loose servos without stops: the present position becomes mid-travel"
    )
    calibrate.add_argument(
        "--only", nargs="+", metavar="MODULE", help="calibrate these modules again and keep the others"
    )
    calibrate.add_argument(
        "--max-torque",
        type=int,
        default=200,
        metavar="N",
        help="highest torque limit to try, per mille (default: 200 = 20 %%)",
    )
    calibrate.add_argument("--max-cap", type=int, default=400, metavar="N", help=argparse.SUPPRESS)
    calibrate.set_defaults(run=_calibrate)

    move = commands.add_parser("move", help="drive modules to positions, e.g. slider=3 switch=II")
    _board_options(move)
    _motion_options(move)
    move.add_argument("targets", nargs="+", metavar="module=position")
    move.set_defaults(run=_move)

    reset = commands.add_parser("reset", help="put a task's start state in place")
    _board_options(reset)
    _motion_options(reset)
    reset.add_argument("task", help="built-in task name or path to a task file")
    reset.add_argument("--seed", type=int, help="make the sampled start repeatable")
    reset.set_defaults(run=_reset)

    selftest = commands.add_parser("selftest", help="measure how repeatably modules reach random targets")
    _board_options(selftest)
    _motion_options(selftest)
    selftest.add_argument("--n", type=int, default=20, help="targets per module (default: 20)")
    selftest.add_argument("--module", action="append", metavar="NAME", help="test this module only (repeatable)")
    selftest.add_argument("--seed", type=int, default=0, help="seed for the random targets (default: 0)")
    selftest.add_argument("--json", metavar="FILE", help="save every move to this file")
    selftest.set_defaults(run=_selftest)

    task = commands.add_parser("task", help="list, show, check, build, import and run tasks")
    task_commands = task.add_subparsers(dest="task_command", required=True, metavar="action")
    task_list = task_commands.add_parser("list", help="list the built-in tasks")
    task_list.set_defaults(run=_task_list)
    task_show = task_commands.add_parser("show", help="show what a task asks for")
    task_show.add_argument("task", help="built-in task name or path to a task file")
    task_show.set_defaults(run=_task_show)
    task_check = task_commands.add_parser("check", help="check task files for mistakes")
    task_check.add_argument("files", nargs="+", metavar="FILE", help="task file(s) to check")
    task_check.set_defaults(run=_task_check)
    task_import = task_commands.add_parser(
        "import",
        help="turn a task written as a table (CSV) into a task file",
        description="Turn a task written as a table (CSV, one row per step) into a task file.",
    )
    task_import.add_argument("table", help="CSV file: columns kind, say, one per module, within_s, hold_s, early_s")
    task_import.add_argument("--name", help="task name (default: the file name)")
    task_import.add_argument("-o", "--output", metavar="FILE", help="write the task file here instead of printing it")
    task_import.set_defaults(run=_task_import)
    task_build = task_commands.add_parser(
        "build",
        help="turn a line of step codes into a task file",
        description="Turn a line of step codes, such as 'A1 B100 C4 D1 > C0 A2 D4 AS B0', into a task file.",
    )
    task_build.add_argument("codes", help="step codes, in quotes")
    task_build.add_argument("--name", help="task name (default: made from the codes)")
    task_build.add_argument("-o", "--output", metavar="FILE", help="write the task file here instead of printing it")
    task_build.set_defaults(run=_task_build)
    task_run = task_commands.add_parser(
        "run",
        help="reset, then score an episode live",
        description="Put the task's start state in place, release the modules and score what happens next, live.",
    )
    _board_options(task_run)
    _motion_options(task_run)
    task_run.add_argument("task", help="built-in task name or path to a task file")
    task_run.add_argument("--seed", type=int, help="make the sampled start repeatable")
    task_run.add_argument("--no-reset", action="store_true", help="score from wherever the modules are now")
    task_run.add_argument("--trace", metavar="FILE", help="save the episode's trace here")
    task_run.add_argument("--hz", type=float, default=20.0, help="samples per second (default: 20)")
    task_run.add_argument(
        "--sim-play", choices=["solve", "idle"], default="solve", help="what the simulated hand does (with --sim)"
    )
    task_run.set_defaults(run=_task_run)

    codes = commands.add_parser("codes", help="list the standard step codes and their wordings")
    codes.set_defaults(run=_codes)

    suite = commands.add_parser("suite", help="the standard test: list it, run it, report on a run")
    suite_commands = suite.add_subparsers(dest="suite_command", required=True, metavar="action")
    suite_list = suite_commands.add_parser("list", help="show the levels and tasks of the standard test")
    suite_list.add_argument(
        "--suite", metavar="FILE", help="a suite file, or v1 for the older built-in test (default: LeBox-42)"
    )
    suite_list.set_defaults(run=_suite_list)
    suite_run = suite_commands.add_parser(
        "run",
        help="run the standard test and report success by level",
        description="Run every task of the standard test several times and report success by level.",
    )
    _board_options(suite_run)
    _motion_options(suite_run)
    suite_run.add_argument(
        "--suite", metavar="FILE", help="a suite file, or v1 for the older built-in test (default: LeBox-42)"
    )
    suite_run.add_argument("--out", required=True, metavar="DIR", help="folder for results.jsonl and the traces")
    suite_run.add_argument(
        "--episodes", type=int, metavar="N", help="episodes per task (default: the suite's own number)"
    )
    suite_run.add_argument("--level", action="append", metavar="ID", help="run this level only (repeatable)")
    suite_run.add_argument(
        "--wording",
        choices=["plain", "varied"],
        default="plain",
        help="plain sentences, or one of the alternatives per episode",
    )
    suite_run.add_argument(
        "--sim-play",
        choices=["solve", "mixed", "idle"],
        default="solve",
        help="what the simulated hand does (with --sim)",
    )
    suite_run.add_argument("--quiet", action="store_true", help="print only the summary")
    suite_run.set_defaults(run=_suite_run)
    suite_report = suite_commands.add_parser("report", help="print the summary of an earlier run")
    suite_report.add_argument("results", help="the run's folder, or its results.jsonl")
    suite_report.set_defaults(run=_suite_report)

    scoring = commands.add_parser(
        "score",
        help="score a recorded trace against a task",
        description="Score a recorded trace (JSON Lines, one board sample per line) against a task.",
    )
    scoring.add_argument("task", help="built-in task name or path to a task file")
    scoring.add_argument("trace", help="trace file")
    scoring.add_argument("--aborted", metavar="REASON", help="mark the episode as stopped from outside")
    scoring.add_argument("--json", action="store_true", help="print the result as JSON")
    scoring.set_defaults(run=_score)
    return parser


def main(argv: Sequence[str] | None = None, out: TextIO | None = None, hooks: Hooks | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.run(args, out or sys.stdout, hooks or Hooks())
    except UsageError as exc:
        print(exc, file=sys.stderr)
        return 2
    except (CalibrationError, BusError, MotionError, ModuleError, TaskError, TraceError, ScoreError, SuiteError) as exc:
        print(f"lebox: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        # Moves release torque on the way out (see motion.drive), so stopping here is safe.
        print("\nlebox: stopped. Torque is released.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        # The reader went away, e.g. 'lebox task list | head -3'. Not an error worth a traceback.
        try:
            os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        except (OSError, ValueError):
            pass
        return 0


if __name__ == "__main__":
    sys.exit(main())
