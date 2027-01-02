// How the controls of Home are laid out in a window: how large the joysticks are, whether all four fit, and whether the
// row at the bottom has room for everything. Numbers only, so that a test can ask for every window.
export interface Room {
  /** the window, and what of its height is left under the strip and the line */
  w: number;
  h: number;
  room: number;
  finger: boolean;
  /** how much larger the text set in the browser is than as delivered */
  text?: number;
  /** the choice of this device: the arm's joysticks are wanted */
  arm: boolean;
}
export interface Deck {
  /** over: the controls lie over the picture. low: so they do on a phone held sideways. upright: it stands above them. */
  layout: 'over' | 'low' | 'upright';
  /** so narrow that photo and video stand behind the three dots */
  few: boolean;
  /** the small pair is there, too */
  four: boolean;
  ring: number;
  small: number;
}
/** Over each joystick stands its name. */
const NAME = 22;
const GAP = 8;
/** The panel of body or arm, which upright takes its height from the picture. */
const OPEN = 150;
/** The camera picture is this much wider than tall. */
const SHAPE = 1.6;

/**
 * How far the camera picture of Home goes up while the lines in it show where the jaws come down: it ends above whatever lies
 * over its middle, so the thing to take is in sight until the jaws have it. `sight`: what is left under the strip and the line.
 */
export function liftOf(
  sight: { left: number; top: number; width: number; height: number },
  over: { left: number; right: number; top: number }[],
): number {
  const high = Math.min(sight.height, sight.width / SHAPE);
  const middle = sight.left + sight.width / 2;
  const tops = over.filter((r) => r.left < middle + high * 0.3 && r.right > middle - high * 0.3).map((r) => r.top);
  const far = sight.top + (sight.height + high) / 2 - Math.min(...tops) + 6;
  return Math.max(0, Math.round(Math.min(far, sight.height / 2 - 16)));
}

export function deckOf({ w, h, room, finger, text = 1, arm }: Room): Deck {
  const upright = w <= h || w < 480; // a window enlarged four times, too: it scrolls
  const low = h <= 500;
  const [ring, small] = upright
    ? w >= 600
      ? [190, 120]
      : h <= 700
        ? [130, 84]
        : [150, 96]
    : w >= 900 && !low
      ? [160, 106]
      : low && w <= 720
        ? [120, 84]
        : [132, 88];
  const name = NAME * text;
  const few = w < 360;
  const both = name + ring + GAP + name + small + GAP;
  if (upright) {
    // the small pair gives way where the picture would lose more than three eighths of its height; a line of warning does
    // not count, so that the pair does not come and go while somebody drives
    const row = 3 * GAP + (finger ? 44 : 36);
    const stop = (h <= 700 ? 44 : 48) + GAP;
    const line = Math.min(44, Math.max(0, h - 48 * text - room));
    const picture = room + line - row - stop - both;
    const four = arm && picture >= Math.max(OPEN, (w / SHAPE) * 0.62);
    return { layout: 'upright', few, four, ring, small };
  }
  return { layout: low ? 'low' : 'over', few, four: arm && both <= room, ring, small };
}
