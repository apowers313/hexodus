// The guard without its surroundings: rules, lease, plans and limits. Time, packets and lines are handed in, so a day
// of heat passes in milliseconds in a test. One thread, no locks.
#pragma once

#include <array>
#include <map>
#include <nlohmann/json.hpp>
#include <optional>
#include <span>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "core/authority.hpp"
#include "core/health.hpp"
#include "core/limiter.hpp"
#include "core/messages.hpp"
#include "core/notes.hpp"
#include "core/player.hpp"
#include "core/robot.hpp"
#include "drivers/driver.hpp"

namespace hexodus::guard {

enum class Status : std::uint8_t { watching, ready, moving, settling, stopped, lying_down, not_known };
enum class Posture : std::uint8_t { standing, lying, other, not_known };
enum class Action : std::uint8_t { arm, walk, pose, joints, stand, lie_down, motors_off, clear_stop, lock };

class Outbox {  // the way to the clients; never waits
 public:
  enum class Kind : std::uint8_t { state, event };  // a state may be skipped, an event never
  Outbox() = default;
  Outbox(const Outbox&) = delete;
  Outbox& operator=(const Outbox&) = delete;
  virtual ~Outbox() = default;
  virtual void send(ClientNumber client, const std::string& line, Kind kind) = 0;
  virtual void close(ClientNumber client) = 0;  // what was sent before still goes out
  virtual std::int64_t skipped() const = 0;     // states, since the start
  virtual void log(const std::string& line) = 0;
};

struct Surroundings {
  std::string boot, release;
};

class Core final : public EventSink {
 public:
  Core(const Robot& robot, BoardDriver& driver, Outbox& out, Notes& notes, Surroundings around);

  // Connections. False: there are too many; the caller says `busy` and closes.
  bool connected(ClientNumber client, Door door, Time now);
  void disconnected(ClientNumber client, Time now);
  // All lines that came at once. Every Stop among them is obeyed first.
  void lines(std::span<const std::pair<ClientNumber, std::string>> lines, Time now);
  void line_too_long(ClientNumber client, Time now);

  Time next() const;    // when step() must be called at the latest
  void step(Time now);  // does what is due
  void port_gone(Time now);
  void set_on_trial(bool on_trial) { on_trial_ = on_trial; }  // a release on trial does not arm (15.1)
  void end(Time now);  // the program is told to end: come to rest, lie down, let go
  bool ended() const { return ended_; }
  RoundNumber round() const { return rounds_.number(); }

  // From the driver
  void heard(Time now) override;
  void reading(const Reading& reading) override;
  void imu(const ImuSample& sample) override;
  void battery(double volts, Time taken) override;
  void supply(Supply supply) override;
  void stop_button(Time now) override;
  void gamepad(const Gamepad& pad) override { gamepad_ = pad; }
  void fault(Fault fault) override;

 private:
  struct Client {
    ClientNumber number = 0;
    Door door = Door::watch;
    Party who;
    bool speaks = false;  // for somebody: false on the shared connection of the web program
    bool greeted = false, wants_state = true;
    Time since = 0;
    int messages = 0;         // in this round; below 0 after a late one
    std::string lost_reason;  // why its last lease ended
    std::optional<Party> lost_by;
  };
  struct Refusal {
    std::string_view code;  // empty: allowed
    std::string part;
    std::optional<Range> allowed;
    std::optional<Holder> holder;
    explicit operator bool() const { return !code.empty(); }
  };
  struct Waiting {  // a command whose result comes later
    enum class For : std::uint8_t { take, arm, lie_down, clear_stop, allow };
    For what;
    ClientNumber client;
    std::optional<std::int64_t> id;
    ClientNumber assistant = 0;
    bool settles = false;            // until the robot is at rest
    std::optional<Time> reads_from;  // until every joint has answered after this time
    Angles seen{};                   // where the joints were the last time that all had answered
    Time first_seen = 0;
  };
  struct WishInForce {
    std::array<double, 3> velocity{};
    std::array<std::optional<double>, 3> pose;
    Angles joints;                                   // of the joints that may be moved directly
    std::vector<std::pair<JointIndex, double>> leg;  // the leg that moves alone. Empty: all stand
    double within = 0.1;
    std::optional<Until> until;
    std::optional<std::string> gait;  // none: the walking program chooses
    std::optional<JointIndex> touch;  // of `leg`: may pass its limits slowly (10.5)
    bool operator==(const WishInForce&) const = default;
  };
  enum class Playing : std::uint8_t { nothing, stand, lie_down, rest_limb, ending };
  enum class LyingPhase : std::uint8_t { sound, motion, release };

  // core.cpp: rounds and the state machine
  int rounds_passed(Time now) const;  // since this one began, at least 1
  void begin_round(Time now, bool at_once);
  void expire(Time now);
  void judge(Time now);
  void judge_tilt(Time now);
  void judge_joints(Time now);
  void judge_heat();
  void judge_battery(Time now);
  void judge_lying(Time now);
  void judge_nobody(Time now);
  std::string_view must_lie(Time now, bool& limb_only) const;  // why, or nothing
  JointSet advance(Time now);                                  // works out the targets; returns the joints to send
  JointSet advance_moving(Time now);
  bool lift_limb();
  void fold();
  bool limb_away() const;
  std::vector<Step> limb_home() const;
  std::vector<Step> tidy(bool body, bool walk);  // what must come back to its place before a movement; may be empty
  void hold_still();
  void pin_pushed(Time now);
  JointSet advance_ready();
  JointSet advance_settling(Time now);
  JointSet advance_lying(Time now);
  void finish_start(Time now);
  void latch(const Party& by, std::string reason, std::optional<JointIndex> part, Time now);
  void clear_stop(Client& client, Time now);
  void settle(std::string_view reason, const std::optional<Party>& by, Time now);
  void settled(Time now);
  void lose_control(std::string_view reason, const std::optional<Party>& by, Time now);
  void end_permission(std::string_view reason, Time now);
  const Holder& give_control(Client& client, Time now);
  void start_waiting(Waiting waiting, Time now);
  void check_waiting(Time now);
  std::optional<JointIndex> still_moving(Waiting& waiting, Time now) const;
  void finish_waiting(Time now);
  void cancel_waiting(const Refusal& why, Time now);
  nlohmann::json stored_in_servos() const;  // `offsets` and `stored_limits`, for hello and for the event
  // Holds every joint where it is (10.3, rule 2), also one outside its limits (rule 9).
  bool adopt_targets(Refusal& why, bool to_lie_down, Time now);
  bool does_without(JointIndex joint) const;
  void arm(const Holder& holder, Time now);
  void wake(JointIndex joint);
  JointSet spare(Time now);
  double told(JointIndex joint) const;  // the target as the servo gets it
  std::optional<JointIndex> outside() const;
  double notice() const { return lying_by_ && lying_by_->kind == "page" ? 0 : kSoundShort; }  // before a lie-down
  void forget(const JointSet& joints);
  bool must_come_down() const;
  void begin_lying(std::string_view reason, double sound, bool limb_only, Time now);
  bool far_from_target(JointIndex joint) const;
  bool stands_at(JointIndex joint, double target, bool holds, double behind = 0) const;
  JointSet read_on_their_way(Time now) const;
  void play_lying();
  void let_go(const JointSet& joints, Time now);
  void repeat_let_go(Time now);
  std::optional<JointIndex> doubtful(Time now) const;
  bool ask_first(Time now);
  void answered_first(const Reading& reading);
  void doubt_power(Time now);
  void power_lost(Time now);
  void board_silent(Time now);
  void look_after_port(Time now);
  void pass_on_assistant(Time now);
  void hold_everything();  // forgets every movement; the servos stay as they are
  void drop(ClientNumber client, Time now);
  Client* motion_client();
  // Begins it, unless a more important one plays. It is played as often as fits whole into `lead` seconds, at least
  // once.
  void play(Chime chime, Time now, double lead = 0);
  void play_on(Time now);  // each round sends the note that is due
  void silence() {
    tune_ = {};
    tune_until_ = note_until_ = 0;
  }
  void tell_condition(Time now);
  void warn(Time now);
  void show(Time now);

  // commands.cpp
  void command(Client& client, const Command& command, Time now);
  Refusal check_kind(const Client& client, const Command& command) const;
  Refusal check_sender(const Client& client, const Command& command, Time now) const;
  void done(const Client& client, const Command& command, Time now);  // accepted, nothing more to say
  static void introduce(Client& client, const Command& hello);
  void hello(Client& client, const Command& command, Time now);
  void take(Client& client, const Command& command, Time now);
  void wish(Client& client, const Command& command, Time now);
  // `tidies`: the robot moves something to its place first, so only the targets themselves are looked at.
  Refusal check_wish(const Command& command, WishInForce& wish, bool tidies);
  Refusal check_arm(const Command& command, const WishInForce& wish, const Angles& legs);
  std::optional<Touch> touch_of(JointIndex joint) const;  // how far a touch may lead it; none: it has no end of its own
  void let_touch();                                       // tells the player what the present wish names
  Refusal refuse_wish(const Command& command) const;
  bool begin_tidy(const Command& command);
  void end_tidy(Time now);
  void stand(Client& client, const Command& command, Time now);
  void lie_down(Client& client, const Command& command, Time now);
  void motors_off(Client& client, const Command& command, Time now);
  void try_chime(Client& client, const Command& command, Time now);
  void allow_assistant(Client& client, const Command& command, Time now);
  void stop(Client& client, const Command& command, Time now);
  void lock(Client& client, const Command& command, Time now);
  void plan(Client& client, Plan plan, Time now);
  Refusal refuse(Action action) const {  // the one answer for a command and for `cannot`
    const Refusal why = refuse_by_state(action);
    return why ? why : refuse_by_rules(action);
  }
  Refusal refuse_by_state(Action action) const;    // before the lease and the age of a command are looked at
  Refusal refuse_by_rules(Action action) const;    // after that
  Refusal refuse_holding(bool to_lie_down) const;  // reasons not to make limp servos hold

  // state.cpp: what clients are told
  void answer(ClientNumber client, const std::optional<std::int64_t>& id, nlohmann::json more, Time now);
  void refused(ClientNumber client, const std::optional<std::int64_t>& id, const Refusal& why, Time now);
  void event(std::string_view what, nlohmann::json more, Time now);
  nlohmann::json state(Time now);
  nlohmann::json leg_wished() const;  // joint and angle; empty when all legs stand
  void tell_clients(Time now);
  void tell_motion(Time now);

  Client* find(ClientNumber client);
  const StopRecord* latched() const { return stopped_ && last_stop_ ? &*last_stop_ : nullptr; }
  bool person_stopped() const;
  void note_stop() {
    if (!notes_.stop(latched(), will_)) out_.log("a restarted guard would not know whether a stop is latched: no note");
  }
  // The sensor may fall silent after the robot was tilted. Then a person who looks at it decides, not the old value.
  bool counts_as_tilted(Time now) const;
  bool holds() const { return health_.supply() != Supply::off && health_.holds(); }
  bool wants_plans() const;
  Posture posture() const;
  bool in_posture(const std::vector<Step>& list) const;
  static constexpr double kSoundAlone = 2;    // s before the robot moves by itself
  static constexpr double kSoundShort = 0.5;  // s of sound before a movement that no page asked for

  JointSet all() const;
  JointSet told_to_hold() const;
  std::string_view line_of_status() const;

  const Robot& robot_;
  BoardDriver& driver_;
  Outbox& out_;
  Notes& notes_;
  Surroundings around_;
  bool on_trial_ = false;
  Health health_;
  Player player_;
  Limiter limiter_;
  Authority authority_;
  Rounds rounds_;
  std::map<ClientNumber, Client> clients_;
  Notes::Found found_;
  double lie_down_after_ = robot_.lie_down_after;  // the page may set another one while this runs

  Status status_ = Status::not_known;
  bool stopped_ = false;                 // a stop is latched
  std::optional<StopRecord> last_stop_;  // also after it was cleared
  bool armed_ = false;
  bool stood_up_ = false;  // the posture counts as standing until the robot lies down or a carrying servo goes limp
  Playing playing_ = Playing::nothing;
  Playing folds_ = Playing::nothing;  // while `playing_` is stand: the list it plays before it rises, if any
  bool rises_ = true;                 // false: it stands, and only something was out of its place
  std::optional<Command> then_;       // `rest_limb` while it moves: something comes back to its place, and then this
  Angles tidied_;                     // where that ended the last time: from there it is not tried again
  std::string last_plan_lease_;       // goes back in the plans, also while the robot settles
  bool gave_up_plans_ = false;
  bool played_ending_ = false;
  WishInForce wish_;
  std::optional<std::array<double, 3>> walking_;  // as the last plan had it
  std::optional<Walked> walked_;
  std::optional<RoundNumber> wish_told_;  // the round in which motion heard of the present wish
  std::string settle_reason_;
  std::optional<Party> settle_by_;
  std::optional<RoundNumber> end_by_;
  std::optional<Path> restart_ending_;
  std::optional<Waiting> waiting_;
  bool lie_when_settled_ = false;

  LyingPhase phase_ = LyingPhase::sound;
  Time phase_until_ = 0;
  Time lying_since_ = 0;
  std::string lying_reason_;  // empty: somebody asked
  std::optional<Party> lying_by_;
  bool rest_limb_first_ = false;
  PersonsWill will_;
  std::optional<Time> nobody_since_;
  bool nobody_sounded_ = false;
  std::array<Tune, kChimes.size()> chimes_ = robot_.chimes;  // the page may set others while this runs
  Chime chime_ = Chime::trial;                               // the last one that began
  std::span<const Note> tune_;                               // its notes; empty when all are sent
  std::size_t note_ = 0;
  int tune_times_ = 0;
  double tune_every_ = 0;
  Time tune_began_ = 0, tune_until_ = 0, note_until_ = 0;
  Tune trial_;
  bool ready_due_ = false;  // the computer has started, and the robot has not said yet that it can be used
  std::optional<Time> low_told_;

  Time sound_until_ = 0;  // before a movement that needs one: stand-up of a program, ending after a restart
  std::optional<Time> assistant_waits_;                            // its first wish is passed on then
  std::optional<Time> assistant_moves_;                            // since
  std::optional<std::pair<WishInForce, Command>> assistant_wish_;  // and as it came
  bool assistant_done_ = false;                                    // its wishes count as empty until one is
  std::optional<ClientNumber> lock_;

  struct OffCode {
    std::string code;
    JointSet joints;
    Time now;
    RoundNumber stop;
    Posture posture;
  };
  std::optional<OffCode> off_code_;
  JointSet letting_go_;
  JointSet released_;  // told to let go; since then no target, and no answer that it did
  Time let_go_again_ = 0;
  int let_go_tries_ = 0;
  JointSet known_;                 // joints with a last target
  JointSet to_pin_, pinned_;       // joints far from their target: to be held, and held, where they are
  JointSet pushed_;                // something pushed them away at rest, since the last movement
  std::vector<int> limp_unasked_;  // readings in a row
  Time hold_again_until_ = 0;      // something moved a joint at rest: until then all targets are sent again
  struct Spared {                  // an arm joint at rest (10.3, rule 13)
    double asked = 0;              // its target
    Time since = 0;                // when that last changed
    double by = 0;                 // how far from it the servo is told to stay instead
    bool tried = false;            // once for each target
    double seen = 0;               // the last reading but one, or the last
    Time seen_at = 0;
  };
  std::vector<Spared> spared_;
  JointSet mute_;                          // said to be silent since a servo or the motion sensor was last heard
  bool power_doubted_ = false;             // until a servo answers again
  Time look_until_ = 0;                    // how long to wait at most to learn whether they still hold
  bool motion_missed_ = false;             // motion data was interrupted, and no servo has said since that it holds
  Time motion_last_ = 0;                   // the last motion data, or when a servo said so
  JointSet fell_silent_;                   // the same for a single servo
  std::optional<JointIndex> asked_first_;  // this servo must answer before the next round
  Time asked_at_ = 0;
  int unanswered_ = 0;     // such questions since the last round
  JointSet asked_;         // since the last round
  JointSet unheard_;       // did not answer the last time it was asked
  JointSet known_silent_;  // since they last answered this was acted on

  bool board_heard_ = false;  // since the start or the last silence
  bool started_ = false;      // the first look at all joints is over
  Time board_last_ = 0, board_since_ = 0;
  bool reopened_ = false;
  bool port_open_ = false;
  Time port_next_ = 0, port_since_ = 0;
  std::string port_trouble_;

  JointSet locked_hot_;
  bool locked_battery_ = false, low_battery_ = false;
  bool warn_battery_ = false;  // for people only: no rule asks for it
  std::optional<Time> flat_since_;
  bool flat_ = false;
  bool tilted_ = false;
  Time level_since_ = 0;
  std::map<std::pair<std::string_view, std::optional<JointIndex>>, std::optional<double>> warnings_;

  Time next_round_ = 0;
  std::optional<Time> tell_motion_at_;
  bool round_at_once_ = false;
  bool in_round_ = false;
  int misses_ = 0;  // rounds in a row without a plan in time
  bool ending_program_ = false, lay_before_end_ = false, ended_ = false;
  Player::Used used_ = Player::Used::none;
  std::optional<PlanFault> plan_fault_;
  std::array<double, 3> moved_{};
  bool gripped_ = false;
  std::vector<ImuSample> imu_state_, imu_motion_;  // not yet told
  std::optional<Gamepad> gamepad_;
  std::string second_line_;
  std::optional<ClientNumber> line_owner_;
  struct {
    std::int64_t rounds_late = 0, longest_round_us = 0, plans_missed = 0, held_up = 0, plans_refused = 0,
                 readings_failed = 0, bad_checksums = 0;
  } count_;
};

std::string_view text(Status status);
std::string_view text(Posture posture);
std::string_view text(Force force);
std::string_view text(Supply supply);
constexpr std::array kActions = {Action::arm,        Action::walk,       Action::pose,
                                 Action::joints,     Action::stand,      Action::lie_down,
                                 Action::motors_off, Action::clear_stop, Action::lock};
std::string_view text(Action action);

}  // namespace hexodus::guard
