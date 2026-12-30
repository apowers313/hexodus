import type { Sign as Name } from '../robot/words.ts';
import type { Walk } from '../robot/moves.ts';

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
  ring: <circle cx="8" cy="8" r="5" fill="none" stroke="currentColor" strokeWidth="2.4" />,
  dot: <circle cx="8" cy="8" r="5.6" fill="currentColor" />,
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
const TURNED: Record<Walk, string> = {
  forward: '',
  right: 'rotate(90 12 12)',
  back: 'rotate(180 12 12)',
  left: 'rotate(-90 12 12)',
  'turn-left': '',
  'turn-right': 'matrix(-1 0 0 1 24 0)',
};
export const MoveSign = ({ way }: { way: Walk }) => (
  <svg className="mvs" viewBox="0 0 24 24" aria-hidden="true">
    <g transform={TURNED[way] || undefined}>{way.startsWith('turn') ? ROUND : UP}</g>
  </svg>
);
