"""A simulated robot: control board, lidar, camera and body, with the real programs on them."""

from rospider_os.sim.hardware import FAULTS
from rospider_os.sim.run import ComputerTooLate, Simulation, SimulationFailed

__all__ = ["FAULTS", "ComputerTooLate", "Simulation", "SimulationFailed"]
