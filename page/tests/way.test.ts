import { describe, expect, it } from 'vitest';
import type { State } from '../src/contract/live.out.ts';
import { limited, LOOK, placeAfter, placesOf, speedNow, wayOfOther } from '../src/robot/way.ts';

const close = (place: readonly number[], to: readonly number[]) => {
  for (const [k, value] of to.entries()) expect(place[k], `${k}`).toBeCloseTo(value, 9);
};
const state = (more: object) => ({ status: 'moving', ...more }) as State;

describe('where a walk leads', () => {
  it('straight: the speed times the time', () => {
    close(placeAfter([0.075, 0, 0], 3), [0.225, 0, 0]);
    close(placeAfter([0, -0.05, 0], 2), [0, -0.1, 0]);
  });
  it('turning in place: only the angle', () => {
    close(placeAfter([0, 0, -0.5], 3), [0, 0, -1.5]);
  });
  it('on a circle: its radius is the speed divided by the rate of turning', () => {
    const [v, w] = [0.106, 0.354];
    for (const [x, y] of placesOf([v, 0, w, 10])) expect(Math.hypot(x, y - v / w)).toBeCloseTo(v / w, 9);
    close(placeAfter([v, 0, w], Math.PI / 2 / w), [v / w, v / w, Math.PI / 2]);
    close(placeAfter([0, 0.1, w], Math.PI / 2 / w), [-0.1 / w, 0.1 / w, Math.PI / 2]);
  });
  it('as many small steps would lead, in every direction', () => {
    const [vx, vy, w] = [-0.05, 0.03, -0.4];
    let [x, y, a] = [0, 0, 0];
    const n = 100000;
    for (let i = 0; i < n; i++) {
      const [c, s] = [Math.cos(a + (w * 3) / n / 2), Math.sin(a + (w * 3) / n / 2)];
      x += ((c * vx - s * vy) * 3) / n;
      y += ((s * vx + c * vy) * 3) / n;
      a += (w * 3) / n;
    }
    close(placeAfter([vx, vy, w], 3), [x, y, a]);
  });
  it('nowhere while the robot stands', () => {
    close(placeAfter([0, 0, 0], 3), [0, 0, 0]);
    expect(speedNow(undefined)).toBeUndefined();
    expect(speedNow(state({ wish: { velocity: [0, 0, 0] } }))).toBeUndefined();
    expect(speedNow(state({ status: 'ready', wish: { velocity: [0.1, 0, 0] } }))).toBeUndefined();
    expect(wayOfOther(state({}))).toBeUndefined();
  });
});

describe('the speed', () => {
  it('is limited as the robot does it: all parts together, in the same direction', () => {
    const max: [number, number, number] = [0.15, 0.1, 0.5];
    expect(limited([0.15, 0, 0], max)).toEqual([0.15, 0, 0]);
    close(limited([0.15, 0, 0.5], max), [0.15 / Math.SQRT2, 0, 0.5 / Math.SQRT2]);
    expect(limited([0.1, 0, 0], undefined)).toEqual([0, 0, 0]);
  });
  it('is that of the gait, where that walks slower than ordered', () => {
    expect(speedNow(state({ wish: { velocity: [0.1, 0, 0] } }))).toEqual([0.1, 0, 0]);
    expect(speedNow(state({ wish: { velocity: [0.1, 0, 0] }, walking: { velocity: [0.06, 0, 0] } }))).toEqual([
      0.06, 0, 0,
    ]);
  });
});

describe('the walk of somebody else', () => {
  it('ends where it was told to', () => {
    const until = { number: 4, unit: 'meters', amount: 0.5 };
    const wish = { velocity: [0.1, 0, 0], until };
    expect(wayOfOther(state({ wish }))).toEqual([0.1, 0, 0, LOOK]);
    const near = wayOfOther(state({ wish, walked: { number: 4, gone: 0.4, reached: false, done: false } }));
    expect(near?.[3]).toBeCloseTo(1, 9);
    const old = { number: 3, gone: 0.4, reached: true, done: true };
    expect(wayOfOther(state({ wish, walked: old }))?.[3]).toBe(LOOK);
  });
});
