// Babylon.js draws the model. Only this file knows it, and it is fetched when somebody opens the model. The modules that
// end in "pure" bring nothing along that is not named here.
import { TargetCamera } from '@babylonjs/core/Cameras/targetCamera.pure';
import { Engine } from '@babylonjs/core/Engines/engine.pure';
import { RegisterStandardEngineExtensions } from '@babylonjs/core/Engines/engineRegistration.pure';
import { ShaderMaterial } from '@babylonjs/core/Materials/shaderMaterial.pure';
import { Color3, Color4 } from '@babylonjs/core/Maths/math.color.pure';
import { Matrix, Vector3 } from '@babylonjs/core/Maths/math.vector.pure';
import { CreateBox } from '@babylonjs/core/Meshes/Builders/boxBuilder.pure';
import { CreateCylinder } from '@babylonjs/core/Meshes/Builders/cylinderBuilder.pure';
import { CreateDisc } from '@babylonjs/core/Meshes/Builders/discBuilder.pure';
import { CreateSphere } from '@babylonjs/core/Meshes/Builders/sphereBuilder.pure';
import { Geometry } from '@babylonjs/core/Meshes/geometry';
import { Mesh } from '@babylonjs/core/Meshes/mesh.pure';
import { VertexData } from '@babylonjs/core/Meshes/mesh.vertexData';
import { Scene } from '@babylonjs/core/scene.pure';
import { type Eye, eyePlace, HALF_VIEW, type Model, type Part } from '../robot/model.ts';
import type { Look, Mesh as Drawn, Place, Vec } from '../robot/shape.ts';

RegisterStandardEngineExtensions();

const VERTEX = `precision highp float;
attribute vec3 position, normal; attribute vec2 uv;
uniform mat4 world, viewProjection;
varying vec3 way, spot; varying vec2 on;
#ifdef MESH
attribute vec3 rim; varying vec3 off;
#endif
void main() {
#ifdef MESH
  off = rim;
#endif
  vec4 at = world * vec4(position, 1.);
  way = mat3(world) * normal; spot = at.xyz; on = uv;
  gl_Position = viewProjection * at;
}`;
/** Edges of a box and lines of the floor are one pixel and a half wide at every size. */
const FRAGMENT = `precision highp float;
uniform vec3 color, line; uniform float edges, stripes, floorlike, dot_;
varying vec3 way, spot; varying vec2 on;
#ifdef MESH
varying vec3 off;
#endif
void main() {
  vec3 light = color * (.76 + .24 * dot(normalize(way), vec3(.36, .48, .8)));
  vec2 rim = min(on, 1. - on) / fwidth(on);
  float edge = edges * step(min(rim.x, rim.y), 1.5);
#ifdef MESH
  vec3 step_ = max(fwidth(off), 1e-6), far = off / step_;
  // a triangle of a few pixels would be nothing but lines
  edge = .5 * clamp(1.5 - min(min(far.x, far.y), far.z), 0., 1.) * clamp(.25 / max(max(step_.x, step_.y), step_.z) - .5, 0., 1.);
#endif
  if (floorlike > .5) {
    vec2 cell = abs(fract(spot.xy * 20. - .5) - .5) / fwidth(spot.xy * 20.);
    light = color; edge = .55 * step(min(cell.x, cell.y), .75);
  }
  if (stripes > .5 && edge < .5 && mod(gl_FragCoord.x + gl_FragCoord.y, 9. * dot_) > 3. * dot_) discard;
  gl_FragColor = vec4(mix(light, line, edge), 1.);
}`;

export type Paint = Look | 'lit' | 'line' | 'floor' | 'ground';
type Color = readonly [number, number, number];
export type Colors = Record<Paint, Color>;
const FORMS = {
  box: (scene: Scene) => CreateBox('', { size: 2 }, scene),
  cylinder: (scene: Scene) => CreateCylinder('', { height: 2, diameter: 2, tessellation: 32 }, scene),
  sphere: (scene: Scene) => CreateSphere('', { diameter: 2, segments: 8 }, scene),
};
/** A bend of more than this is an edge with a line; the sides of a round part have none. */
const BEND = Math.cos(0.9);
/** Flat faces, each with its own points. `rim` is 0 on an edge that is drawn, and 1 at the corner across from it. */
function geometryOf({ points, faces }: Drawn, scene: Scene): Geometry {
  const corner = (n: number) => points[n] ?? [0, 0, 0];
  const normals = faces.map((face) => {
    const [a, b, c] = face.map((n) => new Vector3(...corner(n))) as [Vector3, Vector3, Vector3];
    return Vector3.Cross(b.subtract(a), c.subtract(a)).normalize();
  });
  const beside = new Map<string, Vector3[]>();
  const edge = (face: Vec, k: number) => [face[(k + 1) % 3] ?? 0, face[(k + 2) % 3] ?? 0].sort((p, q) => p - q).join();
  faces.forEach((face, i) => {
    for (const k of [0, 1, 2]) beside.set(edge(face, k), [...(beside.get(edge(face, k)) ?? []), normals[i] ?? Vector3.Zero()]);
  });
  const rims = faces.flatMap((face) => {
    const flat = [0, 1, 2].map((k) => {
      const [one, two, ...more] = beside.get(edge(face, k)) ?? [];
      return !!one && !!two && !more.length && Vector3.Dot(one, two) > BEND;
    });
    return [0, 1, 2].flatMap((n) => flat.map((f, k) => Number(f || n === k)));
  });
  const data = new VertexData();
  data.positions = faces.flatMap((face) => face.flatMap(corner));
  data.normals = normals.flatMap((n) => [0, 1, 2].flatMap(() => [n.x, n.y, n.z]));
  data.uvs = faces.flatMap(() => [0, 0, 0, 0, 0, 0]);
  data.indices = faces.flatMap((_, i) => [3 * i, 3 * i + 2, 3 * i + 1]); // Babylon counts clockwise
  const made = new Geometry(Geometry.RandomId(), scene, data);
  made.setVerticesData('rim', rims, false, 3);
  return made;
} // prettier-ignore
const WHOLE: Vec = [1, 1, 1];
/** `y` stands along the axis of a cylinder, which is z in the robot's drawing. */
function matrixOf({ at, turn }: Place, [a, b, c]: Vec, round = false): Matrix {
  const along = (k: 0 | 1 | 2, by: number) => [turn[0][k] * by, turn[1][k] * by, turn[2][k] * by, 0] as const;
  const [x, y, z] = round ? [along(0, a), along(2, c), along(1, -b)] : [along(0, a), along(1, b), along(2, c)];
  return Matrix.FromValues(...x, ...y, ...z, ...at, 1);
}
const BACK = 1; // Mesh.BACKSIDE: a disc looks along -z, and the floor is seen from above
const LEVEL: Place['turn'] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]; // prettier-ignore

/** Everything that one picture needs. */
export interface Look3 {
  model: Model;
  eye: Eye;
  colors: Colors;
  /** one of the page's paints, or a color of its own, such as that of a temperature */
  paintOf: (part: Part) => Paint | Color;
}

/** The one picture of this page, once somebody has opened the model. */
let kept: ReturnType<typeof make> | undefined;

/** Throws when the browser has no WebGL. */
function make() {
  const canvas = document.createElement('canvas');
  const engine = new Engine(canvas, true, { doNotHandleContextLost: true, audioEngine: false });
  const scene = new Scene(engine);
  scene.useRightHandedSystem = true;
  scene.detachControl(); // mouse and keys are ours: Babylon listens to none
  const camera = new TargetCamera('', new Vector3(1, 0, 0), scene);
  camera.upVector = new Vector3(0, 0, 1);
  camera.fov = 2 * HALF_VIEW;
  const paints = new Map<string, ShaderMaterial>();
  const meshes: { form: string | Drawn; mesh: Mesh }[] = [];
  const shared = new Map<Drawn, Geometry>(); // legs have the same shapes
  const ground = CreateDisc('', { radius: 0.32, tessellation: 64, sideOrientation: BACK }, scene);
  const ahead = CreateDisc('', { radius: 0.018, tessellation: 3, sideOrientation: BACK }, scene);
  ahead.freezeWorldMatrix(matrixOf({ at: [FRONT - 0.05, 0, 0.0008], turn: LEVEL }, [1, 1, 1]));

  const build = ({ form, mesh: drawn }: Part): Mesh => {
    if (form !== 'mesh' || !drawn) return FORMS[form === 'mesh' ? 'box' : form](scene);
    let first = shared.get(drawn);
    if (!first || first.isDisposed()) {
      // new, or gone with the last part that had it
      first = geometryOf(drawn, scene);
      shared.set(drawn, first);
    }
    const mesh = new Mesh('', scene);
    first.applyToMesh(mesh);
    return mesh;
  };

  return {
    canvas,
    /** `dot`: pixels of the screen for one of the page. True when nothing is missing any more, such as a shader. */
    paint: ({ model, eye, colors, paintOf }: Look3, dot: number): boolean => {
      // ponytail: a material for each color; a screen with more than a few hundred should set the color for each mesh
      const paint = (name: Paint | Color, { edges = false, stripes = false, floor = false, mesh = false } = {}) => {
        const key = [name, edges, stripes, mesh].join();
        let made = paints.get(key);
        if (!made) {
          made = new ShaderMaterial(key, scene, { vertexSource: VERTEX, fragmentSource: FRAGMENT }, {
            attributes: ['position', 'normal', 'uv', ...(mesh ? ['rim'] : [])],
            defines: mesh ? ['#define MESH'] : [],
            uniforms: ['world', 'viewProjection', 'color', 'line', 'edges', 'stripes', 'floorlike', 'dot_'],
          });
          made.setFloat('edges', Number(edges)).setFloat('stripes', Number(stripes)).setFloat('floorlike', Number(floor));
          paints.set(key, made);
        }
        made.setColor3('color', new Color3(...(typeof name === 'string' ? colors[name] : name))).setColor3('line', new Color3(...colors.line));
        return made.setFloat('dot_', dot);
      };
      scene.clearColor = new Color4(...colors.ground, 1);
      camera.position.set(...eyePlace(eye).at);
      camera.setTarget(new Vector3(...eye.to));
      camera.minZ = eye.far / 20;
      camera.maxZ = eye.far * 4;
      ground.setEnabled(model.floor);
      ground.material = paint('floor', { floor: true });
      ahead.setEnabled(model.floor);
      ahead.material = paint('line');
      model.parts.forEach((part, i) => {
        const form = part.mesh ?? part.form;
        if (meshes[i]?.form !== form) {
          meshes[i]?.mesh.dispose();
          meshes[i] = { form, mesh: build(part) };
        }
        const { mesh } = meshes[i];
        mesh.material = paint(paintOf(part), {
          edges: part.form === 'box', stripes: part.sure === 'ordered', mesh: !!part.mesh,
        });
        mesh.freezeWorldMatrix(matrixOf(part, part.mesh ? WHOLE : part.half, part.form === 'cylinder'));
      });
      for (const { mesh } of meshes.splice(model.parts.length)) mesh.dispose();
      engine.beginFrame();
      scene.render();
      engine.endFrame();
      return scene.isReady();
    },
    size: (width: number, height: number) => engine.setSize(width, height),
  };
} // prettier-ignore

/**
 * Puts the picture into `host`. A page may have few pictures of this kind, and Safari counts those that were given back
 * until it tidies up, so the page keeps one and takes it out when the model is left. Throws when the browser has no
 * WebGL. `lost`: the picture is gone, because the browser took it away or something went wrong.
 */
export function draw(host: HTMLElement, lost: () => void) {
  const own = (kept ??= make());
  const { canvas } = own;
  let look: Look3 | undefined;
  let frame = 0;
  let dot = 1;
  const gone = () => {
    kept = undefined;
    lost();
  };
  const again = () =>
    (frame ||= requestAnimationFrame(() => {
      frame = 0;
      if (!look || !host.clientHeight) return;
      try {
        if (!own.paint(look, dot)) again();
      } catch (error) {
        console.warn(error);
        gone();
      }
    }));
  const watch = new ResizeObserver(() => {
    if (!host.clientHeight) return; // hidden
    dot = Math.min(2, devicePixelRatio);
    own.size(Math.round(host.clientWidth * dot), Math.round(host.clientHeight * dot));
    again();
  });
  host.append(canvas);
  watch.observe(host);
  canvas.addEventListener('webglcontextlost', gone);
  return {
    /** Draws once, in the browser's next picture. Nothing is drawn while nobody calls. */
    show: (next: Look3) => {
      look = next;
      again();
    },
    end: () => {
      canvas.removeEventListener('webglcontextlost', gone);
      watch.disconnect();
      cancelAnimationFrame(frame);
      canvas.remove();
      own.size(1, 1); // gives the memory of the picture back
    },
  };
}
/** How far ahead of the robot's middle its front is written on the floor. */
export const FRONT = 0.3;
