"""LeBox: a self-resetting, self-scoring test bench for robot manipulation policies."""

from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _version

from .board import Board, MoveResult, Reading
from .bus import BusError, ServoBus, ServoStatus, SimBus
from .calibration import Calibration, CalibrationError, ModuleCalibration
from .codes import codes_for, task_from_codes
from .episode import Episode, run_episode
from .modules import DEFAULT_MODULES, Marking, ModuleError, ModuleSpec
from .motion import Clock, MotionError, MotionSettings, SimClock, StallError, drive
from .rig import Rig, RigError, load_rig
from .scorer import OUTCOMES, Result, ScoreError, Scorer, score
from .session import (
    MOVE_SETS,
    BoxOptions,
    BoxSession,
    Planned,
    SessionError,
    move_codes,
    plan_moves,
    plan_suite,
    plan_task,
)
from .stops import StopResult, StopsError, StopSettings, calibrate_board, find_stops
from .suite import Suite, load_suite, run_suite, summarise
from .task import Goal, Task, TaskError, builtin_names, find_task, load_builtin
from .trace import Sample, TraceError, load_trace, save_trace

try:
    __version__ = _version("lebox")
except PackageNotFoundError:  # running from a source tree that was not installed
    __version__ = "0.0.0+unknown"

__all__ = [
    "DEFAULT_MODULES",
    "MOVE_SETS",
    "OUTCOMES",
    "Board",
    "BoxOptions",
    "BoxSession",
    "BusError",
    "Calibration",
    "CalibrationError",
    "Clock",
    "Episode",
    "Goal",
    "Marking",
    "ModuleCalibration",
    "ModuleError",
    "ModuleSpec",
    "MotionError",
    "MotionSettings",
    "MoveResult",
    "Planned",
    "Reading",
    "Result",
    "Rig",
    "RigError",
    "Sample",
    "ScoreError",
    "Scorer",
    "ServoBus",
    "ServoStatus",
    "SessionError",
    "SimBus",
    "SimClock",
    "StallError",
    "StopResult",
    "StopSettings",
    "StopsError",
    "Suite",
    "Task",
    "TaskError",
    "TraceError",
    "__version__",
    "builtin_names",
    "calibrate_board",
    "codes_for",
    "drive",
    "find_stops",
    "find_task",
    "load_builtin",
    "load_rig",
    "load_suite",
    "load_trace",
    "move_codes",
    "plan_moves",
    "plan_suite",
    "plan_task",
    "run_episode",
    "run_suite",
    "save_trace",
    "score",
    "summarise",
    "task_from_codes",
]
