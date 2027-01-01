import { expect, it } from 'vitest';
import { FakeRobot } from '../fake/robot.ts';
import { entries, isStep, leadsTo } from '../src/ui/screens.ts';
import { ROSPIDER, SMALL } from './line.ts';

const { info } = new FakeRobot(ROSPIDER);
const small = new FakeRobot(SMALL).info;

it('lists what the robot has', () => {
  expect(entries(info).map((e) => e.name)).toEqual([
    'Home', 'Servos', 'Media', 'Lidar', 'Sensors', 'Logs', 'Settings',
  ]); // prettier-ignore
  expect(entries(small).map((e) => e.name)).toEqual(['Home', 'Servos', 'Sensors', 'Logs', 'Settings']);
});
it.each([
  ['/legs', '/servos'],
  ['/legs/lf_hip', '/servos/lf_hip'],
  ['/arm', '/servos/limb_yaw'],
  ['/arm/gripper', '/servos/gripper'],
  ['/limb/gripper', '/servos/gripper'],
  ['/faults', '/logs/active'],
  ['/log', '/logs/all'],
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
  expect(isStep('/servos/lf_hip', '/servos/gripper')).toBe(false);
  expect(isStep('/media', '/media/a.jpg')).toBe(false);
  expect(isStep('/logs/faults', '/logs/all')).toBe(false);
  expect(isStep('/', '/servos/lf_hip')).toBe(true);
  expect(isStep('/settings/system', '/settings/safety')).toBe(true);
  expect(isStep('/', '/media')).toBe(true);
});
