// Every sentence the page makes from the robot's state. No drawing and no connection here.
import errors from '../../../contracts/errors.json' with { type: 'json' };
import type { Calibration, RobotInfo } from '../contract/http.ts';
import type { Event, Party, Result, State } from '../contract/live.out.ts';
import type { View } from './live.ts';

export type Level = 'warning' | 'caution';
export interface Fault {
  /** the same cause has the same key as long as it lasts */
  key: string;
  level: Level;
  title: string;
  /** what the robot did, then what to do */
  more: string;
  /** where the part has its page, and what the button to it says */
  link: string;
  view: string;
  /** names of the parts to mark: joints, `tilt`, `battery`, a sensor */
  parts: string[];
  facts: [string, string][];
  /** the highest temperature of its part, for the color of the temperatures in its texts */
  limit?: number;
}

export const deg = (radians: number) => Math.round((radians * 180) / Math.PI);
export const upper = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
export const lower = (text: string) => text.charAt(0).toLowerCase() + text.slice(1);
/** `look_ahead` as people read it */
export const readable = (code: string) => upper(code.replaceAll('_', ' '));
export const count = (n: number, one: string, more: string) => `${n} ${n === 1 ? one : more}`;

export const jointOf = (info: RobotInfo, name: string | undefined) => info.joints.find((j) => j.name === name);
export const legOf = (info: RobotInfo, joint: string | undefined) =>
  info.legs.find((leg) => joint !== undefined && leg.joints.includes(joint));
export const jointTitle = (info: RobotInfo, name: string | undefined) =>
  jointOf(info, name)?.title ?? readable(name ?? 'A part');
/** The mean of what the tilt sensor sent while the robot lay still on level ground. */
export function tiltOf(samples: State['imu']): Calibration['tilt'] {
  const mean = (k: number) => samples.reduce((sum, s) => sum + (s[k] ?? 0), 0) / Math.max(1, samples.length);
  return { turn: [mean(1), mean(2), mean(3)], acceleration: [mean(4), mean(5), mean(6)] };
}
/** "Servo 7, left front knee": the number that finds it on the robot, and the joint. */
export function servoOf(info: RobotInfo, name: string): string {
  const servo = jointOf(info, name)?.servo;
  const title = jointTitle(info, name);
  return servo === undefined ? title : `Servo ${servo}, ${lower(title)}`;
}
/** The same within a sentence, short: "servo 7". */
const servoIn = (info: RobotInfo, name: string | undefined) => {
  const servo = jointOf(info, name)?.servo;
  return servo === undefined ? lower(jointTitle(info, name)) : `servo ${servo}`;
};
/** Several of them: "servos 5, 3 and 1". */
function servosIn(info: RobotInfo, names: string[]): string {
  const numbers = names.flatMap((name) => jointOf(info, name)?.servo ?? []);
  if (names.length < 2 || numbers.length < names.length) return names.map((name) => servoIn(info, name)).join(', ');
  return `servos ${numbers.slice(0, -1).join(', ')} and ${numbers.at(-1)}`;
}
/** "Left front knee (servo 1)", where the title comes first. */
export const numbered = (joint: { title: string; servo?: number }) =>
  joint.servo === undefined ? joint.title : `${joint.title} (servo ${joint.servo})`;
/** Joints that may be moved one by one: the arm and its gripper. */
export const isLimb = (info: RobotInfo, joint: string) => jointOf(info, joint)?.direct === true;
export const linkOf = (joint: string) => `/servos/${joint}`;
export const viewOf = (info: RobotInfo, joint: string) =>
  isLimb(info, joint) ? 'View arm' : legOf(info, joint) ? 'View leg' : 'View servo';

// ---------------------------------------------------------------- who

export function nameOf(party: Party): string {
  if (party.kind === 'program') return `Program ${party.name}`;
  if (party.kind === 'assistant') return 'Assistant';
  if (party.kind === 'ros') return 'ROS';
  return party.name;
}
/** Who is in control, when it is not this page. */
export function other(view: View): { name: string; kind: Party['kind'] } | null {
  const holder = view.state?.holder;
  if (!holder || holder.client === view.hello?.client) return null;
  return { name: holderName(holder, view.hello?.name), kind: holder.kind };
}
/** `me`: the name of this computer. */
const holderName = (holder: Party, me: string | undefined) =>
  holder.kind === 'page' && holder.name === me ? 'Another window' : nameOf(holder);

// ---------------------------------------------------------------- state

export type Sign =
  | 'spin' | 'offline' | 'device' | 'check' | 'ring' | 'dot' | 'arrow' | 'octagon' | 'warning' | 'caution' | 'assistant'
  | 'link' | 'battery' | 'clock' | 'question' | 'plug' | 'cross' | 'minus' | 'plus' | 'info' | 'download' | 'camera' | 'video'; // prettier-ignore

/** No value on the page can be trusted: no connection, or a Stop that nobody has answered. */
export const blind = (view: View) => view.link !== 'on' || !view.state || view.stop === 'wait' || view.stop === 'fail';
/** Nothing about joints, tilt and battery is known. Camera, lidar and computer do not need the control board. */
export const bodyUnknown = (view: View) => blind(view) || view.state?.status === 'not_known';
export const lost = (view: View) => view.link === 'lost' || view.link === 'trying';
/** What makes the robot fold before it stands up: the guard's own rule (posture_within), so that the page can say it. */
export const outOfPlace = (state: State, info: RobotInfo) =>
  state.posture === 'other' ||
  (state.posture === 'lying' &&
    Object.entries(Object.values(info.poses)[0] ?? {}).some(([name, at]) => {
      const now = state.measured[info.joints.findIndex((j) => j.name === name)];
      return typeof now === 'number' && Math.abs(now - at) > 0.35;
    }));
/** Before it stands up the robot folds what lies out of place: it plays the list of lying down, but stays in control. */
export const folding = (state: State) => state.status === 'moving' && state.playing === 'lie_down';
export const busyMoving = (state: State | undefined) =>
  state?.playing === 'stand' || state?.status === 'lying_down' || (state !== undefined && folding(state));
/**
 * Why an action is refused, for whether its button is there. While another command waits for the servos or the last
 * step ends, everything is refused for a moment: a button that went away then would take the user's hold with it.
 */
export function refusal(state: State | undefined, action: keyof State['cannot']) {
  const why = state?.cannot[action];
  return why === 'busy' && !busyMoving(state) ? undefined : why;
}
/** The motors have let go. A robot that was halted while it stood up lies there and still holds. */
export const isDown = (state: State) => state.force === 'limp';

const DIRECTIONS = [
  ['Walking forward', 'Walking backward'],
  ['Stepping left', 'Stepping right'],
  ['Turning left', 'Turning right'],
] as const;
export function walkingWords(velocity: readonly number[]): string {
  // a turn of 1 rad/s counts as much as 0.3 m/s
  const sizes = [velocity[0] ?? 0, velocity[1] ?? 0, (velocity[2] ?? 0) * 0.3];
  const sideways = Math.abs(sizes[0] ?? 0) < 1e-3;
  const best = sideways ? (Math.abs(sizes[1] ?? 0) >= Math.abs(sizes[2] ?? 0) ? 1 : 2) : 0;
  const value = sizes[best] ?? 0;
  if (Math.abs(value) < 1e-3) return '';
  return DIRECTIONS[best][value > 0 ? 0 : 1];
}
function doing(view: View, state: State): string {
  if (state.status !== 'moving') return '';
  if (state.playing === 'rest_limb') return 'Moving into place';
  if (view.motion) return view.motion.doing;
  const walking = (state.wish && walkingWords(state.wish.velocity)) || view.doing;
  if (walking) return walking;
  if (state.wish?.leg) return 'Moving a leg';
  return state.wish && Object.keys(state.wish.joints).length > 0 ? 'Moving the arm' : 'Moving';
}
export function stateWords(view: View): [Sign, string] {
  const { state } = view;
  if (view.stop === 'sent' || view.stop === 'wait') return ['spin', 'Sending stop...'];
  if (view.link === 'trying') return ['spin', 'Reconnecting...'];
  if (view.link === 'lost') return ['offline', 'No connection'];
  if (!state) return ['spin', 'Connecting...'];
  if (state.status === 'not_known' || view.stop === 'fail')
    return ['question', state.warnings.some((w) => w.code === 'board_silent') ? 'Control board silent' : 'No data'];
  if (state.status === 'lying_down') return ['arrow', 'Lying down...'];
  if (folding(state)) return ['arrow', 'Folding legs...'];
  if (state.playing === 'stand') return ['arrow', 'Standing up...'];
  if (view.stopping) return ['spin', 'Stopping...'];
  if (state.status === 'stopped') return ['octagon', 'Stopped'];
  if (state.supply === 'off') return ['plug', 'Servo power off'];
  if (isDown(state) && state.cannot.stand === 'locked_hot') return ['clock', 'Cooling down'];
  if (isDown(state) && state.cannot.stand === 'locked_battery') return ['battery', 'Battery empty'];
  const words = doing(view, state);
  if (words) return ['arrow', words];
  if (isDown(state)) return ['ring', 'Motors off'];
  if (state.posture === 'standing') return ['dot', 'Standing'];
  return state.force === 'not_known' ? ['question', 'No data'] : ['dot', 'Motors on'];
}

// ---------------------------------------------------------------- faults

export interface Around {
  /** names of the sensors of which the robot says that they give nothing */
  silent?: string[];
  mistakes: { file: string; line?: number; reason: string }[];
}
const LEVEL: Record<string, Level> = {
  servo_hot: 'warning', battery_empty: 'warning', battery_flat: 'warning', settings_refused: 'warning',
  limits_disagree: 'warning', board_silent: 'warning', tilted: 'warning', motor_off: 'warning', part_missing: 'warning',
}; // prettier-ignore

/** The warnings the robot sends and the few that only this page can see, worst first. One cause gives one entry. */
export function faultsNow(view: View, info: RobotInfo, around: Around): Fault[] {
  const { state } = view;
  if (!state || blind(view)) return [];
  const byCode = new Map<string, typeof state.warnings>();
  for (const w of state.warnings) byCode.set(w.code, [...(byCode.get(w.code) ?? []), w]);
  // a motor that is off while its fellows hold; when all are off that is no fault
  if (state.force === 'limp') byCode.delete('motor_off');
  if (byCode.has('servo_hot')) byCode.delete('servo_warm');
  if (byCode.has('battery_empty')) byCode.delete('battery_low');

  const down = isDown(state);
  /** Heat or an empty battery makes the robot lie down; after a Stop on the way it waits for a person. */
  const lies = down
    ? 'The robot lay down to protect it.'
    : state.status === 'stopped'
      ? 'Let the robot lie down.'
      : 'The robot lies down to protect it.';
  const found: Fault[] = [];
  const add = (key: string, level: Level, title: string, more: string, rest: Partial<Fault> = {}) =>
    found.push({
      key,
      level,
      title,
      more,
      link: '/settings/maintenance',
      view: 'View system check',
      parts: [],
      facts: [],
      ...rest,
    });

  for (const [code, list] of byCode) {
    const first = list[0];
    const joint = jointOf(info, first?.part);
    const title = jointTitle(info, first?.part);
    const text = (errors.warnings as Record<string, string>)[code] ?? readable(code);
    const parts = list.flatMap((w) => (w.part ? [w.part] : []));
    const heat = first?.value ?? (joint && state.temperature[info.joints.indexOf(joint)]) ?? undefined;
    const at: Partial<Fault> = joint
      ? {
          parts,
          link: linkOf(joint.name),
          view: viewOf(info, joint.name),
          limit: joint.temperature?.[1],
          facts: [
            ...(joint.servo === undefined ? [] : [['Servo', String(joint.servo)] as [string, string]]),
            ...(heat === undefined || !code.startsWith('servo_')
              ? []
              : [['Temperature', `${Math.round(heat)} C`] as [string, string]]),
            ...(joint.temperature && code.startsWith('servo_')
              ? [['Limit', `${joint.temperature[code === 'servo_hot' ? 1 : 0]} C`] as [string, string]]
              : []),
          ],
        }
      : { parts };
    const volts = ((state.battery.judged ?? first?.value)?.toFixed(1) ?? '?') + ' V';
    const battery: Partial<Fault> = { parts: ['battery'], facts: [['Voltage', volts]] };
    const several = list.length > 1;
    switch (code) {
      case 'joint_pushed':
        add(code + title, 'caution', `${title} was pushed`, 'It stays where it is until the next movement.', at);
        break;
      case 'servo_warm':
        add(
          code + title,
          'caution',
          `${title} is warm${heat === undefined ? '' : ` (${Math.round(heat)} C)`}`,
          'Let it cool before walking.',
          at,
        );
        break;
      case 'servo_hot':
        if (joint?.direct && !down)
          add(
            code + title,
            'warning',
            `${title} motor overheated${heat === undefined ? '' : ` (${Math.round(heat)} C)`}`,
            'The arm is resting.',
            at,
          );
        else
          add(code + title, 'warning', `${title} overheated`, lies, {
            ...at,
            facts: [
              ...(at.facts ?? []),
              [
                'Usual causes',
                joint?.direct
                  ? "Holding something for a long time, or a joint that can't move freely"
                  : "Standing for a long time, or a leg that can't move freely",
              ],
            ],
          });
        break;
      case 'battery_warning': {
        const charge = `${state.battery.charge ?? first?.value}%`;
        add(code, 'caution', `Battery low (${charge})`, down ? 'Charge it before standing up.' : 'Walk the robot to where it can lie down.', {
          parts: ['battery'],
          facts: [['Charge, about', charge], ['Warns below', `${info.battery?.warning}%`]],
        }); // prettier-ignore
        break;
      }
      case 'battery_low':
        add(
          code,
          'caution',
          `Battery too low to walk (${volts})`,
          down ? 'Charge it before standing up.' : 'Lie down and charge it.',
          battery,
        );
        break;
      case 'battery_empty':
        add(code, 'warning', 'Charge the battery', lies, {
          ...battery,
          facts: [['Voltage', volts], ['Note', 'Do not charge a pack that reads below 9 V.']],
        }); // prettier-ignore
        break;
      case 'supply_off':
        add(code, 'caution', 'The servos have no power', switchOn(info), { parts: ['battery'] });
        break;
      case 'settings_refused': {
        const mistake = around.mistakes[0];
        const where = mistake?.line === undefined ? '' : ` in line ${mistake.line}`;
        add(code, 'warning', `Settings file has an error${where}`, 'Fix it to move the robot.', {
          facts: mistake
            ? [
                ['File', mistake.file],
                ...(where ? [['Line', String(mistake.line)] as [string, string]] : []),
                ['Reason', upper(mistake.reason)],
              ]
            : [],
        });
        break;
      }
      case 'servo_exchanged':
        add(
          code,
          'caution',
          several
            ? `${list.length} servos are not those that were calibrated`
            : `${joint ? numbered(joint) : title} has another servo`,
          'The robot moves all the same, a little less exactly.',
          at,
        );
        break;
      case 'motor_off': {
        const leg = legOf(info, first?.part);
        add(
          code + title,
          'warning',
          `${leg ? leg.title + ' leg' : title} failed`,
          `Check ${servosIn(info, parts)} before standing up.`,
          at,
        );
        break;
      }
      case 'no_temperature':
        add(
          code,
          'caution',
          several ? `${list.length} servos send no temperature` : `${title} sends no temperature`,
          `The robot will not start a new walk. Check the cable${several ? 's' : ` of ${servoIn(info, first?.part)}`}.`,
          at,
        );
        break;
      case 'part_missing':
        add(
          code + (first?.part ?? ''),
          'warning',
          `${joint ? title : readable(first?.part ?? 'A part')} doesn't answer`,
          joint ? `Check the cable of ${servoIn(info, joint.name)}.` : 'Check its cable.',
          at,
        );
        break;
      case 'board_silent':
        add(
          code,
          'warning',
          "The control board doesn't answer",
          "The robot can't be moved or stopped from this page. Before you touch it, turn off its power switch: if it stands, it drops. Then check the USB cable and switch it on again.",
          {
            parts: ['battery', 'tilt'],
          },
        );
        break;
      case 'tilted':
        add(code, 'warning', 'Robot is tilted', 'Set it on level ground.', {
          parts: ['tilt'],
          view: 'View system check',
        });
        break;
      default: {
        const [what = text, ...todo] = text.split(/(?<=\.) /);
        add(code + (first?.part ?? ''), LEVEL[code] ?? 'caution', bare(what), todo.join(' '), at);
      }
    }
  }
  for (const { name, title, kinds } of info.sensors.filter((s) => around.silent?.includes(s.name))) {
    const [link, view] = kinds.includes('scan') ? ['/lidar', 'View lidar'] : ['/camera', 'View camera'];
    add(`silent ${name}`, 'caution', `${title} isn't sending data`, 'Check its cable.', { parts: [name], link, view });
  }
  if (view.weak)
    add('weak', 'caution', view.delay > 500 ? 'Connection too slow to drive' : 'Connection keeps breaking off', 'Move closer to the robot or your Wi-Fi router.', {
      parts: ['network'],
      facts: [['Latency', `${view.delay} ms`], ['Limit', '500 ms']],
    }); // prettier-ignore
  return found.sort((a, b) => Number(b.level === 'warning') - Number(a.level === 'warning'));
}
/** What the robot did by itself, and what a person is to do, from the sentences of a fault. */
export function didAndDo(more: string): [did: string, todo: string] {
  const all = more.split(/(?<=\.) /);
  const did = (s: string) => /^(The robot (?!can't)|The arm |It )/.test(s);
  return [all.filter(did).join(' '), all.filter((s) => !did(s)).join(' ')];
}
export const bare = (text: string) => text.replace(/\.$/, '');
export const switchOn = (info: RobotInfo) =>
  info.texts.supply_switch ? `Switch it on: ${info.texts.supply_switch}.` : 'Switch the servo power on.';
export const faultCount = (faults: Fault[]) => {
  const n = faults.filter((f) => f.level === 'warning').length;
  const words = [
    n && count(n, 'warning', 'warnings'),
    faults.length - n && count(faults.length - n, 'caution', 'cautions'),
  ];
  return words.filter(Boolean).join(', ') || 'No faults';
};

// ---------------------------------------------------------------- the banner while the robot is stopped

export interface StopInfo {
  title: string;
  body: string;
  link?: { to: string; label: string };
  lieDownFirst?: boolean;
}
export function stopInfo(view: View, info: RobotInfo, faults: Fault[]): StopInfo | null {
  const { state } = view;
  if (state?.status !== 'stopped') return null;
  const stop = state.last_stop;
  const down = isDown(state);
  const rest = down ? 'Motors off.' : state.posture === 'standing' ? 'Standing with motors on.' : 'Motors on.';
  const failed = faults.find((f) => f.key.startsWith('motor_off'));
  const part = jointTitle(info, stop?.part);
  const to = stop?.part ? { to: linkOf(stop.part), label: viewOf(info, stop.part) } : undefined;
  if (state.cannot.clear_stop === 'tilted')
    return { title: 'Stopped: robot is tilted', body: 'Support the body and set it on level ground.' };
  if (failed)
    return {
      title: `Stopped: ${lower(failed.title)}`,
      body: down ? failed.more : 'The robot is standing without it and may fall.',
      link: down ? { to: failed.link, label: failed.view } : undefined,
      lieDownFirst: !down,
    };
  if (view.clearFailed?.part) {
    const servo = servoIn(info, view.clearFailed.part);
    return {
      title: `Stopped: ${servo} didn't respond`,
      body: `${rest} Check ${servo}, then clear the stop.`,
      link: { to: linkOf(view.clearFailed.part), label: 'View servo' },
    };
  }
  switch (stop?.by.kind === 'guard' ? stop.reason : '') {
    case 'tilted':
      if (state.warnings.some((w) => w.code === 'no_tilt'))
        return {
          title: 'Stopped: robot was tilted',
          body: "The tilt sensor doesn't answer any more. Look at the robot. Clear the stop only when it stands level.",
        };
      return {
        title: 'Stopped: robot is level again',
        body: 'Make sure all feet are on the ground, then clear the stop.',
      };
    case 'joint_blocked':
      return {
        title: `Stopped: ${lower(part)} is blocked`,
        body: `${rest} Something may be pressing against ${servoIn(info, stop?.part)}. Move the robot free, then clear the stop.`,
        link: to,
      };
    case 'joint_silent':
      return {
        title: `Stopped: ${lower(part)} didn't respond`,
        body: `${rest} Check the cable of ${servoIn(info, stop?.part)}.`,
        link: to,
      };
    case 'restarted':
      return {
        title: 'Stopped: robot restarted',
        body: 'Somebody may have stopped it before. Look at the robot, then clear the stop.',
      };
    case 'own_body':
      return { title: 'Stopped: the arm was in the way', body: `${rest} Fold the arm, then go on.` };
    case 'walking_silent':
      return { title: 'Stopped: walking program failed', body: rest };
    case 'board_silent':
      return { title: "Stopped: control board didn't answer", body: rest };
    case 'own_fault':
      return {
        title: 'Stopped: safety program found a fault',
        body: `${rest} Download the logs to find out why.`,
      };
  }
  return { title: stoppedBy(stop?.by, view.hello?.name), body: rest };
}
/** Why a sensor gives nothing, as the robot says it. */
export const whyNothing = (code: string | undefined) =>
  (errors.errors as Record<string, { text: string }>)[code ?? '']?.text;
/** "Stopped" on the computer that did it, and on the others where it came from. */
/** Why the robot stopped itself, to follow "Stopped". */
export const whyOf = (reason: string | undefined) =>
  `: ${lower(bare((errors.reasons as Record<string, string>)[reason ?? ''] ?? 'fault'))}`;
export function stoppedBy(by: Party | undefined, me: string | undefined): string {
  if (!by || by.kind === 'guard' || (by.kind === 'page' && by.name === me)) return 'Stopped';
  if (by.kind === 'page') return `Stopped from ${by.name}`;
  if (by.kind === 'button') return 'Stopped at the robot';
  return `Stopped by ${by.kind === 'ros' ? 'ROS' : by.kind === 'program' ? `program ${by.name}` : 'assistant'}`;
}

// ---------------------------------------------------------------- refusals

const REFUSED: Record<string, string> = {
  busy: 'The robot is busy. Try again in a moment.',
  too_old: 'That took too long to reach the robot. Try again.',
  stopped: 'The robot is stopped. Clear the stop first.',
  not_armed: 'The robot is not ready to move. A motor may be off. Let it lie down, then stand up.',
  newer_stop: 'The robot was stopped again. Look at it, then clear the stop.',
  joint_silent: "A servo doesn't respond. Check its cable.",
};
export function sentence(
  result: Pick<Result, 'error' | 'message' | 'part' | 'allowed' | 'holder'>,
  info?: RobotInfo,
  me?: string,
): string {
  const { error = '', part, allowed, holder } = result;
  if (error === 'held_by_other' && holder) return `${holderName(holder, me)} is in control.`;
  if (error === 'own_body' && info) {
    const leg = info.legs.find((l) => l.name === part)?.title;
    const sensor = info.sensors.find((s) => s.name === part)?.title;
    const what = leg ? `${lower(leg)} leg` : lower(sensor ?? (part === 'body' ? "robot's body" : 'robot itself'));
    return `The arm would hit the ${what}. Go another way, or fold it first.`;
  }
  if (info && part && jointOf(info, part)) {
    const title = jointTitle(info, part);
    if (error === 'outside_limits' && allowed)
      return `${title} can't go that far. Its limits are ${deg(allowed[0])} and ${deg(allowed[1])} deg.`;
    if (error === 'locked_hot') return `${title} is too hot. Let it cool first.`;
    if (error === 'joint_moving') return `${title} is still moving. Let it come to rest, then try again.`;
    if (error === 'joint_silent' || error === 'part_missing')
      return `${title} doesn't respond. Check the cable of ${servoIn(info, part)}.`;
  }
  const known = (errors.errors as Record<string, { text: string }>)[error]?.text;
  return REFUSED[error] ?? result.message ?? known ?? "That didn't work. Try again.";
}

// ---------------------------------------------------------------- the log

export interface Entry {
  /** computer's own time, milliseconds */
  at: number;
  text: string;
  kind: 'move' | 'stop' | 'control' | 'fault';
  from: string;
  result?: string;
  more?: string;
  limit?: number;
}
/** What an event of the robot says in the log; undefined for those that say nothing to a person. */
export function eventEntry(event: Event, view: View, info: RobotInfo, at: number): Entry | undefined {
  const me = view.hello?.name;
  const by = event.by;
  const from =
    !by || by.kind === 'guard'
      ? 'Robot'
      : by.kind === 'button'
        ? 'Button on the robot'
        : by.kind === 'page' && by.name === me
          ? ''
          : nameOf(by);
  const reason = event.reason ? (errors.reasons as Record<string, string>)[event.reason] : undefined;
  const line = (kind: Entry['kind'], text: string, more?: string): Entry => ({ at, text, kind, from, more });
  switch (event.what) {
    case 'stopped': {
      const why = by?.kind === 'guard' ? whyOf(event.reason) : '';
      return line('stop', stoppedBy(by, me) + why, event.part && jointTitle(info, event.part));
    }
    case 'stop_cleared':
      return line('stop', 'Stop cleared');
    case 'control_taken':
      return from && from !== 'Robot' ? line('control', `${from} took control`) : undefined;
    case 'control_ended':
      return event.reason && ['silent', 'idle', 'closed', 'permission_ended', 'supply_off'].includes(event.reason)
        ? line('control', `${from && from !== 'Robot' ? from : 'This computer'} lost control`, reason)
        : undefined;
    case 'permission_given':
      return line('control', 'Assistant may move the robot');
    case 'permission_ended':
      return line('control', "Assistant's permission ended");
    case 'stood_up':
      return line('move', 'Stood up');
    case 'lay_down':
      // the robot gives this reason when it was told to, and does not say by whom
      if (event.reason === 'asked') return { ...line('move', 'Lay down'), from: by ? from : 'Not known' };
      return line('move', 'Lay down by itself', reason);
    case 'motors_off':
      return line(
        'move',
        event.part ? `Motor of ${lower(jointTitle(info, event.part))} turned off` : 'Motors turned off',
      );
    default:
      return undefined;
  }
}
const DONE: Record<string, string> = {
  'Walking forward': 'Walked forward', 'Walking backward': 'Walked backward', 'Stepping left': 'Stepped left',
  'Stepping right': 'Stepped right', 'Turning left': 'Turned left', 'Turning right': 'Turned right',
}; // prettier-ignore
/** "Walked forward 1.2 m": from what the robot was doing and how far that brought it. */
export function walkedWords(doing: string, from: readonly number[], to: readonly number[]): string {
  const [dx, dy, turn] = [0, 1, 2].map((k) => (to[k] ?? 0) - (from[k] ?? 0)) as [number, number, number];
  const far = doing.startsWith('Turning') ? `${Math.abs(deg(turn))} deg` : `${Math.hypot(dx, dy).toFixed(1)} m`;
  return `${DONE[doing] ?? 'Moved'} ${far}`;
}
