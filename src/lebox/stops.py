"""Calibration on the assembled box: finding each module's two hard stops.

One module at a time, the servo creeps to each end of its travel until it
stalls against the printed stop, lets go, and the resting position is read.
Three things keep the printed parts safe and the result trustworthy:

1. **As little torque as possible.** The routine starts at the lowest torque
   limit on its list and only moves up when the module did not get through
   its whole travel. The travel the design predicts is what tells a real stop
   from a tight spot: a short travel means "push a little harder", a long one
   means something is wrong and the routine stops.
2. **The same motion rules as every other move** (``motion.drive``): the
   stored torque cap is checked, the goal creeps, and a stall releases at once.
3. **The encoder is re-centred first.** A servo reads one turn, 0 to 4095, and
   cannot be driven across the point where the reading wraps round. Wherever
   the horn happened to be fitted, the routine stores an offset in the servo
   so that the middle of the travel reads half a turn.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from .bus import MAX_OFFSET, ServoBus
from .calibration import Calibration, CalibrationError, ModuleCalibration
from .modules import DEFAULT_MODULES, TICKS_PER_REV, ModuleSpec
from .motion import Clock, MotionError, MotionSettings, StallError, drive

HALF_TURN = (TICKS_PER_REV - 1) // 2
FULL_RANGE = (0, TICKS_PER_REV - 1)


class StopsError(CalibrationError):
    """The stops could not be found, or are not where the design puts them."""


@dataclass(frozen=True)
class StopSettings:
    torques: tuple[int, ...] = (50, 75, 100, 125, 150, 200)
    """Torque limits to try, lowest first, per mille of stall torque."""
    max_cap: int = 400
    """Refuse to drive a servo whose stored cap is above this."""
    speed_ticks_s: float = 400.0
    """How fast the module creeps towards a stop (400 counts/s is about 35 degrees/s)."""
    travel_tolerance: float = 0.05
    """How far the measured travel may be from the design travel."""
    overrun: float = 0.15
    """How far past where the design puts a stop the search goes before giving up."""
    min_motion_ticks: int = 20
    """Less movement than this between two stalls means the module did not move at all."""
    edge_ticks: int = 10
    """How close to the ends of the encoder's range a search may go."""
    settle_s: float = 0.3
    """Time for the module to come to rest after the servo lets go."""

    def __post_init__(self) -> None:
        if not self.torques or list(self.torques) != sorted(set(self.torques)) or self.torques[0] <= 0:
            raise StopsError("torques must be a rising list of torque limits above 0, per mille")
        if self.torques[-1] > self.max_cap:
            raise StopsError(
                f"the highest torque to try ({self.torques[-1]}) is above the allowed cap ({self.max_cap})"
            )

    def motion(self, torque: int) -> MotionSettings:
        return MotionSettings(
            torque=torque,
            max_cap=self.max_cap,
            speed_ticks_s=self.speed_ticks_s,
            timeout_s=TICKS_PER_REV / self.speed_ticks_s + 10.0,
        )


@dataclass(frozen=True)
class Attempt:
    """One try at one torque limit."""

    torque: int
    travel: int | None
    """Counts between the two places the module stalled; ``None`` if it did not get that far."""
    note: str


@dataclass(frozen=True)
class StopResult:
    module: str
    raw_down: int
    """Resting encoder reading at the stop reached by driving towards lower readings."""
    raw_up: int
    """Resting encoder reading at the other stop."""
    torque: int
    offset: int
    attempts: tuple[Attempt, ...] = field(default=())

    @property
    def travel(self) -> int:
        return self.raw_up - self.raw_down

    @property
    def middle(self) -> int:
        return round((self.raw_up + self.raw_down) / 2)


Report = Callable[[str], None]


def recentre(bus: ServoBus, servo_id: int, clock: Clock, settle_s: float = 0.05) -> int:
    """Store the encoder offset that makes the present position read half a turn. Returns the offset."""
    true_angle = (bus.read_position(servo_id) + bus.read_offset(servo_id)) % TICKS_PER_REV
    offset = max(-MAX_OFFSET, min(MAX_OFFSET, true_angle - HALF_TURN))
    bus.write_offset(servo_id, offset)
    clock.sleep(settle_s)
    now = bus.read_position(servo_id)
    if abs(now - HALF_TURN) > 16:
        raise StopsError(
            f"servo {servo_id} did not re-centre: after storing encoder offset {offset} it reads {now}, "
            f"not about {HALF_TURN}. Nothing was driven. Was the module moving, or does this servo treat "
            "the offset differently from what the driver assumes?"
        )
    return offset


def _seek(
    bus: ServoBus, servo_id: int, target: int, motion: MotionSettings, clock: Clock, settle_s: float
) -> tuple[int, bool]:
    """Creep towards ``target``. Returns the resting position and whether the servo stalled on the way."""
    try:
        return drive(bus, servo_id, target, motion, clock), False
    except StallError:
        clock.sleep(settle_s)
        return bus.read_position(servo_id), True


def _too_long(spec: ModuleSpec, travel: int, settings: StopSettings) -> StopsError:
    design = spec.expected_travel_ticks
    return StopsError(
        f"{spec.name}: travel is {travel} counts, design says {design:.0f} ({(travel - design) / design:+.0%}, "
        f"limit {settings.travel_tolerance:.0%}). A stop may be missing or have given way, or this servo "
        "belongs to another module. Torque is released."
    )


def _attempt(
    bus, spec: ModuleSpec, torque: int, settings: StopSettings, clock: Clock
) -> tuple[Attempt, StopResult | None]:
    servo_id = spec.servo_id
    design = spec.expected_travel_ticks
    motion = settings.motion(torque)
    lowest, highest = settings.edge_ticks, TICKS_PER_REV - 1 - settings.edge_ticks
    short_of = design * (1.0 - settings.travel_tolerance)

    # 1. Wherever the horn was fitted, find one stop: from a centred reading at least one is in reach.
    recentre(bus, servo_id, clock)
    down, stalled_down = _seek(bus, servo_id, lowest, motion, clock, settings.settle_s)
    up, stalled_up = _seek(bus, servo_id, highest, motion, clock, settings.settle_s)
    if stalled_down and stalled_up:
        if up - down < settings.min_motion_ticks:
            return Attempt(torque, None, "did not move"), None
        if up - down < short_of:
            return Attempt(torque, up - down, "stopped short"), None
        if up - down > design * (1.0 + settings.travel_tolerance):
            raise _too_long(spec, up - down, settings)
        middle = (up + down) / 2.0
    elif stalled_down:
        middle = down + design / 2.0
    elif stalled_up:
        middle = up - design / 2.0
    else:
        raise StopsError(
            f"{spec.name}: servo {servo_id} turned almost a whole turn without meeting a stop. "
            "Is it coupled to its module, and is this the right servo id?"
        )

    # 2. Put the middle of the travel on half a turn, so both stops are well inside the encoder's range.
    try:
        drive(bus, servo_id, round(min(highest, max(lowest, middle))), motion, clock)
    except StallError:
        return Attempt(torque, None, "stalled between the stops"), None
    offset = recentre(bus, servo_id, clock)

    # 3. Measure: creep to each stop from the middle and read where the module rests once released.
    reach = design / 2.0 + max(60.0, design * settings.overrun)
    down, stalled_down = _seek(bus, servo_id, max(lowest, round(HALF_TURN - reach)), motion, clock, settings.settle_s)
    up, stalled_up = _seek(bus, servo_id, min(highest, round(HALF_TURN + reach)), motion, clock, settings.settle_s)
    travel = up - down
    if not (stalled_down and stalled_up):
        # Either a tight spot was taken for a stop before, so the middle was misjudged, or a stop is missing.
        missing = (
            "either end"
            if not (stalled_down or stalled_up)
            else ("the low-reading end" if not stalled_down else "the high-reading end")
        )
        return Attempt(torque, travel, f"no stop at {missing}"), None
    deviation = (travel - design) / design
    if deviation < -settings.travel_tolerance:
        return Attempt(torque, travel, "stopped short"), None
    if deviation > settings.travel_tolerance:
        raise _too_long(spec, travel, settings)
    attempt = Attempt(torque, travel, "found both stops")
    return attempt, StopResult(spec.name, down, up, torque, offset)


def find_stops(
    bus: ServoBus,
    spec: ModuleSpec,
    settings: StopSettings = StopSettings(),
    clock: Clock | None = None,
    report: Report | None = None,
) -> StopResult:
    """Find the two hard stops of one module, with the lowest torque that covers the design travel.

    The module is left resting at the stop with the higher encoder reading,
    torque off. Raises ``StopsError`` if the stops are not where the design
    puts them at any torque on the list.
    """
    clock = clock or Clock()
    report = report or (lambda line: None)
    servo_id = spec.servo_id

    cap = bus.read_torque_cap(servo_id)
    if cap > settings.max_cap:
        raise StopsError(
            f"{spec.name}: servo {servo_id} has a stored torque cap of {cap / 10:g} %, above the allowed "
            f"{settings.max_cap / 10:g} %. Run 'lebox setup-motors' first."
        )
    torques = [torque for torque in settings.torques if torque <= cap]
    if not torques:
        raise StopsError(f"{spec.name}: every torque on the list is above the servo's stored cap of {cap / 10:g} %")
    bus.set_torque(servo_id, False)
    if bus.read_position_limits(servo_id) != FULL_RANGE:
        # Left over from another calibration tool; they would cut the travel short.
        bus.write_position_limits(servo_id, *FULL_RANGE)
        report("cleared stored position limits left by another tool")

    attempts: list[Attempt] = []
    for torque in torques:
        try:
            attempt, result = _attempt(bus, spec, torque, settings, clock)
        except MotionError as exc:
            raise StopsError(f"{spec.name}: {exc}") from exc
        attempts.append(attempt)
        if result is None:
            travelled = (
                "" if attempt.travel is None else f" after {attempt.travel} of {spec.expected_travel_ticks:.0f} counts"
            )
            report(f"{torque / 10:g} %: {attempt.note}{travelled}")
            continue
        report(
            f"{torque / 10:g} %: stops at {result.raw_down} and {result.raw_up}, travel {result.travel} counts "
            f"(design {spec.expected_travel_ticks:.0f})"
        )
        return StopResult(result.module, result.raw_down, result.raw_up, result.torque, result.offset, tuple(attempts))

    tried = "; ".join(
        f"{attempt.torque / 10:g} %: {attempt.note}" + ("" if attempt.travel is None else f" ({attempt.travel} counts)")
        for attempt in attempts
    )
    raise StopsError(
        f"{spec.name}: the stops are not where the design puts them ({spec.expected_travel_ticks:.0f} counts apart) "
        f"at any torque up to {torques[-1] / 10:g} %. Tried {tried}. Torque is released. With the power off, move the "
        "module by hand through its whole travel: if it is tight or blocked, free it; if a stop is missing or "
        "broken, fix it. Only then consider a higher --max-torque."
    )


def calibrate_board(
    bus: ServoBus,
    at_high_end: Callable[[ModuleSpec], bool],
    specs: Iterable[ModuleSpec] = DEFAULT_MODULES,
    board_id: str = "box",
    settings: StopSettings = StopSettings(),
    clock: Clock | None = None,
    report: Callable[[ModuleSpec, str], None] | None = None,
    keep: Calibration | None = None,
) -> Calibration:
    """Find the stops of every module in ``specs``, one after the other, and return the calibration.

    After a module's stops are found it rests at the stop with the higher
    encoder reading. ``at_high_end(spec)`` must then say whether that is the
    high end of the module's scale (II, OPEN, 4, 5): a person looks, or the
    design is trusted. The module is then parked mid-travel.

    ``keep`` carries over the modules that are not in ``specs``.
    """
    clock = clock or Clock()
    modules = dict(keep.modules) if keep is not None else {}
    for spec in specs:
        say = (lambda line, spec=spec: report(spec, line)) if report else None
        found = find_stops(bus, spec, settings, clock, say)
        high_is_up = at_high_end(spec)
        raw_lo, raw_hi = (found.raw_down, found.raw_up) if high_is_up else (found.raw_up, found.raw_down)
        modules[spec.name] = ModuleCalibration(raw_lo, raw_hi, offset=found.offset, torque=found.torque)
        try:
            drive(bus, spec.servo_id, found.middle, settings.motion(found.torque), clock)
        except MotionError as exc:
            raise StopsError(f"{spec.name}: stops found, but parking it mid-travel failed: {exc}") from exc
    return Calibration(board_id=board_id, modules=modules)
