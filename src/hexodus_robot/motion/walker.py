"""What the walking program adds to every gait: walks that end by themselves, and that go straight."""

from hexodus_robot.motion.heading import Heading
from hexodus_robot.motion.interface import Body, Observation, Plan, Wish
from hexodus_robot.motion.order import Order
from hexodus_robot.motion.way import Measured, Source
from hexodus_robot.robotfile import RobotDescription


class Walker:
    def __init__(self, body: Body, robot: RobotDescription, source: Source | None = None) -> None:
        """source: where the lidar says that the robot is. Without it steps are counted."""
        self._body, self._heading = body, Heading(robot.round_seconds)
        self.order = Order(robot, Measured(source, self._heading) if source else None)

    def seen(self, now: Observation) -> None:
        """In each round, also while the guard wants no plan: the motion sensor goes on."""
        self._heading.add(now)

    def reset(self, now: Observation) -> None:
        self._body.reset(now)
        self._heading.reset()
        self.order.reset()

    def plan(self, now: Observation, wish: Wish, end_by: int | None) -> Plan:
        self._heading.add(now)
        wish = self.order.wish(now, wish)
        plan = self._body.plan(now, self._heading.hold(now, wish), end_by)
        return self.order.planned(now, self._heading.told(now, plan))
