// The one list of the screens: their names and addresses, which stands one level down, and where the old addresses lead.
import type { RobotInfo } from '../contract/http.ts';
import { cameraOf, scannerOf } from './pictures.tsx';

export interface Entry {
  name: string;
  to: string;
  /** the second tab of the screen above it */
  sub?: boolean;
  /** what a fault names when it is about this screen */
  parts?: string[];
}
/** The sensors without an entry of their own: Sensors leads to them. */
export const otherSensors = (info: RobotInfo) =>
  info.sensors.filter((s) => s !== cameraOf(info) && s !== scannerOf(info));
/** The entries this robot has, in the fixed order. */
export function entries(info: RobotInfo): Entry[] {
  const camera = cameraOf(info);
  const scanner = scannerOf(info);
  const list: (Entry | false | undefined)[] = [
    { name: 'Home', to: '/' },
    info.actions.includes('walk') && { name: 'Drive', to: '/drive' },
    info.joints.length > 0 && { name: 'Servos', to: '/servos', parts: info.joints.map((j) => j.name) },
    camera && { name: camera.title, to: '/camera', parts: [camera.name] },
    camera && { name: 'Media', to: '/media', sub: true },
    scanner && { name: scanner.title, to: '/lidar', parts: [scanner.name] },
    { name: 'Sensors', to: '/sensors', parts: ['battery', 'tilt', ...otherSensors(info).map((s) => s.name)] },
    { name: 'Logs', to: '/logs' },
    { name: 'Settings', to: '/settings' },
  ];
  return list.filter((e) => e !== false && e !== undefined);
}
/** The entry that an address belongs to. Computer is a section of Sensors with an address of its own. */
export const entryOf = (info: RobotInfo, path: string) =>
  entries(info).find((e) => e.to === `/${path.split('/')[1] ?? ''}`.replace('/computer', '/sensors'));
/** The two tabs that stand in the place of a screen's title; none where a screen has one part. */
export function tabsOf(info: RobotInfo, path: string): Entry[] {
  const list = entries(info);
  const at = list.findIndex((e) => e.to === path || (path.startsWith('/media/') && e.to === '/media'));
  const second = list[at]?.sub ? at : at + 1;
  return at >= 0 && list[second]?.sub ? list.slice(second - 1, second + 1) : [];
}

/** The groups of Settings, by the end of their address. */
export const GROUPS = {
  device: 'This device',
  robot: 'Robot',
  safety: 'Safety',
  system: 'System',
  security: 'Security',
  maintenance: 'Maintenance',
} as const;
export type Group = keyof typeof GROUPS;
export const isGroup = (name: string): name is Group => Object.hasOwn(GROUPS, name);
/** Where the sections of the earlier Settings went. */
const WENT: Record<string, string> = {
  check: 'maintenance', servos: 'maintenance', level: 'maintenance',
  rules: 'safety', stop: 'safety',
  sounds: 'robot',
  update: 'system', network: 'system',
  password: 'security', key: 'security',
  computer: 'device',
}; // prettier-ignore

/** Where an old address leads; any other is itself. */
export function leadsTo(info: RobotInfo, path: string): string {
  const [, screen, rest] = path.split('/');
  const arm = info.joints.find((j) => j.direct)?.name;
  const servo = rest || (screen === 'legs' ? undefined : arm);
  if (screen === 'legs' || screen === 'arm' || screen === 'limb') return servo ? `/servos/${servo}` : '/servos';
  if (screen === 'settings' && rest === 'logs') return '/logs/all';
  if (screen === 'settings' && rest && Object.hasOwn(WENT, rest)) return `/settings/${WENT[rest]}`;
  return path === '/faults' ? '/logs/active' : path === '/log' ? '/logs/all' : path;
}
/** Choosing another servo, picture or filter is no step: Back leaves the screen, and does not go through all that were looked at. */
export const isStep = (from: string, to: string) => {
  const screen = /^\/(servos|media|logs)(?=\/|$)/.exec(to)?.[1];
  return screen === undefined || from.split('/')[1] !== screen;
};
