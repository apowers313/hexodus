import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Motion } from '../src/robot/live.ts';
import { Line, pass } from './line.ts';

let line: Line;
const wishes = () => line.sent.filter((m) => m.t === 'wish');
const forward = (): Motion => ({ doing: 'Walking forward', next: () => ({ velocity: [0.15, 0, 0] }) });

async function inControl() {
  line.robot.standNow();
  await pass(300);
  expect((await Promise.all([line.live.take(), pass(200)]))[0].ok).toBe(true);
  await pass(200);
  expect(line.live.view.inControl).toBe(true);
}
beforeEach(() => {
  vi.useFakeTimers();
  line = new Line();
});
afterEach(() => {
  line.end();
  vi.useRealTimers();
});

describe('moving', () => {
  it('sends the wish again and again while pressed, and the robot walks', async () => {
    await inControl();
    line.sent = [];
    expect(line.live.move(forward())).toBe(true);
    await pass(2000);
    expect(wishes().length).toBeGreaterThan(35);
    expect(line.robot.stand.y).toBeGreaterThan(0.2);
    expect(line.live.view.state?.status).toBe('moving');
  });
  it('ends the wish at once when let go, says so until the robot rests, then only keeps control', async () => {
    await inControl();
    line.live.move(forward());
    await pass(1000);
    line.sent = [];
    line.live.letGo();
    expect(wishes()[0]).not.toHaveProperty('velocity');
    await pass(1500);
    expect(line.live.view.state?.status).toBe('ready');
    line.sent = [];
    await pass(1000);
    expect(wishes()).toHaveLength(0);
    expect(line.sent.filter((m) => m.t === 'keep').length).toBeGreaterThan(8);
    expect(line.live.view.inControl).toBe(true);
  });
  it('ends when the page is hidden, and gives control back', async () => {
    await inControl();
    line.live.move(forward());
    await pass(500);
    line.live.setVisible(false);
    expect(line.live.view.motion).toBeNull();
    await pass(1500);
    expect(line.robot.holder).toBeUndefined();
    expect(line.robot.status).toBe('watching');
    line.live.setVisible(true);
    expect(line.live.view.left).toBe(true); // the page says why
    await inControl();
    expect(line.live.view.left).toBe(false);
  });
  it('gives back control that arrives after the page was hidden', async () => {
    line.robot.standNow();
    await pass(300);
    line.delay = 150;
    void line.live.take();
    await pass(100);
    line.live.setVisible(false);
    await pass(1000);
    expect(line.live.view.inControl).toBe(false);
    expect(line.robot.holder).toBeUndefined();
    expect(line.robot.last_end?.reason).toBe('released');
  });
  it.each([100, 500])('does not stand up when the page is hidden %i ms after it asked', async (ms) => {
    await pass(300);
    line.delay = 200;
    void line.live.stand();
    await pass(ms);
    line.live.setVisible(false);
    await pass(3000);
    expect(line.robot.playing).toBeUndefined();
    expect(line.robot.posture).toBe('lying');
    expect(line.robot.holder).toBeUndefined();
  });
  it('takes control from another only when it has seen that one', async () => {
    line.robot.standNow();
    await pass(300);
    const laptop = { id: 99, kind: 'page' as const, name: 'Laptop', visible: true, tell: () => undefined };
    line.robot.clients.set(99, laptop);
    line.robot.answer(laptop, { v: 1, t: 'take', seen: line.robot.round });
    void line.live.take(); // pressed at the same moment
    await pass(20);
    expect(line.robot.holder?.name).toBe('Laptop');
    expect(line.live.view.note?.text).toBe('refused: held_by_other');
    await pass(200);
    void line.live.take();
    await pass(20);
    expect(line.robot.holder?.name).toBe('Desk');
  });
  it('does nothing without control', async () => {
    line.robot.standNow();
    await pass(300);
    expect(line.live.move(forward())).toBe(false);
    expect(wishes()).toHaveLength(0);
  });
  it('ends when another computer takes over, and says that control was lost in the middle of it', async () => {
    await inControl();
    line.live.move(forward());
    await pass(500);
    const laptop = { id: 99, kind: 'page' as const, name: 'Laptop', visible: true, tell: () => undefined };
    line.robot.clients.set(99, laptop);
    line.robot.answer(laptop, { v: 1, t: 'take', seen: line.robot.round, from_other: true });
    await pass(200);
    expect(line.live.view.motion).toBeNull();
    expect(line.live.view.inControl).toBe(false);
    expect(line.lostWhileMoving).toBe(1);
  });
  it('ends when the connection becomes slower than half a second', async () => {
    await inControl();
    line.live.move(forward());
    await pass(500);
    line.delay = 400;
    await pass(1500);
    expect(line.live.view.motion).toBeNull();
    expect(line.live.move(forward())).toBe(false);
  });
});

describe('stop', () => {
  it('goes out on both roads, whatever happens, and is confirmed by the state of the robot alone', async () => {
    await inControl();
    line.live.move(forward());
    await pass(500);
    line.sent = [];
    line.live.stop();
    expect(line.sent[0]).toMatchObject({ t: 'stop' });
    expect(line.posted).toBe(1);
    expect(line.live.view).toMatchObject({ stop: 'sent', motion: null, panel: true });
    await pass(1000);
    expect(line.live.view.stop).toBe('');
    expect(line.live.view.state?.status).toBe('stopped');
  });
  it('is repeated until confirmed, and is said to have failed after two seconds', async () => {
    line.robot.standNow();
    await pass(300);
    line.live.stop();
    line.deaf = true;
    line.robot.status = 'watching';
    await pass(700);
    expect(line.live.view.stop).toBe('wait');
    await pass(2000);
    expect(line.live.view.stop).toBe('fail');
    expect(line.posted).toBeGreaterThan(4);
    line.deaf = false;
    await pass(9000);
    expect(line.live.view.stop).toBe('');
    expect(line.robot.status).toBe('stopped');
  });
  it('works for a page that is not in control and before the first state', () => {
    line.live.stop();
    expect(line.posted).toBe(1);
    expect(line.live.view.stop).toBe('fail');
  });
  it('is sent again after the connection was lost', async () => {
    line.robot.standNow();
    await pass(300);
    line.cut();
    expect(line.live.view).toMatchObject({ link: 'lost', panel: true });
    line.live.stop();
    await pass(3000);
    expect(line.live.view.link).toBe('on');
    expect(line.robot.status).toBe('stopped');
    expect(line.live.view.stop).toBe('');
  });
  it('is not confirmed by an older stop', async () => {
    line.robot.standNow();
    line.robot.latch({ kind: 'button', name: 'button' }, 'button_k1');
    await pass(300);
    line.live.stop();
    expect(line.live.view.stop).toBe('sent');
    await pass(300);
    expect(line.live.view.stop).toBe('');
  });
  it('gives control back when it is cleared', async () => {
    line.robot.standNow();
    line.robot.latch({ kind: 'page', name: 'Desk' }, 'stop_button');
    await pass(300);
    const cleared = line.live.clearStop(false);
    expect(line.live.view.clearing).toBe('Clearing...');
    await pass(300);
    expect((await cleared)?.ok).toBe(true);
    expect(line.live.view).toMatchObject({ clearing: '', inControl: true, panel: false });
    expect(line.robot.status).toBe('ready');
  });
  it('wins over clearing, and nothing says otherwise in between', async () => {
    line.robot.standNow();
    line.robot.latch({ kind: 'page', name: 'Desk' }, 'stop_button');
    await pass(300);
    line.delay = 150;
    void line.live.clearStop(false);
    await pass(50);
    line.live.stop();
    const seen = new Set<string>();
    line.live.subscribe(() => {
      const { stop, note, inControl, state } = line.live.view;
      if (note) seen.add(note.text);
      if (inControl) seen.add('in control');
      if (!stop && state?.last_stop && state.last_stop.now < 1000.35) seen.add('confirmed by the old stop');
    });
    await pass(1000);
    expect([...seen]).toEqual([]);
    expect(line.live.view).toMatchObject({ stop: '', clearing: '', inControl: false });
    expect(line.robot.status).toBe('stopped');
  });
  it('is confirmed although the stop with the button on the robot stays the one that counts', async () => {
    line.robot.standNow();
    line.robot.button();
    await pass(300);
    const { last_stop } = line.robot;
    void line.live.clearStop(false);
    line.live.stop();
    line.robot.last_stop = last_stop;
    await pass(1000);
    expect(line.live.view.stop).toBe('');
  });
  it('is confirmed by a robot whose clock began anew', async () => {
    await pass(300);
    line.live.stop();
    line.cut();
    line.robot.now = 5;
    await pass(3000);
    expect(line.live.view.stop).toBe('');
  });
});

describe('connection', () => {
  it('is lost after a second of silence and comes back by itself', async () => {
    await inControl();
    line.live.move(forward());
    await pass(200);
    line.deaf = true;
    await pass(2000);
    expect(line.live.view).toMatchObject({ link: 'lost', inControl: false, motion: null });
    line.deaf = false;
    await pass(3000);
    expect(line.live.view.link).toBe('on');
    expect(line.live.view.inControl).toBe(false);
    expect(line.live.view.note?.text).toBe('Reconnected');
  });
  it('measures how long an answer takes', async () => {
    line.delay = 120;
    await pass(4000);
    expect(line.live.view.weak).toBe(true);
    expect(line.live.view.delay).toBeGreaterThanOrEqual(240);
    line.delay = 0;
    await pass(6000);
    expect(line.live.view.weak).toBe(false);
  });
  it('tells the page when the robot no longer knows this browser', async () => {
    await pass(100);
    line.robot.answer = () => ({ t: 'result', now: 0, ok: false, error: 'not_signed_in' });
    await pass(1000);
    expect(line.signedOut).toBe(1);
  });
});

it('stands up and lies down', async () => {
  await pass(300);
  const stood = line.live.stand();
  await pass(500);
  expect((await stood).ok).toBe(true);
  expect(line.live.view.state?.playing).toBe('stand');
  await pass(4500);
  expect(line.live.view.state).toMatchObject({ posture: 'standing', force: 'holding' });
  const lay = line.live.lieDown();
  await pass(6000);
  expect((await lay).ok).toBe(true);
  expect(line.live.view.state).toMatchObject({ posture: 'lying', force: 'limp' });
});
it('shows the details of a stop that the robot made itself, and drops a note that is no longer true', async () => {
  const { robot, live } = line;
  robot.standNow();
  await pass(300);
  live.stop();
  await pass(300);
  live.setPanel(false);
  void live.clearStop(false);
  await pass(300);
  expect(live.view.note?.text).toBe('Stop cleared');
  robot.latch({ kind: 'guard', name: 'guard' }, 'joint_blocked', 'lf_upper');
  await pass(300);
  expect(live.view).toMatchObject({ panel: true, note: null });
  void live.clearStop(false);
  await pass(300);
  expect(live.view.note?.text).toBe('Stop cleared');
  live.stop();
  expect(live.view.note).toBeNull();
  await pass(300);
  void live.clearStop(false);
  await pass(300);
  robot.latch({ kind: 'page', name: 'Laptop' }, 'stop_button');
  await pass(300);
  expect(live.view).toMatchObject({ panel: false, note: null }); // who pressed there reads it there
});
