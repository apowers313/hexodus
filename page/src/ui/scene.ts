// Babylon.js draws the model. Only this file knows it, and it is fetched when somebody opens the model. The modules that
// end in "pure" bring nothing along that is not named here.
import { TargetCamera } from '@babylonjs/core/Cameras/targetCamera.pure';
import { Engine } from '@babylonjs/core/Engines/engine.pure';
import { RegisterStandardEngineExtensions } from '@babylonjs/core/Engines/engineRegistration.pure';
import { ShaderMaterial } from '@babylonjs/core/Materials/shaderMaterial.pure';
import { Color3, Color4 } from '@babylonjs/core/Maths/math.color.pure';
import { Matrix, Vector2, Vector3 } from '@babylonjs/core/Maths/math.vector.pure';
import { CreateBox } from '@babylonjs/core/Meshes/Builders/boxBuilder.pure';
import { CreateCylinder } from '@babylonjs/core/Meshes/Builders/cylinderBuilder.pure';
import { CreateDisc } from '@babylonjs/core/Meshes/Builders/discBuilder.pure';
import { CreateSphere } from '@babylonjs/core/Meshes/Builders/sphereBuilder.pure';
import { Geometry } from '@babylonjs/core/Meshes/geometry';
import { Mesh } from '@babylonjs/core/Meshes/mesh.pure';
import { VertexData } from '@babylonjs/core/Meshes/mesh.vertexData';
import { Scene } from '@babylonjs/core/scene.pure';
import { type Eye, eyePlace, HALF_VIEW, type Model, type Part } from '../robot/model.ts';
import { inward, type Look, type Mesh as Drawn, type Place, type Vec } from '../robot/shape.ts';

RegisterStandardEngineExtensions();

const VERTEX = `precision highp float;
attribute vec3 position, normal; attribute vec2 uv;
uniform mat4 world, viewProjection;
varying vec3 way, spot; varying vec2 on;
#ifdef MESH
attribute vec3 rim, shift; attribute vec4 paint;
uniform vec2 pixel; uniform vec3 halo;
varying vec3 off; varying vec4 coat;
#endif
void main() {
  vec4 at = world * vec4(position, 1.);
  way = mat3(world) * normal; spot = at.xyz; on = uv;
  gl_Position = viewProjection * at;
#ifdef MESH
  off = rim; coat = vec4(mix(paint.rgb, halo, shift.z), paint.a);
  if (shift != vec3(0.)) { // an outline: its copies lie round the part, the inner line over the outer
    gl_Position.xy += shift.xy * pixel * gl_Position.w;
    gl_Position.z = .5 * (shift.z - 1.) * gl_Position.w;
  }
#endif
}`;
/** Edges of a box and lines of the floor are one pixel and a half wide at every size. */
const FRAGMENT = `precision highp float;
uniform vec3 color, line, ground, blank, gone; uniform float edges, stripes, floorlike, dot_, fade, alpha, flat_;
varying vec3 way, spot; varying vec2 on;
#ifdef MESH
varying vec3 off; varying vec4 coat;
#endif
void main() {
  vec3 base = color;
  float across = mod(gl_FragCoord.x + gl_FragCoord.y, 9. * dot_) / dot_;
#ifdef MESH
  base = coat.rgb;
  if (coat.a > .5) base = across < 4. ? line : blank; // no value
#endif
  vec3 light = base * mix(.76 + .24 * dot(normalize(way), vec3(.36, .48, .8)), 1., flat_);
  vec2 rim = min(on, 1. - on) / fwidth(on);
  float edge = edges * step(min(rim.x, rim.y), 1.5);
#ifdef MESH
  vec3 step_ = max(fwidth(off), 1e-6), far = off / step_;
  // a triangle of a few pixels would be nothing but lines
  edge = .5 * clamp(1.5 - min(min(far.x, far.y), far.z), 0., 1.) * clamp(.25 / max(max(step_.x, step_.y), step_.z) - .5, 0., 1.);
  edge *= 1. - flat_;
#endif
  if (floorlike > .5) {
    // the floor stays where it is, and the robot in the middle goes over it
    vec2 place = vec2(spot.x * cos(gone.z) - spot.y * sin(gone.z), spot.x * sin(gone.z) + spot.y * cos(gone.z)) + gone.xy;
    vec2 cell = abs(fract(place * 20. - .5) - .5) / fwidth(place * 20.);
    light = color; edge = .55 * step(min(cell.x, cell.y), .75);
  }
  if (stripes > .5 && edge < .5 && across > 3.) discard;
  gl_FragColor = vec4(mix(mix(light, line, edge), ground, fade), min(1., alpha + .5 * edge));
}`;

/** `blank`: the light stripes of a servo whose value nobody knows. `mark`: what bars the hand, and the arm that it bars. */
export type Paint = Look | 'lit' | 'line' | 'floor' | 'ground' | 'blank' | 'mark' | 'grid' | 'ghost' | 'ring' | 'halo';
export type Color = readonly [number, number, number];
export type Colors = Record<Paint, Color>;
const FORMS = {
  box: (scene: Scene) => CreateBox('', { size: 2 }, scene),
  cylinder: (scene: Scene) => CreateCylinder('', { height: 2, diameter: 2, tessellation: 32 }, scene),
  sphere: (scene: Scene) => CreateSphere('', { diameter: 2, segments: 8 }, scene),
};
/** A bend of more than this is an edge with a line; the sides of a round part have none. */
const BEND = Math.cos(0.9);
interface Flat {
  points: Vec[];
  normals: number[];
  rims: number[];
}
/** Flat faces, each with its own points. `rims` is 0 on an edge that is drawn, and 1 at the corner across from it. */
function flatOf({ points, faces }: Drawn): Flat {
  const corner = (n: number): Vec => points[n] ?? [0, 0, 0];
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
  return { points: faces.flatMap((face) => face.map(corner)), normals: normals.flatMap((n) => [0, 1, 2].flatMap(() => [n.x, n.y, n.z])), rims };
} // prettier-ignore
const flats = new Map<Drawn, Flat>(); // legs have the same shapes
const flat = (drawn: Drawn): Flat => {
  const made = flats.get(drawn) ?? flatOf(drawn);
  flats.set(drawn, made);
  return made;
};
/** Where the copies of an outline stand, in pixels, and whether they are its outer (1) or its inner line (0). */
const AROUND = [4.5, 2.5].flatMap((far, k) =>
  Array.from({ length: 12 }, (_, i) => [far * Math.cos((i * Math.PI) / 6), far * Math.sin((i * Math.PI) / 6), 1 - k] as const),
); // prettier-ignore
/** All parts of one link in one piece, in the axes of the first: what is drawn at once costs a phone least. */
function join(parts: Part[], copies: readonly Vec[] | readonly (readonly [number, number, number])[], scene: Scene) {
  const data = { position: [] as number[], normal: [] as number[], rim: [] as number[], shift: [] as number[] };
  const counts = parts.map((part) => {
    const [first] = parts;
    if (!part.mesh || !first) return 0;
    const { points, normals, rims } = flat(part.mesh);
    const off = inward(first, part.at);
    for (const copy of copies) {
      for (const p of points) {
        data.position.push(p[0] + off[0], p[1] + off[1], p[2] + off[2]);
        data.shift.push(...copy);
      }
      for (const n of normals) data.normal.push(n);
      for (const r of rims) data.rim.push(r);
    }
    return points.length * copies.length;
  });
  const long = data.position.length / 3;
  const made = new VertexData();
  made.positions = data.position;
  made.normals = data.normal;
  made.uvs = new Float32Array(2 * long);
  made.indices = Array.from({ length: long / 3 }, (_, i) => [3 * i, 3 * i + 2, 3 * i + 1]).flat(); // Babylon counts clockwise
  const geometry = new Geometry(Geometry.RandomId(), scene, made);
  geometry.setVerticesData('rim', data.rim, false, 3);
  geometry.setVerticesData('shift', data.shift, false, 3);
  geometry.setVerticesData('paint', new Float32Array(4 * long), true, 4);
  const mesh = new Mesh('', scene);
  geometry.applyToMesh(mesh);
  return { mesh, counts };
}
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
  /** one of the page's paints, a color of its own, such as that of a temperature, or `none` for a value nobody knows */
  paintOf: (part: Part) => Paint | Color | 'none';
  /** parts with a line round them, also where others hide them */
  outlined?: Part[];
  /** draws all but the outlined parts pale, so that those are seen through the others */
  through?: boolean;
  /** the arm where it is going, drawn see-through */
  ghost?: Part[];
  /** something bars it */
  barred?: boolean;
  /** how far the robot has gone over the floor, in meters, and turned */
  gone?: readonly [number, number, number];
  /** without the floor and the mark ahead, for a small picture */
  bare?: boolean;
}

/** The one picture of this page, once somebody has opened the model. */
let kept: ReturnType<typeof make> | undefined;

type Style = 'solid' | 'ghost' | 'hidden' | 'through' | 'outline';
const [ALWAYS, DIFFERS, KEEP, REPLACE] = [0x0207, 0x0205, 0x1e00, 0x1e01]; // of WebGL
const ONE: readonly Vec[] = [[0, 0, 0]];

/** Throws when the browser has no WebGL. */
function make() {
  const canvas = document.createElement('canvas');
  // what a finger on it scrolls is said in robot3d.css: Babylon would let it scroll nothing
  const engine = new Engine(canvas, true, {
    doNotHandleContextLost: true,
    doNotHandleTouchAction: true,
    audioEngine: false,
    stencil: true,
  });
  const scene = new Scene(engine);
  scene.useRightHandedSystem = true;
  scene.detachControl(); // mouse and keys are ours: Babylon listens to none
  scene.setRenderingAutoClearDepthStencil(2, false); // outlines are kept off the parts that the group before has marked
  const camera = new TargetCamera('', new Vector3(1, 0, 0), scene);
  camera.upVector = new Vector3(0, 0, 1);
  camera.fov = 2 * HALF_VIEW;
  const paints = new Map<string, ShaderMaterial>();
  const ground = CreateDisc('', { radius: 0.32, tessellation: 64, sideOrientation: BACK }, scene);
  const ahead = CreateDisc('', { radius: 0.018, tessellation: 3, sideOrientation: BACK }, scene);
  ahead.freezeWorldMatrix(matrixOf({ at: [FRONT - 0.05, 0, 0.0008], turn: LEVEL }, [1, 1, 1]));

  /** Draws lists of parts again and again, with one mesh for each link, or each simple shape. */
  const pool = (group: number, copies = ONE as Parameters<typeof join>[1]) => {
    const kept = new Map<string, { forms: unknown[]; mesh: Mesh; counts: number[]; coat: string }>();
    return (parts: Part[], coat: (part: Part) => string, colorOf: (coat: string) => Color, dress: (first: Part) => ShaderMaterial) => {
      const links = new Map<string, Part[]>();
      parts.forEach((part, i) => {
        const key = part.mesh ? part.link : String(i);
        links.set(key, [...(links.get(key) ?? []), part]);
      });
      for (const [key, { mesh }] of kept) if (!links.has(key)) { mesh.dispose(); kept.delete(key); }
      for (const [key, list] of links) {
        const [first] = list;
        if (!first) continue;
        const forms = list.map((p) => p.mesh ?? p.form);
        let made = kept.get(key);
        if (made?.forms.length !== forms.length || made.forms.some((f, i) => f !== forms[i])) {
          made?.mesh.dispose();
          made = { forms, coat: '', ...(first.mesh ? join(list, copies, scene) : { mesh: FORMS[first.form === 'mesh' ? 'box' : first.form](scene), counts: [] }) };
          made.mesh.renderingGroupId = group;
          made.mesh.alwaysSelectAsActiveMesh = true;
          kept.set(key, made);
        }
        const coats = list.map(coat);
        if (first.mesh && made.coat !== coats.join()) {
          made.coat = coats.join();
          const data = new Float32Array(4 * made.counts.reduce((a, b) => a + b, 0));
          let at = 0;
          made.counts.forEach((count, i) => {
            const color = [...colorOf(coats[i] ?? ''), Number(coats[i] === 'none')];
            for (const end = at + 4 * count; at < end; at += 4) data.set(color, at);
          });
          made.mesh.updateVerticesData('paint', data);
        }
        made.mesh.material = dress(first);
        made.mesh.freezeWorldMatrix(matrixOf(first, first.mesh ? WHOLE : first.half, first.form === 'cylinder'));
      }
    };
  };
  const pools = { solid: pool(0), ghost: pool(0), lone: pool(1), outline: pool(2, AROUND) };

  return {
    canvas,
    /** `dot`: pixels of the screen for one of the page. True when nothing is missing any more, such as a shader. */
    paint: ({ model, eye, colors, paintOf, outlined = [], through = false, ghost = [], barred = false, gone: [far, left, turn] = [0, 0, 0], bare = false }: Look3, dot: number): boolean => {
      // ponytail: a material for each color of a simple shape; a robot drawn by hundreds of those should join them, too
      const paint = (name: Color, style: Style, { edges = false, stripes = false, floor = false, mesh = false } = {}) => {
        const key = [mesh || name, style, edges, stripes, floor].join();
        let made = paints.get(key);
        if (!made) {
          made = new ShaderMaterial(key, scene, { vertexSource: VERTEX, fragmentSource: FRAGMENT }, {
            attributes: ['position', 'normal', 'uv', ...(mesh ? ['rim', 'shift', 'paint'] : [])],
            defines: mesh ? ['#define MESH'] : [],
            uniforms: ['world', 'viewProjection', 'color', 'line', 'ground', 'blank', 'halo', 'edges', 'stripes', 'floorlike', 'dot_', 'fade', 'alpha', 'flat_', 'pixel', 'gone'],
            needAlphaBlending: style === 'ghost',
          });
          made.setFloat('edges', Number(edges)).setFloat('stripes', Number(stripes)).setFloat('floorlike', Number(floor));
          made.setFloat('flat_', Number(style === 'outline')).setFloat('alpha', style === 'ghost' ? 0.42 : 1);
          if (style === 'ghost') made.needDepthPrePass = true; // only its outside is seen
          if (style === 'hidden' || style === 'through' || style === 'outline') {
            const { stencil } = made;
            stencil.enabled = true;
            stencil.funcRef = 1;
            stencil.func = style === 'outline' ? DIFFERS : ALWAYS;
            stencil.opStencilDepthPass = style === 'outline' ? KEEP : REPLACE;
            made.disableColorWrite = style === 'hidden';
          }
          paints.set(key, made);
        }
        made.setColor3('color', new Color3(...name));
        for (const other of ['line', 'ground', 'blank', 'halo'] as const) made.setColor3(other, new Color3(...colors[other === 'line' && floor ? 'grid' : other]));
        made.setVector2('pixel', new Vector2((2 * dot) / engine.getRenderWidth(), (2 * dot) / engine.getRenderHeight()));
        return made.setFloat('dot_', dot).setFloat('fade', through && style === 'solid' && mesh ? 0.72 : 0);
      };
      const colorOf = (coat: string): Color => // stripes need no color of their own
        coat === 'none' ? colors.blank : coat.includes(' ') ? (coat.split(' ').map(Number) as unknown as Color) : colors[coat as Paint];
      const coatOf = (part: Part) => {
        const coat = paintOf(part);
        return typeof coat === 'string' ? coat : coat.join(' ');
      };
      // the colors of the page may have changed while the name of a paint has not
      const named = (coat: string) => (coat === 'none' || coat.includes(' ') ? coat : colorOf(coat).join(' '));
      const look = (style: Style, coat: (part: Part) => string) => (part: Part) =>
        paint(part.mesh ? [0, 0, 0] : colorOf(coat(part)), style, { edges: part.form === 'box', stripes: style !== 'ghost' && part.sure === 'ordered', mesh: !!part.mesh });
      scene.clearColor = new Color4(...colors.ground, 1);
      camera.position.set(...eyePlace(eye).at);
      camera.setTarget(new Vector3(...eye.to));
      camera.minZ = eye.far / 20;
      camera.maxZ = eye.far * 4;
      ground.setEnabled(model.floor && !bare);
      ground.material = paint(colors.floor, 'solid', { floor: true }).setVector3('gone', new Vector3(far % 0.05, left % 0.05, turn));
      ahead.setEnabled(model.floor && !bare);
      ahead.material = paint(colors.grid, 'solid');
      const coat = (part: Part) => named(coatOf(part));
      const grey = () => named(barred ? 'mark' : 'ghost');
      pools.solid(model.parts, coat, colorOf, look('solid', coat));
      pools.ghost(ghost, grey, colorOf, look('ghost', grey));
      pools.lone(outlined, coat, colorOf, look(through ? 'through' : 'hidden', coat));
      pools.outline(outlined, () => 'ring', colorOf, look('outline', () => 'ring'));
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
