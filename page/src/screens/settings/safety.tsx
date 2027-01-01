// Safety: what the robot does by itself and at which limit, how fast it may go, and what STOP is. Only to read.
import type { JointInfo } from '../../contract/http.ts';
import { deg, numbered } from '../../robot/words.ts';
import { useApp } from '../../ui/app.ts';
import { Box } from '../../ui/form.tsx';
import { Facts, Table } from '../../ui/table.tsx';
import { Temp, TempScale } from '../../ui/temp.tsx';
import { AboutStop } from '../sign-in.tsx';

/** A hot servo counts as cool again this much below its highest temperature (ARCHITECTURE.md, 10.1). */
const COOLER = 15;
interface Rule {
  when: string;
  limit?: React.ReactNode;
  does: React.ReactNode;
}
/** Servos that bear the same, the coolest kind last: "Base turn, shoulder". */
function kinds(joints: JointInfo[]): { of: string; limits: [number, number]; legs: boolean }[] {
  const all = new Map<string, JointInfo[]>();
  for (const joint of joints)
    if (joint.temperature) {
      const key = `${joint.direct ? 'arm' : 'legs'} ${joint.temperature.join()}`;
      all.set(key, [...(all.get(key) ?? []), joint]);
    }
  return [...all].map(([key, [first, ...more]]) => ({
    legs: key.startsWith('legs'),
    limits: first?.temperature ?? [0, 0],
    of: key.startsWith('legs')
      ? 'Leg servos'
      : [first?.title, ...more.map((j) => j.title.toLowerCase())].filter(Boolean).join(', '),
  }));
}

/** One scale for all that have the same two limits. */
function scales(servos: ReturnType<typeof kinds>): [of: string, limits: [number, number]][] {
  const all = new Map<string, [string, [number, number]]>();
  for (const { of, limits } of servos) {
    const before = all.get(limits.join());
    all.set(limits.join(), [before ? `${before[0]}, ${of.toLowerCase()}` : of, limits]);
  }
  return [...all.values()];
}

export function Safety() {
  const { info } = useApp();
  const { battery, max_speed: speed } = info;
  const servos = kinds(info.joints);
  const walks = info.actions.includes('walk');
  const arm = info.joints.some((j) => j.direct);
  const rows: (Rule | string | false | undefined)[] = [
    battery && 'Battery',
    battery?.warning !== undefined && { when: 'Battery charge', limit: `Below ${battery.warning}%`, does: 'Warns' },
    battery && { when: 'Battery voltage', limit: `Below ${battery.refuse_walk.toFixed(1)} V`, does: 'No walking' },
    battery && { when: 'Battery voltage ', limit: `Below ${battery.lie_down.toFixed(1)} V`, does: 'Lies down' },
    servos.length > 0 && 'Servo temperature',
    ...servos.flatMap(({ of, limits: [first, most], legs }) => [
      { when: of, limit: <Temp heat={first} limit={most} />, does: 'No walking' },
      {
        when: `${of} `,
        limit: <Temp heat={most} limit={most} />,
        does: (
          <>
            {legs ? 'Lies down' : 'Folds the arm, lies down'} until <Temp heat={most - COOLER} limit={most} />
          </>
        ),
      },
    ]),
    'Body',
    { when: 'Tilt', limit: `Over ${deg(info.max_tilt)} deg`, does: 'Stops' },
    { when: 'Joint blocked', does: 'Stops' },
    { when: 'Servo not responding', does: 'Stops' },
    arm && { when: 'Arm near legs, lidar or body', does: 'Arm stops' },
    'Control',
    walks && { when: 'Walking program not responding', does: 'Stops' },
    { when: 'No command', limit: '0.5 s', does: 'Stands still' },
    { when: 'No one in control', limit: `${info.lie_down_after} s`, does: 'Lies down' },
  ];
  return (
    <>
      <Box title="Safety rules" wide>
        <Table<Rule>
          label="Safety rules"
          columns={[
            { head: 'Condition', of: (r) => r.when },
            { head: 'Limit', of: (r) => r.limit },
            { head: 'Response', of: (r) => r.does },
          ]}
          rows={rows.filter((r) => r !== false && r !== undefined)}
          keyOf={(r) => r.when}
        />
        <div className="scales">
          {scales(servos).map(([of, limits]) => (
            <TempScale key={of} of={of} limits={limits} names={['No walking', 'Max']} />
          ))}
        </div>
      </Box>
      {speed && (
        <Box title="Max speed">
          <Facts
            list={[
              ['Forward and backward', `${(speed[0] * 100).toFixed(1)} cm/s`],
              ['Sideways', `${(speed[1] * 100).toFixed(1)} cm/s`],
              ['Turning', `${deg(speed[2])} deg/s`],
            ]}
          />
        </Box>
      )}
      <details className="box">
        <summary>Joint ranges</summary>
        <Table
          label="Joint ranges"
          columns={[
            { head: 'Joint', of: numbered },
            { head: 'From (deg)', number: true, of: (j) => deg(j.limits[0]) },
            { head: 'To (deg)', number: true, of: (j) => deg(j.limits[1]) },
          ]}
          rows={info.joints}
          keyOf={(j) => j.name}
        />
      </details>
      <Box title="About STOP">
        <AboutStop />
      </Box>
    </>
  );
}
