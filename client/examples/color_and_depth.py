"""Color and depth of one exposure: where the point in the middle of the picture is, as the camera sees it.

Where the camera was comes from robot.description.urdf, with any kinematics library."""

from rospider_client import Robot

with Robot() as robot:
    f = robot.camera.frame("color", "depth")
    lens = f.lens["depth"]
    row, column = f.depth.shape[0] // 2, f.depth.shape[1] // 2
    z = float(f.depth[row, column])
    x, y = (column - lens.cx) / lens.fx * z, (row - lens.cy) / lens.fy * z
    print(f"point in the frame {f.frame}: {x:.3f} {y:.3f} {z:.3f} m, color {f.color[row, column].tolist()}")
