// What fake/robot.ts reads from the disk, for the browser: vite.config.ts beside this puts it in the place of node:fs.
import model from '../../../robots/rospider/model.json?raw';
import robot from '../../../robots/rospider/robot.json?raw';
import urdf from '../../../robots/rospider/robot.urdf?raw';

const FILES: Record<string, string> = { 'model.json': model, 'robot.json': robot, 'robot.urdf': urdf };
const nameOf = (url: URL) => url.pathname.split('/').at(-1) ?? '';
export const existsSync = (url: URL) => nameOf(url) in FILES;
export const readFileSync = (url: URL) => FILES[nameOf(url)] ?? '';
