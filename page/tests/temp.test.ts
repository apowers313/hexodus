// The colors themselves are tried in heat.test.ts; here what the tables and texts make of them.
import { createElement, type ReactElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import { heatOf } from '../src/robot/heat.ts';
import type { App } from '../src/ui/app.ts';
import { heatsOf } from '../src/ui/heat.tsx';
import { colorOf, inkOf, Temp, TempCell, temps, TempScale } from '../src/ui/temp.tsx';
import { ROSPIDER } from './line.ts';

const light = (color: string) =>
  (color.match(/\d+/g) ?? [])
    .map(Number)
    .map((v) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4))
    .reduce((sum, v, i) => sum + v * ([0.2126, 0.7152, 0.0722][i] ?? 0), 0);

it.each([80, 65, 102])('is blue at half of %s C, purple between and red at it', (limit) => {
  expect([0, limit / 2, (limit * 3) / 4, limit, 2 * limit].map((heat) => colorOf(heat, limit))).toEqual([
    'rgb(90 110 255)', 'rgb(90 110 255)', 'rgb(185 100 170)', 'rgb(235 65 50)', 'rgb(235 65 50)',
  ]); // prettier-ignore
});
it('lets its number be read at every degree', () => {
  for (const limit of [80, 65, 102])
    for (let heat = 20; heat <= limit + 5; heat++) {
      const [a, b] = [light(colorOf(heat, limit)) + 0.05, (inkOf(heat, limit) === '#000' ? 0 : 1) + 0.05];
      expect(Math.max(a, b) / Math.min(a, b), `${heat} of ${limit} C`).toBeGreaterThan(4.5);
    }
});
it('gives one servo one color, in the drawings, the tables and the robot in 3D', () => {
  const robot = new FakeRobot(ROSPIDER);
  robot.heat('limb_elbow', 56);
  robot.heat('lf_lower', 56);
  const app = { info: robot.info, state: robot.state(), view: { link: 'on', stop: '', state: robot.state() } } as unknown as App; // prettier-ignore
  const looks = heatsOf(app);
  for (const [name, limit] of [['limb_elbow', 65], ['lf_lower', 80]] as const) {
    const color = `rgb(${heatOf(56, limit).join(' ')})`;
    expect(looks.get(name)?.color).toBe(color);
    expect(renderToStaticMarkup(createElement(TempCell, { heat: 56, limit }))).toContain(`background:${color}`);
  }
  expect(renderToStaticMarkup(createElement(TempCell, { heat: undefined }))).toBe('<td class="tc none">?</td>');
}); // prettier-ignore
it('names the marks of its scale, each where it is', () => {
  const scale = (limits: [number, number]) => renderToStaticMarkup(createElement(TempScale, { of: 'Legs', limits }));
  expect(scale([70, 80])).toContain(
    '75%) minmax(max-content, 1fr)"><span>Walking stops 70</span><span>Max 80 C</span>',
  );
  expect(scale([98, 102])).toContain('<span>Walking stops 98</span><span>Max 102 C</span>'); // too close for that: side by side
});
it('finds every temperature in a sentence, and nothing else', () => {
  const found = (text: string) => {
    const { children: parts } = (temps(text, 65) as ReactElement<{ children: unknown }>).props as { children: (string | { type: unknown; props: { heat: number; limit: number } })[] };
    return parts.flatMap((p) => (typeof p === 'object' && p.type === Temp ? [[p.props.heat, p.props.limit]] : []));
  };
  expect(found('Elbow is warm (61 C). Let it cool.')).toEqual([[61, 65]]);
  expect(found('cpu 61 C, gpu 58 C')).toEqual([[61, 65], [58, 65]]);
  expect(found('-4 C at the start, 1.5 GB, 3 Cores, 12 V, within 10 degrees')).toEqual([[-4, 65]]);
  expect((temps('Standing') as ReactElement<{ children: unknown }>).props.children).toEqual(['Standing']);
}); // prettier-ignore
