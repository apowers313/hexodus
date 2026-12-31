import { expect, test } from 'vitest';
import { wave } from '../src/ui/wave.ts';

/** how often the sound rises through zero between two moments: its pitch */
const pitch = (file: DataView, from: number, to: number) => {
  let rises = 0;
  for (let i = Math.round(from * 22050); i < Math.round(to * 22050); i++)
    if (file.getInt16(44 + 2 * i, true) <= 0 && file.getInt16(46 + 2 * i, true) > 0) rises++;
  return rises / (to - from);
};
test('a chime is a sound file with its notes at their times', () => {
  const file = new DataView(wave([[0, 1000, 0.2], [0.3, 2000, 0.1]])); // prettier-ignore
  const word = (at: number) => String.fromCharCode(...[0, 1, 2, 3].map((i) => file.getUint8(at + i)));
  expect([word(0), word(8), word(36)]).toEqual(['RIFF', 'WAVE', 'data']);
  expect(file.getUint32(4, true)).toBe(file.byteLength - 8);
  expect(file.getUint32(40, true)).toBe(2 * Math.ceil(0.4 * 22050));
  expect(pitch(file, 0.05, 0.15)).toBeCloseTo(1000, -2);
  expect(pitch(file, 0.21, 0.29)).toBe(0);
  expect(pitch(file, 0.31, 0.39)).toBeCloseTo(2000, -2);
});
