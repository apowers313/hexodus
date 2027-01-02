// The imitated robot walks as the real one: the same angles as the gait of the robot, and feet that stand still.
import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import { Gait, type GaitFile } from '../fake/gait.ts';
import { ROSPIDER } from './line.ts';

const file = JSON.parse(readFileSync(new URL('robot.json', ROSPIDER), 'utf8')) as GaitFile & {
  pose_list: { stand: { joints: Record<string, number> }[] };
};
const { every, walks } = JSON.parse(readFileSync(new URL('../../tests/walks.json', import.meta.url), 'utf8')) as {
  every: number;
  walks: { name: string; parts: [number, number[]][]; rows: number[][] }[];
};
const stand = Object.assign({}, ...file.pose_list.stand.map((s) => s.joints)) as Record<string, number>;

it.each(walks)('walks $name as src/hexodus_robot/motion/legged.py does', ({ parts, rows }) => {
  const gait = new Gait(file);
  const height = gait.reset(file.leg.flatMap((leg) => leg.joints.map((j) => stand[j] ?? 0)));
  let round = 0;
  let worst = 0;
  for (const [rounds, velocity] of parts)
    for (let i = 0; i < rounds; i++, round++) {
      const angles = gait.next(velocity, [height, 0, 0]);
      if (round % every === 0) worst = Math.max(worst, ...angles.map((a, k) => Math.abs(a - (rows[round / every]?.[k] ?? NaN))));
    }
  expect(worst).toBeLessThan(0.006); // 0.0001 while it walks, a third of a degree while it comes to rest
  expect(gait.walks).toBe(false);
}); // prettier-ignore
