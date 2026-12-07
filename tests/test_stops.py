"""Finding the hard stops: on simulated modules fitted at any angle, and through the real driver."""

import io

import pytest
from fake_serial import FakeSerial

from lebox import (
    Board,
    Calibration,
    SimBus,
    SimClock,
    StopsError,
    StopSettings,
    calibrate_board,
    find_stops,
)
from lebox.bus import BusError, SimServo
from lebox.cli import Hooks, main
from lebox.feetech import FeetechBus
from lebox.modules import DEFAULT_MODULES, DIAL, PLUNGER, SLIDER, SWITCH
from lebox.stops import HALF_TURN, recentre

CAP = 300


def module(spec, low_stop=1500.0, at=0.5, **kwargs):
    """One simulated module: its low stop at ``low_stop`` on the unwrapped scale, resting at fraction ``at`` of its travel."""
    travel = spec.expected_travel_ticks
    servo = SimServo(
        position=low_stop + at * travel,
        stop_a=low_stop,
        stop_b=low_stop + travel,
        torque_cap=CAP,
        torque_limit=CAP,
        **kwargs,
    )
    bus = SimBus({spec.servo_id: servo})
    return bus, servo, SimClock(bus)


class Watch:
    """Wraps a bus and notes the torque limits and torque switches it is given."""

    def __init__(self, bus):
        self._bus = bus
        self.limits = []
        self.enabled = 0

    def __getattr__(self, name):
        return getattr(self._bus, name)

    def write_torque_limit(self, servo_id, permille):
        self.limits.append(permille)
        self._bus.write_torque_limit(servo_id, permille)

    def set_torque(self, servo_id, enabled):
        self.enabled += bool(enabled)
        self._bus.set_torque(servo_id, enabled)


@pytest.mark.parametrize("spec", DEFAULT_MODULES, ids=lambda spec: spec.name)
@pytest.mark.parametrize("low_stop", [1500.0, 3900.0, 150.0, -900.0])  # wherever the horn happened to be fitted
@pytest.mark.parametrize("at", [0.0, 0.5, 1.0])  # resting on a stop or mid-travel
def test_stops_are_found_wherever_the_horn_was_fitted(spec, low_stop, at):
    bus, servo, clock = module(spec, low_stop, at)
    result = find_stops(bus, spec, clock=clock)
    assert result.travel == pytest.approx(spec.expected_travel_ticks, abs=3)
    # The travel is centred on the encoder, so neither stop is near the point where the reading wraps.
    assert result.middle == pytest.approx(HALF_TURN, abs=3)
    assert not bus.torque_enabled(spec.servo_id)
    assert servo.position == pytest.approx(servo.stop_b, abs=2)  # left resting at the high-reading stop
    assert result.offset == bus.read_offset(spec.servo_id)


def test_the_lowest_torque_that_moves_the_module_is_used():
    bus, servo, clock = module(SLIDER, min_moving_torque=110)
    watch = Watch(bus)
    lines = []
    result = find_stops(watch, SLIDER, clock=clock, report=lines.append)
    assert result.torque == 125 and max(watch.limits) == 125
    assert [attempt.note for attempt in result.attempts] == ["did not move"] * 3 + ["found both stops"]
    assert lines[0] == "5 %: did not move" and lines[-1].startswith("12.5 %: stops at ")


def test_a_tight_spot_is_not_taken_for_a_stop():
    bus, servo, clock = module(DIAL, at=0.2)
    middle = (servo.stop_a + servo.stop_b) / 2
    servo.tight = (middle - 40, middle + 40, 140)
    result = find_stops(bus, DIAL, clock=clock)
    assert result.torque == 150 and result.travel == pytest.approx(DIAL.expected_travel_ticks, abs=3)
    assert [attempt.note for attempt in result.attempts[:-1]] == [
        "did not move",
        "stopped short",
        "stopped short",
        "stopped short",
    ]
    assert all(attempt.travel < 0.5 * DIAL.expected_travel_ticks for attempt in result.attempts[1:-1])


def test_a_tight_spot_next_to_the_encoder_wrap_still_only_costs_a_higher_torque():
    # Going down the module sticks at a tight spot; going up it runs out of encoder before it meets the stop.
    bus, servo, clock = module(DIAL, low_stop=3900.0, at=0.3)
    servo.tight = (servo.position - 300, servo.position - 200, 120)
    result = find_stops(bus, DIAL, clock=clock)
    assert result.torque == 125 and result.travel == pytest.approx(DIAL.expected_travel_ticks, abs=3)


def test_a_blocked_module_is_reported_and_released():
    bus, servo, clock = module(SWITCH)
    bus.hold(SWITCH.servo_id)
    watch = Watch(bus)
    with pytest.raises(StopsError) as error:
        find_stops(watch, SWITCH, clock=clock)
    message = str(error.value)
    assert "switch: the stops are not where the design puts them" in message and "20 %: did not move" in message
    assert "by hand" in message and max(watch.limits) == 200
    assert not bus.torque_enabled(SWITCH.servo_id)


def test_a_travel_longer_than_the_design_stops_the_search_at_once():
    bus, servo, clock = module(SLIDER)
    servo.stop_b += 0.1 * SLIDER.expected_travel_ticks  # a stop has given way
    watch = Watch(bus)
    with pytest.raises(StopsError, match=r"slider: travel is 80\d counts, design says 735 \(\+10%"):
        find_stops(watch, SLIDER, clock=clock)
    assert max(watch.limits) == 75  # found at the first torque that moves it; nothing pushed harder
    assert not bus.torque_enabled(SLIDER.servo_id)


def test_a_missing_stop_is_reported():
    bus, servo, clock = module(PLUNGER)
    servo.stop_b += 600  # nothing where the design has the pulled-out stop
    with pytest.raises(StopsError, match=r"plunger: travel is 97\d counts, design says 378"):
        find_stops(bus, PLUNGER, clock=clock)
    assert not bus.torque_enabled(PLUNGER.servo_id)


def test_a_servo_that_is_not_coupled_to_anything_is_reported():
    servo = SimServo(position=1000.0, stop_a=-1e6, stop_b=1e6, torque_cap=CAP, torque_limit=CAP)
    bus = SimBus({SLIDER.servo_id: servo})
    with pytest.raises(StopsError, match="turned almost a whole turn without meeting a stop"):
        find_stops(bus, SLIDER, clock=SimClock(bus))


def test_nothing_is_touched_on_a_servo_without_a_stored_cap():
    bus, servo, clock = module(SLIDER, low_stop=3900.0)
    servo.torque_cap = 1000
    watch = Watch(bus)
    with pytest.raises(StopsError, match="Run 'lebox setup-motors' first"):
        find_stops(watch, SLIDER, clock=clock)
    assert watch.enabled == 0 and servo.offset == 0


def test_the_torque_list_stops_at_the_stored_cap():
    bus, servo, clock = module(SLIDER, min_moving_torque=500)
    servo.torque_cap = 120
    watch = Watch(bus)
    with pytest.raises(StopsError, match="at any torque up to 10 %"):
        find_stops(watch, SLIDER, clock=clock)
    assert max(watch.limits) == 100


def test_position_limits_left_by_another_tool_are_cleared():
    bus, servo, clock = module(DIAL)
    servo.position_limits = (1200, 2900)  # they would stop the valve short at both ends
    lines = []
    result = find_stops(bus, DIAL, clock=clock, report=lines.append)
    assert servo.position_limits == (0, 4095) and "cleared stored position limits" in lines[0]
    assert result.travel == pytest.approx(DIAL.expected_travel_ticks, abs=3)


def test_unsafe_settings_are_rejected():
    with pytest.raises(StopsError):
        StopSettings(torques=(100, 50))
    with pytest.raises(StopsError):
        StopSettings(torques=(100, 500))
    with pytest.raises(StopsError):
        StopSettings(torques=())


def board_of_modules(low_stops, at=0.3):
    servos = {}
    for spec, low_stop in zip(DEFAULT_MODULES, low_stops):
        travel = spec.expected_travel_ticks
        servos[spec.servo_id] = SimServo(
            position=low_stop + at * travel, stop_a=low_stop, stop_b=low_stop + travel, torque_cap=CAP, torque_limit=CAP
        )
    bus = SimBus(servos)
    return bus, servos, SimClock(bus)


def test_a_whole_board_is_calibrated_and_then_reads_true():
    bus, servos, clock = board_of_modules([3900.0, 150.0, 2000.0, -500.0])
    # The switch and the plunger are built so that their scale runs against the encoder.
    high_at_up = {"switch": False, "dial": True, "plunger": False, "slider": True}
    asked = []

    def at_high_end(spec):
        asked.append(spec.name)
        assert servos[spec.servo_id].position == pytest.approx(servos[spec.servo_id].stop_b, abs=2)
        return high_at_up[spec.name]

    calibration = calibrate_board(bus, at_high_end, clock=clock)
    assert asked == ["switch", "dial", "plunger", "slider"]
    assert not calibration.bench and not calibration.nominal and calibration.problems() == []
    assert calibration.modules["switch"].raw_lo > calibration.modules["switch"].raw_hi
    assert calibration.modules["dial"].raw_lo < calibration.modules["dial"].raw_hi
    assert calibration.modules["dial"].torque == 75 and calibration.stale_offsets(bus) == []

    board = Board(bus, calibration)
    for spec in DEFAULT_MODULES:
        servo = servos[spec.servo_id]
        assert not bus.torque_enabled(spec.servo_id)
        # Parked mid-travel, which reads as the middle of the scale.
        assert board.values()[spec.name] == pytest.approx(
            sum(spec.stops) / 2, abs=(spec.stops[1] - spec.stops[0]) * 0.01
        )
        # Put by hand on the stop at the higher encoder reading, it reads as the end the person named.
        bus.place(spec.servo_id, servo.stop_b)
        expected = spec.stops[1] if high_at_up[spec.name] else spec.stops[0]
        assert board.values()[spec.name] == pytest.approx(expected, abs=(spec.stops[1] - spec.stops[0]) * 0.01)
    # And the board can be driven with it, also on the modules whose scale runs backwards.
    board.move({"switch": "II", "plunger": 0, "dial": 25}, clock=clock)
    assert board.values()["switch"] == pytest.approx(40, abs=1) and board.values()["dial"] == pytest.approx(25, abs=1)


def test_calibration_keeps_offset_and_torque_through_a_save(tmp_path):
    bus, servos, clock = board_of_modules([3900.0, 150.0, 2000.0, -500.0])
    calibration = calibrate_board(bus, lambda spec: True, board_id="box", clock=clock)
    loaded = Calibration.load(calibration.save(tmp_path / "box.json"))
    assert loaded.modules == calibration.modules and loaded.modules["slider"].offset == servos[4].offset
    # Design-value and bench calibrations carry no offset, and their files do not change.
    assert "offset" not in Calibration.from_design().to_dict()["modules"]["slider"]
    assert Calibration.from_design().stale_offsets(bus) == []


def test_a_servo_re_zeroed_since_calibration_is_noticed():
    bus, servos, clock = board_of_modules([1500.0] * 4)
    calibration = calibrate_board(bus, lambda spec: True, clock=clock)
    bus.write_offset(DIAL.servo_id, bus.read_offset(DIAL.servo_id) + 100)
    assert calibration.stale_offsets(bus) == [
        f"dial: servo 2 now holds encoder offset {servos[2].offset}, but was calibrated with {servos[2].offset - 100}"
    ]


def test_only_some_modules_can_be_calibrated_again():
    bus, servos, clock = board_of_modules([1500.0] * 4)
    first = calibrate_board(bus, lambda spec: True, clock=clock)
    again = calibrate_board(bus, lambda spec: False, specs=[SLIDER], clock=clock, keep=first)
    assert again.modules["dial"] == first.modules["dial"]
    assert again.modules["slider"].raw_lo == first.modules["slider"].raw_hi


# The simulated encoder


def test_the_simulated_encoder_wraps_and_honours_the_offset():
    bus, servo, clock = module(SLIDER, low_stop=3900.0, at=0.5)
    assert bus.read_position(4) == round(servo.position) - 4096  # past the wrap point it starts again from 0
    bus.write_offset(4, 100)
    assert bus.read_position(4) == round(servo.position) - 4096 - 100
    assert recentre(bus, 4, clock) == round(servo.position) - 4096 - HALF_TURN and bus.read_position(4) == HALF_TURN
    bus.set_torque(4, True)
    with pytest.raises(BusError, match="torque must be off"):
        bus.write_offset(4, 0)
    with pytest.raises(BusError):
        SimBus({4: SimServo(position=0.0)}).write_offset(4, 3000)


# The real driver, on an emulated serial bus


def driver(fake):
    return FeetechBus("/dev/fake", port_factory=lambda *_: fake, sleep=lambda dt: None)


def test_the_driver_stores_the_offset_as_sign_and_magnitude():
    fake = FakeSerial((2,))
    bus = driver(fake)
    assert bus.read_offset(2) == 0
    bus.write_offset(2, 684)
    assert fake.get(2, 31, size=2) == 684 and bus.read_offset(2) == 684
    bus.write_offset(2, -1765)
    assert fake.get(2, 31, size=2) == 0x800 | 1765 and bus.read_offset(2) == -1765
    assert fake.get(2, 55) == 1 and fake.lock_violations == 0  # unlocked for the write, locked again after
    with pytest.raises(BusError, match="from -2047 to 2047"):
        bus.write_offset(2, 2048)
    bus.set_torque(2, True)
    with pytest.raises(BusError, match="torque must be off"):
        bus.write_offset(2, 0)
    assert bus.read_offset(2) == -1765


def test_the_driver_reads_and_clears_position_limits():
    fake = FakeSerial((2,))
    bus = driver(fake)
    assert bus.read_position_limits(2) == (0, 4095)
    fake.set(2, 9, 1200, size=2)
    fake.set(2, 11, 2900, size=2)
    assert bus.read_position_limits(2) == (1200, 2900)
    bus.write_position_limits(2, 0, 4095)
    assert bus.read_position_limits(2) == (0, 4095) and fake.get(2, 55) == 1 and fake.lock_violations == 0
    with pytest.raises(BusError):
        bus.write_position_limits(2, 3000, 100)


def test_a_servo_that_does_not_apply_the_offset_is_caught_before_anything_moves():
    # The emulated servo stores the offset but its position does not shift: stands for a servo
    # (or firmware) that treats the offset differently from what the driver assumes.
    fake = FakeSerial((4,))
    fake.set(4, 16, CAP, size=2)
    fake.set(4, 56, 300, size=2)
    bus = driver(fake)

    class NoWait:
        def now(self):
            return 0.0

        def sleep(self, seconds):
            pass

    with pytest.raises(StopsError, match="did not re-centre"):
        find_stops(bus, SLIDER, clock=NoWait())
    assert fake.get(4, 40) == 0 and not any(
        packet[4:6] == bytes([0x03, 40]) and packet[6] == 1 for packet in fake.written
    )


# The command


def run(*argv, hooks=None):
    out = io.StringIO()
    code = main(list(argv), out=out, hooks=hooks)
    return code, out.getvalue()


def box_hooks(bus, answers):
    prompts = []
    replies = iter(answers)

    def ask(prompt):
        prompts.append(prompt)
        return next(replies)

    return Hooks(ask=ask, open_bus=lambda port: bus, clock=SimClock(bus)), prompts


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("LEBOX_HOME", str(tmp_path))
    return tmp_path


def test_calibrate_on_the_simulated_board():
    code, text = run("calibrate", "--sim")
    assert code == 0
    assert (
        "  switch: 5 %: did not move\n  switch: 7.5 %: stops at 1569 and 2525, travel 956 counts (design 956)\n" in text
    )
    assert "dial       2      488      3606    3118    3118    7.5 %" in text
    assert "(not saved: simulated board)" in text


def test_calibrate_a_box_asks_which_end_is_which_and_saves(home):
    bus, servos, clock = board_of_modules([3900.0, 150.0, 2000.0, -500.0])
    hooks, prompts = box_hooks(bus, ["", "i", "maybe", "OPEN", "0", "5"])
    code, text = run("calibrate", "--port", "/dev/box", hooks=hooks)
    assert code == 0, text
    assert prompts[0] == "Press Enter to start (q to quit): "
    assert prompts[1] == "  The black switch now rests at one end of its travel. Which marking is that end, I or II? "
    assert "Which marking is that end, CLOSED or OPEN? " in prompts[2] and prompts[2] == prompts[3]
    assert "Please answer CLOSED or OPEN." in text
    assert "Which marking is that end, 0 or 4? " in prompts[4] and "Which marking is that end, 1 or 5? " in prompts[5]
    saved = home / "calibration" / "box.json"
    assert f"Saved to {saved}" in text
    calibration = Calibration.load(saved)
    assert calibration.modules["switch"].raw_lo > calibration.modules["switch"].raw_hi  # it rested at I
    assert calibration.modules["plunger"].raw_lo > calibration.modules["plunger"].raw_hi  # and the plunger at 0
    assert calibration.modules["dial"].raw_lo < calibration.modules["dial"].raw_hi
    assert bus.closed

    # The saved calibration is what the other commands now use.
    bus.closed = False
    code, text = run("monitor", "--port", "/dev/box", "--once", hooks=hooks)
    assert code == 0 and "calibration 'box'" in text and "(bench)" not in text
    assert "50.0 %" in text.splitlines()[-3]  # the valve, parked mid-travel


def test_calibrate_can_be_called_off_before_anything_moves(home):
    bus, servos, clock = board_of_modules([1500.0] * 4)
    watch = Watch(bus)
    hooks, prompts = box_hooks(watch, ["q"])
    code, text = run("calibrate", "--port", "/dev/box", hooks=hooks)
    assert code == 1 and "Nothing was driven" in text
    assert watch.enabled == 0 and not (home / "calibration" / "box.json").exists()


def test_calibrate_one_module_first_and_the_rest_after(home, capsys):
    bus, servos, clock = board_of_modules([1500.0] * 4)
    watch = Watch(bus)
    hooks, prompts = box_hooks(watch, ["", "5"])
    assert run("calibrate", "--port", "/dev/box", "--only", "lever", hooks=hooks)[0] == 2

    # The cautious first run: one module, and nothing else is touched.
    code, text = run("calibrate", "--port", "/dev/box", "--only", "slider", hooks=hooks)
    assert code == 0 and "Finding the hard stops of: slider." in text
    assert "Still to calibrate: switch, dial, plunger. Run 'lebox calibrate --only switch dial plunger'." in text
    assert "not calibrated" not in text
    assert all(servos[servo_id].offset == 0 for servo_id in (1, 2, 3)) and servos[4].offset != 0
    first = Calibration.load(home / "calibration" / "box.json")
    assert list(first.modules) == ["slider"]

    # Until the rest is done, commands that need the whole board say what is missing.
    bus.closed = False
    assert run("monitor", "--port", "/dev/box", "--once", hooks=hooks)[0] == 1
    assert "has no entry for: switch, dial, plunger" in capsys.readouterr().err

    bus.closed = False
    hooks, prompts = box_hooks(bus, ["", "II", "OPEN", "4"])
    code, text = run("calibrate", "--port", "/dev/box", "--only", "switch", "dial", "plunger", hooks=hooks)
    assert code == 0 and "Every module is parked mid-travel" in text
    whole = Calibration.load(home / "calibration" / "box.json")
    assert whole.modules["slider"] == first.modules["slider"] and set(whole.modules) == {
        "switch",
        "dial",
        "plunger",
        "slider",
    }

    # One module again later: answered the other way round, its scale turns over.
    bus.closed = False
    hooks, prompts = box_hooks(bus, ["", "1"])
    code, text = run("calibrate", "--port", "/dev/box", "--only", "slider", hooks=hooks)
    assert code == 0 and len(prompts) == 2
    again = Calibration.load(home / "calibration" / "box.json")
    assert again.modules["dial"] == whole.modules["dial"]
    assert again.modules["slider"].raw_lo == pytest.approx(whole.modules["slider"].raw_hi, abs=2)


def test_a_failed_calibration_saves_nothing_and_says_why(home, capsys):
    bus, servos, clock = board_of_modules([1500.0] * 4)
    bus.hold(DIAL.servo_id)
    hooks, _ = box_hooks(bus, ["", "II"])
    code, text = run("calibrate", "--port", "/dev/box", hooks=hooks)
    assert code == 1 and "dial: the stops are not where the design puts them" in capsys.readouterr().err
    assert not (home / "calibration" / "box.json").exists()
    assert not any(servo.torque for servo in servos.values())


def test_commands_refuse_a_calibration_whose_servo_was_re_zeroed(home, capsys):
    bus, servos, clock = board_of_modules([1500.0] * 4)
    hooks, _ = box_hooks(bus, ["", "II", "OPEN", "4", "5"])
    assert run("calibrate", "--port", "/dev/box", hooks=hooks)[0] == 0
    bus.closed = False
    bus.write_offset(SLIDER.servo_id, 0)
    code, _ = run("move", "--port", "/dev/box", "slider=3", hooks=hooks)
    assert code == 1
    error = capsys.readouterr().err
    assert "the calibration no longer fits the servos: slider: servo 4 now holds encoder offset 0" in error
    assert "lebox calibrate --port /dev/box" in error


def test_max_torque_limits_the_list(home, capsys):
    bus, servos, clock = board_of_modules([1500.0] * 4)
    servos[1].min_moving_torque = 140
    hooks, _ = box_hooks(bus, [""])
    code, text = run("calibrate", "--port", "/dev/box", "--max-torque", "100", hooks=hooks)
    assert code == 1 and "rises only if the module does not get through, to at most 10 %" in text
    assert "at any torque up to 10 %" in capsys.readouterr().err
    assert run("calibrate", "--sim", "--max-torque", "10")[0] == 2
