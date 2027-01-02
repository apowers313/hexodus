// Where the two panels of Home and the mark of the nearest thing stand.
import { expect, test } from 'vitest';
import { nearMark } from '../src/ui/map.tsx';
import { type Around, arrange, type Kept, moved, nextSize } from '../src/ui/panels.tsx';

const panel = (name: Kept['name'], more: Partial<Kept> = {}): Kept => ({ name, open: true, corner: name === 'map' ? 'l' : 'r', size: 'm', at: 0, ...more }); // prettier-ignore
const both = [panel('map'), panel('robot')];
const desk: Around = {
  width: 1440, height: 850, tall: false, finger: false, group: false, middle: [600], safe: { l: 8, r: 8 }, chips: { map: 90, robot: 60 },
  corners: [{ left: 10, right: 300, top: 440, bottom: 840 }, { left: 1140, right: 1430, top: 440, bottom: 840 }],
}; // prettier-ignore
const phone: Around = {
  ...desk, width: 844, height: 340, finger: true, middle: [250],
  corners: [{ left: 10, right: 180, top: 30, bottom: 330 }, { left: 664, right: 834, top: 30, bottom: 330 }],
}; // prettier-ignore

test('a panel ends above the joysticks, and begins beside them where there is no room above', () => {
  const wide = arrange(both, desk);
  for (const p of Object.values(wide.panels)) expect(p.top + p.height).toBeLessThanOrEqual(432);
  expect(wide.panels.map).toMatchObject({ side: 'left', inset: 8 });
  const low = arrange(both, phone);
  expect(low.panels.map?.inset).toBeGreaterThanOrEqual(180);
  expect(low.panels.robot?.inset).toBeGreaterThanOrEqual(180);
  expect(low.panels.map && low.panels.map.top + low.panels.map.height).toBeLessThanOrEqual(242);
});
test('panels wait while a group is open, and upright one shows at a time: the last that was opened', () => {
  expect(arrange(both, { ...phone, group: true })).toMatchObject({ wait: true, panels: {}, chips: {} });
  const upright = { ...phone, width: 390, height: 700, tall: true, middle: [240] };
  const places = arrange([panel('map'), panel('robot', { at: -1 })], upright);
  expect(Object.keys(places.panels)).toEqual(['robot']);
  expect(Object.keys(places.chips)).toEqual(['map']);
});
test('two panels share a corner where there is room, and change places where there is none', () => {
  const corners = (list: Kept[]) => list.map((p) => p.corner).join('');
  expect(corners(moved(both, 'map', { tall: false, room: 424 }, 1))).toBe('rr');
  expect(corners(moved(both, 'map', { tall: false, room: 200 }, 1))).toBe('rl');
  expect(corners(moved([panel('map'), panel('robot', { open: false })], 'map', { tall: false, room: 200 }, 1))).toBe('rr');
  const [map, robot] = Object.values(arrange(moved(both, 'map', { tall: false, room: 424 }, 1), desk).panels);
  expect(map && robot && Math.abs(map.top - robot.top)).toBeGreaterThanOrEqual(120);
}); // prettier-ignore
test('of two in one corner the one whose size was changed last gets its height, and both stay whole', () => {
  for (const corner of ['l', 'r'] as const)
    for (const [name, other] of [['map', 'robot'], ['robot', 'map']] as const) {
      const at = (more: Partial<Kept>) => {
        const { panels } = arrange([panel(name, { corner, ...more }), panel(other, { corner, at: 1, sized: 1 })], desk);
        const [mine, its] = [panels[name], panels[other]];
        if (!mine || !its) throw new Error('both have room');
        expect(its.height).toBeGreaterThanOrEqual(88);
        expect(mine.top + mine.height + 8).toBeLessThanOrEqual(its.top);
        expect(its.top + its.height).toBeLessThanOrEqual(432);
        return mine.height;
      };
      expect(at({ size: 'l', sized: 2 })).toBeGreaterThan(at({}) + 40);
      expect(at({ h: 100, sized: 2 })).toBe(100);
    }
}); // prettier-ignore

test('upright the panel that was moved stays in sight', () => {
  const upright = { ...phone, width: 390, height: 700, tall: true, middle: [240] };
  const list = moved([panel('map'), panel('robot', { at: -1 })], 'robot', { tall: true, room: 224 }, 1);
  expect(Object.keys(arrange(list, upright).panels)).toEqual(['robot']);
  expect(list.map((p) => p.corner).join('')).toBe('rl');
});
test('a press on size gives another width, and one that would be as wide is passed over', () => {
  const sizes = (around: Around) => {
    let list = [panel('map')];
    return [1, 2, 3].map(() => {
      const at = arrange(list, around).panels.map;
      list = list.map((p) => ({ ...p, size: at ? nextSize(p, at.widths) : p.size }));
      return list[0]?.size;
    });
  };
  expect(sizes(desk)).toEqual(['l', 's', 'm']);
  // a narrow phone has room for two: medium and large are as wide
  expect(sizes({ ...phone, width: 390, height: 700, tall: true, middle: [400] })).toEqual(['s', 'm', 's']);
});
test('under a finger no panel is narrower than its three signs and a little of its name', () => {
  const tiny = panel('map', { w: 60, h: 60 });
  expect(arrange([tiny], phone).panels.map?.width).toBe(148);
  expect(arrange([tiny], desk).panels.map?.width).toBe(132);
});

type Box = readonly [number, number, number, number];
const cuts = (a: Box, b: Box) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3];
test('the distance stands whole beside its ring, under nothing, and an arrow stands for what is beyond the edge', () => {
  const grip = [110, 70, 150, 100] as const;
  for (let deg = 0; deg < 360; deg += 15)
    for (const far of [40, 90, 400]) {
      const at = [Math.cos((deg * Math.PI) / 180) * far, Math.sin((deg * Math.PI) / 180) * far] as const;
      const mark = nearMark(at, [150, 100], 12, 40, 1, [grip], []);
      const box = mark.plate?.box ?? ([0, 0, 1e3, 0] as const);
      expect(box[0] >= -150 && box[2] <= 150 && box[1] >= -100 && box[3] <= 100).toBe(true);
      expect(cuts(box, grip), `${deg} deg, ${far}`).toBe(false);
      const [x, y] = mark.ring;
      expect(cuts(box, [x - mark.r * 0.7, y - mark.r * 0.7, x + mark.r * 0.7, y + mark.r * 0.7]), `${deg} deg, ${far}`).toBe(false);
      if (far === 400) expect(mark.beyond).toBe(true);
      if (far === 40) expect(mark.beyond).toBe(false);
    }
}); // prettier-ignore

test('the distance keeps its place beside the ring while the mark trembles, and leaves it for what lies over it', () => {
  let was: [number, number] | undefined;
  const places = Array.from({ length: 60 }, (_, i) => {
    const mark = nearMark(
      [-55 + Math.sin(i * 5), -75 + Math.cos(i * 3)],
      [150, 110],
      14,
      44,
      1,
      [],
      [[60, -90, 90, -70]],
      was,
    );
    was = mark.plate && [mark.plate.at[0] - mark.ring[0], mark.plate.at[1] - mark.ring[1]];
    return was ?? [0, 0];
  });
  const [[a = 0, b = 0] = []] = places;
  for (const [x = 0, y = 0] of places) expect(Math.hypot(x - a, y - b)).toBeLessThan(1); // pixel
  const [x = 0, y = 0] = was ?? [];
  const over: [number, number, number, number] = [-55 + x - 20, -75 + y - 8, -55 + x + 20, -75 + y + 8];
  const mark = nearMark([-55, -75], [150, 110], 14, 44, 1, [over], [], was);
  expect(Math.hypot((mark.plate?.at[0] ?? 0) + 55 - x, (mark.plate?.at[1] ?? 0) + 75 - y)).toBeGreaterThan(10);
});
