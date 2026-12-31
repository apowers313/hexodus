// Another view, for example of temperatures, gives every servo a color and a text of its own; its number stays.
import { readFileSync } from 'node:fs';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import { readUrdf } from '../src/robot/shape.ts';
import { type App, AppContext } from '../src/ui/app.ts';
import { BodyDrawing, LimbDrawing } from '../src/ui/body.tsx';
import { ROSPIDER } from './line.ts';

const { info } = new FakeRobot(ROSPIDER);
const shape = readUrdf(readFileSync(new URL('robot.urdf', ROSPIDER), 'utf8'));
const looks = new Map(info.joints.map((j) => [j.name, { color: 'rgb(1 2 3)', text: `${j.servo}00` }]));
it.each([
  ['the robot from above', createElement(BodyDrawing, { info, looks }), 1, 18],
  ['the arm from the side', createElement(LimbDrawing, { angles: {}, looks }), 19, 24],
])('%s takes its looks from outside', (_, drawing, first, last) => {
  const app = { info, shape } as unknown as App;
  const html = renderToStaticMarkup(createElement(AppContext, { value: app }, drawing));
  for (let n = first; n <= last; n++) {
    expect(html).toContain(`>${n}</text>`);
    expect(html).toContain(`>${n}00</text>`);
  }
  expect(html.match(/fill:rgb\(1 2 3\)/g)).toHaveLength(last - first + 1);
});
