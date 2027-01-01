// The movement of the robot between its reports. The robot reports ten times a second what it has ordered of its servos
// just then, but it reads the servos one after another, so the angles measured are of different moments, and legs drawn
// by them slide and stumble. A servo that follows is where it was ordered to be a moment ago. So that is played, with how
// far the servo was off when it was read last. A joint that does not follow, or that nobody orders, is where it was read.
import type { State } from '../contract/live.out.ts';

/** Seconds that a servo is behind its order: measured on the robot, and LAG in selfcheck/check.py. */
export const LAG = 0.09;
/** Seconds after which a next reading of a joint has come: each is read about every 0.13 s and told up to 0.1 s later. */
export const READ = 0.25;
/** Seconds that are kept: a resting servo of the arm is read about every 0.6 s. */
const KEPT = 2;
/** Radians. A walking servo is off by 0.045 in 99 of 100 readings: it follows. Farther than the second it does not. */
const OFF = [0.07, 0.11] as const;

type Row = readonly (number | null)[];
interface Reading {
  at: number;
  is: number;
  /** how far it was from where it was ordered to be; undefined when it was not */
  off: number | undefined;
  told: number | undefined;
  /** the same over the readings before, while it moves */
  mean: number | undefined;
  /** 0: it follows its orders, 1: it does not, or has none */
  lost: number;
}
const [STEADY, MOVED] = [0.005, 0.05]; // radians between two readings
const SHARE = 0.2; // of a new reading in the mean
const known = (v: number | null | undefined): v is number => typeof v === 'number';

export class Play {
  private reports: State[] = [];
  /** of each joint, the newest last */
  private readings: Reading[][] = [];

  /** the newest report */
  get last(): State | undefined {
    return this.reports.at(-1);
  }

  add(state: State): void {
    const { last } = this;
    if (last && (state.now < last.now || state.now > last.now + KEPT)) this.forget(); // it was started anew, or long silent
    if (state.now === this.last?.now) this.reports.pop();
    this.reports.push(state);
    while ((this.reports[1]?.now ?? state.now) < state.now - KEPT) this.reports.shift();
    state.measured.forEach((is, i) => {
      const list = (this.readings[i] ??= []);
      const before = list.at(-1);
      const at = state.taken[i];
      if (!known(is) || !known(at)) list.length = 0;
      else if (at !== before?.at || is !== before.is) {
        const told = this.ordered(i, at - LAG);
        const off = told === undefined ? undefined : is - told;
        const way = told === undefined || before?.told === undefined ? 0 : told - before.told;
        // while it moves it is off now to this side and now to that, and only what remains of it is played
        const mean = before?.mean;
        const whole = off === undefined || mean === undefined || Math.abs(way) < STEADY;
        // One reading far off is a hard step; two are a joint that is held, pushed or limp. A leg that is held is past its
        // place twice a step: it follows again once it goes along with its orders.
        const least = Math.min(Math.abs(off ?? 0), Math.abs(before?.off ?? off ?? 0));
        const along = Math.abs(way) > MOVED && Math.abs(is - (before?.is ?? is) - way) < Math.abs(way) / 2;
        const lost = Math.max(along ? 0 : (before?.lost ?? 0), Math.min(1, (least - OFF[0]) / (OFF[1] - OFF[0])));
        list.push({ at, is, off, told, mean: whole ? off : mean + SHARE * (off - mean), lost });
        if (list.length > 4) list.shift();
      }
    });
  }
  forget(): void {
    this.reports = [];
    this.readings = [];
  }

  /** The robot as it was at this time of its own clock, as far as is known: up to LAG after the last report. */
  at(time: number): State | undefined {
    const { last } = this;
    if (!last) return undefined;
    const then = time - LAG;
    const commanded = last.commanded.map((v, i) => this.ordered(i, then) ?? v);
    const tilt = this.mixed((s) => s.tilt, time);
    return {
      ...last,
      commanded,
      measured: last.measured.map((v, i) => (known(v) ? this.angle(i, time, last) : null)),
      moved: (this.mixed((s) => s.moved, then) ?? last.moved) as State['moved'],
      ...(last.tilt && tilt && { tilt: tilt as [number, number] }),
    };
  }

  private angle(i: number, time: number, last: State): number {
    const list = this.readings[i] ?? [];
    // on the straight way between two readings
    const next = list.findIndex((r) => r.at > time - READ);
    const b = list.at(next);
    const a = next > 0 ? list[next - 1] : b;
    if (!a || !b) return last.measured[i] ?? 0;
    const part = b.at > a.at ? (time - READ - a.at) / (b.at - a.at) : 1;
    const mix = (from: number, to: number) => from + part * (to - from);
    const read = mix(a.is, b.is);
    const told = this.ordered(i, time - LAG);
    const [off, then] = [a.mean ?? b.mean, b.mean ?? a.mean];
    if (told === undefined || off === undefined || then === undefined || last.holding[i] === false) return read;
    const follows = told + mix(off, then);
    return follows + mix(a.lost, b.lost) * (read - follows);
  }
  private ordered(i: number, time: number): number | undefined {
    return this.mixed((s) => [s.commanded[i] ?? null], time)?.[0];
  }
  /** Numbers of the reports as they were at this time; undefined where one of the two reports around it lacks them. */
  private mixed(of: (state: State) => Row | undefined, time: number): number[] | undefined {
    const { reports } = this;
    let n = reports.length - 1;
    while (n > 0 && (reports[n]?.now ?? 0) > time) n -= 1;
    const [a, b] = [reports[n], reports[n + 1]];
    const [from, to] = [a && of(a), b && of(b)];
    if (!a || a.now > time || !from?.every(known)) return undefined;
    if (!b) return [...from];
    if (!to?.every(known)) return undefined;
    const part = Math.max(0, (time - a.now) / (b.now - a.now));
    return from.map((v, k) => v + part * ((to[k] ?? 0) - v));
  }
}

/** Seconds that the picture is behind: reports are up to 0.14 s apart, and come unevenly. */
const WAIT = 0.07;
/** Which time of the robot's clock the picture shows: it runs evenly, however unevenly the reports come. Seconds. */
export class Clock {
  /** from the robot's clock to ours, for a report that was not held up */
  private behind = Infinity;
  private shown = NaN;
  private at = 0;

  hear(now: number, here: number): void {
    const behind = here - now;
    if (!(Math.abs(behind - this.behind) < 2)) this.behind = behind; // another robot, or its clock began anew
    // a slower way, or a clock that runs unlike ours, is believed after a while
    this.behind = Math.min(behind, this.behind + 0.005);
  }
  /** After a rest it begins where it should be. */
  reset(): void {
    this.shown = NaN;
  }
  /** `most`: the last moment of which something is known. */
  go(here: number, most: number): number {
    const to = here - this.behind - WAIT;
    const [passed, late] = [Math.max(0, here - this.at), to - this.shown];
    this.at = here;
    // what is late is made up for a little faster, and never at once
    if (!(Math.abs(late) < 1)) this.shown = to;
    else this.shown += passed * Math.max(0.5, Math.min(2, 1 + (late - passed) / 0.1));
    return (this.shown = Math.min(this.shown, most));
  }
}
