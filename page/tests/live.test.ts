import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { type Motion, signalOf } from '../src/robot/live.ts';
import { later, Line, now, pass } from './line.ts';
import { faultsNow } from '../src/robot/words.ts';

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
  it('ends when the connection is silent for half a second, and the next press goes on', async () => {
    await inControl();
    for (const gap of [600, 1500, 2300]) {
      expect(line.live.move(forward())).toBe(true);
      await pass(1000);
      expect(line.robot.status).toBe('moving');
      line.gap(gap);
      await pass(gap - 20);
      expect(line.live.view.motion).toBeNull();
      expect(line.robot.status).not.toBe('moving');
      expect(line.live.view.note?.text).toContain('Press again');
      await pass(300); // it does not walk on by itself
      expect(line.live.view).toMatchObject({ link: 'on', inControl: true, motion: null, panel: false });
      expect(line.robot.status).not.toBe('moving');
      await pass(200);
    }
    expect(line.live.move(forward())).toBe(true);
    await pass(500);
    expect(line.robot.status).toBe('moving');
    expect(line.lostWhileMoving).toBe(0);
  });
  it('goes on through a gap shorter than a wish counts', async () => {
    await inControl();
    line.live.move(forward());
    await pass(1000);
    line.gap(300);
    await pass(3000);
    expect(line.live.view.motion).not.toBeNull();
    expect(line.robot.status).toBe('moving');
  });
  it('ends when the robot has come to rest because the wishes came late', async () => {
    await inControl();
    line.live.move(forward());
    await pass(1000);
    line.robot.silence();
    await pass(150);
    expect(line.live.view).toMatchObject({ motion: null, inControl: true });
    expect(line.live.view.note?.text).toContain('Press again');
    expect(line.live.move(forward())).toBe(true); // while the feet are still set down
    await pass(1000);
    expect(line.robot.status).toBe('moving');
  });
  it('does not begin over a connection that is always slower than half a second', async () => {
    await inControl();
    line.delay = 300;
    await pass(6000);
    expect(line.live.move(forward())).toBe(false);
  });
});

describe('a robot that did not let itself be moved when control was taken', () => {
  const arms = () => line.sent.filter((m) => m.t === 'arm').length;
  /** The robot refuses, or with `null` is slow to answer, every request to allow motion. */
  function refuse(error: string | null) {
    const answer = line.robot.answer.bind(line.robot);
    line.robot.answer = (client, message) => {
      if (message.t !== 'arm') return answer(client, message);
      if (error) return { t: 'result', now: line.robot.now, ok: false, error, id: message.id };
      later(300, () => client.tell(answer(client, message) as never));
      return { t: 'result', now: line.robot.now, ok: true }; // without a number it answers nothing
    };
    return () => (line.robot.answer = answer);
  }
  async function refusedOnce(error = 'too_old') {
    line.robot.standNow();
    await pass(300);
    const again = refuse(error);
    void line.live.take();
    await pass(200);
    again();
    expect(line.live.view).toMatchObject({ inControl: true, note: { text: `refused: ${error}` } });
    expect(line.robot.status).toBe('watching');
    line.sent = [];
  }

  it('may be moved although the connection was held up for half a second', async () => {
    line.robot.standNow();
    await pass(380); // the news of the page is some 80 ms old
    line.heldUntil = now() + 460;
    void line.live.take();
    await pass(1000);
    expect(line.live.view.note).toBeNull();
    expect(line.robot.status).toBe('ready');
    line.sent = [];
    expect(line.live.move(forward())).toBe(true);
    await pass(2000);
    expect(line.robot.status).toBe('moving');
    expect(line.robot.stand.y).toBeGreaterThan(0.1);
    expect(arms()).toBe(0);
  });
  it('asks once for each press while the robot refuses, and says why', async () => {
    await refusedOnce();
    refuse('joint_silent');
    for (const press of [1, 2]) {
      line.live.note('');
      expect(line.live.move(forward())).toBe(true);
      await pass(3000);
      expect(line.live.view).toMatchObject({ motion: null, note: { text: 'refused: joint_silent' } });
      expect(arms()).toBe(press);
    }
  });
  it('does not ask without end when the robot agrees and still does not move', async () => {
    await refusedOnce();
    line.robot.answer = (_, { t, id }) =>
      t === 'wish' ? { t: 'result', now: 0, ok: false, error: 'not_armed', id } : { t: 'result', now: 0, ok: true, id };
    line.live.move(forward());
    await pass(3000);
    expect(line.live.view).toMatchObject({ motion: null, note: { text: 'refused: not_armed' } });
    expect(arms()).toBe(1);
  });
  it('waits for the answer that is on its way, and does not ask beside it', async () => {
    line.robot.standNow();
    await pass(300);
    refuse(null);
    void line.live.take();
    await pass(50);
    expect(line.live.move(forward())).toBe(true);
    await pass(1000);
    expect(line.robot.status).toBe('moving');
    expect(arms()).toBe(1);
    expect(line.live.view.note).toBeNull();
  });
  it('does not walk when the control was let go before the robot agreed', async () => {
    await refusedOnce();
    refuse(null);
    line.live.move(forward());
    await pass(100);
    line.live.letGo();
    await pass(1000);
    expect(arms()).toBe(1);
    expect(line.robot.status).toBe('ready');
    expect(line.robot.stand.y).toBe(0);
  });
  it.each([
    ['a Stop', () => line.live.stop()],
    ['the motors were turned off', () => line.robot.limpNow()],
    ['the motors of one part were turned off', () => (line.robot.holding[line.robot.holding.length - 1] = false)],
    [
      'another computer took control',
      () => {
        const laptop = { id: 99, kind: 'page' as const, name: 'Laptop', visible: true, tell: () => undefined };
        line.robot.clients.set(99, laptop);
        line.robot.answer(laptop, { v: 1, t: 'take', seen: line.robot.round, from_other: true });
      },
    ],
  ])('does not ask after %s', async (_, happens) => {
    await refusedOnce();
    happens();
    await pass(1000);
    line.live.move(forward());
    await pass(1000);
    expect(arms()).toBe(0);
    expect(line.live.view.motion).toBeNull();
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
    expect(line.live.view).toMatchObject({ stop: 'sent', motion: null, panel: false }); // who pressed it knows why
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
    line.robot.latch({ kind: 'button', name: 'button' }, 'robot_button');
    await pass(300);
    line.live.stop();
    expect(line.live.view.stop).toBe('sent');
    await pass(300);
    expect(line.live.view.stop).toBe('');
  });
  it('gives control back when it is cleared', async () => {
    line.robot.standNow();
    line.robot.latch({ kind: 'page', name: 'Desk' }, 'page_stop');
    await pass(300);
    const cleared = line.live.clearStop(false);
    expect(line.live.view.clearing).toBe('Clearing...');
    await pass(300);
    expect((await cleared)?.ok).toBe(true);
    expect(line.live.view).toMatchObject({ clearing: '', inControl: true, panel: false });
    expect(line.robot.status).toBe('ready');
  });
  it('is cleared although the first request was held up on its way', async () => {
    line.robot.standNow();
    line.robot.latch({ kind: 'page', name: 'Desk' }, 'page_stop');
    await pass(300);
    line.gap(800);
    const cleared = line.live.clearStop(false);
    await pass(1500);
    expect((await cleared)?.ok).toBe(true);
    expect(line.live.view).toMatchObject({ clearing: '', clearFailed: null, inControl: true });
    expect(line.robot.status).toBe('ready');
  });
  it('is not cleared by a request that was held up while somebody stopped it again', async () => {
    line.robot.standNow();
    line.robot.latch({ kind: 'page', name: 'Desk' }, 'page_stop');
    await pass(300);
    line.gap(800);
    void line.live.clearStop(false);
    await pass(400);
    line.robot.latch({ kind: 'button', name: 'button' }, 'robot_button');
    await pass(1500);
    expect(line.robot.status).toBe('stopped');
    expect(line.live.view).toMatchObject({ clearing: '', inControl: false, panel: true }); // with the reason
  });
  it('lets the robot lie down with a press that comes while it takes hold again', async () => {
    line.robot.standNow();
    line.robot.latch({ kind: 'page', name: 'Desk' }, 'page_stop');
    await pass(300);
    line.delay = 150;
    void line.live.clearStop(false);
    while (line.live.view.note?.text !== 'Stop cleared') await pass(10);
    const last = () => line.sent.filter(({ t }) => t === 'arm' || t === 'lie_down').at(-1)?.t;
    const lying = line.live.lieDown();
    await pass(50);
    expect(last()).toBe('arm'); // until that is answered the robot refuses everything else
    await pass(1000);
    expect((await lying).ok).toBe(true);
    expect(last()).toBe('lie_down');
    expect(line.robot.status).toBe('lying_down');
  });
  it('wins over clearing, and nothing says otherwise in between', async () => {
    line.robot.standNow();
    line.robot.latch({ kind: 'page', name: 'Desk' }, 'page_stop');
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
  it('is lost after a second of silence, with control after three, and comes back by itself', async () => {
    await inControl();
    line.live.move(forward());
    await pass(200);
    line.deaf = true;
    await pass(1500);
    expect(line.live.view).toMatchObject({ link: 'lost', motion: null });
    await pass(2500);
    line.deaf = false;
    await pass(6000);
    expect(line.live.view.link).toBe('on');
    expect(line.live.view.inControl).toBe(false);
    expect(line.live.view.note?.text).toBe('Reconnected');
  });
  it('is weak when answers usually take long, and not for a single late one', async () => {
    await inControl();
    const weak: number[] = [];
    line.live.subscribe(() => line.live.view.weak && weak.push(line.live.view.delay));
    for (const gap of [250, 300, 450, 700]) {
      line.gap(gap);
      await pass(6000);
    }
    expect(weak).toEqual([]);
    line.delay = 160; // the sign shows it, and nothing is stopped or said
    await pass(6000);
    expect(line.live.view.weak).toBe(false);
    expect(signalOf(line.live.view)).toEqual({ level: 1, word: 'Poor', limitedBy: 'Latency' });
    line.delay = 280;
    await pass(6000);
    expect(line.live.view.weak).toBe(true);
    expect(line.live.view.delay).toBeGreaterThan(500);
    line.delay = 0;
    await pass(6000);
    expect(line.live.view.weak).toBe(false);
  });
  it('tells how long ago the robot was last heard, whatever was tried since', async () => {
    await inControl();
    line.deaf = true;
    await pass(12_000);
    expect(line.live.view.link).not.toBe('on');
    expect(line.live.silence).toBe(12);
  });
  it.each([
    [-54, 35, 4, 'Strong', undefined],
    [-60, 99, 4, 'Strong', undefined],
    [-61, 35, 3, 'Good', 'Wi-Fi strength'],
    [-70, 199, 3, 'Good', 'Both'],
    [-76, 35, 2, 'Weak', 'Wi-Fi strength'],
    [-54, 299, 2, 'Weak', 'Latency'],
    [-81, 35, 1, 'Poor', 'Wi-Fi strength'],
    [-54, 300, 1, 'Poor', 'Latency'],
    [undefined, 35, 4, 'Strong', undefined], // over a cable
  ])('shows the worse of %s dBm and %s ms', (strength, delay, level, word, limitedBy) => {
    expect(signalOf({ link: 'on', delay }, strength)).toEqual({ level, word, limitedBy });
    expect(signalOf({ link: 'lost', delay }, strength)).toMatchObject({ level: 0, word: 'No connection' });
  });
  it('is weak when it breaks off again and again', async () => {
    await inControl();
    for (let i = 0; i < 2; i++) {
      line.gap(700);
      await pass(5000);
    }
    expect(line.live.view.weak).toBe(true);
    expect(faultsNow(line.live.view, line.robot.info, { mistakes: [] })[0]?.title).toBe('Connection keeps dropping');
    await pass(30_000);
    expect(line.live.view.weak).toBe(false);
  });
  it('is not blamed for a browser that was busy', async () => {
    await inControl();
    const seen = new Set<unknown>();
    line.live.subscribe(() => {
      const { weak, link, delay, inControl } = line.live.view;
      seen.add(`${weak} ${link} ${inControl} ${delay > 100}`);
    });
    for (let i = 0; i < 4; i++) {
      // nothing runs for 1.5 s, neither timers nor messages, and then the timers are first
      line.stall(1500);
      await pass(3000);
    }
    expect([...seen].filter((each) => each !== 'false on true false')).toEqual([]);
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
  robot.latch({ kind: 'page', name: 'Laptop' }, 'page_stop');
  await pass(300);
  expect(live.view).toMatchObject({ panel: false, note: null }); // who pressed there reads it there
});
