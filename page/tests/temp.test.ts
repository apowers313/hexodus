import { expect, it } from 'vitest';
import { colorOf, inkOf, Temp, temps } from '../src/ui/temp.tsx';

type Rgb = [number, number, number];
type Matrix = [Rgb, Rgb, Rgb];
const read = (color: string) => color.match(/\d+/g)?.map(Number) as Rgb;
const linear = (rgb: Rgb) =>
  rgb.map((v) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4)) as Rgb;
const dot = (a: Rgb, b: Rgb) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const light = (rgb: Rgb) => dot([0.2126, 0.7152, 0.0722], linear(rgb));
const contrast = (a: Rgb, b: Rgb) => {
  const [x, y] = [light(a), light(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
};
/** Machado, Oliveira and Fernandes 2009, severity 1.0, on linear RGB. */
const EYES: Record<string, Matrix> = {
  all: [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
  'not red': [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
  'not green': [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]],
  'not blue': [[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.3039]],
}; // prettier-ignore
const lab = (rgb: Rgb, eye: Matrix): Rgb => {
  const seen = eye.map((row) => Math.min(1, Math.max(0, dot(row, linear(rgb))))) as Rgb;
  const f = (t: number) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116);
  const x = f(dot([0.4124, 0.3576, 0.1805], seen) / 0.95047);
  const y = f(dot([0.2126, 0.7152, 0.0722], seen));
  const z = f(dot([0.0193, 0.1192, 0.9505], seen) / 1.08883);
  return [116 * y - 16, 500 * (x - y), 200 * (y - z)];
};
const degrees = Array.from({ length: 61 }, (_, i) => 20 + i);

it('has its five colors at fixed degrees, and beyond the ends those of the ends', () => {
  expect([20, 35, 50, 65, 80].map(colorOf)).toEqual([
    'rgb(44 95 168)', 'rgb(138 180 214)', 'rgb(232 232 228)', 'rgb(238 160 128)', 'rgb(201 32 31)',
  ]); // prettier-ignore
  expect([colorOf(-5), colorOf(120)]).toEqual([colorOf(20), colorOf(80)]);
});
it('lets its number be read at every degree', () => {
  expect(contrast([255, 255, 255], [0, 0, 0])).toBeCloseTo(21, 9);
  for (const c of degrees)
    expect(contrast(read(colorOf(c)), inkOf(c) === '#000' ? [0, 0, 0] : [255, 255, 255]), `${c} C`).toBeGreaterThan(
      4.6,
    );
});
it.each(Object.entries(EYES))('keeps cold, middle and hot apart for eyes that see %s', (_, eye) => {
  const apart = (a: number, b: number) => {
    const [p, q] = [lab(read(colorOf(a)), eye), lab(read(colorOf(b)), eye)];
    return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
  };
  for (const [a, b] of [[20, 80], [20, 50], [50, 80]] as const) expect(apart(a, b)).toBeGreaterThan(40); // prettier-ignore
  for (const c of degrees.filter((d) => d <= 65)) expect(apart(c, c + 15), `${c} C`).toBeGreaterThan(12);
});
it('finds every temperature in a sentence, and nothing else', () => {
  const found = (text: string) => {
    const parts = temps(text) as (string | { type: unknown; props: { heat: number } })[];
    return parts.flatMap((p) => (typeof p === 'object' && p.type === Temp ? [p.props.heat] : []));
  };
  expect(found('Left front knee is warm (71 C). Let it cool.')).toEqual([71]);
  expect(found('cpu 61 C, gpu 58 C')).toEqual([61, 58]);
  expect(found('-4 C at the start, 1.5 GB, 3 Cores, 12 V, within 10 degrees')).toEqual([-4]);
  expect(temps('Standing')).toEqual(['Standing']);
});
