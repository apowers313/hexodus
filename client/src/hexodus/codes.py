"""The one table of codes: errors, reasons, warnings, events, plan checks.

Codes are part of the public interface (section 12.3): one may be added, none may change its meaning.
`python -m rospider_os.messages` writes contracts/errors.json (page, clients) and contracts/errors.hpp (guard, camera).
"""

from collections.abc import Mapping
from typing import NamedTuple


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
    "stopped": Error(409, "The robot is stopped. Clear the stop on the page first."),
    "locked_hot": Error(409, "A servo is too hot. Wait until it has cooled."),
    "locked_battery": Error(409, "The battery is too low. Charge it."),
    "supply_off": Error(409, "The servos have no power. Switch the servo supply on."),
    "outside_limits": Error(422, "That is outside the limits of this robot."),
    "own_body": Error(409, "The arm would hit the robot itself. Go another way, or fold the arm first."),
    "too_old": Error(409, "That took too long to reach the robot. Try again."),
    "not_stopped": Error(409, "That is possible only while the robot is stopped."),
    "newer_stop": Error(409, "The robot was stopped again. Look at it, then clear the stop."),
    "board_not_known": Error(503, "The control board does not answer. The state of the robot is not known."),
    "busy": Error(409, "The robot is busy. Try again in a moment."),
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
    "wifi_in_use": Error(
        409,
        "The robot is in this Wi-Fi now. Without it the robot joins another one it knows, if that is in reach. "
        "If not, you reach it with a network cable only.",
    ),
    "wifi_last": Error(
        409, "This is the only Wi-Fi the robot knows. Without it you reach the robot with a network cable only."
    ),
    # update service
    "no_internet": Error(502, "The release page could not be reached."),
    "not_newer": Error(409, "This robot already had that release or a newer one."),
    "needs_host": Error(409, "This release needs a newer host system. Run the host script first."),
    "bad_signature": Error(409, "The release is damaged or not signed by this project. It was not installed."),
    "no_previous": Error(409, "There is no earlier release on the card."),
    "no_space": Error(507, "The card has too little free space."),
    "trial_failed": Error(409, "The new release did not pass its check. The earlier one runs again."),
    "internal": Error(500, "Something went wrong in the robot's software. The log says more."),
}

# Why something happened: `reason` of stops, of the end of control, of a lie-down and of an ending.
# A person or program may send words of its own as the reason of a Stop; those are not in this table.
REASONS: Mapping[str, str] = {
    # Stop
    "page_stop": "Stop was pressed on a page.",
    "robot_button": "The stop button on the robot was pressed.",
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

# Reasons that had another word before the first release. Lists and notes on a robot may still hold the old one.
RENAMED: Mapping[str, str] = {"stop_button": "page_stop", "button_k1": "robot_button"}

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

# The serious ones: the page shows them as warnings and ROS as errors. The others are cautions.
SEVERE = (
    "servo_hot", "battery_empty", "battery_flat", "settings_refused", "limits_disagree", "board_silent", "tilted",
    "motor_off", "part_missing",
)  # fmt: skip

# With what the robot is busy, where its `status` says it.
BUSY: Mapping[str, str] = {
    "lying_down": "The robot is lying down. Try again when it lies.",
    "settling": "The robot is still coming to rest. Try again in a moment.",
}


# Who drives or stopped the robot, within a sentence: by `kind` of a party.
SPEAKERS: Mapping[str, str] = {
    "page": "{name}",
    "program": "program {name}",
    "assistant": "the assistant",
    "ros": "ROS",
    "button": "the button on the robot",
    "guard": "the robot itself",
}


def who(kind: str, name: str) -> str:
    return SPEAKERS.get(kind, "{name}").replace("{name}", name)


def in_control(kind: str, name: str) -> str:
    """Who is, in a sentence, for error `held_by_other`."""
    text = who(kind, name)
    return f"{text if kind == 'page' else text[:1].upper() + text[1:]} is in control."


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
    "offsets": "The offsets and limits stored in the servos were read.",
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
    "too_far_ahead": "A joint that may pass its limits is led too far ahead of where it is.",
    "not_at_rest": "The ending does not end at rest.",
    "too_long": "The ending takes longer than allowed, or ends after the time given.",
}
