import { expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import { entries, isStep, leadsTo } from '../src/ui/screens.ts';
import { ROSPIDER, SMALL } from './line.ts';

const { info } = new FakeRobot(ROSPIDER);
const small = new FakeRobot(SMALL).info;

it('lists what the robot has', () => {
  expect(entries(info).map((e) => e.name)).toEqual([
    'Home', 'Robot', 'Media', 'Sensors', 'Logs', 'Settings',
  ]); // prettier-ignore
  expect(entries(small).map((e) => e.name)).toEqual(['Home', 'Robot', 'Sensors', 'Logs', 'Settings']);
});
it.each([
  ['/legs', '/robot'],
  ['/legs/lf_hip', '/robot/lf_hip'],
  ['/arm', '/robot/limb_yaw'],
  ['/arm/gripper', '/robot/gripper'],
  ['/limb/gripper', '/robot/gripper'],
  ['/faults', '/logs/active'],
  ['/log', '/logs/all'],
  ['/servos', '/robot'],
  ['/servos/lf_hip', '/robot/lf_hip'],
  ['/lidar', '/'],
  ['/camera', '/'],
  ['/computer', '/computer'],
  ['/media/a.jpg', '/media/a.jpg'],
  ['/', '/'],
  ['/settings/check', '/settings/maintenance'],
  ['/settings/logs', '/logs/all'],
  ['/settings/robot', '/settings/robot'],
])('leads from %s to %s', (from, to) => {
  expect(leadsTo(info, from)).toBe(to);
});
it('takes another servo, picture or filter for no step', () => {
  expect(isStep('/robot/lf_hip', '/robot/gripper')).toBe(false);
  expect(isStep('/media', '/media/a.jpg')).toBe(false);
  expect(isStep('/logs/faults', '/logs/all')).toBe(false);
  expect(isStep('/', '/robot/lf_hip')).toBe(true);
  expect(isStep('/settings/system', '/settings/safety')).toBe(true);
  expect(isStep('/', '/media')).toBe(true);
});
