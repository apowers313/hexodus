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
/** How the body leans, in degrees: `back 9`, `forward 3, left 6`, or 0. */
export const leaning = ({ roll, pitch }: { roll: number; pitch: number }) =>
  ([[deg(pitch), 'forward', 'back'], [deg(roll), 'right', 'left']] as const)
    .flatMap(([by, more, less]) => (by ? [`${by > 0 ? more : less} ${Math.abs(by)}`] : []))
    .join(', ') || '0'; // prettier-ignore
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
export const linkOf = (joint: string) => `/robot/${joint}`;

// ---------------------------------------------------------------- who

/** Within a sentence. */
const who = (party: Party) => errors.speakers[party.kind].replace('{name}', () => party.name);
/** As a title: without the article. */
export const nameOf = (party: Party) => (party.kind === 'page' ? party.name : upper(who(party).replace(/^the /, '')));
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
  | 'link' | 'battery' | 'clock' | 'question' | 'plug' | 'cross' | 'minus' | 'plus' | 'info' | 'download' | 'camera' | 'video'
  | 'square' | 'power'; // prettier-ignore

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
  if (state.playing === 'rest_limb') return 'Moving into position';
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
    return ['question', state.warnings.some((w) => w.code === 'board_silent') ? 'Control board offline' : 'No data'];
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
      view: 'Open System check',
      parts: [],
      facts: [],
      ...rest,
    });

  for (const [code, list] of byCode) {
    const level: Level = errors.severe.includes(code) ? 'warning' : 'caution';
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
          view: 'View servo',
          limit: joint.temperature?.[1],
          facts: [
            ...(joint.servo === undefined ? [] : [['Servo number', String(joint.servo)] as [string, string]]),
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
        add(code + title, level, `${title} was pushed`, 'It stays where it is until the next movement.', at);
        break;
      case 'servo_warm':
        add(
          code + title,
          level,
          `${title} is warm${heat === undefined ? '' : ` (${Math.round(heat)} C)`}`,
          'Let it cool before walking.',
          at,
        );
        break;
      case 'servo_hot':
        if (joint?.direct && !down)
          add(
            code + title,
            level,
            `${title} motor overheated${heat === undefined ? '' : ` (${Math.round(heat)} C)`}`,
            'The arm is resting.',
            at,
          );
        else
          add(code + title, level, `${title} overheated`, lies, {
            ...at,
            facts: [
              ...(at.facts ?? []),
              [
                'Likely causes',
                joint?.direct
                  ? "Holding something for a long time, or a joint that can't move freely"
                  : "Standing for a long time, or a leg that can't move freely",
              ],
            ],
          });
        break;
      case 'battery_warning': {
        const charge = `${state.battery.charge ?? first?.value}%`;
        add(code, level, `Battery low (${charge})`, down ? 'Charge it before standing up.' : 'Walk the robot to where it can lie down.', {
          parts: ['battery'],
          facts: [['Charge (estimated)', charge], ['Warning level', `${info.battery?.warning}%`]],
        }); // prettier-ignore
        break;
      }
      case 'battery_low':
        add(
          code,
          level,
          `Battery too low to walk (${volts})`,
          down ? 'Charge it before standing up.' : 'Lie down and charge it.',
          battery,
        );
        break;
      case 'battery_empty':
        add(code, level, 'Charge the battery', lies, {
          ...battery,
          facts: [['Voltage', volts], ['Note', 'Do not charge a pack that reads below 9 V.']],
        }); // prettier-ignore
        break;
      case 'supply_off':
        add(code, level, 'The servos have no power', `${switchOn(info)} ${goesOn(info, around, 'servo power')}`, {
          parts: ['battery'],
        });
        break;
      case 'settings_refused': {
        const mistake = around.mistakes[0];
        const where = mistake?.line === undefined ? '' : `, line ${mistake.line}`;
        add(code, level, `Settings file error${where}`, 'Fix it to move the robot.', {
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
          level,
          several
            ? `${list.length} servos were replaced since calibration`
            : `${joint ? numbered(joint) : title}: servo replaced since calibration`,
          'The robot still works, slightly less accurately.',
          at,
        );
        break;
      case 'motor_off': {
        const leg = legOf(info, first?.part);
        add(
          code + title,
          level,
          `${leg ? leg.title + ' leg' : title} failed`,
          `Check ${servosIn(info, parts)} before standing up.`,
          at,
        );
        break;
      }
      case 'no_temperature':
        add(
          code,
          level,
          several ? `${list.length} servos report no temperature` : `${title} reports no temperature`,
          `The robot will not start a new walk. Check the cable${several ? 's' : ` of ${servoIn(info, first?.part)}`}.`,
          at,
        );
        break;
      case 'part_missing':
        add(
          code + (first?.part ?? ''),
          level,
          `${joint ? title : readable(first?.part ?? 'A part')} not responding`,
          joint ? `Check the cable of ${servoIn(info, joint.name)}.` : 'Check its cable.',
          at,
        );
        break;
      case 'board_silent':
        add(
          code,
          level,
          'Control board not responding',
          // the board says nothing then, so nobody can know which of the two it is
          `The robot can't be moved or stopped from here. That is normal while its power switch is off: the servos have no power then. ${goesOn(info, around, 'the control board')} Otherwise turn off its power switch before you touch the robot: if it stands, it will drop. Then check the USB cable and turn it on again.`,
          {
            parts: ['battery', 'tilt'],
          },
        );
        break;
      case 'tilted':
        add(code, level, 'Robot is tilted', 'Set it on level ground.', {
          parts: ['tilt'],
          view: 'Open System check',
        });
        break;
      default: {
        const [what = text, ...todo] = text.split(/(?<=\.) /);
        add(code + (first?.part ?? ''), level, bare(what), todo.join(' '), at);
      }
    }
  }
  for (const { name, title } of info.sensors.filter((s) => around.silent?.includes(s.name))) {
    add(`silent ${name}`, 'caution', `${title}: no data`, 'Check its cable.', {
      parts: [name],
      link: '/',
      view: 'Open Home',
    });
  }
  if (view.weak)
    add('weak', 'caution', view.delay > 500 ? 'Connection too slow to drive' : 'Connection keeps dropping', 'Move closer to the robot or your Wi-Fi router.', {
      parts: ['network'],
      facts: [['Latency', `${view.delay} ms`], ['Limit', '500 ms']],
    }); // prettier-ignore
  return found.sort((a, b) => Number(b.level === 'warning') - Number(a.level === 'warning'));
}
/** What needs neither the control board nor the power of the servos, but for a sensor that gives nothing. */
function goesOn(info: RobotInfo, { silent }: Around, without: string): string {
  const titles = info.sensors.filter((s) => !silent?.includes(s.name)).map((s) => lower(s.title));
  const all = [...titles, 'logs'];
  return upper(`${[all.slice(0, -1).join(', '), all.at(-1)].filter(Boolean).join(' and ')} work without ${without}.`);
}
/** What the robot did by itself, and what a person is to do, from the sentences of a fault. */
export function didAndDo(more: string): [did: string, todo: string] {
  const all = more.split(/(?<=\.) /);
  const did = (s: string) => /^(The robot (?!can't)|The arm |It )/.test(s);
  return [all.filter(did).join(' '), all.filter((s) => !did(s)).join(' ')];
}
export const bare = (text: string) => text.replace(/\.$/, '');
/** As the robot itself names and places it: "power switch S1, on the right side of the robot". */
export const powerSwitch = (info: RobotInfo) => lower(info.texts.supply_switch ?? 'its power switch');
export const switchOn = (info: RobotInfo) =>
  info.texts.supply_switch ? `Turn on ${powerSwitch(info)}.` : 'Turn on the servo power.';
/** Why the robot walks nowhere although its body and its arm still move, and until when; empty when it walks, or does nothing at all. */
export function noWalking(state: State, info: RobotInfo): string {
  const why = refusal(state, 'walk');
  if (!why || (refusal(state, 'pose') && refusal(state, 'joints'))) return '';
  if (why === 'locked_battery') return 'The battery is too low to walk. Charge it.';
  const warm = state.warnings
    .flatMap((w) => (w.code === 'servo_warm' ? [{ joint: jointOf(info, w.part), heat: w.value ?? 0 }] : []))
    .sort((a, b) => b.heat - (b.joint?.temperature?.[0] ?? 0) - (a.heat - (a.joint?.temperature?.[0] ?? 0)))[0]?.joint;
  if (why === 'locked_hot' && warm?.temperature)
    return `${warm.title} is warm. Walking resumes below ${Math.round(warm.temperature[0] - COOLER)} C.`;
  return sentence({ error: why }, info);
}
/** A warm servo counts as warm until it is this much below its first limit (guard/core/health.cpp). */
const COOLER = 2;

// ---------------------------------------------------------------- the banner while the robot is stopped

/** A stopped robot whose motors are on. */
export const HELD = 'The motors hold the robot in place.';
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
  const rest = down ? 'Motors off.' : HELD;
  const failed = faults.find((f) => f.key.startsWith('motor_off'));
  const part = jointTitle(info, stop?.part);
  const to = stop?.part ? { to: linkOf(stop.part), label: 'View servo' } : undefined;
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
      title: `Stopped: ${servo} not responding`,
      body: `${rest} Check ${servo}, then clear the stop.`,
      link: { to: linkOf(view.clearFailed.part), label: 'View servo' },
    };
  }
  switch (stop?.by.kind === 'guard' ? stop.reason : '') {
    case 'tilted':
      if (state.warnings.some((w) => w.code === 'no_tilt'))
        return {
          title: 'Stopped: robot was tilted',
          body: 'The IMU is not responding. Check the robot. Clear the stop only when it stands level.',
        };
      return {
        title: 'Stopped: robot is level again',
        body: 'Make sure all feet are on the ground, then clear the stop.',
      };
    case 'joint_blocked':
      return {
        title: `Stopped: ${lower(part)} is blocked`,
        body: `${rest} Something may be pressing against ${servoIn(info, stop?.part)}. Free the robot, then clear the stop.`,
        link: to,
      };
    case 'joint_silent':
      return {
        title: `Stopped: ${lower(part)} not responding`,
        body: `${rest} Check the cable of ${servoIn(info, stop?.part)}.`,
        link: to,
      };
    case 'restarted':
      return {
        title: 'Stopped: robot restarted',
        body: 'It may have been stopped before the restart. Check the robot, then clear the stop.',
      };
    case 'own_body':
      return { title: 'Stopped: the arm was in the way', body: `${rest} Fold the arm, then continue.` };
    case 'walking_silent':
      return { title: 'Stopped: walking program failed', body: rest };
    case 'board_silent':
      return { title: 'Stopped: control board not responding', body: rest };
    case 'own_fault':
      return {
        title: 'Stopped: safety program found a fault',
        body: `${rest} Download the logs to find out why.`,
      };
  }
  const title = stoppedBy(stop?.by, view.hello?.name);
  const here = stop?.by.kind === 'page' && title === 'Stopped';
  return { title: here ? 'Stopped: STOP pressed in this browser' : title, body: rest };
}
/** Why a sensor gives nothing, by its name: "Camera not connected." */
export const whyNothing = (code: string | undefined, title: string) =>
  code === 'sensor_missing' ? `${title} not connected.`
  : code === 'no_data' ? `${title} not responding.`
  : (errors.errors as Record<string, { text: string }>)[code ?? '']?.text; // prettier-ignore
/** Why the robot stopped itself, to follow "Stopped". */
export const whyOf = (reason: string | undefined) =>
  `: ${lower(bare((errors.reasons as Record<string, string>)[reason ?? ''] ?? 'fault'))}`;
/** "Stopped" on the computer that did it, and on the others where it came from. */
export function stoppedBy(by: Party | undefined, me: string | undefined): string {
  if (!by || by.kind === 'guard' || (by.kind === 'page' && by.name === me)) return 'Stopped';
  if (by.kind === 'page') return `Stopped from ${by.name}`;
  if (by.kind === 'button') return 'Stopped at the robot';
  return `Stopped by ${who(by)}`;
}

/** The same as an entry of the log, which tells why a robot stopped itself. */
export function stopEntry(by: Party | undefined, reason: string | undefined, me: string | undefined) {
  if (by?.kind === 'guard' && reason === 'board_silent')
    return { text: 'Control board stopped responding', more: 'That is normal when the power switch is turned off.' };
  return { text: stoppedBy(by, me) + (by?.kind === 'guard' ? whyOf(reason) : '') };
}

// ---------------------------------------------------------------- refusals

/** The page arms the robot by itself, so the robot's own sentence would not help here. */
const REFUSED: Record<string, string> = {
  not_armed: 'The robot is not ready to move. A motor may be off. Let it lie down, then stand up.',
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
    return `The arm would hit the ${what}. Move it another way, or fold it first.`;
  }
  if (info && part && jointOf(info, part)) {
    const title = jointTitle(info, part);
    if (error === 'outside_limits' && allowed)
      return `${title} can't go that far. Range: ${deg(allowed[0])} to ${deg(allowed[1])} deg.`;
    if (error === 'locked_hot') return `${title} is too hot. Let it cool first.`;
    if (error === 'joint_moving') return `${title} is still moving. Wait until it stops, then try again.`;
    if (error === 'joint_silent' || error === 'part_missing')
      return `${title} is not responding. Check the cable of ${servoIn(info, part)}.`;
  }
  const known = (errors.errors as Record<string, { text: string }>)[error]?.text;
  return REFUSED[error] ?? result.message ?? known ?? 'Something went wrong. Try again.';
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
  const from = !by || by.kind === 'guard' ? 'Robot' : by.kind === 'page' && by.name === me ? '' : nameOf(by);
  const reason = event.reason ? (errors.reasons as Record<string, string>)[event.reason] : undefined;
  const line = (kind: Entry['kind'], text: string, more?: string): Entry => ({ at, text, kind, from, more });
  switch (event.what) {
    case 'stopped': {
      const { text, more } = stopEntry(by, event.reason, me);
      return line('stop', text, more ?? (event.part && jointTitle(info, event.part)));
    }
    case 'stop_cleared':
      return line('stop', 'Stop cleared');
    case 'control_taken':
      return from && from !== 'Robot' ? line('control', `${from} took control`) : undefined;
    case 'control_ended':
      return event.reason && ['silent', 'idle', 'closed', 'permission_ended', 'supply_off'].includes(event.reason)
        ? line('control', `${from && from !== 'Robot' ? from : 'This device'} lost control`, reason)
        : undefined;
    case 'permission_given':
      return line('control', 'Assistant allowed to move the robot');
    case 'permission_ended':
      return line('control', "Assistant's permission ended");
    case 'stood_up':
      return line('move', 'Stood up');
    case 'lay_down':
      // the robot gives this reason when it was told to, and does not say by whom
      if (event.reason === 'asked') return { ...line('move', 'Lay down'), from: by ? from : 'Unknown' };
      return line('move', 'Lay down automatically', reason);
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
