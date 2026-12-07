"""The standard test: a fixed set of tasks, run many times, reported by level.

A suite is a file of tasks written in step codes and grouped into levels.
Two ship with LeBox. LeBox-42 (``v2``, the default) gives every task a
number, a start state for all four tiles and a board pose, and is run in
rounds: tasks 1 to 42 in order, then again. The LeBox Standard Test v1.0
(``v1``) draws its start states from a seed and repeats each task in turn.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from importlib import resources
from pathlib import Path
from typing import Any

import yaml

from .board import Board
from .codes import task_from_codes
from .episode import Episode, SimHand, run_episode
from .motion import Clock, MotionSettings, SimClock
from .scorer import Scorer
from .task import Task, TaskError
from .trace import save_trace


class SuiteError(ValueError):
    """The suite file is wrong."""


@dataclass(frozen=True)
class SuiteTask:
    level: str
    group: str
    code: str
    """The task as written in the suite file, in step codes."""
    task: Task
    id: int | None = None
    """The task's number in the suite, where the suite numbers its tasks."""
    pose: tuple[float, float, float] | None = None
    """The board pose the task is defined at: X and Y in mm, R in degrees. Needs the XY-R stage."""


@dataclass(frozen=True)
class Suite:
    name: str
    version: str
    episodes: int
    seed: int
    tasks: tuple[SuiteTask, ...]
    titles: Mapping[str, str]
    """Titles of the levels (``single``) and groups (``single/stops``)."""
    order: str = "tasks"
    """``tasks``: each task all its episodes in turn. ``rounds``: every task once, then again."""

    @property
    def levels(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.level for item in self.tasks))

    def groups(self, level: str) -> tuple[str, ...]:
        return tuple(dict.fromkeys(item.group for item in self.tasks if item.level == level))


BUILTIN_SUITES = {"v1": "standard_test_v1.yaml", "v2": "lebox42.yaml", "lebox42": "lebox42.yaml"}
DEFAULT_SUITE = "v2"


def load_suite(path: Path | str | None = None) -> Suite:
    """A suite from a file, or a built-in one by name (``v1``, ``v2``); with no path, LeBox-42."""
    if path is None or str(path) in BUILTIN_SUITES:
        name = BUILTIN_SUITES[DEFAULT_SUITE if path is None else str(path)]
        text = resources.files("lebox.library").joinpath(name).read_text(encoding="utf-8")
        where = "the built-in standard test"
    else:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise SuiteError(f"cannot read suite file {path}: {exc.strerror or exc}") from None
        where = str(path)
    try:
        data = yaml.safe_load(text)
        tasks: list[SuiteTask] = []
        titles: dict[str, str] = {}
        for level in data["levels"]:
            titles[level["id"]] = level.get("title", level["id"])
            for group in level["groups"]:
                titles[f"{level['id']}/{group['id']}"] = group.get("title", group["id"])
                for entry in group["tasks"]:
                    number, pose = None, None
                    code = entry
                    if isinstance(entry, Mapping):
                        code = entry["task"]
                        number = int(entry["id"]) if "id" in entry else None
                        if "pose" in entry:
                            pose = tuple(float(value) for value in entry["pose"])
                            if len(pose) != 3:
                                raise SuiteError(f"{where}: task '{code}': pose is [X, Y, R]")
                    try:
                        task = task_from_codes(str(code))
                    except TaskError as exc:
                        raise SuiteError(f"{where}: task '{code}' in {level['id']}/{group['id']}: {exc}") from None
                    tasks.append(SuiteTask(level["id"], group["id"], str(code), task, number, pose))
        if not tasks:
            raise SuiteError(f"{where}: the suite has no tasks")
        numbers = [item.id for item in tasks]
        if any(number is not None for number in numbers):
            if None in numbers or len(set(numbers)) != len(numbers):
                raise SuiteError(f"{where}: give every task its own id, or none")
            tasks.sort(key=lambda item: item.id)
        order = str(data.get("order", "tasks"))
        if order not in ("tasks", "rounds"):
            raise SuiteError(f"{where}: order is 'tasks' or 'rounds', not '{order}'")
        return Suite(
            name=str(data["name"]),
            version=str(data["version"]),
            episodes=int(data["episodes"]),
            seed=int(data["seed"]),
            tasks=tuple(tasks),
            titles=titles,
            order=order,
        )
    except (yaml.YAMLError, KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, SuiteError):
            raise
        raise SuiteError(f"{where} is not a valid suite: {exc!r}") from None


def episode_seed(suite_seed: int, code: str, episode: int) -> int:
    """The seed for one episode. It depends only on the suite seed, the task and the episode number."""
    digest = hashlib.sha256(f"{suite_seed}|{code}|{episode}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def episode_order(
    suite: Suite, episodes: int | None = None, levels: Iterable[str] | None = None
) -> list[tuple[SuiteTask, int]]:
    """Every (task, episode number) of a run, in the order the suite asks for."""
    wanted = set(levels) if levels else None
    count = episodes or suite.episodes
    chosen = [item for item in suite.tasks if wanted is None or item.level in wanted]
    if suite.order == "rounds":
        return [(item, number) for number in range(count) for item in chosen]
    return [(item, number) for item in chosen for number in range(count)]


def run_suite(
    suite: Suite,
    make_board: Callable[[], tuple[Board, Clock]],
    out_dir: Path | str,
    episodes: int | None = None,
    levels: Iterable[str] | None = None,
    varied_wording: bool = False,
    settings: MotionSettings = MotionSettings(),
    sim_play: str | None = None,
    sim_skill: float = 1.0,
    hz: float = 20.0,
    save_traces: bool = True,
    progress: Callable[[dict], None] | None = None,
) -> list[dict]:
    """Run the suite and write ``results.jsonl`` (one line per episode) into ``out_dir``.

    ``make_board`` is called once and gives the board and its clock. With
    ``sim_play`` set, a simulated hand plays the robot. Returns the records.
    Ctrl+C stops the run after the present episode, keeping what was done.
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    board, clock = make_board()
    records: list[dict] = []
    with board, (out / "results.jsonl").open("w", encoding="utf-8") as results:
        for item, number in episode_order(suite, episodes, levels):
            seed = episode_seed(suite.seed, item.code, number)
            rng = random.Random(seed)
            scorer = Scorer(item.task)
            hand = None
            episode_clock = clock
            if sim_play is not None:
                hand = SimHand(board, scorer, sim_play, skill=sim_skill, rng=random.Random(seed + 1))
                episode_clock = SimClock(board.bus, on_tick=hand)
            episode: Episode = run_episode(
                board,
                item.task,
                episode_clock,
                settings,
                rng,
                varied_wording=varied_wording,
                hz=hz,
                scorer=scorer,
                on_ready=(lambda start, instruction: hand.start(episode_clock.now())) if hand else None,  # noqa: B023
            )
            record = make_record(
                suite.name,
                suite.version,
                item.level,
                item.group,
                item.code,
                item.task,
                number,
                seed,
                varied_wording,
                episode.instruction,
                episode.start,
                episode.result,
                id=item.id,
                pose=item.pose,
            )
            if save_traces:
                trace = out / "traces" / trace_name(item.level, item.group, item.code, number)
                save_trace(trace, episode.samples)
                record["trace"] = str(trace.relative_to(out))
            results.write(json.dumps(record) + "\n")
            results.flush()
            records.append(record)
            if progress:
                progress(record)
            if episode.interrupted:
                break
    return records


def make_record(
    suite: str,
    version: str,
    level: str,
    group: str,
    code: str,
    task,
    number: int,
    seed: int,
    varied_wording: bool,
    instruction: str,
    start: Mapping[str, float],
    result,
    id: int | None = None,
    pose: tuple[float, float, float] | None = None,
) -> dict:
    """One line of ``results.jsonl``: what was asked, how it was worded, where it started and how it went.

    ``pose`` is the pose the suite defines for the task. It is written down, not carried out:
    this software does not drive the XY-R stage yet.
    """
    record = {
        "suite": suite,
        "version": version,
        "level": level,
        "group": group,
        "code": code,
        "task": task.name,
        "standard": task.signature,
        "episode": number,
        "seed": seed,
        "wording": "varied" if varied_wording else "plain",
        "instruction": instruction,
        "start": dict(start),
        "result": result.to_dict(),
    }
    if id is not None:
        record["id"] = id
    if pose is not None:
        record["pose"] = list(pose)
    return record


def trace_name(level: str, group: str, code: str, number: int) -> str:
    """File name of an episode's trace; tasks that differ only in their start state do not collide."""
    return "-".join(part for part in (level, group, _slug(code)) if part) + f"-{number:02d}.jsonl"


def _slug(code: str) -> str:
    """A task's codes as a file name: 'B0 > B100' becomes 'b0__b100'."""
    return code.lower().replace(" > ", "__").replace(" ", "_").replace("+", "-").replace(".", "p")


def load_results(path: Path | str) -> list[dict]:
    source = Path(path)
    if source.is_dir():
        source = source / "results.jsonl"
    try:
        lines = source.read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise SuiteError(f"cannot read results {source}: {exc.strerror or exc}") from None
    try:
        records = [json.loads(line) for line in lines if line.strip()]
    except json.JSONDecodeError as exc:
        raise SuiteError(f"{source} is not a results file: {exc}") from None
    if not records:
        raise SuiteError(f"{source} holds no results")
    return records


def longest_run(records: Iterable[Mapping[str, Any]]) -> int:
    """The longest run of successes in a row, in the order the episodes were run."""
    best = run = 0
    for record in records:
        run = run + 1 if record["result"]["success"] else 0
        best = max(best, run)
    return best


def wilson_interval(successes: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """The 95 % Wilson score interval for a success rate."""
    if total == 0:
        return (0.0, 1.0)
    rate = successes / total
    centre = (rate + z * z / (2 * total)) / (1 + z * z / total)
    half = z * math.sqrt(rate * (1 - rate) / total + z * z / (4 * total * total)) / (1 + z * z / total)
    return (max(0.0, centre - half), min(1.0, centre + half))


@dataclass(frozen=True)
class Row:
    level: str
    group: str
    """A group id, or ``all`` for the whole level."""
    tasks: int
    episodes: int
    successes: int
    low: float
    high: float
    steps_done: float
    steps_total: float
    outcomes: Mapping[str, int]

    @property
    def rate(self) -> float:
        return self.successes / self.episodes if self.episodes else 0.0


def summarise(records: Iterable[Mapping[str, Any]]) -> list[Row]:
    """Success rates by level and group, in the order the levels were run."""
    records = list(records)
    rows: list[Row] = []

    def row(level: str, group: str, chosen: list) -> Row:
        results = [record["result"] for record in chosen]
        successes = sum(1 for result in results if result["success"])
        low, high = wilson_interval(successes, len(results))
        return Row(
            level=level,
            group=group,
            tasks=len({record["code"] for record in chosen}),
            episodes=len(results),
            successes=successes,
            low=low,
            high=high,
            steps_done=sum(result["steps_completed"] for result in results) / len(results),
            steps_total=sum(result["steps_total"] for result in results) / len(results),
            outcomes=dict(Counter(result["outcome"] for result in results)),
        )

    for level in dict.fromkeys(record["level"] for record in records):
        in_level = [record for record in records if record["level"] == level]
        groups = list(dict.fromkeys(record["group"] for record in in_level))
        if len(groups) > 1:
            for group in groups:
                rows.append(row(level, group, [record for record in in_level if record["group"] == group]))
        rows.append(row(level, "all", in_level))
    return rows
