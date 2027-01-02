// npm run fake [-- --state NAME] [--robot rospider|small] [--port N] [--sign-in] [--setup code|own_wifi|closed]: a robot that is only a program.
import { parseArgs } from 'node:util';
import { SCENARIOS } from './scenarios.ts';
import { FakeServer, PASSWORD } from './server.ts';

const { values } = parseArgs({
  options: {
    state: { type: 'string', default: 'lying' },
    robot: { type: 'string', default: 'rospider' },
    port: { type: 'string', default: '9710' },
    'sign-in': { type: 'boolean', default: false },
    setup: { type: 'string' },
  },
});
const scenario = SCENARIOS[values.state];
if (!scenario) {
  console.error(`No such state. There are: ${Object.keys(SCENARIOS).join(', ')}`);
  process.exit(2);
}
const folder = values.robot === 'small' ? '../../tests/robots/small/' : `../../robots/${values.robot}/`;
const server = await new FakeServer(new URL(folder, import.meta.url), { open: !values['sign-in'] }).listen(
  Number(values.port),
);
server.clock.live();
scenario(server);
if (values.setup) server.setup = values.setup as typeof server.setup;
console.log(`The fake robot is at ${server.url}${values['sign-in'] ? `, password ${PASSWORD}` : ''}`);
