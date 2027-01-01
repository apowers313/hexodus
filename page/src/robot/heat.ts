// The color of a temperature: blue, purple, red. It says how near a part is to its own limit, not how many degrees it has:
// 60 C is harmless for a processor that slows down at 98 C, and close to the end for a servo that gives up at 65 C.

export type Rgb = readonly [number, number, number];
/**
 * From half of the limit, or colder, to the limit. No white, so that no servo looks like metal. All three are about
 * equally light: each stands 3 to 1 or more from the light and from the dark ground, and people who do not see red or
 * green tell a quarter of the scale apart. A scale that grows darker one way cannot do both. heat.test.ts holds it to that.
 */
export const HEAT: readonly [Rgb, Rgb, Rgb] = [
  [90, 110, 255],
  [185, 100, 170],
  [235, 65, 50],
];

/** 0 at half of the limit, 1 at the limit. */
export const nearness = (heat: number, limit: number) => Math.max(0, Math.min(1, (2 * heat) / limit - 1));
export function heatOf(heat: number, limit: number): Rgb {
  const at = 2 * nearness(heat, limit);
  const [from, to, part] = at < 1 ? [HEAT[0], HEAT[1], at] : [HEAT[1], HEAT[2], at - 1];
  const mix = (k: 0 | 1 | 2) => Math.round(from[k] + part * (to[k] - from[k]));
  return [mix(0), mix(1), mix(2)];
}
