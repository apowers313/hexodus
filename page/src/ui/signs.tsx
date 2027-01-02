import type { Sign as Name } from '../robot/words.ts';

const PATHS: Record<Name, React.ReactNode> = {
  spin: <path d="M8 1.8a6.2 6.2 0 1 1-6.2 6.2" fill="none" stroke="currentColor" strokeWidth="2.4" />,
  offline: (
    <>
      <path d="M2 11v3M6 8v6M10 9v5M14 13v1M10 5v1M14 2v7" stroke="currentColor" strokeWidth="2.4" opacity=".55" />
      <path d="M1.5 1.5l13 13" stroke="currentColor" strokeWidth="2" />
    </>
  ),
  device: (
    <>
      <rect x="1.4" y="2.4" width="13.2" height="8.6" rx="1.2" fill="none" stroke="currentColor" strokeWidth="1.7" />
      <path d="M8 11v2.6M4.6 13.9h6.8" stroke="currentColor" strokeWidth="1.7" />
    </>
  ),
  check: <path d="M2.5 8.5l3.6 3.7L13.5 4" fill="none" stroke="currentColor" strokeWidth="2.2" />,
  cross: <path d="M3.5 3.5l9 9M12.5 3.5l-9 9" stroke="currentColor" strokeWidth="2.4" />,
  minus: <path d="M3 8h10" stroke="currentColor" strokeWidth="2.2" />,
  plus: <path d="M3 8h10M8 3v10" stroke="currentColor" strokeWidth="2.2" />,
  info: (
    <path
      d="M8 1.3a6.7 6.7 0 1 0 0 13.4A6.700 6.700 0 0 0 8 1.300zM7.200 4.500h1.600v1.700H7.200zm0 2.800h1.600v4.200H7.200z"
      fill="currentColor"
      fillRule="evenodd"
    />
  ),
  size: <path d="M2 2h12v12H2zM3.500 3.500v9h9v-9zM4.700 7.300h4v4h-4z" fill="currentColor" fillRule="evenodd" />,
  aside: <path d="M1.300 7H8V4l4.700 4L8 12V9H1.300zM13.700 2.700h1.600v10.600h-1.600z" fill="currentColor" />,
  download: <path d="M7 1.500h2v6.300h2.800L8 12 4.200 7.800H7zM2.500 13h11v1.800h-11z" fill="currentColor" />,
  camera: (
    <path
      d="M5.5 2.500h5l1 1.800H14a1 1 0 0 1 1 1V13a1 1 0 0 1-1 1H2a1 1 0 0 1-1-1V5.300a1 1 0 0 1 1-1h2.500zM8 6a3 3 0 1 0 0 6 3 3 0 0 0 0-6z"
      fill="currentColor"
      fillRule="evenodd"
    />
  ),
  video: <path d="M1.500 4h8.500v3l4.500-2.500v7L10 9v3H1.500z" fill="currentColor" />,
  ring: <circle cx="8" cy="8" r="5" fill="none" stroke="currentColor" strokeWidth="2.4" />,
  dot: <circle cx="8" cy="8" r="5.6" fill="currentColor" />,
  square: <path d="M3 3h10v10H3z" fill="currentColor" />,
  arrow: <path d="M4 2.5 L13.5 8 L4 13.5 Z" fill="currentColor" />,
  octagon: <path d="M5.3 1.5h5.4l3.8 3.8v5.4l-3.8 3.8H5.3l-3.8-3.8V5.3z" fill="currentColor" />,
  warning: (
    <>
      <path d="M8 1 L15.4 14.5 H.6 Z" fill="currentColor" />
      <path d="M8 5.6v4.2M8 11.3v1.7" stroke="var(--on-mark,#fff)" strokeWidth="1.8" />
    </>
  ),
  caution: <path d="M8 1.6 L14.4 8 L8 14.4 L1.6 8 Z" fill="none" stroke="currentColor" strokeWidth="2.2" />,
  assistant: <path d="M8 1 L10 6 L15 8 L10 10 L8 15 L6 10 L1 8 L6 6 Z" fill="currentColor" />,
  link: <path d="M2 11v3M6 8v6M10 5v9M14 2v12" stroke="currentColor" strokeWidth="2.4" />,
  battery: (
    <>
      <rect x="1" y="4.5" width="12" height="7.5" rx="1.2" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <path d="M14.6 7v2.6" stroke="currentColor" strokeWidth="1.8" />
      <rect x="3" y="6.5" width="6" height="3.5" fill="currentColor" />
    </>
  ),
  clock: (
    <>
      <circle cx="8" cy="8" r="6.2" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <path d="M8 4.4V8l2.6 1.8" fill="none" stroke="currentColor" strokeWidth="1.6" />
    </>
  ),
  question: (
    <>
      <path d="M5 5.6a3 3 0 1 1 4.6 2.5C8.5 8.8 8 9.3 8 10.4" fill="none" stroke="currentColor" strokeWidth="1.9" />
      <path d="M8 12.2v2" stroke="currentColor" strokeWidth="2" />
    </>
  ),
  plug: (
    <>
      <path
        d="M5.5 1.5v4M10.5 1.5v4M3.5 5.5h9v2.5a4.5 4.5 0 0 1-9 0zM8 12.5v3"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.7"
      />
      <path d="M1.5 14.5l13-13" stroke="currentColor" strokeWidth="1.7" />
    </>
  ),
};
export const Sign = ({ name }: { name: Name }) => (
  <svg className={`sign s-${name}`} viewBox="0 0 16 16" aria-hidden="true">
    {PATHS[name]}
  </svg>
);

const UP = <path d="M12 3L21 13H15.5V21H8.5V13H3Z" fill="currentColor" />;
const ROUND = (
  <>
    <path d="M6.2 8.2A7.6 7.6 0 1 1 4.6 14.5" fill="none" stroke="currentColor" strokeWidth="2.8" />
    <path d="M3 2.5V11H11.5Z" fill="currentColor" />
  </>
);
const HAND = <path className="thin" d="M3 12h7M10 12l4-5h7M10 12l4 5h7" />;
const BAR = <rect x="3" y="15" width="18" height="6" rx="1.5" fill="currentColor" />;
const PLATE = <rect x="2" y="10" width="20" height="5" rx="1.5" fill="currentColor" />;
const line = (d: string) => <path className="thin" d={d} />;
const turned = (sign: React.ReactNode, transform: string) => <g transform={transform}>{sign}</g>;
const MIRROR = 'matrix(-1 0 0 1 24 0)';
const RISE = 'M12 1L18 8H14V13H10V8H6Z';
/** What each control does, drawn as people see it: the hand and the body from the side. */
const ACT: Record<string, React.ReactNode> = {
  'walk-forward': UP,
  'walk-back': turned(UP, 'rotate(180 12 12)'),
  'walk-left': turned(UP, 'rotate(-90 12 12)'),
  'walk-right': turned(UP, 'rotate(90 12 12)'),
  'walk-turn-left': ROUND,
  'walk-turn-right': turned(ROUND, MIRROR),
  'body-up': <>{BAR}<path d={RISE} fill="currentColor" /></>,
  'body-down': turned(<>{BAR}<path d={RISE} fill="currentColor" /></>, 'rotate(180 12 12)'),
  'body-forward': <>{turned(PLATE, 'rotate(22 12 12)')}{line('M19 3v5M16.5 6L19 8.5 21.5 6')}</>,
  'body-back': <>{turned(PLATE, 'rotate(-22 12 12)')}{line('M5 3v5M2.5 6L5 8.5 7.5 6')}</>,
  'body-left': turned(PLATE, 'rotate(-22 12 12)'),
  'body-right': turned(PLATE, 'rotate(22 12 12)'),
  'arm-out': line('M3 12h16M13 6l6 6-6 6'),
  'arm-in': line('M21 12H5M11 6l-6 6 6 6'),
  'arm-up': line('M12 21V5M6 11l6-6 6 6'),
  'arm-down': line('M12 3v16M6 13l6 6 6-6'),
  'arm-left': ROUND,
  'arm-right': turned(ROUND, MIRROR),
  'arm-tilt-up': turned(HAND, 'rotate(-35 6 12)'),
  'arm-tilt-down': turned(HAND, 'rotate(35 6 12)'),
  'arm-roll-left': line('M4 15a8 8 0 0 1 16 0M4 15l-2-4M4 15l4-2'),
  'grip-open': line('M12 22v-5M12 17l-8-4V4M12 17l8-4V4'),
  'grip-close': line('M12 22v-5M12 17l-5-4 3-4V3M12 17l5-4-3-4V3'),
  'arm-roll-right': turned(line('M4 15a8 8 0 0 1 16 0M4 15l-2-4M4 15l4-2'), MIRROR),
  'grip:1': line('M12 21v-5M12 16L4 10l3-7M12 16l8-6-3-7'),
  'grip:-1': line('M12 21v-5M12 16L7 10l4-7M12 16l5-6-4-7'),
}; // prettier-ignore
const legs = (d: string) => <path d={d} fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinejoin="round" strokeLinecap="round" />; // prettier-ignore
/** What stands in the row at the bottom of Home beside the signs of photo and video. */
const TOOL = {
  lying: <><rect x="6" y="14" width="12" height="5" rx="1.5" fill="currentColor" />{legs('M6 16.5L3.500 11.500L1.500 19M18 16.500l2.500-5l2 7.500')}</>,
  standing: <><rect x="6" y="5" width="12" height="5" rx="1.5" fill="currentColor" />{legs('M6 7.500L2.500 11v9M18 7.500l3.500 3.500v9')}</>,
  body: <><rect x="3" y="9.500" width="18" height="5" rx="1.5" fill="currentColor" />{legs('M12 6V2.500M9.500 4.500L12 2l2.500 2.500M12 18v3.500M9.500 19.500L12 22l2.500-2.500')}</>,
  arm: <><path d="M2 18.500h9V22H2z" fill="currentColor" />{legs('M6.500 18V11L13.500 7M20.500 2.500L15.500 2.500L13.500 7L17.500 10.500L21.500 8.500')}</>,
  pick: <path d="M10 1h4v6h4.500L12 13.500 5.500 7H10zM8.500 15h7v5h-7zM1 21h22v2.400H1z" fill="currentColor" />,
  more: <path d="M3 9.500h5v5H3zM9.500 9.500h5v5h-5zM16 9.500h5v5h-5z" fill="currentColor" />,
}; // prettier-ignore
export const ToolSign = ({ name }: { name: keyof typeof TOOL }) => (
  <svg className="toolsign" viewBox="0 0 24 24" aria-hidden="true">
    {TOOL[name]}
  </svg>
);
/** The gripper has one sign, and one pair of keys, whichever control moves it. */
export const signOf = (id: string) => id.replace(/^joint:.*:(-?)1$/, (_, less) => (less ? 'grip-close' : 'grip-open'));
export const ActSign = ({ id }: { id: string }) => (
  <svg className="mvs" viewBox="0 0 24 24" aria-hidden="true">
    {ACT[signOf(id)]}
  </svg>
);
