// Where the parts of the robot are, worked out from its URDF file and the joint angles. Meters and radians;
// x forward, y left, z up, from the middle of the body.

export type Vec = [number, number, number];
export type Turn = [Vec, Vec, Vec]; // rows of a rotation matrix

interface UrdfJoint {
  name: string;
  parent: string;
  child: string;
  at: Vec;
  turn: Turn;
  axis: Vec;
  /** the joint that moves this one: itself, or the one that it follows */
  moves: string;
  factor: number;
  /** nothing moves here */
  fixed: boolean;
}
export interface Shape {
  root: string;
  joints: UrdfJoint[]; // parents first
  /** what is drawn as a box or a round disc: its middle in the link, and half of its length, width and height */
  solids: { link: string; at: Vec; half: Vec }[];
  /** what the robot looks like, in simple shapes; `half` as above, a cylinder stands along z */
  visuals: Visual[];
}
export interface Visual extends Place {
  link: string;
  form: 'box' | 'cylinder' | 'sphere' | 'mesh';
  half: Vec; // of a mesh: of the box around it
  mesh?: Mesh;
  look?: Look;
  /** this is the servo of that joint. It sits on `link`, which is often the one before the link that it turns */
  servo?: string;
}
export type Look = 'metal' | 'servo' | 'dark' | 'bright';
/** Points from the middle of the box around them, and three of them for each triangle, counterclockwise from outside. */
export interface Mesh {
  points: Vec[];
  faces: Vec[];
}
/** model.json of a robot, which a script writes. Points in tenths of a millimeter. */
export interface Drawn {
  /** joints that only the picture has: they hang on links of robot.urdf and follow one of its joints */
  joints: {
    name: string;
    parent: string;
    child: string;
    at: Vec;
    rpy: Vec;
    axis: Vec;
    moves: string;
    factor: number;
  }[];
  parts: { link: string; look: Look; shape: number; servo?: string }[];
  shapes: { points: number[]; faces: number[] }[];
}
export interface Place {
  at: Vec;
  turn: Turn;
}

export const mul = (a: Turn, b: Turn): Turn => {
  const cell = (row: Vec, k: 0 | 1 | 2) => row[0] * b[0][k] + row[1] * b[1][k] + row[2] * b[2][k];
  return a.map((row) => [cell(row, 0), cell(row, 1), cell(row, 2)]) as Turn;
};
/** A point given in the axes of `place`, in the axes of the body. */
export const outward = ({ at, turn }: Place, v: Vec): Vec => [
  at[0] + turn[0][0] * v[0] + turn[0][1] * v[1] + turn[0][2] * v[2],
  at[1] + turn[1][0] * v[0] + turn[1][1] * v[1] + turn[1][2] * v[2],
  at[2] + turn[2][0] * v[0] + turn[2][1] * v[1] + turn[2][2] * v[2],
];
/** A point of the body, in the axes of `place`. */
export const inward = ({ at, turn }: Place, v: Vec): Vec => {
  const d: Vec = [v[0] - at[0], v[1] - at[1], v[2] - at[2]];
  const along = (k: 0 | 1 | 2) => turn[0][k] * d[0] + turn[1][k] * d[1] + turn[2][k] * d[2];
  return [along(0), along(1), along(2)];
};

function about([x, y, z]: Vec, angle: number): Turn {
  const c = Math.cos(angle);
  const s = Math.sin(angle);
  const k = 1 - c;
  return [
    [c + x * x * k, x * y * k - z * s, x * z * k + y * s],
    [y * x * k + z * s, c + y * y * k, y * z * k - x * s],
    [z * x * k - y * s, z * y * k + x * s, c + z * z * k],
  ];
}
/** The turn that a URDF file calls roll, pitch and yaw. */
export const rolled = ([r, p, y]: Vec): Turn => mul(mul(about([0, 0, 1], y), about([0, 1, 0], p)), about([1, 0, 0], r));

function numbers(text: string | undefined, otherwise: Vec): Vec {
  const v = text?.trim().split(/\s+/).map(Number) ?? [];
  return v.length === 3 && v.every(Number.isFinite) ? (v as Vec) : otherwise;
}

/** Reads the joints and the boxes of our own robot.urdf, which a script writes; the rest of the file does not matter here. */
export function readUrdf(text: string): Shape {
  const rest: UrdfJoint[] = [];
  for (const [, head = '', body = ''] of text.matchAll(/<joint\s([^>]*)>([\s\S]*?)<\/joint>/g)) {
    const pick = (tag: string, name: string) => new RegExp(`<${tag}\\s[^>]*?${name}="([^"]*)"`).exec(body)?.[1];
    const name = /name="([^"]*)"/.exec(head)?.[1] ?? '';
    rest.push({
      name,
      parent: pick('parent', 'link') ?? '',
      child: pick('child', 'link') ?? '',
      at: numbers(pick('origin', 'xyz'), [0, 0, 0]),
      turn: rolled(numbers(pick('origin', 'rpy'), [0, 0, 0])),
      axis: numbers(pick('axis', 'xyz'), [1, 0, 0]),
      moves: pick('mimic', 'joint') ?? name,
      factor: Number(pick('mimic', 'multiplier') ?? 1),
      fixed: head.includes('type="fixed"'),
    });
  }
  const children = new Set(rest.map((j) => j.child));
  const root = rest.find((j) => !children.has(j.parent))?.parent ?? '';
  const joints: UrdfJoint[] = [];
  const reached = new Set([root]);
  for (let before = -1; before !== joints.length;) {
    before = joints.length;
    for (const j of rest)
      if (reached.has(j.parent) && !reached.has(j.child)) {
        joints.push(j);
        reached.add(j.child);
      }
  }
  const solids: Shape['solids'] = [];
  for (const [, link = '', inside = ''] of text.matchAll(/<link name="([^"]*)">([\s\S]*?)<\/link>/g))
    for (const [, body = ''] of inside.matchAll(/<collision>([\s\S]*?)<\/collision>/g)) {
      const at = numbers(/<origin xyz="([^"]*)"/.exec(body)?.[1], [0, 0, 0]);
      const size = numbers(/<box size="([^"]*)"/.exec(body)?.[1], [0, 0, 0]);
      const [, r = '0', length = '0'] = /<cylinder radius="([^"]*)" length="([^"]*)"/.exec(body) ?? [];
      const half: Vec = size[0] ? [size[0] / 2, size[1] / 2, size[2] / 2] : [Number(r), Number(r), Number(length) / 2];
      if (half[0]) solids.push({ link, at, half });
    }
  return { root, joints, solids, visuals: readVisuals(text) };
}
/** Files with drawings are not read: a link that is drawn only by one shows its collision shapes. */
function readVisuals(text: string): Visual[] {
  const out: Visual[] = [];
  for (const [, link = '', inside = ''] of text.matchAll(/<link name="([^"]*)">([\s\S]*?)<\/link>/g))
    for (const tag of ['visual', 'collision']) {
      const before = out.length;
      for (const [body] of inside.matchAll(new RegExp(`<${tag}[\\s>][\\s\\S]*?</${tag}>`, 'g'))) {
        const pick = (what: string, name: string) => new RegExp(`<${what}\\s[^>]*?${name}="([^"]*)"`).exec(body)?.[1];
        const [r, length] = [Number(pick('(?:cylinder|sphere)', 'radius')), Number(pick('cylinder', 'length'))];
        const size = numbers(pick('box', 'size'), [0, 0, 0]);
        const [form, half]: [Visual['form'], Vec] = size[0]
          ? ['box', [size[0] / 2, size[1] / 2, size[2] / 2]]
          : length
            ? ['cylinder', [r, r, length / 2]]
            : ['sphere', [r, r, r]];
        const at = numbers(pick('origin', 'xyz'), [0, 0, 0]);
        if (half[0]) out.push({ link, form, half, at, turn: rolled(numbers(pick('origin', 'rpy'), [0, 0, 0])) });
      }
      if (out.length > before) break;
    }
  return out;
}

const threes = (list: number[]) =>
  Array.from({ length: list.length / 3 }, (_, i) => list.slice(3 * i, 3 * i + 3) as Vec);
/** The same robot, its links drawn as model.json has them. The joints of the simple drawing stay as they are. */
export function withModel(shape: Shape, { joints, parts, shapes }: Drawn): Shape {
  const meshes = shapes.map(({ points, faces }) => {
    const at = threes(points.map((v) => v / 10000));
    const ends = ([0, 1, 2] as const).map((k) => [Math.min(...at.map((p) => p[k])), Math.max(...at.map((p) => p[k]))] as const);
    const middle = ends.map(([low, high]) => (low + high) / 2) as Vec;
    const mesh: Mesh = { points: at.map((p) => p.map((v, k) => v - (middle[k] ?? 0)) as Vec), faces: threes(faces) };
    return { form: 'mesh', mesh, at: middle, half: ends.map(([low, high]) => (high - low) / 2) as Vec } as const;
  }); // prettier-ignore
  return {
    ...shape,
    joints: [...shape.joints, ...joints.map(({ rpy, ...j }) => ({ ...j, turn: rolled(rpy), fixed: false }))],
    visuals: parts.flatMap(({ shape: number, ...part }) => {
      const mesh = meshes[number];
      return mesh ? [{ ...part, ...mesh, turn: about([0, 0, 1], 0) }] : [];
    }),
  };
}

/** Every link with these joint angles; a joint that is not named stands at 0. A joint sits at its child link. */
export function place(shape: Shape, angles: Record<string, number>): Map<string, Place> {
  const out = new Map<string, Place>([[shape.root, { at: [0, 0, 0], turn: about([0, 0, 1], 0) }]]);
  for (const j of shape.joints) {
    const parent = out.get(j.parent);
    if (!parent) continue;
    const turned = mul(j.turn, about(j.axis, (angles[j.moves] ?? 0) * j.factor));
    out.set(j.child, { at: outward(parent, j.at), turn: mul(parent.turn, turned) });
  }
  return out;
}

export const childOf = (shape: Shape, joint: string) => shape.joints.find((j) => j.name === joint)?.child ?? '';
