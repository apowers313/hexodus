"""Every setting an owner can write, and the two files beside it: calibration and board (section 13.2)."""

from typing import Annotated, Literal

from pydantic import Field
from pydantic.config import JsonDict

from rospider_os.robotfile.model import Id, Positive, Range, Vector
from rospider_os.tomlfile import FileModel


def unit(name: str) -> JsonDict:
    """Shown on the reference page and on the page Settings."""
    return {"unit": name}


FolderName = Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,39}$")]


class Limits(FileModel):
    walk_speed: Annotated[
        Positive | None,
        Field(description="Highest speed of the body forward, back and sideways.", json_schema_extra=unit("m/s")),
    ] = None
    turn_speed: Annotated[
        Positive | None, Field(description="Highest turning speed of the body.", json_schema_extra=unit("rad/s"))
    ] = None
    joints: Annotated[
        dict[Id, Range],
        Field(description="Lowest and highest angle of single joints.", json_schema_extra=unit("rad")),
    ] = Field(default_factory=dict[Id, Range])


class Ros(FileModel):
    enabled: Annotated[bool, Field(description="Whether ROS programs can see and drive the robot.")] = True
    transport: Annotated[
        Literal["fastdds", "zenoh"], Field(description="How ROS programs reach each other. All must use the same.")
    ] = "fastdds"


class Motion(FileModel):
    program: Annotated[
        FolderName,
        Field(description='Which gait walks: "legged", or the name of a folder in /etc/rospider/gaits/.'),
    ] = "legged"


BatteryWarning = Annotated[int, Field(ge=5, le=50)]  # percent


class Camera(FileModel):
    mode: Annotated[
        Literal["auto", "off"], Field(description='"auto" runs the camera while somebody asks for pictures.')
    ] = "auto"


class Recorder(FileModel):
    keep_gib: Annotated[
        float,
        Field(ge=0.5, le=64, description="Space for recordings. The oldest go first.", json_schema_extra=unit("GiB")),
    ] = 4.0


class OwnerFile(FileModel):
    """/etc/rospider/robot.toml."""

    format: Annotated[Literal[1], Field(description="Version of this file's layout.")]
    robot: Annotated[FolderName, Field(description="Name of the folder in robots/ that describes this robot.")]
    board: Annotated[FolderName, Field(description="Name of the folder in boards/ for the computer in it.")]
    power: Annotated[
        str,
        Field(
            pattern=r"^[a-z0-9-]{1,40}$",
            description="What feeds the servos; the robot file lists the names. A battery has thresholds of voltage.",
        ),
    ]
    sounds: Annotated[
        bool,
        Field(
            description="Whether the robot plays a few notes before it moves without an order from the page, and when "
            "a battery is empty. Without them it waits as long, in silence. The control board itself also beeps "
            "below 9.6 V."
        ),
    ] = True
    lie_down_after: Annotated[
        float,
        Field(
            ge=10,
            le=600,
            description="How long the robot stands with nobody in control before it lies down by itself. It says so "
            "2 seconds ahead. Hot servos or an empty battery bring it down earlier.",
            json_schema_extra=unit("s"),
        ),
    ] = 60.0
    battery_warning: Annotated[
        BatteryWarning,
        Field(
            description="Warn when the battery is below this charge. The page can set it too, and what was set there "
            "counts. When the robot refuses to walk and lies down for its battery does not depend on it.",
            json_schema_extra=unit("%"),
        ),
    ] = 10
    limits: Annotated[Limits, Field(description="May be tighter than the robot file, never looser.")] = Limits()
    ros: Ros = Ros()
    motion: Motion = Motion()
    camera: Camera = Camera()
    recorder: Recorder = Recorder()


class JointCalibration(FileModel):
    range: Range  # radians, measured by hand, after correcting the zero point
    zero: float = 0.0  # radians that the uncorrected joint shows in the drawn zero pose; subtracted from readings
    offset: int | None = None  # stored in the servo when this was measured; another one now means another servo


class PageFile(FileModel):
    """/var/lib/rospider/web/page.toml: what the owner has set on the page. It counts before the owner's file."""

    format: Literal[1]
    battery_warning: BatteryWarning


class Tilt(FileModel):
    """Means at rest on level ground, in body axes and before any correction."""

    acceleration: Vector  # m/s2
    turn: Vector  # rad/s


class CalibrationFile(FileModel):
    """/var/lib/rospider/web/calibration.toml."""

    format: Literal[1]
    joint: dict[Id, JointCalibration] = Field(default_factory=dict[Id, JointCalibration])
    tilt: Tilt | None = None


MemoryName = Literal["motion", "web", "camera", "ros_bridge", "lidar", "recorder", "mcp"]


class Run(FileModel):
    control_core: Annotated[int, Field(ge=0)] | None = None
    other_cores: list[Annotated[int, Field(ge=0)]] = Field(default_factory=list[int])
    memory_mib: dict[MemoryName, int] = Field(default_factory=dict[MemoryName, int])


class Compute(FileModel):
    backend: Literal["cuda", "cpu"] = "cpu"
    host_libraries: str | None = None  # file beside board.toml: GPU libraries of the host to show inside the release


class Watchdog(FileModel):
    hardware: bool = False
    seconds: Annotated[int, Field(ge=1, le=600)] = 16


class BoardFile(FileModel):
    """boards/<name>/board.toml."""

    format: Literal[1]
    name: FolderName
    title: Annotated[str, Field(min_length=1, max_length=40)]
    ports: dict[Annotated[str, Field(pattern=r"^[a-z0-9-]{1,40}$")], str] = Field(default_factory=dict[str, str])
    run: Run = Run()
    compute: Compute = Compute()
    watchdog: Watchdog = Watchdog()


class Speed(FileModel):
    x: float
    y: float
    turn: float


class JointInForce(FileModel):
    limits: Range  # robot file, calibration and owner's file together
    zero: float = 0.0  # as in JointCalibration
    offset: int | None = None
    calibrated: bool = False


class Joined(FileModel):
    """/run/rospider/settings/settings.json: what every program reads at its start."""

    format: Literal[1] = 1
    owner: OwnerFile  # as used, defaults filled in
    speed: Speed | None = None  # left out where the robot does not walk
    joint: dict[str, JointInForce]  # every joint, in the order of the robot file
    tilt: Tilt | None = None
    origins: dict[str, str] = Field(
        default_factory=dict[str, str]
    )  # setting -> file that set it; the others are defaults
    refused: list[dict[str, str | int]] = Field(
        default_factory=list[dict[str, str | int]]
    )  # mistakes: file, line, path, reason, allowed. Not empty: no arming
