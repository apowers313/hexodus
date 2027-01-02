"""A simulated robot: control board, lidar, camera and body, with the real programs on them."""

from hexodus_robot.sim.hardware import FAULTS
from hexodus_robot.sim.run import Simulation, SimulationFailed

__all__ = ["FAULTS", "Simulation", "SimulationFailed"]
