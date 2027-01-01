// How the controls of Drive are laid out in a window: which groups are open, how large the joysticks are, and whether all
// four fit. Numbers only, so that a test can ask for every window.
export interface Room {
  /** the window, and what of it is left for the screen beside the menu and under the strip and the line */
  w: number;
  h: number;
  width: number;
  room: number;
  finger: boolean;
  /** how much larger the text set in the browser is than as delivered */
  text?: number;
  /** the keys are shown, not the joysticks */
  keys: boolean;
  /** the choice of this device: the arm's joysticks are wanted */
  arm: boolean;
}
export interface Deck {
  /** every group open; a group opens above the rows; the same, over the picture; the picture above the controls */
  layout: 'wide' | 'beside' | 'over' | 'upright';
  /** an open group takes the place of the rows */
  swaps: boolean;
  /** upright, beside the keys of walking: those of the body stay open */
  body: boolean;
  /** the small pair is there, too */
  four: boolean;
  ring: number;
  small: number;
}
/** Over each joystick stands its name. */
const NAME = 22;
const GAP = 8;
/** The camera picture is this much wider than tall. */
const SHAPE = 1.6;

export function deckOf({ w, h, width, room, finger, text = 1, keys, arm }: Room): Deck {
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
  const one = name + ring + GAP;
  const both = one + name + small + GAP;
  if (upright) {
    // the small pair gives way where the picture would lose more than three eighths of its height; a line of warning does
    // not count, so that the pair does not come and go while somebody drives
    const rows = 2 * GAP + text * (50 + (finger ? 44 : 32));
    const line = Math.min(44, Math.max(0, h - 48 * text - room));
    const picture = room + line - rows - both;
    return {
      layout: 'upright',
      swaps: true,
      body: keys && width >= 384,
      four: arm && picture >= Math.max(90, (w / SHAPE) * 0.62),
      ring,
      small,
    };
  }
  const four = arm && both <= room;
  if (keys && !low) return { layout: width >= 860 ? 'wide' : 'beside', swaps: false, body: false, four, ring, small };
  if (keys || room - (four ? both : one) < 190) return { layout: 'over', swaps: true, body: false, four, ring, small };
  return { layout: width >= 1040 ? 'wide' : 'beside', swaps: low, body: false, four, ring, small };
}
