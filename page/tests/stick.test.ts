import { expect, it } from 'vitest';
import { deckOf, liftOf, type Room } from '../src/ui/deck.ts';
import { curve, DEAD, pushOf } from '../src/ui/stick.tsx';

const free = { split: false, lock: '' as const, least: [0, 0] as const };
it('a thumb that settles pushes nothing, on a large joystick and on a small one', () => {
  for (const R of [36, 42, 57])
    for (let turn = 0; turn < 6.3; turn += 0.1)
      expect(pushOf((DEAD - 0.01) * Math.cos(turn), (DEAD - 0.01) * Math.sin(turn), R, free).push).toEqual([0, 0]);
});
it('grows from nothing to full, and no farther', () => {
  const at = (px: number) => pushOf(0, -px, 40, free).push[1];
  expect(at(DEAD + 0.1)).toBeLessThan(0.01);
  expect(at(25)).toBeCloseTo((14 / 29) ** 2, 9);
  expect(at(40)).toBeCloseTo(1, 9);
  expect(at(400)).toBeCloseTo(1, 9);
  expect(pushOf(40, 0, 40, free).push).toEqual([1, 0]);
});
it('is fine near the middle and full at the rim, in every direction', () => {
  expect(curve([0, 0.1])[1]).toBeCloseTo(0.01, 9);
  expect(curve([0, 0.5])[1]).toBeCloseTo(0.25, 9);
  expect(curve([0, 1])).toEqual([0, 1]);
  expect(Math.hypot(...curve([-Math.SQRT1_2, Math.SQRT1_2]))).toBeCloseTo(1, 9);
  for (let k = 0; k < 20; k++) expect(curve([(k + 1) / 20, 0])[0]).toBeGreaterThan(curve([k / 20, 0])[0]);
});
it('of two things one at a time: the way out of the middle holds until the knob is back', () => {
  const split = { split: true, least: [0, 0.35] as const };
  for (const deg of [0, 12, 20, 30, 40]) {
    const way = [45 * Math.sin((deg * Math.PI) / 180), -45 * Math.cos((deg * Math.PI) / 180)] as const;
    const { push, lock } = pushOf(...way, 40, { ...split, lock: '' });
    expect(push[0]).toBe(0);
    expect(push[1]).toBeGreaterThan(0.25);
    expect(pushOf(40, -2, 40, { ...split, lock }).push).toEqual([0, 0]); // the arc of a thumb turns nothing
    expect(pushOf(3, 3, 40, { ...split, lock }).lock).toBe('');
  }
  expect(pushOf(35, -27, 40, { ...split, lock: '' }).push[1]).toBe(0);
  // height begins later than turning
  expect(pushOf(0, -13, 40, { ...split, lock: '' }).push[1]).toBe(0);
  expect(pushOf(13, 0, 40, { ...split, lock: '' }).push[0]).toBeGreaterThan(0);
  // height and gripper on one joystick: both begin late, so that a thumb that drifts while it lifts opens nothing
  const both = { split: true, least: [0.35, 0.35] as const, lock: '' as const };
  for (const way of [13, -13]) expect(pushOf(way, 0, 40, both).push).toEqual([0, 0]);
  expect(pushOf(30, 0, 40, both).push[0]).toBeGreaterThan(0.25);
});

const room = (size: string, more: Partial<Room> = {}): Room => {
  const [w = 0, h = 0] = size.split('x').map(Number);
  return { w, h, room: h - 48, finger: true, arm: true, ...more };
};
it("four joysticks where they fit; where they do not, the arm's pair gives way", () => {
  for (const size of ['1024x768', '844x390', '667x375', '390x844', '390x664', '375x667', '360x640', '768x1024'])
    expect(deckOf(room(size)).four, size).toBe(true);
  for (const size of ['760x320', '375x553', '320x568']) expect(deckOf(room(size)).four, size).toBe(false);
  expect(deckOf(room('390x844', { arm: false })).four).toBe(false);
  expect(deckOf(room('844x390', { room: 200 })).four).toBe(false); // a question takes the room
});
it('a warning of one line takes no joystick away from an upright phone', () => {
  expect(deckOf(room('390x664', { room: 664 - 48 - 44 })).four).toBe(true);
});
it('larger text takes more of the room, so that the small pair gives way sooner', () => {
  expect(deckOf(room('390x664')).four).toBe(true);
  expect(deckOf(room('390x664', { text: 2, room: 664 - 96 })).four).toBe(false);
});
it('the layout of a window', () => {
  const as = (size: string) => deckOf(room(size)).layout;
  for (const size of ['1440x900', '1280x720', '1024x768']) expect(as(size), size).toBe('over');
  expect(as('844x390')).toBe('low');
  for (const size of ['390x844', '768x1024', '320x256']) expect(as(size), size).toBe('upright');
});
it('photo and video leave the row only on the narrowest phones', () => {
  expect(deckOf(room('360x640')).few).toBe(false);
  expect(deckOf(room('320x568')).few).toBe(true);
});

it('the picture goes up until it ends above what covers its middle, and never under the line across the top', () => {
  const sight = { left: 0, top: 48, width: 844, height: 342 };
  const rows = { left: 200, right: 640, top: 290 };
  expect(liftOf(sight, [rows])).toBe(106); // 390 - 290 + 6
  expect(liftOf(sight, [{ left: 0, right: 180, top: 100 }])).toBe(0); // a joystick in the corner covers nothing of it
  expect(liftOf(sight, [{ ...rows, top: 100 }])).toBe(155); // its middle stays 16 under the line
  expect(liftOf({ ...sight, width: 480, height: 800 }, [{ ...rows, top: 790 }])).toBe(0); // it ends above them already
});
