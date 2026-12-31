"""The one table of codes: errors, reasons, warnings, events, plan checks.

Codes are part of the public interface (section 12.3): one may be added, none may change its meaning.
`python -m rospider_os.errors` writes contracts/errors.json (page, clients) and contracts/errors.hpp (guard, camera).
"""

import json
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from rospider_os.paths import TREE


class Error(NamedTuple):
    http: int
    text: str


# Why a request was refused.
ERRORS: Mapping[str, Error] = {
    "bad_message": Error(400, "The robot did not understand this request."),
    "not_signed_in": Error(401, "Sign in first."),
    "not_allowed": Error(403, "This client may not do that."),
    "no_lease": Error(409, "This client is not in control. Take control first."),
    "held_by_other": Error(409, "Somebody else is in control."),
    "not_armed": Error(409, "Motion is not allowed yet. Arm the robot first."),
    "stopped": Error(409, "The robot is stopped. Clear the stop on the page."),
    "locked_hot": Error(409, "A servo is too hot. Wait until it has cooled."),
    "locked_battery": Error(409, "The battery is too low. Charge it."),
    "supply_off": Error(409, "The servos have no power. Switch the servo supply on."),
    "outside_limits": Error(422, "That is outside the limits of this robot."),
    "own_body": Error(409, "The arm would hit the robot itself. Go another way, or fold the arm first."),
    "too_old": Error(409, "The request came too late, or the connection is too slow."),
    "not_stopped": Error(409, "That is possible only while the robot is stopped."),
    "newer_stop": Error(409, "The robot was stopped again in the meantime. Look at the new stop first."),
    "board_not_known": Error(503, "The control board does not answer. The state of the robot is not known."),
    "busy": Error(409, "The robot is busy with something else. Try again in a moment."),
    "not_supported": Error(422, "This robot cannot do that."),
    "settings_refused": Error(409, "The settings hold a mistake. Correct it to move the robot."),
    "tilted": Error(409, "The robot is tilted. Set it on level ground first."),
    "part_missing": Error(409, "A sensor or part the robot needs for that sends nothing. The warnings name it."),
    "motion_missing": Error(503, "The walking program is not running. Try again in a moment."),
    "joint_silent": Error(409, "A servo does not answer. Check its cable."),
    "joint_moving": Error(409, "A joint without force still moves. Let it come to rest, then try again."),
    "on_trial": Error(409, "This release is on trial. The robot moves once the check has passed."),
    "wrong_posture": Error(409, "The robot is not in the right posture for that. Lie down or stand up first."),
    "walk_ended": Error(409, "The walk ended before its goal."),
    "motors_on": Error(409, "The motors must be off for that. Lie down first."),
    "guard_silent": Error(503, "The safety program does not answer. Turn off the power switch if the robot moves."),
    # sensors
    "no_data": Error(504, "The sensor sent nothing in the time given."),
    "sensor_missing": Error(503, "The sensor is not connected."),
    "not_installed": Error(503, "The camera library is not installed. The guide says how to add it."),
    "switched_off": Error(503, "That is switched off in the settings."),
    # pictures and videos
    "recorder_missing": Error(503, "The recorder is not running. Try again in a moment."),
    "not_found": Error(404, "There is nothing of that name."),
    # Wi-Fi
    "wifi_wrong_password": Error(409, "The robot could not join: the password of the Wi-Fi seems to be wrong."),
    "wifi_not_found": Error(409, "The robot could not join: it does not find that Wi-Fi. Check its name."),
    "wifi_no_address": Error(409, "The robot joined that Wi-Fi, but got no address from it."),
    "wifi_failed": Error(409, "The robot could not join that Wi-Fi. Check its password."),
    # update service
    "no_internet": Error(502, "The release page could not be reached."),
    "not_newer": Error(409, "That release is not newer than the one in use."),
    "needs_host": Error(409, "This release needs a newer host system. Run the host script first."),
    "bad_signature": Error(409, "The release is damaged or not signed by the project. It was not installed."),
    "no_previous": Error(409, "There is no earlier release on the card."),
    "no_space": Error(507, "The card has too little free space."),
    "trial_failed": Error(409, "The new release did not pass its check. The earlier one runs again."),
    "internal": Error(500, "Something went wrong in the robot's software. The log says more."),
}

# Why something happened: `reason` of stops, of the end of control, of a lie-down and of an ending.
# A person or program may send words of its own as the reason of a Stop; those are not in this table.
REASONS: Mapping[str, str] = {
    # Stop
    "stop_button": "Stop was pressed on a page.",
    "button_k1": "The stop button on the robot was pressed.",
    "asked": "A program or person asked for it.",
    "joint_blocked": "A joint did not follow its target. Something may be pressing against it.",
    "joint_silent": "A servo did not answer three times in a row.",
    "tilted": "The body was tilted more than allowed.",
    "walking_silent": "The walking program sent nothing for three rounds.",
    "own_body": "The arm and another part of the robot would have hit each other.",
    "board_silent": "The control board did not answer.",
    "restarted": "The computer restarted. Whether the robot had been stopped before is not known.",
    "own_fault": "The safety program caught a mistake of its own software.",
    # end of control
    "silent": "The client in control sent nothing in time.",
    "idle": "The client in control gave no command for 5 minutes.",
    "taken_over": "A page took control.",
    "lay_down": "The robot has lain down.",
    "new_key": "A new program key was made.",
    "permission_ended": "The permission for the assistant ended.",
    "robot_restarted": "The safety program restarted.",
    "released": "The client gave control back.",
    "supply_off": "The servos lost their power.",
    "stopped": "The robot was stopped.",
    "closed": "The connection closed.",
    # lying down by itself
    "nobody": "Nobody was in control for a while.",
    "hot": "A servo was too hot.",
    "battery": "The battery was too low.",
    "no_temperature": "The temperature of a servo was not known for 30 seconds.",
    "shutting_down": "The robot's software was told to end.",
    # end of the assistant's question
    "allowed": "The owner allowed it.",
    "not_now": "The owner said not now.",
    "timeout": "Nobody answered within 60 seconds.",
    "gone": "The client that asked has gone.",
}

# What is wrong now: `warnings` in the state. `part` names the joint; without it, all of them are meant, or the robot.
WARNINGS: Mapping[str, str] = {
    "servo_warm": "A servo is warm. The robot does not walk until it has cooled.",
    "servo_hot": "A servo is too hot. The robot lies down and waits until it has cooled.",
    "no_temperature": "The temperature of a servo is not known.",
    "battery_warning": "The battery is getting low.",
    "battery_low": "The battery is too low to walk.",
    "battery_empty": "The battery is empty. Charge it.",
    "battery_flat": "The battery is almost flat. The computer shuts down.",
    "supply_off": "The servos have no power.",
    "no_tilt": "The tilt sensor sends nothing. The robot will not start a new walk.",
    "servo_exchanged": "This servo is not the one that was calibrated. The robot moves a little less exactly.",
    "settings_refused": "The settings hold a mistake. The last good ones are in use, and the robot does not move.",
    "limits_disagree": "The settings are looser than this robot allows. The robot does not move.",
    "motion_missing": "The walking program is not running.",
    "motor_off": "The motor of this joint is off.",
    "joint_pushed": "This joint was pushed away while the robot was at rest. It stays there until the next movement.",
    "part_missing": "A part this robot should have does not answer.",
    "on_trial": "This release is on trial. The robot does not move.",
    "board_silent": "The control board does not answer.",
    "tilted": "The robot is tilted.",
}

# `what` of an event.
EVENTS: Mapping[str, str] = {
    "stopped": "The robot was stopped. The stop is latched.",
    "stop_cleared": "The stop was cleared. Nothing moves.",
    "control_taken": "A client took control.",
    "control_given": "Control was handed to this connection. The event carries its lease.",
    "control_ended": "The client in control lost it or gave it back.",
    "permission_given": "The owner allowed the assistant to move the robot.",
    "permission_ended": "The permission for the assistant ended.",
    "armed": "Motion is allowed.",
    "standing_up": "The robot began to stand up.",
    "stood_up": "The robot stands.",
    "lying_down": "The robot began to lie down.",
    "lay_down": "The robot has lain down, and its motors are off.",
    "motors_off": "Motors were turned off.",
    "ending_played": "The robot brought its feet to the floor from a stored ending.",
    "plan_refused": "The safety program refused a plan of the walking program.",
    "warning": "A warning began.",
    "warning_ended": "A warning ended.",
    "offsets": "The offsets stored in the servos were read.",
    "asked": "The assistant asks for permission to move the robot.",
    "ask_ended": "The assistant's question was answered or withdrawn.",
}

# Why the guard refused a plan: `check` of the event plan_refused, `error` in last_plan.
PLAN_CHECKS: Mapping[str, str] = {
    "malformed": "It is not a plan.",
    "wrong_lease": "It belongs to another lease.",
    "wrong_round": "It answers neither this round nor the last one.",
    "wrong_length": "It does not have one number for each joint.",
    "limits": "A joint leaves its limits.",
    "pair_limit": "Two neighboring joints come too close.",
    "own_body": "The arm comes too close to a leg, the body or a sensor.",
    "speed": "A joint moves faster than it may.",
    "not_at_rest": "The ending does not end at rest.",
    "too_long": "The ending takes longer than allowed, or ends after the time given.",
}


def as_json() -> str:
    """contracts/errors.json."""
    table = {
        "comment": "THIS FILE IS AUTO GENERATED: DO NOT EDIT THIS FILE. INSTEAD EDIT src/rospider_os/errors.py",
        "errors": {code: {"http": e.http, "text": e.text} for code, e in ERRORS.items()},
        "reasons": dict(REASONS),
        "warnings": dict(WARNINGS),
        "events": dict(EVENTS),
        "plan_checks": dict(PLAN_CHECKS),
    }
    return json.dumps(table, indent=1) + "\n"


def as_cpp() -> str:
    """contracts/errors.hpp: the codes as constants, so that a misspelled one does not compile."""
    groups = {
        "error": ERRORS,
        "reason": REASONS,
        "warning": WARNINGS,
        "event": EVENTS,
        "plan_check": PLAN_CHECKS,
    }
    lines = [
        "// THIS FILE IS AUTO GENERATED: DO NOT EDIT THIS FILE. INSTEAD EDIT src/rospider_os/errors.py",
        "#pragma once",
        "",
        "#include <string_view>",
    ]
    for name, table in groups.items():
        lines += ["", f"namespace rospider::{name} {{"]
        lines += [f'inline constexpr std::string_view {code} = "{code}";' for code in table]
        lines += [f"}}  // namespace rospider::{name}"]
    return "\n".join(lines) + "\n"


def main() -> int:
    contracts = Path(sys.argv[1]) if len(sys.argv) > 1 else TREE / "contracts"
    (contracts / "errors.json").write_text(as_json(), encoding="ascii")
    (contracts / "errors.hpp").write_text(as_cpp(), encoding="ascii")
    return 0


if __name__ == "__main__":
    sys.exit(main())
