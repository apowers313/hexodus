// What this page has seen since it was opened: the log, ended faults, temperatures for the charts.
// In the first release the robot does not hand out its own record; its last stops are the exception.
import type { RobotInfo, Stops } from '../contract/http.ts';
import type { Event, Result, State } from '../contract/live.out.ts';
import type { View } from './live.ts';
import {
  eventEntry,
  type Entry,
  type Fault,
  sentence,
  stateWords,
  stoppedBy,
  upper,
  whyOf,
  bare,
  walkedWords,
} from './words.ts';

export interface SeenFault extends Fault {
  since: number;
  until?: number;
  times: number;
}
const KEEP = 500;
const EVERY = 5; // seconds between two points of a chart
const LONG = 600;
const METER_LONG = 300;

export class History {
  /** the computer's own time from which on this page has seen everything */
  readonly since = Date.now();
  log: Entry[] = [];
  active: SeenFault[] = [];
  ended: SeenFault[] = [];
  /** for each joint: seconds of the robot's clock and degrees Celsius */
  readonly heat = new Map<string, [number, number][]>();
  /** for each meter of the computer that is drawn as a line: seconds of the robot's clock and its value */
  readonly meters = new Map<string, [number, number][]>();
  /** smallest difference seen between the computer's clock and the robot's, milliseconds */
  private behind = Infinity;
  private boot: string | undefined;
  /** who told the robot to lie down: it says so when it begins, not when it lies */
  private lyingBy: Event['by'];
  /** the stops that wait to be cleared, by what the log says of them */
  private readonly stops = new Set<string>();
  private walk: { doing: string; from: readonly number[]; who: string } | undefined;

  /** The computer's own time for a time of the robot's clock. */
  timeOf = (now: number) => (Number.isFinite(this.behind) ? now * 1000 + this.behind : Date.now());

  readState(state: State, view: View, info: RobotInfo): boolean {
    // the robot's clock begins anew with every start of its computer
    const boot = view.hello?.boot;
    if (boot !== this.boot) {
      this.behind = Infinity;
      this.heat.clear();
      this.meters.clear();
    }
    this.boot = boot;
    this.behind = Math.min(this.behind, Date.now() - state.now * 1000);
    info.joints.forEach((joint, i) => {
      const heat = state.temperature[i];
      if (heat === null || heat === undefined) return;
      const list = this.heat.get(joint.name) ?? [];
      if (state.now - (list.at(-1)?.[0] ?? -Infinity) < EVERY) return;
      list.push([state.now, heat]);
      while (state.now - (list[0]?.[0] ?? state.now) > LONG) list.shift();
      this.heat.set(joint.name, list);
    });
    if (['watching', 'ready', 'moving'].includes(state.status)) this.stops.clear();
    // a walk becomes one line when it ends or turns into another movement
    const [sign, words] = stateWords(view);
    const doing = sign === 'arrow' && /^(Walk|Step|Turn)/.test(words) ? words : '';
    if (doing === (this.walk?.doing ?? '')) return false;
    const done = this.walk;
    const who = state.holder?.kind === 'page' ? (state.holder.client === view.hello?.client ? '' : state.holder.name) : state.holder?.kind === 'program' ? `Program ${state.holder.name}` : upper(state.holder?.kind ?? ''); // prettier-ignore
    this.walk = doing ? { doing, from: state.moved, who } : undefined;
    if (!done) return false;
    const what = walkedWords(done.doing, done.from, state.moved);
    if (/ 0(\.0)? /.test(what)) return false;
    this.add({ at: this.timeOf(state.now), text: what, kind: 'move', from: done.who, result: 'Finished' });
    return true;
  }
  readMeter(key: string, now: number, value: number) {
    const list = this.meters.get(key) ?? [];
    if (now <= (list.at(-1)?.[0] ?? -Infinity)) return; // two answers crossed on their way
    list.push([now, value]);
    while (now - (list[0]?.[0] ?? now) > METER_LONG) list.shift();
    this.meters.set(key, list);
  }
  readEvent(event: Event, view: View, info: RobotInfo) {
    if (event.what === 'lying_down') this.lyingBy = event.by;
    const by = event.by ?? (event.what === 'lay_down' && event.reason === 'asked' ? this.lyingBy : undefined);
    const entry = eventEntry({ ...event, by }, view, info, this.timeOf(event.now));
    if (!entry) return;
    if (event.what === 'stopped') {
      // one press arrives on two roads, and one stop is one line until it is cleared
      if (this.stops.has(entry.text)) return;
      this.stops.add(entry.text);
    }
    this.add(entry);
  }
  readRefusal(result: Result, info: RobotInfo) {
    this.add({ at: Date.now(), text: bare(sentence(result, info)), kind: 'move', from: '', result: 'Refused' });
  }
  readFaults(now: Fault[]) {
    const at = Date.now();
    const before = this.active;
    this.active = now.map((fault) => {
      const old = before.find((f) => f.key === fault.key);
      if (old) return { ...fault, since: old.since, times: old.times };
      this.add({ at, text: fault.title, kind: 'fault', from: 'Robot', more: fault.more, limit: fault.limit });
      return { ...fault, since: at, times: 1 + this.ended.filter((f) => f.key === fault.key).length };
    });
    for (const old of before)
      if (!now.some((f) => f.key === old.key)) this.ended = [{ ...old, until: at }, ...this.ended].slice(0, KEEP);
    return { began: this.active.filter((f) => !before.some((old) => old.key === f.key)) };
  }
  /** The stops from before this page was opened. */
  readStops({ stops }: Stops, me: string | undefined) {
    const older = stops.flatMap((stop): Entry[] => {
      if (!stop.time) return [];
      const from =
        stop.by.kind === 'page' && stop.by.name === me ? '' : stop.by.kind === 'guard' ? 'Robot' : stop.by.name;
      const why = stop.by.kind === 'guard' ? whyOf(stop.reason) : '';
      return [{ at: Date.parse(stop.time), text: stoppedBy(stop.by, me) + why, kind: 'stop', from }];
    });
    const first = Math.min(...this.log.map((e) => e.at), Date.now());
    this.log = [...this.log, ...older.filter((e) => e.at < first - 1000)].sort((a, b) => b.at - a.at).slice(0, KEEP);
  }
  private add(entry: Entry) {
    this.log = [entry, ...this.log].slice(0, KEEP);
  }
  /** Minutes until a servo that cools has come down to this temperature, from how fast it cooled so far. */
  minutesTo(joint: string, ready: number): number | undefined {
    const list = this.heat.get(joint) ?? [];
    const last = list.at(-1);
    const top = list.reduce<[number, number] | undefined>(
      (best, p) => (!best || p[1] >= best[1] ? p : best),
      undefined,
    );
    if (!last || !top || top[1] - last[1] < 1 || last[0] - top[0] < 20) return undefined;
    return Math.max(1, Math.round(((last[1] - ready) * (last[0] - top[0])) / (top[1] - last[1]) / 60));
  }
}
