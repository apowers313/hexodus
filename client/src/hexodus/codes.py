"""The one table of codes: errors, reasons, warnings, events, plan checks.

Codes are part of the public interface (section 12.3): one may be added, none may change its meaning.
`python -m hexodus_robot.messages` writes contracts/errors.json (page, clients) and contracts/errors.hpp (guard,
camera).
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
    "not_allowed": Error(403, "Not allowed for this client."),
    "no_lease": Error(409, "Not in control. Take control first."),
    "held_by_other": Error(409, "Somebody else is in control."),
    "not_armed": Error(409, "Motion is not allowed yet. Arm the robot first."),
    "stopped": Error(409, "The robot is stopped. Clear the stop on the website first."),
    "locked_hot": Error(409, "A servo is too hot. Wait until it has cooled."),
    "locked_battery": Error(409, "The battery is too low. Charge it."),
    "supply_off": Error(409, "The servos have no power. Turn on the servo power."),
    "outside_limits": Error(422, "That is outside the limits of this robot."),
    "own_body": Error(409, "The arm would hit the robot. Move it another way, or fold the arm first."),
    "too_old": Error(409, "The command reached the robot too late. Try again."),
    "not_stopped": Error(409, "Stop the robot first."),
    "newer_stop": Error(409, "The robot was stopped again. Check it, then clear the stop."),
    "board_not_known": Error(503, "Control board not responding. The state of the robot is unknown."),
    "busy": Error(409, "The robot is busy. Try again in a moment."),
    "not_supported": Error(422, "This robot cannot do that."),
    "settings_refused": Error(409, "The settings file has an error. Fix it to move the robot."),
    "tilted": Error(409, "The robot is tilted. Set it on level ground first."),
    "part_missing": Error(409, "A sensor or part needed for this is not responding. See the active faults."),
    "motion_missing": Error(503, "The walking program is not running. Try again in a moment."),
    "joint_silent": Error(409, "A servo is not responding. Check its cable."),
    "joint_moving": Error(409, "A joint with its motor off is still moving. Wait until it stops, then try again."),
    "on_trial": Error(409, "This version is being checked. The robot can move once the check passes."),
    "wrong_posture": Error(409, "The robot is not in the right posture for that. Lie down or stand up first."),
    "walk_ended": Error(409, "The walk ended before its goal."),
    "motors_on": Error(409, "The motors must be off for that. Lie down first."),
    "guard_silent": Error(503, "The safety program is not responding. If the robot moves, turn off the power switch."),
    # sensors
    "no_data": Error(504, "No data from the sensor in time."),
    "sensor_missing": Error(503, "The sensor is not connected."),
    "not_installed": Error(503, "The camera library is not installed. See the guide."),
    "switched_off": Error(503, "Turned off in the settings."),
    # pictures and videos
    "recorder_missing": Error(503, "The recorder is not running. Try again in a moment."),
    "not_found": Error(404, "Not found."),
    "replay": Error(409, "This is a recording, not the robot. Nothing can be steered."),
    # Wi-Fi
    "wifi_wrong_password": Error(409, "The robot couldn't join: wrong Wi-Fi password."),
    "wifi_not_found": Error(409, "The robot couldn't join: network not found. Check the name."),
    "wifi_no_address": Error(409, "The robot joined the network but got no IP address."),
    "wifi_failed": Error(409, "The robot couldn't join the network. Check the password."),
    "wifi_in_use": Error(
        409,
        "The robot is using this Wi-Fi now. Without it, the robot joins another known network in range. "
        "If there is none, you need a network cable.",
    ),
    "wifi_last": Error(409, "This is the only Wi-Fi the robot knows. Without it, you need a network cable."),
    # update service
    "no_internet": Error(502, "Couldn't reach the update server."),
    "not_newer": Error(409, "Already on this version or a newer one."),
    "needs_host": Error(409, "This version needs a newer host system. Run the host script first."),
    "bad_signature": Error(409, "Update rejected: the file is damaged or not signed by this project."),
    "no_previous": Error(409, "No earlier version on the SD card."),
    "no_space": Error(507, "Not enough free space on the SD card."),
    "trial_failed": Error(409, "The new version failed its check. The robot is back on the previous one."),
    "internal": Error(500, "Internal error in the robot's software. See the logs."),
}

# Why something happened: `reason` of stops, of the end of control, of a lie-down and of an ending.
# A person or program may send words of its own as the reason of a Stop; those are not in this table.
REASONS: Mapping[str, str] = {
    # Stop
    "page_stop": "STOP was pressed in a browser.",
    "robot_button": "The stop button on the robot was pressed.",
    "asked": "A program or person asked for it.",
    "joint_blocked": "A joint did not follow its target. Something may be pressing against it.",
    "joint_silent": "A servo did not respond three times in a row.",
    "tilted": "The body was tilted more than allowed.",
    "walking_silent": "The walking program sent nothing for three cycles.",
    "own_body": "The arm and another part of the robot would have hit each other.",
    "board_silent": "The control board did not respond.",
    "restarted": "The computer restarted. Whether the robot had been stopped before is not known.",
    "own_fault": "The safety program detected an internal error.",
    # end of control
    "silent": "The client in control sent nothing in time.",
    "idle": "The client in control gave no command for 5 minutes.",
    "taken_over": "A browser took control.",
    "lay_down": "The robot lay down.",
    "new_key": "The key or password with which it had signed in was changed or deleted.",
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
    "shutting_down": "The robot's software is shutting down.",
    # end of the assistant's question
    "allowed": "The owner allowed it.",
    "not_now": "The owner declined.",
    "timeout": "Nobody answered within 60 seconds.",
    "gone": "The client that asked disconnected.",
}

# Reasons that had another word before the first release. Lists and notes on a robot may still hold the old one.
RENAMED: Mapping[str, str] = {"stop_button": "page_stop", "button_k1": "robot_button"}

# What is wrong now: `warnings` in the state. `part` names the joint; without it, all of them are meant, or the robot.
WARNINGS: Mapping[str, str] = {
    "servo_warm": "A servo is warm. No walking until it has cooled.",
    "servo_hot": "A servo is too hot. The robot lies down and waits until it has cooled.",
    "no_temperature": "A servo reports no temperature.",
    "battery_warning": "The battery is getting low.",
    "battery_low": "The battery is too low to walk.",
    "battery_empty": "The battery is empty. Charge it.",
    "battery_flat": "The battery is almost flat. The computer is shutting down.",
    "supply_off": "The servos have no power.",
    "no_tilt": "No data from the IMU. The robot will not start a new walk.",
    "servo_exchanged": "This servo was replaced since calibration. The robot moves slightly less accurately.",
    "settings_refused": "The settings file has an error. The last valid settings are in use, and the robot does "
    "not move.",
    "limits_disagree": "The settings exceed the limits of this robot. The robot does not move.",
    "motion_missing": "The walking program is not running.",
    "motor_off": "The motor of this joint is off.",
    "joint_pushed": "This joint was pushed out of position while the robot was at rest. It stays there until the "
    "next movement.",
    "part_missing": "A part of this robot is not responding.",
    "on_trial": "This version is being checked. The robot does not move.",
    "board_silent": "Control board not responding.",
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
    "button": "the stop button on the robot",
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
