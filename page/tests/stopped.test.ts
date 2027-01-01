// Wherever the robot is stopped the page shows the way on: every combination of what it can say of itself.
import { createElement, Fragment } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import type { State } from '../src/contract/live.out.ts';
import type { View } from '../src/robot/live.ts';
import { faultsNow } from '../src/robot/words.ts';
import { type App, AppContext } from '../src/ui/app.ts';
import { BannerLine, bannerNow, BannerPanel, isOpen, NextStep } from '../src/ui/banner.tsx';
import { ROSPIDER } from './line.ts';

const { info } = new FakeRobot(ROSPIDER);
const page = (name: string) => ({ kind: 'page' as const, name });
const guard = { kind: 'guard' as const, name: 'guard' };
const ALL = {
  stop: [
    undefined, // a robot that does not say why
    { by: page('Desk'), reason: 'stop_button' },
    { by: page('Laptop'), reason: 'stop_button' },
    { by: { kind: 'button' as const, name: 'button' }, reason: 'button_k1' },
    { by: { kind: 'program' as const, name: 'gait' }, reason: 'asked' },
    ...['tilted', 'joint_blocked', 'joint_silent', 'restarted', 'own_body', 'walking_silent', 'board_silent', 'own_fault', 'new_one'].map(
      (reason) => ({ by: guard, reason, part: 'lf_lower' }),
    ),
  ],
  body: [
    { posture: 'lying', force: 'limp' }, { posture: 'lying', force: 'holding' }, { posture: 'standing', force: 'holding' },
    { posture: 'standing', force: 'mixed' }, { posture: 'other', force: 'holding' }, { posture: 'other', force: 'limp' },
    { posture: 'not_known', force: 'not_known' },
  ],
  clear: [undefined, 'busy', 'tilted'],
  lie: [undefined, 'busy', 'tilted', 'supply_off'],
  stand: [undefined, 'locked_hot', 'locked_battery'],
  warning: [undefined, 'motor_off', 'no_tilt', 'servo_hot', 'supply_off'],
  open: [false, true],
  failed: [null, { text: 'A servo.', part: 'lf_lower' }],
} as const; // prettier-ignore

function* every<T extends Record<string, readonly unknown[]>>(all: T): Generator<{ [K in keyof T]: T[K][number] }> {
  const names = Object.keys(all);
  const count = names.reduce((n, name) => n * (all[name]?.length ?? 1), 1);
  for (let i = 0; i < count; i++) {
    let rest = i;
    yield Object.fromEntries(
      names.map((name) => {
        const list = all[name] ?? [];
        const one = list[rest % list.length];
        rest = Math.floor(rest / list.length);
        return [name, one];
      }),
    ) as { [K in keyof T]: T[K][number] };
  }
}

it('shows "Clear stop" wherever the robot is stopped, or says what to do first', () => {
  const robot = new FakeRobot(ROSPIDER);
  robot.heat('lf_lower', 81);
  const plain = robot.state();
  const seen = { clear: 0, lie: 0, sentence: 0 };
  for (const now of every(ALL)) {
    const { clear, lie, stand, warning, open, failed } = now;
    const state = {
      ...plain, ...now.body, status: 'stopped', holder: undefined,
      last_stop: now.stop && { now: 1, round: 1, ...now.stop },
      cannot: { ...(clear && { clear_stop: clear }), ...(lie && { lie_down: lie }), ...(stand && { stand }) },
      warnings: warning ? [{ code: warning, part: 'lf_lower', value: 81 }] : [],
    } as unknown as State; // prettier-ignore
    const view = {
      link: 'on', stop: '', stopping: false, panel: open, clearing: '', clearFailed: failed, state, weak: false, delay: 0,
      hello: { client: 1, name: 'Desk' }, motion: null, asked: null, left: false, inControl: false,
    } as unknown as View; // prettier-ignore
    const faultList = faultsNow(view, info, { mistakes: [] });
    const app = {
      info, view, state, faultList, path: '/', live: {}, confirm: () => undefined, go: () => undefined,
      controls: { freesHand: () => false, onLetGo: () => () => undefined }, history: { timeOf: () => 0, minutesTo: () => 5 },
    } as unknown as App; // prettier-ignore
    const banner = bannerNow(app);
    const shown = isOpen(app, banner);
    const html = (...parts: Parameters<typeof createElement>[2][]) =>
      renderToStaticMarkup(createElement(AppContext, { value: app }, createElement(Fragment, null, ...(parts as []))));
    const line = html(createElement(BannerLine, { banner, open: shown }), banner && shown && createElement(BannerPanel, { banner })); // prettier-ignore
    const what = JSON.stringify(now);
    const clears = line.split('Clear stop<').length - 1;
    const lies = line.includes('role="switch"') && line.includes('may fall');
    if (clear !== 'tilted' && !lies) {
      expect(clears, what).toBe(1);
      seen.clear += 1;
    } else if (clear !== 'tilted') {
      expect(clears, what).toBe(0);
      seen.lie += 1;
    } else {
      expect(clears, what).toBe(0);
      expect(line, what).toContain('Support the body and set it on level ground.');
      seen.sentence += 1;
    }
    // the card on Home, Drive, Legs and Arm offers nothing twice, and nothing that would be refused
    expect(html(createElement(NextStep)), what).not.toMatch(/Clear stop<|stand up|Take control/);
  }
  expect(Math.min(...Object.values(seen))).toBeGreaterThan(0);
});
