import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SCENARIOS } from '../fake/scenarios.ts';
import { Clock } from '../fake/clock.ts';
import { FakeServer } from '../fake/server.ts';
import { didAndDo, eventEntry, faultsNow, sentence, stateWords, stopInfo } from '../src/robot/words.ts';
import { History } from '../src/robot/history.ts';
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
  SCENARIOS[name]?.(
    Object.assign(Object.create(FakeServer.prototype) as FakeServer, {
      robot: line.robot,
      media: [],
      clock: new Clock(),
    }),
  );
  await pass(300);
  const { info, mistakes } = line.robot;
  const { view } = line.live;
  const faults = faultsNow(view, info, { mistakes });
  const stop = stopInfo(view, info, faults);
  return {
    state: stateWords(view)[1],
    stop: stop?.title,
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
  [[{ part: 'left_front_knee' }], 'Left front knee: servo replaced since calibration'],
  [[{ part: 'left_front_knee' }, { part: 'right_rear_knee' }], '2 servos were replaced since calibration'],
])('says which servo was exchanged: %j', async (parts, title) => {
  await words('standing');
  const { view } = line.live;
  const state = view.state && { ...view.state, warnings: parts.map((p) => ({ code: 'servo_exchanged', ...p })) };
  expect(faultsNow({ ...view, state }, line.robot.info, { mistakes: [] }).map((f) => f.title)).toEqual([title]);
});
it.each([
  ['part_missing', 'lm_hip', 'Check the cable of servo 11.'],
  ['no_temperature', 'gripper', 'The robot will not start a new walk. Check the cable of servo 24.'],
  ['motor_off', 'rm_lower', 'Check servo 8 before standing up.'],
])('names the servo by its number where somebody must find it: %s', async (code, part, more) => {
  await words('standing');
  const { view } = line.live;
  const state = view.state && { ...view.state, warnings: [{ code, part }] };
  expect(faultsNow({ ...view, state }, line.robot.info, { mistakes: [] })[0]?.more).toBe(more);
});
it('names every servo whose motor is off, not only the first', async () => {
  await words('standing');
  const { view } = line.live;
  const warnings = ['rm_hip', 'rm_upper', 'rm_lower'].map((part) => ({ code: 'motor_off', part }));
  const state = view.state && { ...view.state, warnings };
  const faults = faultsNow({ ...view, state }, line.robot.info, { mistakes: [] });
  expect(faults.map((f) => f.more)).toEqual(['Check servos 12, 10 and 8 before standing up.']);
});
it('tells the number with a refusal, a failed leg and an exchanged servo', async () => {
  await words('legFailed');
  const { info } = line.robot;
  expect(sentence({ error: 'joint_silent', part: 'lm_hip' }, info)).toBe(
    'Left middle hip is not responding. Check the cable of servo 11.',
  );
  const { view } = line.live;
  const state = view.state && { ...view.state, posture: 'lying' as const, force: 'limp' as const };
  const failed = faultsNow(view, info, { mistakes: [] });
  expect(stopInfo({ ...view, state }, info, failed)?.body).toBe(failed[0]?.more);
  const other = view.state && { ...view.state, warnings: [{ code: 'servo_exchanged', part: 'rr_lower' }] };
  expect(faultsNow({ ...view, state: other }, info, { mistakes: [] })[0]?.title).toBe(
    'Right rear knee (servo 14): servo replaced since calibration',
  );
});
it('names the servo that stopped the robot by its number', async () => {
  await words('blocked');
  const { view } = line.live;
  const said = (reason: string) => {
    const stop = view.state?.last_stop && { ...view.state.last_stop, reason, part: 'lm_hip' };
    return stopInfo({ ...view, state: view.state && { ...view.state, last_stop: stop } }, line.robot.info, [])?.body;
  };
  expect(said('joint_silent')).toBe('The motors hold the robot in place. Check the cable of servo 11.');
  expect(said('own_body')).toBe('The motors hold the robot in place. Fold the arm, then continue.');
  expect(said('joint_blocked')).toContain('Something may be pressing against servo 11.');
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
    "Left front knee can't go that far. Range: -29 to 29 deg.",
  );
  const hits = (part: string) => sentence({ error: 'own_body', part }, info);
  expect(hits('lf')).toBe('The arm would hit the left front leg. Move it another way, or fold it first.');
  expect(hits('scan')).toContain('hit the lidar.');
  expect(hits('body')).toContain("hit the robot's body.");
  expect(sentence({ error: 'held_by_other', holder: { kind: 'page', name: 'Laptop', client: 2, since: 1 } })).toBe(
    'Laptop is in control.',
  );
  // the guard also says this when the robot may not stand up
  expect(sentence({ error: 'wrong_posture' })).toMatch(/^The robot is not in the right posture/);
  expect(sentence({ error: 'nobody_knows_this' })).toBe('Something went wrong. Try again.');
});

it('says that a leg moves when one is moved alone, as in the check of the servos', async () => {
  await words('standing');
  const { view } = line.live;
  // the guard names all joints of the arm in every wish in force, also while the arm is still
  const wish = { velocity: [0, 0, 0], pose: {}, joints: { limb_yaw: 0 }, within: 0.5 } as const;
  const said = (more: object) => {
    const state = view.state && { ...view.state, status: 'moving' as const, wish: { ...wish, ...more } };
    return stateWords({ ...view, state } as typeof view)[1];
  };
  expect(said({ leg: { lf_hip: 0.1, lf_upper: 1, lf_lower: -1 } })).toBe('Moving a leg');
  expect(said({})).toBe('Moving the arm');
});
it('names a silent control board as the fault, and not as a lost connection', async () => {
  const { state, faults } = await words('noBoard');
  expect(state).toBe('Control board offline');
  expect(faults[0]).toBe('warning: Control board not responding');
  const more = (silent: string[]) => faultsNow(line.live.view, line.robot.info, { silent, mistakes: [] })[0]?.more;
  expect(more([])).toContain(
    'That is normal while its power switch is off: the servos have no power then. Lidar, camera and logs work without the control board.',
  );
  expect(more(['camera'])).toContain(' Lidar and logs work without the control board.'); // it promises nothing of a camera that is silent
  expect(more(['scan', 'camera'])).toContain(' Logs work without the control board.');
});
it('says what the robot did until its feet are down, and never that the arm moves', async () => {
  await words('standing');
  await Promise.all([line.live.take(), pass(200)]);
  const said = new Set<string>();
  let landing = 0;
  line.live.subscribe(() => {
    const { view } = line.live;
    said.add(stateWords(view)[1]);
    if (!view.motion && view.state?.status === 'moving' && view.state.wish?.velocity.every((v) => v === 0)) landing++;
  });
  line.live.move({ doing: 'Walking forward', next: () => ({ velocity: [0.1, 0, 0] }) });
  await pass(1000);
  line.live.letGo();
  await pass(3000);
  expect(landing).toBeGreaterThan(0);
  expect([...said].filter((w) => w !== 'Standing')).toEqual(['Walking forward']);
});
it('says Motors off only when they are off: not of a robot that was halted while it stood up', async () => {
  await words('lying');
  void line.live.stand();
  await pass(300);
  expect(stateWords(line.live.view)[1]).toBe('Standing up...');
  line.live.stop();
  await pass(1000);
  const { info } = line.robot;
  expect(line.live.view.state).toMatchObject({ status: 'stopped', posture: 'lying', force: 'holding' });
  expect(stopInfo(line.live.view, info, [])?.body).toBe('The motors hold the robot in place.');
  void line.live.clearStop(false);
  await pass(300);
  expect(stateWords(line.live.view)[1]).toBe('Motors on');
});
it('says of a hot servo what the robot does at that moment, and what a person can do', async () => {
  await words('standing');
  const { robot, live } = line;
  const more = () => faultsNow(live.view, robot.info, { mistakes: [] }).find((f) => f.key.startsWith('servo_hot'));
  robot.heat('rf_lower', 81);
  await pass(300);
  expect(live.view.state?.status).toBe('lying_down');
  expect(more()?.more).toBe('The robot lies down to protect it.');
  live.stop();
  await pass(1000);
  expect(live.view.state).toMatchObject({ status: 'stopped', force: 'holding' });
  expect(more()?.more).toBe('Let the robot lie down.');
  robot.limpNow();
  await pass(300);
  expect(more()?.more).toBe('The robot lay down to protect it.');
  expect(more()?.facts.map(([name]) => name)).toEqual(['Servo number', 'Temperature', 'Limit', 'Likely causes']);
});
it('tells a robot that lies to be charged, not to lie down', async () => {
  for (const volts of [10.4, 9.9]) {
    line.robot.volts = volts;
    await pass(300);
    const [fault] = faultsNow(line.live.view, line.robot.info, { mistakes: [] });
    expect(fault?.more).toBe('Charge it before standing up.');
  }
});
it('does not say of a robot that walks that it does not walk', async () => {
  await words('standing');
  const { view } = line.live;
  const state = view.state && { ...view.state, warnings: [{ code: 'no_tilt' }] };
  const [fault] = faultsNow({ ...view, state }, line.robot.info, { mistakes: [] });
  expect([fault?.title, fault?.more]).toEqual(['No data from the IMU', 'The robot will not start a new walk.']);
});
it('keeps the silent control board in the bar when nobody answers a Stop', async () => {
  await words('noBoard');
  const { view } = line.live;
  expect(stateWords({ ...view, stop: 'fail' })[1]).toBe('Control board offline');
  expect(stateWords({ ...view, stop: 'fail', link: 'lost' })[1]).toBe('No connection');
  const [fault] = faultsNow(view, line.robot.info, { mistakes: [] });
  expect(fault?.more).toMatch(/^The robot can't be moved or stopped from here\. .*turn off its power switch/);
});
it('logs who made the robot lie down, and one stop once', async () => {
  line.end();
  const log = new History();
  const { info } = line.robot;
  line = new Line(undefined, {
    onEvent: (event) => log.readEvent(event, line.live.view, info),
    onState: (state) => log.readState(state, line.live.view, info),
  });
  await words('standing');
  void line.live.lieDown();
  await pass(12_000);
  expect(log.log[0]).toMatchObject({ text: 'Lay down', from: '', more: undefined });
  line.robot.standNow();
  await pass(25_000);
  expect(log.log[0]).toMatchObject({ text: 'Lay down automatically', from: 'Robot' });
  line.robot.standNow();
  await pass(300);
  const stops = () => log.log.filter((e) => e.text === 'Stopped').length;
  for (const wanted of [1, 2]) {
    line.live.stop();
    line.live.stop(); // as the second road does
    await pass(1000);
    expect(stops()).toBe(wanted);
    void line.live.clearStop(false);
    await pass(500);
  }
});
it('does not log a control board without power as a stop of everything', async () => {
  await words('noBoard');
  const log = new History();
  const by = { kind: 'guard' as const, name: 'guard' };
  log.readEvent(
    { t: 'event', now: 1, round: 1, what: 'stopped', by, reason: 'board_silent' },
    line.live.view,
    line.robot.info,
  );
  log.readStops(
    { stops: [{ time: '2026-01-02T03:04:05Z', boot: 'x', round: 1, now: 1, by, reason: 'board_silent' }] } as never,
    'Mac',
  );
  const entry = {
    text: 'Control board stopped responding',
    more: 'That is normal when the power switch is turned off.',
    from: 'Robot',
  };
  expect(log.log).toEqual([expect.objectContaining(entry), expect.objectContaining(entry)]);
});
it('tells in the log that control ended because the servos lost their power', async () => {
  await pass(300);
  const event = { t: 'event' as const, now: 1, round: 1, what: 'control_ended', client: 1, reason: 'supply_off' };
  expect(eventEntry(event, line.live.view, line.robot.info, 0)).toMatchObject({
    kind: 'control',
    text: 'This device lost control',
    more: 'The servos lost their power.',
  });
});

it.each([
  ['The robot lay down to protect it.', 'The robot lay down to protect it.', ''],
  ['Let it cool before walking.', '', 'Let it cool before walking.'],
  [
    'The robot will not start a new walk. Check the cables.',
    'The robot will not start a new walk.',
    'Check the cables.',
  ],
  [
    "The robot can't be moved or stopped from here. Before you touch it, turn off its power switch.",
    '',
    "The robot can't be moved or stopped from here. Before you touch it, turn off its power switch.",
  ],
])('what a fault says: %s', (more, did, todo) => expect(didAndDo(more)).toEqual([did, todo]));
