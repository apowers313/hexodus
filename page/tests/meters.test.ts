import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { Meters } from '../src/contract/http.ts';
import { History } from '../src/robot/history.ts';
import type { View } from '../src/robot/live.ts';
import { bytes, lasting, mainMeters, moreMeters } from '../src/robot/meters.ts';
import { Line } from './line.ts';

let line: Line;
beforeEach(() => {
  vi.useFakeTimers();
  line = new Line();
});
afterEach(() => {
  line.end();
  vi.useRealTimers();
});
const LAPTOP: Meters = {
  now: 10,
  up: 90000,
  load: 0.5,
  cores: [0.2, 0.8],
  memory: [1e9, 4e9],
  temperatures: {},
  network: {},
  programs: {},
};
const values = (m: Meters) => mainMeters(m).map((one) => `${one.name} ${one.value}${one.odd ? ` ${one.odd}` : ''}`);

it('shows only what a computer can tell', () => {
  expect(values(LAPTOP)).toEqual(['Processor 50%', 'Memory 75%']);
  expect(moreMeters(LAPTOP, line.robot.info).map((g) => g.name)).toEqual(['Computer']);
});
it('says what is odd in words', () => {
  const hot: Meters = {
    ...LAPTOP,
    slowed: true,
    memory: [1e8, 4e9],
    temperature: 88,
    slows_at: 97,
    off_at: 102,
    gpu: { load: 0, asleep: true },
  };
  expect(values(hot)).toEqual(['Processor 50% Slowed down', 'Memory 98% Almost full', 'GPU Asleep', 'Temperature 88 C Too hot']); // prettier-ignore
  expect(mainMeters(hot)[3]?.what).toContain('From 97 C on it works slower');
  expect(mainMeters({ ...hot, slows_at: 98, off_at: 96 })[3]?.what).toContain('At 96 C it switches itself off');
});
it('names the servos that lost most, with their numbers', () => {
  const joints = line.robot.info.joints;
  const lost = Object.fromEntries(joints.map((j, i) => [j.name, i]));
  const group = moreMeters({ ...LAPTOP, counters: { readings_failed: 276 }, lost }, line.robot.info).at(-1);
  const servos = group?.meters.filter((m) => m.key.startsWith('lost ')) ?? [];
  expect(servos).toHaveLength(6);
  expect(servos[0]?.name).toContain(joints.at(-1)?.title);
  expect(servos[0]?.value).toBe(`${joints.length - 1} lost answers`);
});
it('writes sizes and times short', () => {
  expect([0, 9.2e4, 3.4e8, 1.8e10].map(bytes)).toEqual(['0 kB', '92 kB', '340 MB', '18 GB']);
  expect([42, 300, 4320, 90000].map(lasting)).toEqual(['42 s', '5 min', '1 h 12 min', '1 day']);
});
it('keeps the line when two answers cross, and begins it anew with the robot', () => {
  const history = new History();
  const state = line.robot.state();
  const view = (boot: string) => ({ ...line.live.view, hello: { boot } }) as View;
  history.readState(state, view('one'), line.robot.info);
  for (const at of [100, 102, 101.5, 104]) history.readMeter('load', at, 0.5);
  expect(history.meters.get('load')?.map(([t]) => t)).toEqual([100, 102, 104]);
  history.readState(state, view('two'), line.robot.info);
  history.readMeter('load', 5, 0.5);
  expect(history.meters.get('load')).toEqual([[5, 0.5]]);
});
it('calls a card without room for recordings almost full, and the assistant by its name', () => {
  const m: Meters = {
    ...LAPTOP,
    storage: [1.9e9, 29e9],
    programs: { 'mcp@3_71_996': { load: 0, memory: 1, runs: 1 } },
  };
  const all = moreMeters(m, line.robot.info).flatMap((g) => g.meters);
  expect(all.find((one) => one.key === 'storage')?.odd).toBe('Almost full');
  expect(all.at(-1)?.name).toBe("Assistant's tools");
});
