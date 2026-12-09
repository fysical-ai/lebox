"""A LeBox session for a control loop that belongs to someone else.

``run_episode`` and ``run_suite`` own their loop, which is right for a hand
or the simulator. A robot stack such as LeRobot has its own loop: it reads
cameras, runs the policy and sends actions at its own pace. ``BoxSession``
gives such a loop the three things LeBox does around an episode, without
taking the loop over:

    planned = session.begin()   # the box puts the start state in place and lets go
    session.go()                # from now on the encoders are scored
    ... the robot acts; the loop looks at session.done ...
    record = session.end()      # outcome saved to results.jsonl, trace saved

The box is read on its own thread, at its own rate, so a slow serial adapter
never holds up the robot's loop. Results are written in the same format as
``lebox suite run``, so ``lebox suite report`` reads them.
"""

from __future__ import annotations

import json
import random
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .board import Board
from .bus import BusError, SimBus
from .calibration import Calibration, CalibrationError, default_path
from .modules import DEFAULT_MODULES, ModuleSpec
from .motion import Clock, MotionSettings, SimClock
from .scorer import Result, Scorer, score
from .suite import Suite, SuiteError, episode_order, episode_seed, load_results, load_suite, make_record, trace_name
from .task import Task, find_task
from .trace import Sample, save_trace


class SessionError(Exception):
    """The session was used out of order, or its plan or output folder is not usable."""


@dataclass(frozen=True)
class Planned:
    """One episode that is going to be run."""

    task: Task
    code: str
    """What the task was asked for by: its step codes, or its name."""
    number: int
    """Which repeat of this task this is, from 0."""
    seed: int
    level: str = ""
    group: str = ""
    suite: str = ""
    version: str = ""
    id: int | None = None
    pose: tuple[float, float, float] | None = None


def plan_suite(suite: Suite, episodes: int | None = None, levels: Iterable[str] | None = None) -> list[Planned]:
    """Every episode of a suite, in its order: each task in turn, or in rounds if the suite says so."""
    wanted = set(levels) if levels else None
    unknown = (wanted or set()) - set(suite.levels)
    if unknown:
        raise SessionError(f"no level {', '.join(sorted(unknown))} in {suite.name}; it has {', '.join(suite.levels)}")
    return [
        Planned(
            item.task,
            item.code,
            number,
            episode_seed(suite.seed, item.code, number),
            item.level,
            item.group,
            suite.name,
            suite.version,
            item.id,
            item.pose,
        )
        for item, number in episode_order(suite, episodes, levels)
    ]


def plan_task(task: Task, episodes: int = 1, seed: int = 0, code: str | None = None) -> list[Planned]:
    """One task, ``episodes`` times."""
    code = code or task.name
    return [Planned(task, code, number, episode_seed(seed, code, number)) for number in range(episodes)]


WORDINGS = {"plain": "", "varied": "all", "train": "train", "held_out": "held_out"}
"""How an episode's instruction is chosen: ``plain`` is the plain sentence every time; ``varied``
picks among all the alternative wordings; ``train`` picks among all but the last alternative, and
``held_out`` gives that last one, so a policy can be tested on a wording it was never trained on."""

MOVE_SETS = ("all", "mid_to_end", "end_to_end", "end_to_mid", "first_round")
"""Which single moves to plan. ``all``: every move between two standard states of one tile.
``mid_to_end``: from the middle state to each end, the easiest to do by hand because every move
finishes against a stop. ``end_to_end``: from one end to the other. ``end_to_mid``: from each end
to the middle state, the hardest, because the move has to stop on a mark. ``first_round``: the
``mid_to_end`` moves with the whole board set to ``FIRST_ROUND_START`` before every episode, so
that all eight episodes begin from the same scene and only the instruction tells them apart."""

FIRST_ROUND_START = "A0 B50 C2 D2.5"
"""Where every tile starts in the ``first_round`` moves: each at the middle of its travel, except
the slider at 2.5. No LeBox-42 task starts with the plunger half way or the slider at 2.5, so no
``first_round`` episode is a copy of a test task."""


def move_codes(which: str = "all", specs: Iterable[ModuleSpec] = DEFAULT_MODULES) -> list[str]:
    """The step-code lines of a set of single moves, tile by tile: ``"D3 > D1"`` and so on."""
    if which not in MOVE_SETS:
        raise SessionError(f"moves must be one of {', '.join(MOVE_SETS)}; got '{which}'")
    codes = []
    for spec in specs:
        if not spec.letter:
            continue
        # The standard states in the order they lie along the travel.
        states = sorted(spec.standard_codes, key=spec.value_for_code)
        names = [f"{spec.letter}{number:g}" for number in states]
        low, high = names[0], names[-1]
        centre = (spec.value_for_code(states[0]) + spec.value_for_code(states[-1])) / 2
        middle = min(names[1:-1], key=lambda name: abs(spec.value_for_code(float(name[1:])) - centre), default=None)
        if which == "all":
            codes += [f"{start} > {goal}" for start in names for goal in names if start != goal]
        elif which == "end_to_end":
            codes += [f"{low} > {high}", f"{high} > {low}"]
        elif which == "first_round":
            codes += [f"{FIRST_ROUND_START} > {low}", f"{FIRST_ROUND_START} > {high}"]
        elif middle is not None and which == "mid_to_end":
            codes += [f"{middle} > {low}", f"{middle} > {high}"]
        elif middle is not None:
            codes += [f"{low} > {middle}", f"{high} > {middle}"]
    return codes


def plan_moves(
    repeats: int = 1, seed: int = 0, specs: Iterable[ModuleSpec] = DEFAULT_MODULES, which: str = "all"
) -> list[Planned]:
    """A set of single moves (see ``MOVE_SETS``), each ``repeats`` times, shuffled round by round.

    Every round holds each move once, in its own shuffled order, so a plan
    cut short still covers the moves evenly. The moves are the building
    blocks of the standard test's longer tasks, so they make a training set:
    demonstrate each move, then test on sequences.
    """
    from .codes import task_from_codes

    rng = random.Random(seed)
    planned = []
    for number in range(repeats):
        one_round = [
            # The group is the tile the move acts on: the letter of the step, not of the start state.
            Planned(
                task_from_codes(code),
                code,
                number,
                episode_seed(seed, code, number),
                "moves",
                code.rpartition(">")[2].strip()[0],
            )
            for code in move_codes(which, specs)
        ]
        rng.shuffle(one_round)
        planned += one_round
    return planned


@dataclass(frozen=True)
class Snapshot:
    """The latest reading of the box during an episode."""

    t: float
    values: Mapping[str, float]
    step: int
    """Index of the step the robot is on."""
    done: bool


class BoxSession:
    def __init__(
        self,
        board: Board,
        plan: Iterable[Planned],
        out_dir: Path | str,
        clock: Clock | None = None,
        settings: MotionSettings = MotionSettings(),
        varied_wording: bool = False,
        wording: str | None = None,
        save_traces: bool = True,
        resume: bool = False,
        hz: float = 30.0,
        score_clock: Clock | None = None,
    ):
        self.board = board
        self.out = Path(out_dir)
        self._clock = clock or Clock()
        # Resets run on ``clock``; episodes are timed on ``score_clock``. They differ only for a
        # simulated box inside a real robot loop: its servos move in simulated time, the robot in real time.
        self._score_clock = score_clock or self._clock
        self._settings = settings
        self._wording = wording or ("varied" if varied_wording else "plain")
        if self._wording not in WORDINGS:
            raise SessionError(f"wording must be one of {', '.join(WORDINGS)}; got '{self._wording}'")
        self._save_traces = save_traces
        self._hz = hz
        self.records: list[dict] = []

        results = self.out / "results.jsonl"
        done: set[tuple[str, int]] = set()
        if results.exists() and results.stat().st_size:
            if not resume:
                raise SessionError(
                    f"{results} already holds results. Choose another folder, or resume to carry on from it."
                )
            try:
                self.records = load_results(results)
            except SuiteError as exc:
                raise SessionError(str(exc)) from None
            done = {(record["code"], record["episode"]) for record in self.records}
        self._plan = [planned for planned in plan if (planned.code, planned.number) not in done]
        self.skipped = len(done)
        self.out.mkdir(parents=True, exist_ok=True)
        self._results = results.open("a", encoding="utf-8")

        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._failure: Exception | None = None
        self._planned: Planned | None = None
        self._scorer: Scorer | None = None
        self._samples: list[Sample] = []
        self._origin: float | None = None
        self._snapshot: Snapshot | None = None
        self.instruction = ""
        self.start: dict[str, float] = {}

    # What is left, and what is running

    @property
    def remaining(self) -> int:
        """Episodes still to run, not counting the one in progress."""
        return len(self._plan)

    @property
    def current(self) -> Planned | None:
        return self._planned

    @property
    def done(self) -> bool:
        """Whether the episode in progress has ended (solved, failed for good, or out of time)."""
        with self._lock:
            return self._snapshot is not None and self._snapshot.done

    @property
    def snapshot(self) -> Snapshot | None:
        """The latest reading; ``None`` before the first one of this episode."""
        with self._lock:
            return self._snapshot

    # One episode

    def begin(self) -> Planned | None:
        """Put the start state of the next planned episode in place and release the box.

        Blocks while the modules move. Nothing must be touching the modules.
        Returns the planned episode, or ``None`` when the plan is finished.
        Raises ``MotionError`` if the reset fails; the episode then stays at
        the head of the plan, so ``skip`` can record it as aborted.
        """
        if self._planned is not None:
            raise SessionError("the previous episode has not been ended")
        if not self._plan:
            return None
        planned = self._plan[0]
        rng = random.Random(planned.seed)
        start = planned.task.sample_start(rng)
        if self._wording == "plain":
            instruction = planned.task.instruction
        else:
            instruction = planned.task.sample_instruction(rng, WORDINGS[self._wording])
        self.board.reset(start, self._settings, self._clock)
        self._plan.pop(0)
        self._planned, self.start, self.instruction = planned, start, instruction
        self._scorer = Scorer(planned.task)
        self._samples, self._origin, self._snapshot, self._failure = [], None, None, None
        return planned

    def go(self, threaded: bool = True) -> None:
        """Start scoring. With ``threaded`` the box is read in the background; otherwise call ``sample`` yourself."""
        if self._planned is None:
            raise SessionError("begin() an episode before go()")
        if self._origin is not None:
            raise SessionError("this episode is already being scored")
        self._origin = self._score_clock.now()
        self.sample()
        if threaded:
            self._stop.clear()
            self._thread = threading.Thread(target=self._watch, name="lebox-sampler", daemon=True)
            self._thread.start()

    def sample(self) -> bool:
        """Read the box once and score the reading. Returns whether the episode has ended."""
        if self._scorer is None or self._origin is None:
            raise SessionError("go() before sample()")
        t = self._score_clock.now() - self._origin
        values = self.board.values()
        with self._lock:
            if self._snapshot is not None and self._snapshot.done:
                return True
            self._samples.append(Sample(round(t, 4), values))
            done = self._scorer.update(t, values)
            self._snapshot = Snapshot(t, dict(values), self._scorer.current_step, done)
        return done

    def _watch(self) -> None:
        period = 1.0 / self._hz
        misses = 0
        while not self._stop.is_set():
            try:
                if self.sample():
                    return
                misses = 0
            except BusError as exc:
                misses += 1
                if misses >= 5:  # the box has gone quiet: end the episode rather than score nothing
                    self._failure = exc
                    with self._lock:
                        last = self._snapshot
                        self._snapshot = Snapshot(
                            last.t if last else 0.0, last.values if last else {}, last.step if last else 0, True
                        )
                    return
            self._stop.wait(period)

    def _halt(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def result(self) -> Result:
        """How the episode in progress stands, without ending it on file. Stops the background reading."""
        if self._planned is None or self._scorer is None:
            raise SessionError("there is no episode in progress")
        self._halt()
        with self._lock:
            return self._scorer.result()

    def end(self, abort_reason: str | None = None, extra: Mapping | None = None) -> dict:
        """End the episode: stop reading, score it, save the record and the trace, and return the record.

        ``abort_reason`` marks the episode as stopped from outside. ``extra``
        is added to the record as given (which policy, which dataset episode).
        """
        if self._planned is None or self._scorer is None:
            raise SessionError("there is no episode to end")
        self._halt()
        if self._origin is None:
            self._origin = self._score_clock.now()
            self.sample()
        if self._failure is not None and abort_reason is None:
            abort_reason = f"lost contact with the box: {self._failure}"
        with self._lock:
            if abort_reason is not None:
                self._scorer.abort(abort_reason)
            result = self._scorer.result()
            samples = tuple(self._samples)
        return self._write(self._planned, result, samples, extra)

    def skip(self, reason: str, extra: Mapping | None = None) -> dict:
        """Record the next planned episode as aborted without running it (its reset failed, say)."""
        if self._planned is not None:
            raise SessionError("end the episode in progress first")
        if not self._plan:
            raise SessionError("nothing left to skip")
        planned = self._plan.pop(0)
        self.start, self.instruction = {}, planned.task.instruction
        try:
            self.board.passive()
            samples = (Sample(0.0, self.board.values()),)
        except BusError:
            samples = (Sample(0.0, {spec.name: sum(spec.work) / 2 for spec in planned.task.specs.values()}),)
        self._planned = planned
        return self._write(planned, score(planned.task, samples, abort_reason=reason), samples, extra)

    def discard(self) -> None:
        """Forget the episode in progress; ``begin`` will run the same one again."""
        if self._planned is None:
            raise SessionError("there is no episode to discard")
        self._halt()
        self._plan.insert(0, self._planned)
        self._planned = self._scorer = None

    def _write(self, planned: Planned, result: Result, samples: tuple[Sample, ...], extra: Mapping | None) -> dict:
        record = make_record(
            planned.suite,
            planned.version,
            planned.level,
            planned.group,
            planned.code,
            planned.task,
            planned.number,
            planned.seed,
            self._wording != "plain",
            self.instruction,
            self.start,
            result,
            id=planned.id,
            pose=planned.pose,
        )
        record["wording"] = self._wording
        if self._save_traces:
            trace = self.out / "traces" / trace_name(planned.level, planned.group, planned.code, planned.number)
            save_trace(trace, samples)
            record["trace"] = str(trace.relative_to(self.out))
        if extra:
            record.update(extra)
        self._results.write(json.dumps(record) + "\n")
        self._results.flush()
        self.records.append(record)
        self._planned = self._scorer = None
        return record

    def close(self) -> None:
        """Stop reading, leave the box passive and release the port."""
        self._halt()
        self._results.close()
        try:
            self.board.passive()
        except BusError:
            pass
        self.board.close()

    def __enter__(self) -> BoxSession:
        return self

    def __exit__(self, *exc) -> None:
        self.close()


@dataclass
class BoxOptions:
    """What a robot stack needs to be told to run LeBox episodes. Every field can be a command-line flag."""

    port: str | None = None
    """Serial port of the LeBox servo adapter (not the arm's)."""
    sim: bool = False
    """Use the simulated box: a dry run of the whole pipeline with no box connected."""
    board_id: str = "box"
    calibration: str | None = None
    """Calibration file, instead of the one saved for ``board_id``."""
    out: str = "runs/lebox"
    """Folder for results.jsonl and the traces."""
    resume_results: bool = False
    """Carry on from the results already in ``out``, skipping the episodes done."""
    task: str | None = None
    """Run one task instead of the standard test: a built-in name, a task file, or step codes."""
    moves: str | None = None
    """Run single moves instead of the standard test: ``all`` (every move between two standard
    states of one tile, 52), ``mid_to_end`` (from the middle to each end, 8), ``end_to_end`` (8)
    or ``end_to_mid`` (8)."""
    suite: str | None = None
    """A suite file, instead of the built-in standard test."""
    levels: list[str] = field(default_factory=list)
    """Run only these levels of the suite."""
    episodes: int | None = None
    """Episodes per task (default: the suite's own number, or 1)."""
    wording: str = "plain"
    """``plain`` gives every episode the plain sentence; ``varied`` picks among the alternatives;
    ``train`` picks among all but the last alternative and ``held_out`` gives that last one."""
    limit: int | None = None
    """Stop after this many episodes of the plan: a short test batch."""
    torque: int = 150
    """Torque limit for resets, per mille."""
    seed: int = 0
    """Seed for a single task or the moves; a suite carries its own."""

    def plan(self) -> list[Planned]:
        if self.wording not in WORDINGS:
            raise SessionError(f"wording must be one of {', '.join(WORDINGS)}; got '{self.wording}'")
        if sum([self.task is not None, self.moves is not None, self.suite is not None]) > 1:
            raise SessionError("give one of task, moves or suite")
        if self.limit is not None and self.limit < 1:
            raise SessionError("limit must be at least 1")
        if self.task is not None:
            plan = plan_task(find_task(self.task), self.episodes or 1, self.seed, self.task)
        elif self.moves is not None:
            plan = plan_moves(self.episodes or 1, self.seed, which=self.moves)
        else:
            plan = plan_suite(load_suite(self.suite), self.episodes, self.levels or None)
        return plan[: self.limit]

    def open(self) -> BoxSession:
        """Open the box (or the simulated one) and return a session over the planned episodes."""
        plan = self.plan()
        settings = MotionSettings(torque=self.torque)
        if self.sim:
            calibration = Calibration.load(self.calibration) if self.calibration else Calibration.from_design()
            bus = SimBus.for_board(calibration)
            for spec in DEFAULT_MODULES:
                bus.write_torque_cap(spec.servo_id, 300)
            bus.power_cycle()
            clock: Clock = SimClock(bus)
            score_clock: Clock | None = Clock()
        else:
            if not self.port:
                raise SessionError("give the serial port of the LeBox servo adapter (port), or sim=true for a dry run")
            path = Path(self.calibration) if self.calibration else default_path(self.board_id)
            if not path.is_file():
                raise CalibrationError(f"no calibration at {path}. Run 'lebox calibrate --port {self.port}' first.")
            calibration = Calibration.load(path)
            missing = [spec.name for spec in DEFAULT_MODULES if spec.name not in calibration.modules]
            if missing or calibration.bench:
                raise CalibrationError(
                    f"the calibration at {path} is not for a whole assembled box. Run 'lebox calibrate --port {self.port}'."
                )
            from .feetech import FeetechBus

            bus = FeetechBus(self.port)
            stale = calibration.stale_offsets(bus)
            if stale:
                bus.close()
                raise CalibrationError(
                    "the calibration no longer fits the servos: " + "; ".join(stale) + ". Run 'lebox calibrate' again."
                )
            clock, score_clock = Clock(), None
        return BoxSession(
            Board(bus, calibration),
            plan,
            self.out,
            clock,
            settings,
            wording=self.wording,
            resume=self.resume_results,
            score_clock=score_clock,
        )
