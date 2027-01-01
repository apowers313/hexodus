// Walking, body and arm with a real mouse and real keys. What a control asks for is counted at the robot.
import type { Page } from '@playwright/test';
import type { FakeServer } from '../fake/server.ts';
import { poseNow } from '../src/robot/moves.ts';
import { ACTS, digitOf, keysOf } from '../src/ui/controls.ts';
import { faultsOfLayout } from './faults-of-layout.ts';
import { expect, holdMouse, keepStanding, tap, test } from './setup.ts';

interface Wish {
  velocity?: number[];
  joints?: Record<string, number>;
  pose?: { height?: number; roll?: number; pitch?: number };
}
/** Every wish that reaches the robot from now on. */
function listen({ robot }: FakeServer): Wish[] {
  const wishes: Wish[] = [];
  const answer = robot.answer.bind(robot);
  robot.answer = (client, message) => {
    if (message.t === 'wish') wishes.push(message);
    return answer(client, message);
  };
  return wishes;
}
const moves = (w: Wish | undefined) => !!w && ((w.velocity ?? []).some(Boolean) || !!w.joints || !!w.pose);
const rests = async ({ robot }: FakeServer) => {
  await expect.poll(() => robot.status).toBe('ready');
};
const go = (page: Page, id: string) => page.locator(`.dash [data-go="${id}"], .armctl [data-go="${id}"]`);
const act = (page: Page, id: string) => page.locator(`[data-act="${id}"]`);
const at = ({ robot }: FakeServer, joint: string) => robot.measured[robot.index(joint)] ?? 0;
const pose = ({ robot }: FakeServer) => poseNow(robot.info, robot.state());
const arrives = async (page: Page, server: FakeServer, name: string) => {
  await expect.poll(() => pose(server)).toBe(name);
  await expect(page.locator('.going')).toHaveCount(0);
  await rests(server);
};
/** Everything has ended: the page asks for nothing more, and says that by a wish without anything in it. */
const ended = async (server: FakeServer, wishes: Wish[]) => {
  await rests(server);
  const count = wishes.length;
  await new Promise((done) => setTimeout(done, 400));
  expect(wishes.slice(count).filter(moves)).toEqual([]);
};
const drive = async (page: Page, open: (path: string, state: string) => Promise<void>, path = '/drive') => {
  await open(path, 'standing');
  await keepStanding(page);
};
/**
 * The marked point of the hand, or the body, in the drawing, once the drawing has found its size. It is drawn from measured
 * angles, so it trembles by a part of a pixel for ever: at rest is less than a pixel from where it was, not the same number.
 */
const handle = async (page: Page, what: '.handle' | '.bodygrip'): Promise<[number, number]> => {
  let at: [number, number] = [NaN, NaN];
  await expect
    .poll(async () => {
      const box = await page.locator(what).boundingBox();
      if (!box) return false;
      const [x, y] = at;
      at = [box.x + box.width / 2, box.y + box.height / 2];
      return Math.hypot(at[0] - x, at[1] - y) < 1;
    })
    .toBe(true);
  return at;
};

test.describe('on Drive', () => {
  test.beforeEach(async ({ page, open }) => {
    await drive(page, open);
  });

  test('pointing at things moves nothing, and neither does coming to them with Tab', async ({ page, server }) => {
    const wishes = listen(server);
    for (const button of await page.locator('[data-act], [data-go]').all()) {
      await button.hover({ force: true });
      await button.focus();
    }
    await page.mouse.move(...(await handle(page, '.handle')));
    await page.mouse.move(...(await handle(page, '.bodygrip')));
    await ended(server, wishes);
    expect(wishes).toEqual([]);
  });

  test('a short press of each key moves its own part its own way, and then all rests', async ({ page, server }) => {
    const wishes = listen(server);
    for (const [id, { key, axis, way }] of Object.entries(ACTS)) {
      wishes.length = 0;
      await page.keyboard.press(key, { delay: 60 });
      await expect.poll(() => wishes.some(moves), { message: id }).toBe(true);
      await expect(act(page, id), id).not.toHaveClass(/pressed/);
      await rests(server);
      const asked = wishes.filter(moves);
      const last = asked.at(-1);
      const k = ['x', 'y', 'turn'].indexOf(axis);
      if (k >= 0) expect(Math.sign(last?.velocity?.[k] ?? 0), id).toBe(way);
      expect(
        asked.every((w) => !!w.joints === id.startsWith('arm') && !!w.pose === id.startsWith('body')),
        id,
      ).toBe(true);
    }
  });

  test('keys held together act together, and rolling from one to the next does not stop', async ({ page, server }) => {
    const wishes = listen(server);
    for (const key of ['w', 'r', 'j']) await page.keyboard.down(key);
    await expect.poll(() => wishes.some((w) => w.velocity?.[0] && w.pose?.height && w.joints)).toBe(true);
    for (const key of ['r', 'j']) await page.keyboard.up(key);
    await expect.poll(() => Object.keys(wishes.at(-1) ?? {})).not.toContain('joints');
    const from = wishes.length;
    await page.keyboard.down('q');
    await page.keyboard.up('w');
    await expect.poll(() => wishes.at(-1)?.velocity?.[0]).toBe(0);
    expect(wishes.slice(from).every((w) => w.velocity?.some(Boolean))).toBe(true);
    await page.keyboard.up('q');
    await ended(server, wishes);
  });

  test('letting go of one key leaves the others on', async ({ page, server }) => {
    const wishes = listen(server);
    await page.keyboard.down('w');
    await page.keyboard.down('j');
    const yaw = at(server, 'limb_yaw');
    await expect.poll(() => at(server, 'limb_yaw') - yaw).toBeGreaterThan(0.1);
    await page.keyboard.up('w');
    await expect.poll(() => wishes.at(-1)?.velocity?.some(Boolean) ?? false).toBe(false);
    const then = at(server, 'limb_yaw');
    await expect.poll(() => at(server, 'limb_yaw') - then).toBeGreaterThan(0.1);
    await page.keyboard.up('j');
    await ended(server, wishes);
  });

  test('goes to every stored position after one click, and with its key also while Shift is held', async ({
    page,
    server,
  }) => {
    const { info } = server.robot;
    for (const name of Object.keys(info.poses).reverse()) {
      await go(page, `go-${name}`).click();
      await expect(go(page, `go-${name}`)).toHaveText(/Cancel/);
      await arrives(page, server, name);
    }
    for (const name of Object.keys(info.poses)) {
      const digit = digitOf(info, name);
      await page.keyboard.down('Shift');
      await page.keyboard.press(digit === '-' ? 'Minus' : `Digit${digit}`);
      await page.keyboard.up('Shift');
      await arrives(page, server, name);
    }
  });

  test('a second click on the same position cancels, a double click does not', async ({ page, server }) => {
    await go(page, 'go-straight_up').dblclick({ delay: 20 });
    await expect(go(page, 'go-straight_up')).toHaveClass(/going/);
    await page.waitForTimeout(700); // longer than a double click
    await go(page, 'go-straight_up').click();
    await expect(page.locator('.going')).toHaveCount(0);
    await rests(server);
    expect(pose(server)).not.toBe('straight_up');
  });

  test('opens and closes the gripper with one click each', async ({ page, server }) => {
    const [closed, wide] = server.robot.info.joints.find((j) => j.opening)?.opening ?? [0, 0];
    await go(page, 'grip-open').dblclick();
    await expect.poll(() => at(server, 'gripper')).toBeCloseTo(wide, 1);
    await page.keyboard.press('m');
    await expect.poll(() => at(server, 'gripper')).toBeCloseTo(closed, 1);
  });

  test('Space presses no button: at rest it does nothing, and Enter is what presses', async ({ page, server }) => {
    const wishes = listen(server);
    for (const id of ['go-look_ahead', 'go-reach_forward', 'grip-open', 'grip-close', 'body-level']) {
      if (id === 'body-level') {
        await page.keyboard.press('ArrowUp', { delay: 300 });
        await rests(server);
      }
      await go(page, id).click();
      await expect(page.locator('.going')).toHaveCount(0);
      await rests(server);
      await page.waitForTimeout(1300); // for a second after it moved Space still stops
      wishes.length = 0;
      await page.keyboard.press(' ');
      await page.waitForTimeout(200);
      expect(wishes, id).toEqual([]);
      expect(server.robot.status, id).toBe('ready');
    }
    await go(page, 'go-look_ahead').focus();
    await page.keyboard.press(' ');
    await expect(page.locator('.toast')).toHaveText('Enter presses a button. Space is for STOP.');
    expect(wishes).toEqual([]);
    for (let i = 0; i < 12; i++) await page.keyboard.down('Enter'); // held
    await expect(go(page, 'go-look_ahead')).toHaveClass(/going/);
    await page.keyboard.up('Enter');
  });

  const hand = async (page: Page) => {
    const [x, y] = await handle(page, '.handle');
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 20, y - 90, { steps: 3 });
  };
  const ways: [string, (page: Page) => Promise<void>][] = [
    ['W held', (page) => page.keyboard.down('w')],
    ['R held', (page) => page.keyboard.down('r')],
    ['J held', (page) => page.keyboard.down('j')],
    [
      'ten steps',
      async (page) => {
        await page.getByRole('button', { name: '10', exact: true }).click();
        await tap(act(page, 'walk-left'));
      },
    ],
    ['a stored position', (page) => go(page, 'go-straight_up').click()],
    ['the gripper', (page) => go(page, 'grip-open').click()],
    ['the hand dragged', hand],
  ];
  for (const [what, begin] of ways) {
    for (const [how, end] of [
      [
        'a right click',
        (page: Page) =>
          page.evaluate(() =>
            document
              .querySelector('.rows')
              ?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true })),
          ),
      ],
      ['another window', (page: Page) => page.evaluate(() => dispatchEvent(new Event('blur')))],
      ['a shortcut of the browser', (page: Page) => page.keyboard.down('Meta')],
    ] as const)
      test(`${what}: ${how} ends it, without any release`, async ({ page, server }) => {
        const wishes = listen(server);
        await begin(page);
        await expect.poll(() => wishes.some(moves)).toBe(true);
        await expect.poll(() => server.robot.status).toBe('moving');
        await end(page);
        await ended(server, wishes);
      });
    for (const key of ['Escape', ' '])
      test(`${what}: ${key === ' ' ? 'Space' : key} is STOP`, async ({ page, server }) => {
        await begin(page);
        await expect.poll(() => server.robot.status).toBe('moving');
        await page.keyboard.press(key);
        await expect.poll(() => server.robot.status).toBe('stopped');
      });
  }

  test('the keyboard comes to no button that moves the robot by itself', async ({ page, server }) => {
    const wishes = listen(server);
    await page.keyboard.press('?');
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.keyboard.press('Enter'); // closes it
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await page.keyboard.press('Enter');
    await ended(server, wishes);
    expect(wishes.filter(moves)).toEqual([]);
    await expect(page.locator('[data-act]:focus, [data-go]:focus')).toHaveCount(0);
  });

  /** One key as another keyboard layout reports it. */
  const send = (page: Page, type: 'keydown' | 'keyup', key: string, code: string) =>
    page.evaluate(
      ([type, key, code]) => dispatchEvent(new KeyboardEvent(type, { key, code, bubbles: true, cancelable: true })),
      [type, key, code] as const,
    );
  for (const [what, down, up] of [
    ['the layout changes', 'w', '\u0446'],
    ['Shift makes another letter of it', 'W', '\u0131'],
  ] as const)
    test(`a held key is let go although ${what}`, async ({ page, server }) => {
      const wishes = listen(server);
      await send(page, 'keydown', down, 'KeyW');
      await expect.poll(() => wishes.some(moves)).toBe(true);
      await send(page, 'keyup', up, 'KeyW');
      await expect(page.locator('.pressed')).toHaveCount(0);
      await ended(server, wishes);
    });
  test('keys of other layouts: other scripts by place, "?" by its sign, no digit block', async ({ page, server }) => {
    const wishes = listen(server);
    for (const [key, code] of [
      ['7', 'Numpad7'],
      ['8', 'Numpad8'],
      ['0', 'Numpad0'],
    ] as const) {
      await send(page, 'keydown', key, code);
      await send(page, 'keyup', key, code);
    }
    for (const code of ['Minus', 'Digit7']) {
      await send(page, 'keydown', '?', code);
      await expect(page.getByRole('dialog')).toBeVisible();
      await page.keyboard.press('Escape');
      await expect(page.getByRole('dialog')).toHaveCount(0);
      await expect.poll(() => server.robot.status).not.toBe('moving');
      if (server.robot.status === 'stopped') throw new Error('Esc stopped it');
    }
    expect(wishes.filter(moves)).toEqual([]);
    await send(page, 'keydown', '\u0446', 'KeyW');
    await expect.poll(() => wishes.at(-1)?.velocity?.[0] ?? 0).toBeGreaterThan(0);
    await send(page, 'keyup', '\u0446', 'KeyW');
    await ended(server, wishes);
  });
  test('ten steps begin with a click only: not when the mouse slides off, nor when the browser takes the pointer', async ({
    page,
    server,
  }) => {
    await page.getByRole('button', { name: '10', exact: true }).click();
    const box = await act(page, 'walk-forward').boundingBox();
    if (!box) throw new Error('no button');
    for (const end of ['slide', 'cancel']) {
      const wishes = listen(server);
      await page.evaluate(
        ([x, y, end]) => {
          const el = document.querySelector('[data-act="walk-forward"]');
          const fire = (type: string, clientX: number, buttons: number) =>
            el?.dispatchEvent(new PointerEvent(type, { clientX, clientY: y, buttons, bubbles: true }));
          fire('pointerdown', x, 1);
          if (end === 'slide') fire('pointermove', x - 90, 1);
          else fire('pointercancel', x, 0);
          fire('pointerup', x - 90, 0);
        },
        [box.x + 20, box.y + 20, end] as const,
      );
      await expect.poll(() => wishes.some(moves)).toBe(true);
      await expect(page.locator('.runbox')).toHaveCount(0);
      await expect(page.locator('.pressed')).toHaveCount(0);
      await ended(server, wishes);
    }
  });
  test('a drag ends when the mouse comes back with its button up', async ({ page, server }) => {
    const wishes = listen(server);
    const mouse = page.evaluate(
      () => new Promise<number>((tell) => { addEventListener('pointerdown', (e) => { tell(e.pointerId); }, { once: true }); }),
    ); // prettier-ignore
    await hand(page);
    await expect.poll(() => wishes.some((w) => w.joints)).toBe(true);
    await page.evaluate(
      (pointerId) => {
        document.querySelector('.side svg')?.dispatchEvent(new PointerEvent('pointermove', { pointerId, clientX: 900, clientY: 200, buttons: 0, bubbles: true })); // prettier-ignore
      },
      await mouse,
    );
    await expect(page.locator('.handle.lit')).toHaveCount(0);
    await ended(server, wishes);
    await page.mouse.up();
  });

  test('typing in a field moves nothing', async ({ page, server }) => {
    const wishes = listen(server);
    await page.evaluate(() => {
      const field = document.body.appendChild(document.createElement('input'));
      field.focus();
    });
    await page.keyboard.type('wasdrfikjl789nmx ');
    await ended(server, wishes);
    expect(wishes).toEqual([]);
  });

  test('dragging the hand leads it there, and letting go drops the rest of the way', async ({ page, server }) => {
    await go(page, 'go-look_ahead').click();
    await arrives(page, server, 'look_ahead');
    const [x, y] = await handle(page, '.handle');
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x + 25, y - 40, { steps: 4 });
    await expect
      .poll(async () => {
        const [a, b] = await handle(page, '.handle');
        return Math.hypot(a - x - 25, b - y + 40);
      })
      .toBeLessThan(8);
    await page.mouse.move(x - 10, y - 110);
    await page.mouse.up();
    await ended(server, listen(server));
    const [, z] = await handle(page, '.handle');
    expect(z - (y - 110)).toBeGreaterThan(15);
  });
  test('dragging the body changes its height', async ({ page, server }) => {
    const { robot } = server;
    const { height } = robot.stand;
    const [x, y] = await handle(page, '.bodygrip');
    await page.mouse.move(x, y);
    await page.mouse.down();
    await page.mouse.move(x, y + 12, { steps: 3 });
    await expect.poll(() => robot.stand.height).toBeLessThan(height - 0.01);
    await page.mouse.up();
    await ended(server, listen(server));
  });

  test('the body tilts, and Level makes it level', async ({ page, server }) => {
    await page.keyboard.down('ArrowUp');
    await expect.poll(() => server.robot.tilt[1]).toBeGreaterThan(0.08);
    await page.keyboard.up('ArrowUp');
    await rests(server);
    await expect(page.locator('.group[aria-label="Body"] header')).toContainText(/Tilt [4-9] deg/);
    await page.keyboard.down('ArrowRight');
    await expect.poll(() => server.robot.tilt[0]).toBeGreaterThan(0.08);
    await page.keyboard.up('ArrowRight');
    await rests(server);
    // in the drawing all feet still stand on the floor
    const offs = await page.evaluate(() => {
      const floor = document.querySelector<SVGPathElement>('.side .ground')?.getBBox().y ?? 0;
      return [...document.querySelectorAll<SVGPathElement>('.side .legline')].map((leg) => {
        const { y, height } = leg.getBBox();
        return Math.abs(y + height - floor);
      });
    });
    expect(offs).toHaveLength(6);
    expect(Math.max(...offs)).toBeLessThan(5);
    await page.keyboard.press('x');
    await expect.poll(() => Math.abs(server.robot.tilt[1])).toBeLessThan(0.01);
    await expect(page.locator('.group[aria-label="Body"] header')).toContainText('Tilt 0 deg');
  });

  test('says where the camera looks, and the button beside it takes the note away at every height', async ({
    page,
    server,
  }) => {
    const note = page.locator('.look');
    for (const height of ['f', 'r']) {
      await page.keyboard.down(height);
      await expect(act(page, height === 'f' ? 'body-down' : 'body-up')).toHaveAttribute('aria-disabled', 'true');
      await page.keyboard.up(height);
      await go(page, 'go-straight_up').click();
      await arrives(page, server, 'straight_up');
      await expect(note).toContainText('The way ahead is not in the picture');
      await note.locator('[data-go]').click();
      await expect(note).toHaveCount(0);
      await rests(server);
    }
    await page.keyboard.down('j');
    await expect(note).toContainText(/Camera looks \d+ deg left/);
    await page.keyboard.up('j');
    await rests(server);
    await note.locator('[data-go]').click();
    await expect(note).toHaveCount(0);
  });

  test('another key of the walk, body or arm ends a run of steps and does its own', async ({ page, server }) => {
    const wishes = listen(server);
    await page.getByRole('button', { name: '10', exact: true }).click();
    for (const [key, part] of [
      ['a', 'velocity'],
      ['j', 'joints'],
      ['r', 'pose'],
    ] as const) {
      await tap(act(page, 'walk-forward'));
      await expect(page.locator('.runbox')).toBeVisible();
      await page.keyboard.down(key); // at once, within the time of a double click
      await expect(page.locator('.runbox')).toHaveCount(0);
      await expect
        .poll(() => (part === 'velocity' ? wishes.at(-1)?.velocity?.[1] : wishes.at(-1)?.[part]))
        .toBeTruthy();
      expect(wishes.at(-1)?.velocity?.[0] ?? 0).toBe(0);
      await page.keyboard.up(key);
      await rests(server);
    }
  });

  test('stopped while the gripper closes: one action clears the stop and opens it', async ({ page, server }) => {
    await go(page, 'grip-open').click();
    const wide = () => at(server, 'gripper');
    await expect.poll(wide).toBeGreaterThan(0.6);
    await expect(page.locator('.going')).toHaveCount(0);
    await page.keyboard.press('m');
    await expect.poll(wide).toBeLessThan(0.5);
    await page.keyboard.press(' ');
    await expect.poll(() => server.robot.status).toBe('stopped');
    const before = wide();
    await page.waitForTimeout(600); // what opens under the mouse is dead for half a second
    await page.getByRole('button', { name: 'Clear stop and open gripper' }).click();
    await expect.poll(wide).toBeGreaterThan(before + 0.1);
    expect(server.robot.status).not.toBe('stopped');
  });
});

for (const pop of [false, true])
  for (const key of ['Escape', ' '])
    for (const what of ['lies down', 'walks for a program', 'pauses while the assistant is in control'])
      test(`${key === ' ' ? 'Space' : key} stops a robot that ${what}${pop ? ', also with something open' : ''}`, async ({
        page,
        open,
        server,
      }) => {
        await open('/drive', what === 'lies down' ? 'standing' : what.startsWith('walks') ? 'program' : 'assistant');
        if (pop) await page.keyboard.press('?');
        if (pop) await expect(page.getByRole('dialog')).toBeVisible();
        if (what === 'lies down') {
          const other = server.join('page', 'Laptop');
          const { lease = '' } = server.robot.answer(other, { v: 1, t: 'take', seen: server.robot.round });
          server.robot.answer(other, { v: 1, t: 'lie_down', lease, seen: server.robot.round } as never);
          await expect(page.locator('.bar .st')).toContainText('Lying down');
        } else if (what.startsWith('walks')) await expect(page.locator('.bar .st')).toContainText('Walking forward');
        else {
          await expect(page.locator('.bar .who')).toBeVisible();
          await page.waitForTimeout(1100); // longer than a movement counts after its end
          await expect(page.locator('.bar .st')).toHaveText('Standing');
        }
        await page.keyboard.press(key);
        await expect.poll(() => server.robot.status).toBe('stopped');
      });

test('a key works only where its button is, and says where that is', async ({ page, open, server }) => {
  await drive(page, open, '/arm');
  const wishes = listen(server);
  const nav = page.getByRole('navigation', { name: 'Screens' });
  for (const [key, id] of keysOf(server.robot.info)) {
    if (!/^(walk|body)/.test(id)) continue;
    await page.keyboard.press(key);
    if (!key.startsWith('Arrow')) await expect(page.locator('.toast')).toContainText('is on Drive');
  }
  await ended(server, wishes);
  expect(wishes).toEqual([]);
  await page.keyboard.press('y');
  await expect.poll(() => wishes.some((w) => w.joints)).toBe(true);
  await rests(server);
  for (const screen of ['Home', 'Camera', 'Legs', 'Lidar', 'Media', 'Faults', 'Log', 'Settings']) {
    await nav.getByText(screen, { exact: true }).click();
    wishes.length = 0;
    for (const key of keysOf(server.robot.info).keys()) await page.keyboard.press(key);
    await page.waitForTimeout(150);
    expect(wishes.filter(moves), screen).toEqual([]);
  }
  await page.keyboard.press('Escape');
  await expect.poll(() => server.robot.status).toBe('stopped');
});

for (const [width, height] of [
  [720, 450],
  [1000, 700],
  [1024, 600],
  [1024, 724],
  [1280, 720],
  [1440, 900],
] as const)
  test(`at ${width} x ${height} every control can be reached and none lies on another`, async ({ page, open }) => {
    await page.setViewportSize({ width, height });
    await open('/drive', 'aside');
    await keepStanding(page);
    for (const screen of ['Drive', 'Arm']) {
      if (screen === 'Arm') {
        await page.goto(new URL('/arm', page.url()).href);
        await page.getByRole('button', { name: 'Keep standing' }).or(page.locator('.armctl')).first().waitFor();
        if (!(await page.locator('.armctl').isVisible())) await keepStanding(page);
      }
      if (await page.locator('.opener').first().isVisible()) await page.locator('.opener').last().click();
      await expect(page.locator('.g6')).toBeVisible();
      const found = await page.evaluate(() => {
        const main = document.querySelector('main');
        const hidden: string[] = [];
        for (const el of document.querySelectorAll('main button')) {
          if (!el.checkVisibility()) continue;
          el.scrollIntoView({ block: 'nearest' });
          const box = el.getBoundingClientRect();
          const on = document.elementFromPoint((box.left + box.right) / 2, (box.top + box.bottom) / 2);
          // the knob of the speed lies on the speed that is chosen
          if (!el.contains(on) && !on?.matches('.knob')) hidden.push(el.textContent);
        }
        const side = document.querySelector('.side')?.getBoundingClientRect();
        return {
          hidden,
          wide: (main?.scrollWidth ?? 0) - (main?.clientWidth ?? 0),
          drawing:
            !side?.height || Boolean(main && side.height >= 150 && side.top >= main.getBoundingClientRect().top - 1),
        };
      });
      expect(found, screen).toEqual({ hidden: [], wide: 0, drawing: true });
      // scrolled down, the picture that stays in sight covers text on purpose
      await page.evaluate(() => document.querySelector('main')?.scrollTo(0, 0));
      const faults = await page.evaluate(faultsOfLayout, { zoomed: width < 1000, signIn: false });
      // under the pictures that stay in sight the rest scrolls away: that is no fault of a low window
      if (width >= 1024 && height > 600) expect(faults, screen).toEqual([]);
      if (screen === 'Drive') {
        const [note, camera] = [
          await page.locator('.look').boundingBox(),
          await page.locator('.pics .cam').boundingBox(),
        ];
        if (!note || !camera) throw new Error('no note');
        expect((note.width * note.height) / (camera.width * camera.height)).toBeLessThan(0.5);
      }
    }
  });
test('a hand that trembles across the border of two pixels is at rest, one that moves is not', async () => {
  const reads = [100, 140, 180, 220.4, 220.6, 220.4];
  let count = 0;
  const boundingBox = () => {
    const x = reads[count++] ?? (count % 2 ? 220.6 : 220.4);
    return Promise.resolve({ x, y: x, width: 0, height: 0 });
  };
  const page = { locator: () => ({ boundingBox }) } as unknown as Page;
  expect(await handle(page, '.handle')).toEqual([220.6, 220.6]);
});
test('the hand is led from the drawing of Arm too, and one joint by its button', async ({ page, open, server }) => {
  await drive(page, open, '/arm');
  const wishes = listen(server);
  await holdMouse(page, 'Elbow, back');
  await expect.poll(() => wishes.some((w) => w.joints)).toBe(true);
  await page.mouse.up();
  await ended(server, wishes);
  wishes.length = 0;
  const [x, y] = await handle(page, '.handle');
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 10, y - 20);
  await expect.poll(() => wishes.some((w) => w.joints)).toBe(true);
  await page.mouse.up();
  await ended(server, wishes);
});

test('a light button begins with the press of the mouse, and its click does nothing more', async ({
  page,
  open,
  server,
}) => {
  const { robot } = server;
  await open('/drive', 'standing');
  await keepStanding(page);
  const at = () => robot.measured[robot.index('gripper')] ?? 0;
  const [closed, wide] = robot.info.joints[robot.index('gripper')]?.opening ?? [0, 0];
  for (const [name, end] of [
    ['Open gripper', wide],
    ['Close gripper', closed],
  ] as const) {
    await holdMouse(page, name);
    await expect.poll(at).toBeCloseTo(end, 1); // the mouse is still down
    await page.mouse.up();
    await expect(page.locator('.going')).toHaveCount(0);
    expect(at()).toBeCloseTo(end, 1);
  }
});
