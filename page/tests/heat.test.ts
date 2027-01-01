// The colors of a temperature are told apart on both grounds, and by people who do not see red, green or blue.
import { describe, expect, it } from 'vitest';
import { heatOf, type Rgb } from '../src/robot/heat.ts';

const linear = (v: number) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4);
const light = ([r, g, b]: number[]) => 0.2126 * (r ?? 0) + 0.7152 * (g ?? 0) + 0.0722 * (b ?? 0);
// Machado, Oliveira, Fernandes 2009, on linear light
const EYES: Record<string, number[][]> = {
  'sees all colors': [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
  'does not see red': [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
  'does not see green': [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]],
  'does not see blue': [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.3039]],
}; // prettier-ignore
function lab(color: Rgb, eye: number[][]): number[] {
  const seen = color.map(linear);
  const [r = 0, g = 0, b = 0] = eye.map((row) => Math.max(0, Math.min(1, row.reduce((sum, v, i) => sum + v * (seen[i] ?? 0), 0)))); // prettier-ignore
  const f = (t: number) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
  const [x, y, z] = [f((0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047), f(light([r, g, b])), f((0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883)]; // prettier-ignore
  return [116 * y - 16, 500 * (x - y), 200 * (y - z)];
}
const steps = Array.from({ length: 21 }, (_, i) => heatOf(40 + 2 * i, 80));

describe('the color of a temperature', () => {
  it('is blue up to half of the limit, purple between and red from the limit on', () => {
    for (const [limit, heats] of [[80, [20, 40, 60, 80, 95]], [98, [20, 49, 73.5, 98, 110]]] as const) {
      const [cold, half, between, hot, beyond] = heats.map((h) => heatOf(h, limit));
      expect(cold).toEqual(half);
      expect(hot).toEqual(beyond);
      expect(half?.indexOf(Math.max(...half))).toBe(2);
      expect(hot?.indexOf(Math.max(...hot))).toBe(0);
      expect(between?.indexOf(Math.min(...between))).toBe(1);
    }
  }); // prettier-ignore
  it('is that of its own limit: 60 C is cool for the computer and hot for a small servo', () => {
    const [r, , b] = heatOf(60, 98);
    expect(b).toBeGreaterThan(1.5 * r);
    const [red, , blue] = heatOf(60, 65);
    expect(red).toBeGreaterThan(1.5 * blue);
  });
  it('stands out from the ground, light or dark', () => {
    for (const ground of [[230, 234, 236], [251, 252, 252], [18, 25, 30], [27, 37, 44]])
      for (const color of steps) {
        const [a, b] = [light(color.map(linear)) + 0.05, light(ground.map(linear)) + 0.05];
        expect(Math.max(a, b) / Math.min(a, b)).toBeGreaterThan(3);
      }
  }); // prettier-ignore
  it.each(Object.entries(EYES))('a quarter of the scale is a difference that somebody who %s sees', (_, eye) => {
    for (const [i, color] of steps.slice(0, -5).entries()) {
      const [a, b] = [lab(color, eye), lab(steps[i + 5] ?? color, eye)];
      expect(Math.hypot(...a.map((v, k) => v - (b[k] ?? 0)))).toBeGreaterThan(11);
    }
  });
});
