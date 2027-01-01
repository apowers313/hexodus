import { expect, it, vi } from 'vitest';
import { lengthText, whenText } from '../src/robot/media.ts';

it('says how long a video is', () => {
  expect([0.4, 12, 59.7, 92.4, 3725].map(lengthText)).toEqual([
    '0 s',
    '12 s',
    '1 min 00 s',
    '1 min 32 s',
    '1 h 02 min',
  ]);
});
it('says when something was taken: the time alone today, the year only when it was another one', () => {
  vi.useFakeTimers({ now: new Date(2026, 11, 31, 20, 0) });
  const at = (...when: [number, number, number, number, number]) => whenText(new Date(...when).toISOString());
  expect(at(2026, 11, 31, 18, 40)).toBe('18:40');
  expect(at(2026, 11, 30, 0, 5)).toBe('Dec 30, 00:05');
  expect(at(2025, 11, 31, 18, 40)).toBe('Dec 31, 2025, 18:40');
  expect(whenText(undefined)).toBe('No date');
  vi.useRealTimers();
});
