import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SCENARIOS } from '../fake/scenarios.ts';
import { FakeServer } from '../fake/server.ts';
import { faultsNow, sentence, stateWords, stopInfo } from '../src/robot/words.ts';
import { Line, pass } from './line.ts';

let line: Line;
beforeEach(() => {
  vi.useFakeTimers();
  line = new Line();
});
afterEach(() => {
  line.end();
  vi.useRealTimers();
});
/** What the page says about a state of the fake robot. */
async function words(name: string) {
  SCENARIOS[name]?.(Object.assign(Object.create(FakeServer.prototype) as FakeServer, { robot: line.robot }));
  await pass(300);
  const { info, mistakes } = line.robot;
  const { view } = line.live;
  const faults = faultsNow(view, info, { mistakes });
  const stop = stopInfo(view, info, faults);
  return {
    state: stateWords(view)[1],
    stop: stop?.title,
    red: stop?.red,
    faults: faults.map((f) => `${f.level}: ${f.title}`),
  };
}
it.each([
  ['lying', 'Motors off', undefined, []],
  ['standing', 'Standing', undefined, []],
  ['warm', 'Standing', undefined, ['caution: Left front knee is warm (71 C)']],
  ['hot', 'Cooling down', undefined, ['warning: Left front knee overheated']],
  ['stopped', 'Stopped', 'Stopped from This laptop', []],
  ['stoppedAtRobot', 'Stopped', 'Stopped at the robot', []],
  ['tilted', 'Stopped', 'Stopped: robot is tilted', ['warning: Robot is tilted']],
  ['levelAgain', 'Stopped', 'Stopped: robot is level again', []],
  ['blocked', 'Stopped', 'Stopped: right rear knee is blocked', []],
  ['legFailed', 'Stopped', 'Stopped: right middle leg failed', ['warning: Right middle leg failed']],
] as const)('says for %s: %s', async (name, state, stop, faults) => {
  const said = await words(name);
  expect(said).toMatchObject({ state, faults: [...faults] });
  expect(said.stop).toBe(stop);
});
it('offers to clear a stop made with the button on the robot', async () => {
  await words('stoppedAtRobot');
  expect(line.live.view.state?.cannot).not.toHaveProperty('clear_stop');
});
it('does not call a robot level whose tilt sensor is silent', async () => {
  await words('levelAgain');
  const { view } = line.live;
  const state = view.state && { ...view.state, warnings: [{ code: 'no_tilt' }] };
  expect(stopInfo({ ...view, state }, line.robot.info, [])?.title).toBe('Stopped: robot was tilted');
});
it.each([
  [[{}], 'The joints are not calibrated'],
  [[{ part: 'left_front_knee' }], 'Left front knee is not calibrated'],
  [[{ part: 'left_front_knee' }, { part: 'right_rear_knee' }], '2 joints are not calibrated'],
])('says what is not calibrated: %j', async (parts, title) => {
  await words('standing');
  const { view } = line.live;
  const state = view.state && { ...view.state, warnings: parts.map((p) => ({ code: 'not_calibrated', ...p })) };
  expect(faultsNow({ ...view, state }, line.robot.info, { mistakes: [] }).map((f) => f.title)).toEqual([title]);
});
it('says every situation of the fake robot in plain sentences', async () => {
  for (const name of Object.keys(SCENARIOS)) {
    if (/other|program|assistant|slow/i.test(name)) continue; // these need the server
    line.end();
    line = new Line();
    const said = JSON.stringify(await words(name));
    expect(said, name).not.toMatch(/undefined|NaN|_|\[object/);
  }
});
it('turns a refusal into a sentence with its part and limits', () => {
  const { info } = line.robot;
  expect(sentence({ error: 'outside_limits', part: 'lf_lower', allowed: [-0.5, 0.5] }, info)).toBe(
    "Left front knee can't go that far. Its limits are -29 and 29 deg.",
  );
  expect(sentence({ error: 'held_by_other', holder: { kind: 'page', name: 'Laptop', client: 2, since: 1 } })).toBe(
    'Laptop is in control.',
  );
  // the guard also says this when the robot may not stand up
  expect(sentence({ error: 'wrong_posture' })).toMatch(/^The robot is not in the right posture/);
  expect(sentence({ error: 'nobody_knows_this' })).toBe("That didn't work. Try again.");
});

it('names a silent control board as the fault, and not as a lost connection', async () => {
  const { state, faults } = await words('noBoard');
  expect(state).toBe('Control board silent');
  expect(faults[0]).toBe("warning: The control board doesn't answer");
});
