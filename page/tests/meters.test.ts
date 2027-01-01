import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { Meters } from '../src/contract/http.ts';
import { History } from '../src/robot/history.ts';
import type { View } from '../src/robot/live.ts';
import {
  bytes,
  lasting,
  mainMeters,
  networks,
  power,
  programs,
  sensorRows,
  storage,
  system,
  zones,
} from '../src/robot/meters.ts';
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
  expect(values(LAPTOP)).toEqual(['CPU 50%', 'Memory 75%']);
  expect(system(LAPTOP)).toEqual([['Uptime', '1 day']]);
  for (const none of [power(LAPTOP), zones(LAPTOP), networks(LAPTOP), programs(LAPTOP)]) expect(none).toEqual([]);
  expect(storage(LAPTOP)).toBeUndefined();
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
  expect(values(hot)).toEqual(['CPU 50% Throttled', 'Memory 98% Almost full', 'GPU Idle', 'Temperature 88 C Too hot']); // prettier-ignore
  const heat = (more: Partial<Meters>) => mainMeters({ ...hot, ...more })[3];
  expect(heat({})?.facts).toContainEqual(['Throttles at', '97 C']);
  expect(heat({})?.limits).toEqual([97, 102]);
  // one that switches off before it would slow down has one mark
  expect(heat({ slows_at: 98, off_at: 96 })?.limits).toEqual([undefined, 96]);
  expect(heat({ slows_at: 98, off_at: 96 })?.facts.map(([name]) => name)).not.toContain('Throttles at');
});
it('names the warmest zone, so that the meter and the table agree', () => {
  const m: Meters = {
    ...LAPTOP,
    temperature: 61.2,
    temperatures: { gpu: 58, cpu: 61.2, pllx: 57, mem: 59, ao_therm: 50 },
  };
  expect(values(m).at(-1)).toBe('Temperature CPU 61 C');
  expect(zones(m).map((z) => z.name)).toEqual(['GPU', 'CPU', 'PLL', 'Memory', 'Ao therm']);
});
it('says of every sensor how often it gives something, and why it gives nothing', () => {
  const m: Meters = {
    ...LAPTOP,
    sensors: {
      camera: {},
      lidar: { rate: 9.9, age: 0.14 },
      imu: { rate: 113.6, age: 0.02 },
      other: { rate: 0, age: 9 },
    },
  };
  const rows = (silent = '') =>
    sensorRows(m, line.robot.info, (name) => name === silent).map((r) => [r.name, r.rate, r.last, r.odd]);
  expect(rows()).toEqual([
    ['Camera', undefined, 'Not in use', false],
    ['Lidar', '9.9', '0.1 s ago', false],
    ['IMU', '113.6', 'Now', false],
    ['Other', '0.0', 'No data', true],
  ]);
  expect(rows('camera')[0]).toEqual(['Camera', undefined, 'Not responding', true]);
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
  expect(storage(m)).toEqual({ text: '27 GB of 29 GB', share: 1 - 1.9 / 29, full: true });
  expect(programs(m).map((p) => p.name)).toEqual(['Assistant tools']);
});
