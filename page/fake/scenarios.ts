// Situations of the robot by name, for looking at the page and for its tests: `npm run fake -- --state tilted`.
import { Block } from './block.ts';
import type { FakeServer } from './server.ts';

const DEG = Math.PI / 180;
const by = (name: string) => ({ kind: 'page' as const, name });
/** Another client takes the standing robot and, if it walks, goes on until somebody stops it. */
function driven(server: FakeServer, kind: 'page' | 'program' | 'assistant', name: string, walks: boolean) {
  const { robot } = server;
  robot.standNow();
  robot.poseNow('carry');
  const owner = server.join('page', 'Owner');
  const client = server.join(kind, name);
  let lease: string | undefined;
  if (kind === 'assistant') {
    client.tell = (event) => {
      if (event.what === 'control_given') lease = event.lease;
    };
    robot.answer(owner, { v: 1, t: 'allow_assistant', seen: robot.round, client: client.id });
  } else {
    lease = robot.answer(client, { v: 1, t: 'take', seen: robot.round }).lease;
    robot.answer(client, { v: 1, t: 'arm', lease: lease ?? '', seen: robot.round });
  }
  robot.clients.delete(owner.id);
  const end = server.clock.every(100, () => {
    const head = { v: 1, lease: lease ?? '', seen: robot.round };
    const done = robot.answer(
      client,
      walks ? { ...head, t: 'wish', velocity: [0.05, 0, 0.12] } : { ...head, t: 'keep' },
    );
    if (!done.ok) end();
  });
}

export const SCENARIOS: Record<string, (server: FakeServer) => void> = {
  lying: () => undefined,
  media: (server) => {
    server.keep('picture', { name: 'picture-000001-no-date.jpg', time: undefined });
    server.keep('picture', { name: 'picture-000002-20260214T090807Z.jpg', time: '2026-02-14T09:08:07Z' });
    server.keep('video', { seconds: 92.4 });
    server.keep('picture');
  },
  standing: ({ robot }) => robot.standNow(),
  /** something to take from the floor: 25 cm ahead */
  block: ({ robot }) => {
    robot.standNow();
    robot.poseNow('look_ahead');
    robot.blocks = [new Block(0, 0.25)];
  },
  aside: ({ robot }) => {
    robot.standNow();
    robot.info.poses['aside'] = { ...robot.info.poses['look_ahead'], limb_yaw: 0.8 };
    robot.poseNow('aside');
    delete robot.info.poses['aside'];
  },
  warm: ({ robot }) => {
    robot.standNow();
    robot.heat('lf_lower', 71);
  },
  hot: ({ robot }) => {
    robot.heat('lf_lower', 81);
    robot.ambient[robot.index('lf_lower')] = 40;
  },
  hotAndStopped: ({ robot }) => {
    robot.heat('lf_lower', 81);
    robot.latch(by('Laptop'), 'page_stop');
  },
  wrist: ({ robot }) => {
    robot.standNow();
    robot.heat('limb_wrist', 58);
  },
  other: (server) => driven(server, 'page', 'Laptop', true),
  program: (server) => driven(server, 'program', 'gait-test', true),
  assistant: (server) => driven(server, 'assistant', 'assistant', false),
  stopped: ({ robot }) => {
    robot.standNow();
    robot.latch(by('This laptop'), 'page_stop');
  },
  stoppedElsewhere: ({ robot }) => {
    robot.standNow();
    robot.latch(by('Laptop'), 'page_stop');
  },
  stoppedAtRobot: ({ robot }) => {
    robot.standNow();
    robot.button();
  },
  stoppedLying: ({ robot }) => robot.latch(by('This laptop'), 'page_stop'),
  tilted: ({ robot }) => {
    robot.standNow();
    robot.tip(0.1, 37 * DEG);
  },
  levelAgain: ({ robot }) => {
    robot.standNow();
    robot.latch({ kind: 'guard', name: 'guard' }, 'tilted');
  },
  blocked: ({ robot }) => {
    robot.standNow();
    robot.latch({ kind: 'guard', name: 'guard' }, 'joint_blocked', 'rr_lower');
  },
  legFailed: ({ robot }) => {
    robot.standNow();
    robot.fail('rm_lower');
  },
  restarted: ({ robot }) => {
    robot.standNow();
    robot.latch({ kind: 'guard', name: 'guard' }, 'restarted');
  },
  batteryLow: ({ robot }) => {
    robot.standNow();
    robot.volts = 10.4;
  },
  batteryTooLow: ({ robot }) => {
    robot.standNow();
    robot.volts = 9.9;
  },
  batteryEmpty: ({ robot }) => {
    robot.volts = 9.5;
  },
  powerOff: ({ robot }) => {
    robot.supply = 'off';
  },
  /** as when somebody turns off the main switch while the computer has a supply of its own */
  noBoard: ({ robot }) => {
    robot.latch({ kind: 'guard', name: 'guard' }, 'board_silent');
    robot.status = 'not_known';
  },
  mistake: ({ robot }) => {
    robot.mistakes = [
      {
        file: '/etc/rospider/robot.toml',
        line: 12,
        path: 'speed.x',
        reason: '0.3 is larger than this robot allows',
        allowed: '0.01 to 0.15',
      },
    ];
  },
  videoPaused: ({ robot }) => {
    robot.standNow();
    robot.poseNow('carry');
    robot.stalled.set('camera', robot.now - 3);
  },
  noVideo: ({ robot }) => {
    robot.stalled.set('camera', null);
  },
  lidarPaused: ({ robot }) => {
    robot.stalled.set('scan', robot.now - 3);
  },
  noLidar: ({ robot }) => {
    robot.stalled.set('scan', null);
  },
  slow: (server) => {
    server.robot.standNow();
    server.delay = 170;
  },
  tooSlow: (server) => {
    server.robot.standNow();
    server.delay = 300;
  },
};
