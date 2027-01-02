"""The simulated board and its servos in passed-in time: bytes in, bytes out."""

import struct
from math import radians

import pytest

from hexodus_robot import robotfile, settings
from hexodus_robot.settings import CalibrationFile, JointCalibration, OwnerFile
from hexodus_robot.sim.board import BUFFER, UNANSWERED, Board, Gamepad
from hexodus_robot.sim.body import COUNT, TOOTH, Body, Servos
from hexodus_robot.sim.packets import Function, Parser, Sub, packet

ROBOT = robotfile.load_robot("rospider")
GRIPPER, ELBOW, HIP = 24, 21, 5  # servo numbers


class Wire:
    """A computer that talks to the board and keeps every answer with its time."""

    def __init__(self, board: Board) -> None:
        self.board, self.t, self._parser = board, board.body.now, Parser()
        self.got: list[tuple[float, int, bytes]] = []

    def wait(self, seconds: float) -> list[tuple[float, int, bytes]]:
        first, until = len(self.got), self.t + seconds
        while self.t < until:
            self.t = min(self.t + 0.0005, until)
            self.got += [(self.t, *found) for found in self._parser.feed(self.board.run(self.t))]
        return self.got[first:]

    def send(self, function: int, payload: bytes) -> None:
        self.board.feed(packet(function, payload))

    def move(self, counts: dict[int, int], seconds: float = 1.0) -> None:
        groups = b"".join(struct.pack("<BH", *item) for item in counts.items())
        self.send(5, struct.pack("<BHB", Sub.MOVE, round(seconds * 1000), len(counts)) + groups)

    def ask(self, sub: Sub, number: int) -> tuple[float, bytes]:
        """Time until the answer, and what follows servo number and subcommand."""
        asked = self.t
        self.send(5, bytes((sub, number)))
        for t, function, payload in self.wait(0.04):
            if function == Function.SERVO_BUS and payload[:2] == bytes((number, sub)):
                return t - asked, payload[2:]
        raise AssertionError("no answer")

    def position(self, number: int) -> int:
        return struct.unpack("<bh", self.ask(Sub.POSITION, number)[1])[1]


@pytest.fixture
def wire() -> Wire:
    return Wire(Board(ROBOT, Body(ROBOT)))


def _reports(got: list[tuple[float, int, bytes]], function: int) -> list[bytes]:
    return [payload for _, f, payload in got if f == function]


def test_reports_come_by_themselves(wire: Wire) -> None:
    got = wire.wait(10.0)
    assert [round(struct.unpack("<xH", p)[0], -2) for p in _reports(got, Function.SYSTEM)] == [11600] * 10
    motion = [struct.unpack("<6f", p) for p in _reports(got, Function.IMU)]
    assert 1130 < len(motion) < 1150
    mean = [sum(axis) / len(motion) for axis in zip(*motion, strict=True)]
    # Sensor axes: body x is sensor y, body y is sensor -x. In g and degrees a second.
    assert mean == pytest.approx([0.10 / 9.81, 0.15 / 9.81, 1.0, -2.29, -3.44, -0.57], abs=0.02)
    assert not wire.board.judge.violations


def test_k2_held_makes_the_board_move_the_legs_by_itself(wire: Wire) -> None:
    before = wire.board.servos.angle.copy()
    wire.board.press(2, 1.0)
    wire.wait(3)
    assert (wire.board.servos.angle == before).all()
    wire.board.press(2, 2.0)
    most = 0.0
    for _ in range(120):
        wire.wait(0.1)
        most = max(most, float(abs(wire.board.servos.angle - before).max()))
    assert 0.15 < most < 0.3
    assert abs(wire.board.servos.angle - before).max() < 0.02
    assert not wire.board.judge.violations


def test_every_reading(wire: Wire) -> None:
    times = [wire.ask(Sub.POSITION, n)[0] for n in range(1, 25)]
    assert min(times) > 0.0015 and max(times) < 0.0035
    assert sum(times) / 24 == pytest.approx(0.0021 + 0.00025, abs=0.0003)  # measured, and what the steps of wait() add
    assert wire.position(HIP) == round(500 - 0.126 / COUNT)
    assert wire.ask(Sub.HOLDING, GRIPPER)[1] == b"\x00\x00"  # a servo waits limp after power-on
    assert wire.ask(Sub.ID, GRIPPER)[1] == b"\x00\x18"
    assert wire.ask(Sub.TEMPERATURE, GRIPPER)[1] == b"\x00\x1e"
    assert wire.ask(Sub.TEMPERATURE_LIMIT, GRIPPER)[1] == b"\x00\x46"
    assert wire.ask(Sub.TEMPERATURE_LIMIT, HIP)[1] == b"\x00\x55"
    assert struct.unpack("<bH", wire.ask(Sub.VOLTAGE, HIP)[1]) == (0, 11600)
    assert struct.unpack("<bHH", wire.ask(Sub.ANGLE_LIMITS, HIP)[1]) == (0, 0, 1000)
    assert struct.unpack("<bHH", wire.ask(Sub.VOLTAGE_LIMITS, HIP)[1]) == (0, 4500, 14000)
    assert struct.unpack("<bb", wire.ask(Sub.OFFSET, HIP)[1])[1] == -5


def test_a_servo_cuts_a_target_to_the_limits_stored_in_it(wire: Wire) -> None:
    assert struct.unpack("<bHH", wire.ask(Sub.ANGLE_LIMITS, ELBOW)[1]) == (0, 50, 950)
    servos = wire.board.servos
    i = servos.index[ELBOW]
    servos.angle[i] = radians(-119)
    wire.wait(0.1)
    assert servos.angle[i] == pytest.approx(radians(-119))  # limp, it stays where somebody put it
    wire.position(ELBOW)
    wire.move({ELBOW: servos.counts(i)}, 0.1)
    wire.wait(0.5)
    assert servos.counts(i) == pytest.approx(50, abs=4)


def test_what_a_servo_has_stored_stands_in_the_file_of_its_robot() -> None:
    first = ROBOT.joint[0]
    named = first.model_copy(update={"name": "gripper"})  # of another robot, whose file says nothing of it
    told = first.model_copy(update={"wire": first.wire | {"stored_low": 20, "stored_high": 980}})
    for joint, limits in ((named, (0, 1000)), (told, (20, 980))):
        assert Servos(ROBOT.model_copy(update={"joint": [joint]})).stored_limits == [limits]


@pytest.mark.parametrize("tooth", [0, 1])
def test_a_joint_ends_at_its_own_metal_wherever_its_horn_sits(wire: Wire, tooth: int) -> None:
    servos = wire.board.servos
    knee, hip = servos.names.index("lf_lower"), servos.names.index("lf_hip")
    servos.mount(knee, tooth * TOOTH)
    for i, target, end in ((knee, 2.05, 1.9), (knee, -2.05, -1.6), (hip, -1.5, -0.9), (hip, 0.6, None)):
        servos.move(wire.t, i, servos.counts_at(i, target), 1.0)
        wire.wait(1.5)
        assert servos.angle[i] == pytest.approx(target if end is None else end, abs=4 * COUNT)
        assert (servos.load[i] > 0.9) == (end is not None)
        inside = servos.angle[i] * 0.95
        servos.move(wire.t, i, servos.counts_at(i, inside), 0.1)  # nothing is wound up
        wire.wait(0.3)
        assert servos.angle[i] == pytest.approx(inside, abs=4 * COUNT)
        assert servos.load[i] < 0.2


def test_a_cable_holds_a_joint_early(wire: Wire) -> None:
    servos = wire.board.servos
    i = servos.names.index("lf_lower")
    servos.tie(i, 1.0)
    servos.move(wire.t, i, servos.counts_at(i, 1.2), 0.5)
    wire.wait(1)
    assert servos.angle[i] == 1.0
    servos.tie(i, None)
    wire.wait(1)
    assert servos.angle[i] == pytest.approx(1.2, abs=4 * COUNT)


def test_silence_costs_five_milliseconds(wire: Wire) -> None:
    wire.board.servos.silent[0] = True
    for number in (HIP, 99):
        seconds, answer = wire.ask(Sub.POSITION, number)
        assert answer == b"\xff\x00\x00"
        assert 0.005 < seconds < 0.0065


def test_a_sound_servo_leaves_a_question_open_now_and_then(wire: Wire) -> None:
    assert wire.board.unanswered == UNANSWERED < 0.001
    wire.board.unanswered = 1.0
    seconds, answer = wire.ask(Sub.POSITION, HIP)
    assert answer == b"\xff\x00\x00"
    assert 0.006 < seconds < 0.0072
    wire.board.unanswered = 0.0
    assert wire.position(HIP) == 470


def test_the_wire_carries_one_message_at_a_time(wire: Wire) -> None:
    for number in range(1, 25):
        wire.position(number)
    wire.move({n: wire.board.servos.counts(wire.board.servos.index[n]) for n in range(1, 25)}, 0.1)
    seconds, _ = wire.ask(Sub.POSITION, HIP)
    assert 0.0245 < seconds < 0.0280  # behind 24 targets: measured 25.0 to 26.6 ms


def test_a_servo_moves_as_measured(wire: Wire) -> None:
    """The gripper, 24 counts in 0.1 s, six times on a robot: two counts after 41 to 59 ms, half the way after 94 to
    99, 11 to 12 counts short after 0.1 s, at most 1 at the end. Then 80 counts at full speed: 90 percent after 113 to
    123 ms.
    """
    servos, i = wire.board.servos, wire.board.servos.index[GRIPPER]
    angle = servos.angle
    wire.position(GRIPPER)
    wire.move({GRIPPER: 500}, 0.1)
    wire.wait(0.2)
    began = wire.t
    wire.move({GRIPPER: 524}, 0.1)
    for counts, soonest, latest in ((2, 0.041, 0.059), (12, 0.092, 0.101)):
        while angle[i] < (counts - 0.5) * COUNT:
            wire.wait(0.001)
        assert soonest <= wire.t - began <= latest
    wire.wait(began + 0.1 - wire.t)
    assert 11 <= 524 - wire.position(GRIPPER) <= 13
    wire.wait(0.5)
    assert 523 <= wire.position(GRIPPER) <= 524
    wire.move({GRIPPER: 500}, 0.1)
    wire.wait(0.5)

    servos.short[i] = 3 * COUNT
    servos.angle[i] = servos.wanted[i] = 0.0
    wire.move({GRIPPER: 503}, 0.1)
    wire.wait(0.2)
    wire.wait(0.2)
    assert wire.position(GRIPPER) == 500  # smaller than what this one can do
    wire.board.servos.move(wire.t, i, 583, 0.0)
    began = wire.t
    while angle[i] < 0.002:
        wire.wait(0.001)
    assert 0.025 <= wire.t - began < 0.032
    while angle[i] < 72 * COUNT:
        wire.wait(0.001)
    assert 0.110 < wire.t - began < 0.140
    wire.wait(0.5)
    assert wire.position(GRIPPER) == 580


def test_a_slow_move_takes_its_time(wire: Wire) -> None:
    wire.position(GRIPPER)
    wire.move({GRIPPER: 500}, 0.1)
    for target in range(520, 621, 20):  # five steps of a path, 10 Hz
        wire.wait(0.1)
        wire.move({GRIPPER: target}, 0.1)
    wire.wait(0.5)
    assert wire.position(GRIPPER) == 619
    assert not wire.board.judge.violations


def test_let_go_and_take_hold(wire: Wire) -> None:
    wire.position(GRIPPER)
    wire.move({GRIPPER: 500}, 0.1)
    wire.wait(0.1)
    assert wire.ask(Sub.HOLDING, GRIPPER)[1] == b"\x00\x01"
    wire.send(5, bytes((Sub.RELEASE, GRIPPER)))
    wire.wait(0.1)
    assert wire.ask(Sub.HOLDING, GRIPPER)[1] == b"\x00\x00"
    wire.position(GRIPPER)
    wire.send(5, bytes((Sub.HOLD, GRIPPER)))
    wire.wait(0.1)
    assert wire.ask(Sub.HOLDING, GRIPPER)[1] == b"\x00\x01"
    assert not wire.board.judge.violations


def test_heat_lets_go_and_comes_back(wire: Wire) -> None:
    servos, i = wire.board.servos, wire.board.servos.index[GRIPPER]
    wire.position(GRIPPER)
    wire.move({GRIPPER: 500}, 0.1)
    wire.wait(0.1)
    servos.heated_to[i] = 71.0
    wire.wait(15)
    assert not servos.on[i]
    assert wire.ask(Sub.HOLDING, GRIPPER)[1] == b"\x00\x01"  # it still means to
    servos.heated_to[i] = 40.0
    wire.wait(2)
    assert servos.on[i]


def test_only_a_strained_servo_gets_hot_short_of_its_target(wire: Wire) -> None:
    """limb_yaw of a robot, 3 counts short: 38 to 54 C in 55 s, then let go, and 42 C after 35 s."""
    servos, i, still = wire.board.servos, wire.board.servos.index[GRIPPER], wire.board.servos.index[HIP]
    servos.short[[i, still]] = 3 * COUNT
    servos.temperature[[i, still]] = 38.0
    servos.strained[i] = True
    for number in (GRIPPER, HIP):
        wire.move({number: wire.position(number) + 3}, 0.1)
    wire.wait(55)
    assert servos.temperature[i] == pytest.approx(54, abs=2)
    assert servos.temperature[still] < 38
    wire.send(5, bytes((Sub.RELEASE, GRIPPER)))
    wire.wait(35)
    assert servos.temperature[i] == pytest.approx(42, abs=2)


def test_a_blocked_joint_gets_hot(wire: Wire) -> None:
    servos, i = wire.board.servos, wire.board.servos.index[GRIPPER]
    wire.position(GRIPPER)
    wire.move({GRIPPER: 500}, 0.1)
    wire.wait(0.1)
    servos.blocked[i] = True
    for target in (550, 600):
        wire.move({GRIPPER: target}, 0.1)
        wire.wait(0.1)
    before = servos.temperature[i]
    wire.wait(20)
    assert wire.position(GRIPPER) == 500
    assert servos.temperature[i] > before + 2


def test_without_supply(wire: Wire) -> None:
    wire.board.switch(False)
    got = wire.wait(3.0)
    assert _reports(got, Function.SYSTEM)[-1] == struct.pack("<BH", 4, 3410)
    assert not _reports(got[5:], Function.IMU)
    assert wire.ask(Sub.POSITION, HIP)[1][0] == 0xFF
    wire.board.switch(True)
    assert wire.position(HIP) == 470
    assert wire.ask(Sub.HOLDING, HIP)[1] == b"\x00\x00"


def test_the_rest_of_a_packet_reaches_servos_that_have_power_again(wire: Wire) -> None:
    here = {number: wire.position(number) for number in range(1, 25)}
    wire.move(here)
    wire.wait(0.006)
    wire.board.switch(False)
    wire.wait(0.006)
    wire.board.switch(True)
    wire.wait(0.1)
    holding = [wire.ask(Sub.HOLDING, number)[1][1] for number in here]
    assert holding[0] == 0  # it had its target before, and forgot it
    assert holding == sorted(holding) and holding[-1] == 1


def test_hang_and_reset(wire: Wire) -> None:
    wire.wait(1.0)
    wire.board.hang()
    wire.send(5, bytes((Sub.POSITION, HIP)))
    assert not wire.wait(3.0)
    wire.board.reset()
    assert not wire.wait(0.99)
    assert wire.wait(0.1)
    assert wire.position(HIP) == 470


def test_buttons(wire: Wire) -> None:
    wire.board.press(1)
    wire.board.press(2, 2.0)
    got = [(round(t, 1), p[0], p[1]) for t, f, p in wire.wait(3.0) if f == Function.BUTTON]
    assert got == [
        (0.0, 1, 0x01), (0.0, 2, 0x01), (0.1, 1, 0x10), (0.1, 1, 0x20), (1.5, 2, 0x02), (1.9, 2, 0x04), (2.0, 2, 0x08),
    ]  # fmt: skip


def test_gamepad_sound_and_display(wire: Wire) -> None:
    assert not _reports(wire.wait(1.0), Function.GAMEPAD)
    wire.board.gamepad = Gamepad(0x0100, 15, (0, 127, -128, 0))
    pads = _reports(wire.wait(1.0), Function.GAMEPAD)
    assert len(pads) in (19, 20, 21)
    assert pads[0] == bytes.fromhex("00 01 0F 00 7F 80 00")
    wire.send(Function.BUZZER, struct.pack("<4H", 1900, 200, 0, 1))
    wire.send(Function.DISPLAY, b"\x02\x05HELLO")
    wire.wait(0.1)
    assert [tuple(s[1:]) for s in wire.board.sounds] == [(1900, 0.2, 0.0, 1)]
    assert wire.board.display == ["", "HELLO"]


def test_damaged_and_lost_packets(wire: Wire) -> None:
    wire.board.damaged = 0.5
    parser_before = len(wire.wait(2.0))
    assert 60 < parser_before < 180  # of about 230
    wire.board.damaged, wire.board.lost = 0.0, 0.5
    assert 60 < len(wire.wait(2.0)) < 180
    for _ in range(20):
        wire.send(5, bytes((Sub.POSITION, HIP)))
        wire.wait(0.01)
    assert wire.board.counts["bad"] > 3


# ---------------------------------------------------------------- what fails a run


def texts(wire: Wire) -> str:
    return "\n".join(v.text for v in wire.board.judge.violations)


def hold_all(wire: Wire) -> None:
    servos = wire.board.servos
    for number in servos.number:
        wire.position(number)
    wire.move({n: servos.counts(i) for n, i in servos.index.items()}, 0.1)
    wire.wait(0.1)
    assert not texts(wire)


def _to(wire: Wire, number: int, angle: float, step: float = 0.1) -> None:
    """Goes there in legal steps."""
    servos = wire.board.servos
    i = servos.index[number]
    direction = -1 if number < 19 and number not in (4, 10, 16, 2, 8, 14) else 1
    here = wire.board.judge.targets[i] or 0.0
    while abs(angle - here) > 1e-9:
        here += max(-step, min(step, angle - here))
        wire.move({number: round(500 + direction * here / COUNT)}, 0.033)
        wire.wait(0.033)


def test_a_target_outside_its_limits_fails_the_run(wire: Wire) -> None:
    hold_all(wire)
    _to(wire, HIP, 0.6)
    assert not texts(wire)
    _to(wire, HIP, 0.61)
    assert "lf_hip: target 0.612 is outside -0.6 to 0.6" in texts(wire)


def test_the_tighter_limits_of_the_settings_count() -> None:
    owner = OwnerFile.model_validate(
        {"format": 1, "robot": "rospider", "board": "laptop", "power": "lipo-3s"}
        | {"limits": {"joints": {"gripper": (-0.2, 0.2)}}}
    )
    measured = CalibrationFile(format=1, joint={"gripper": JointCalibration(range=(-0.5, 0.71), zero=0.02)})
    joined = settings.combine(ROBOT, owner, measured)
    zero = [joined.joint[j.name].zero for j in ROBOT.joint]
    wire = Wire(Board(ROBOT, Body(ROBOT, zero), joined))
    assert wire.position(GRIPPER) == 505  # the servo shows 0.02 rad where the joint is at 0
    wire.move({GRIPPER: 505}, 0.1)
    for counts in (525, 545, 552):
        wire.wait(0.1)
        wire.move({GRIPPER: counts}, 0.1)
    wire.wait(0.1)
    assert not texts(wire)
    wire.move({GRIPPER: 555}, 0.1)
    wire.wait(0.1)
    assert "outside -0.2 to 0.2" in texts(wire)


def test_neighbors_that_close_on_each_other_fail_the_run(wire: Wire) -> None:
    hold_all(wire)
    _to(wire, HIP, 0.5)
    _to(wire, 11, -0.4)
    assert not texts(wire)
    _to(wire, 11, -0.45)
    assert "lf_hip and lm_hip together break their pair limit" in texts(wire)


def test_a_jump_fails_the_run(wire: Wire) -> None:
    hold_all(wire)
    wire.move({GRIPPER: 540}, 0.033)  # 0.17 rad in one round
    wire.wait(0.1)
    assert "gripper: target 0.168 is 0.168 rad from the last target" in texts(wire)


def test_a_target_may_be_set_to_where_the_joint_is(wire: Wire) -> None:
    hold_all(wire)
    servos, i = wire.board.servos, wire.board.servos.index[GRIPPER]
    servos.blocked[i] = True
    _to(wire, GRIPPER, 0.5, step=0.05)
    wire.move({GRIPPER: 500}, 0.033)  # 0.5 rad from the last target
    wire.wait(0.1)
    assert not texts(wire)


def test_waking_a_limp_servo_blindly_fails_the_run(wire: Wire) -> None:
    wire.move({GRIPPER: 500}, 0.1)
    wire.wait(0.1)
    assert "gripper was limp and got a target, but nobody had asked where it is" in texts(wire)


def test_waking_a_limp_servo_with_a_jump_fails_the_run(wire: Wire) -> None:
    wire.position(GRIPPER)
    wire.move({GRIPPER: 530}, 0.1)
    wire.wait(0.1)
    assert "from where the limp joint is" in texts(wire)


def test_a_witness_tells_that_the_guard_was_not_armed(wire: Wire) -> None:
    judge = wire.board.judge
    judge.guard_is(wire.t, "watching")
    hold_all(wire)
    judge.guard_is(wire.t, "ready")
    wire.wait(1.0)
    judge.guard_is(wire.t, "watching")
    assert not texts(wire)
    for number in wire.board.servos.number:
        wire.send(5, bytes((Sub.RELEASE, number)))
    wire.wait(2.0)
    wire.position(GRIPPER)
    wire.move({GRIPPER: 500}, 0.1)
    for _ in range(10):
        wire.wait(0.1)
        judge.guard_is(wire.t, "stopped")
    assert texts(wire) == "gripper should be limp and got a target; the guard was stopped"


@pytest.mark.parametrize(
    ("function", "payload", "text"),
    [
        (5, bytes((Sub.SET_OFFSET, 24, 1)), "change a servo for good"),
        (5, bytes((Sub.SET_ID, 24, 1)), "change a servo for good"),
        (5, bytes((Sub.MOVE, 100, 0, 2, 24, 244, 1)), "length does not fit"),
        (5, struct.pack("<BHBBH", Sub.MOVE, 100, 1, 99, 500), "servo 99, which this robot does not have"),
        (3, b"\x01\x00", "may not send"),
        (10, b"\x01\x18" + b"x" * 24, "longer than the 23"),
    ],
)
def test_forbidden_packets_fail_the_run(wire: Wire, function: int, payload: bytes, text: str) -> None:
    wire.send(function, payload)
    wire.wait(0.1)
    assert text in texts(wire)


def test_flooding_the_board_fails_the_run(wire: Wire) -> None:
    for _ in range(BUFFER // 7 + 50):
        wire.send(5, bytes((Sub.POSITION, HIP)))
    wire.wait(0.1)
    assert "more was sent than the board can keep" in texts(wire)


def test_ground_that_tilts(wire: Wire) -> None:
    wire.board.body.tilt = (radians(40), 0.0)
    motion = struct.unpack("<6f", _reports(wire.wait(0.5), Function.IMU)[-1])
    assert -motion[0] == pytest.approx(0.643 - 0.01, abs=0.02)  # body y
    assert motion[2] == pytest.approx(0.766, abs=0.02)


def test_another_robot() -> None:
    small = robotfile.load_robot("small")
    wire = Wire(Board(small, Body(small)))
    assert wire.position(2) == round(500 - 0.6 / COUNT)
    assert wire.ask(Sub.POSITION, 9)[1][0] == 0xFF
