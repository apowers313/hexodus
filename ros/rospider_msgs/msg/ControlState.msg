# What the robot does, who drives it, and why it stopped. A released type is never edited: a changed one gets a new name.
# All codes are those of contracts/errors.json, which has a sentence for each.

std_msgs/Header header

string status            # watching, ready, moving, settling, stopped, lying_down, not_known
string force             # holding, limp, mixed, not_known
string posture           # standing, lying, other, not_known
string supply            # of the servos: on, off, not_known

bool in_control          # ROS programs hold control
string holder_kind       # page, program, ros, assistant; empty: nobody is in control
string holder_name

string last_end_reason   # why the last client in control lost it or gave it back; empty: nobody has yet
string last_end_kind     # who that client was
string last_end_name

builtin_interfaces/Time last_stop   # zero: the robot was not stopped since its start
string last_stop_reason             # a code, or the words of the person or program
string last_stop_kind               # who stopped it
string last_stop_name
string last_stop_joint              # the joint that was the cause, if one was

string[] warnings        # codes
string[] warning_joints  # for each warning the joint it is about, or empty

string[] cannot          # actions that are refused now, also to a client in control: arm, walk, pose, joints, stand, lie_down
string[] cannot_why      # for each of them the code

bool gripped             # the gripper holds something
float32 lie_down_in      # seconds until the robot lies down by itself; not a number: it will not
