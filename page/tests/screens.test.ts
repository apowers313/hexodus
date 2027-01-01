import { expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import { entries, isStep, leadsTo, tabsOf } from '../src/ui/screens.ts';
import { ROSPIDER, SMALL } from './line.ts';

const { info } = new FakeRobot(ROSPIDER);
const small = new FakeRobot(SMALL).info;

it('lists what the robot has', () => {
  expect(entries(info).map((e) => `${e.sub ? '- ' : ''}${e.name}`)).toEqual([
    'Home', 'Drive', 'Servos', 'Camera', '- Media', 'Lidar', 'Sensors', '- Computer', 'Logs', 'Settings',
  ]); // prettier-ignore
  expect(entries(small).map((e) => e.name)).toEqual(['Home', 'Servos', 'Sensors', 'Computer', 'Logs', 'Settings']);
});
it.each([
  ['/legs', '/servos'],
  ['/legs/lf_hip', '/servos/lf_hip'],
  ['/arm', '/servos/limb_yaw'],
  ['/arm/gripper', '/servos/gripper'],
  ['/limb/gripper', '/servos/gripper'],
  ['/faults', '/logs/active'],
  ['/log', '/logs/all'],
  ['/computer', '/computer'],
  ['/media/a.jpg', '/media/a.jpg'],
  ['/', '/'],
  ['/settings/check', '/settings/maintenance'],
  ['/settings/logs', '/logs/all'],
  ['/settings/robot', '/settings/robot'],
])('leads from %s to %s', (from, to) => {
  expect(leadsTo(info, from)).toBe(to);
});
it('gives the two screens of a pair the same two tabs', () => {
  const tabs = (path: string) => tabsOf(info, path).map((t) => t.name);
  for (const path of ['/camera', '/media', '/media/a.jpg']) expect(tabs(path)).toEqual(['Camera', 'Media']);
  for (const path of ['/sensors', '/computer']) expect(tabs(path)).toEqual(['Sensors', 'Computer']);
  for (const path of ['/', '/lidar', '/servos', '/sensors/other', '/nothing']) expect(tabs(path)).toEqual([]);
});
it('takes another servo, picture or filter for no step', () => {
  expect(isStep('/servos/lf_hip', '/servos/gripper')).toBe(false);
  expect(isStep('/media', '/media/a.jpg')).toBe(false);
  expect(isStep('/logs/faults', '/logs/all')).toBe(false);
  expect(isStep('/', '/servos/lf_hip')).toBe(true);
  expect(isStep('/settings/system', '/settings/safety')).toBe(true);
  expect(isStep('/camera', '/media')).toBe(true);
});
