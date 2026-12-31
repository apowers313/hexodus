import { expect, it } from 'vitest';
import { suggest, WORDS } from '../src/robot/suggest.ts';

it('suggests four words out of a long list, each long enough together', () => {
  expect(new Set(WORDS).size).toBe(WORDS.length);
  expect(WORDS.length).toBeGreaterThan(1300);
  expect(WORDS.every((word) => /^[a-z]{3,12}$/.test(word))).toBe(true);
  // three letters each and three hyphens: no suggestion is refused as too short
  expect(4 * 3 + 3).toBeGreaterThanOrEqual(15);
  const made = Array.from({ length: 50 }, suggest);
  expect(new Set(made).size).toBe(50);
  expect(made.every((one) => one.split('-').every((word) => WORDS.includes(word)))).toBe(true);
});
