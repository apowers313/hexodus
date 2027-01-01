// A temperature in the color of how near its part is to its own limit (robot/heat.ts): in a table the cell is filled,
// everywhere else a small square stands before the number. The number is always there: color alone never warns.
import type { ReactNode } from 'react';
import { heatOf } from '../robot/heat.ts';
import './temp.css';

/** The highest temperature of a leg's servo, for a caller that names none. */
const LIMIT = 80;
/** Where the computer switches itself off, when it does not say so itself. */
export const COMPUTER_LIMIT = 102;

/** What the two limits of a servo are called, wherever they stand: at the first the robot starts no walk, whichever servo it is. */
export const LIMITS = ['Walking stops', 'Max'] as const;

export const colorOf = (heat: number, limit = LIMIT) => `rgb(${heatOf(heat, limit).join(' ')})`;
/** Black or white, whichever is read better on that color. */
export function inkOf(heat: number, limit = LIMIT): '#000' | '#fff' {
  const [r, g, b] = heatOf(heat, limit).map((v) => (v <= 10 ? v / 3294.6 : ((v / 255 + 0.055) / 1.055) ** 2.4)) as [number, number, number]; // prettier-ignore
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.179 ? '#000' : '#fff';
}

interface One {
  heat: number;
  /** the highest temperature of this part */
  limit?: number;
}
export const Temp = ({ heat, limit }: One) => (
  <span className="temp">
    <i style={{ background: colorOf(heat, limit) }} />
    {Math.round(heat)} C
  </span>
);
/** A cell of a table, with the bare number: the unit stands in the head. `children`: what stands there in its place, as a button. */
export const TempCell = ({ heat, limit, children }: { heat: number | undefined; limit?: number; children?: ReactNode }) =>
  heat === undefined ? (
    <td className="tc none">{children ?? '?'}</td>
  ) : (
    <td className="tc" style={{ background: colorOf(heat, limit), color: inkOf(heat, limit) }}>
      {children ?? Math.round(heat)}
    </td>
  ); // prettier-ignore
/** A sentence, with the square before every temperature in it. */
export const temps = (text: string, limit?: number): ReactNode => (
  <span>
    {text
      .split(/(-?\d+ C\b)/)
      .map((part, i) => (i % 2 ? <Temp key={i} heat={parseFloat(part)} limit={limit} /> : part))}
  </span>
);

const QUARTERS = [0, 1, 2, 3, 4].map((k) => k / 4);
/** The scale of one kind of part, from half of its highest temperature to it. Its two marks carry their names. */
export function TempScale({
  of,
  limits: [first, most],
  names = LIMITS,
  at: now,
}: {
  of: string;
  limits: readonly [first: number | undefined, most: number];
  /** what happens at the first limit and at the highest temperature */
  names?: readonly [string, string];
  /** a ring stands there; without it the kind of part is named */
  at?: number;
}) {
  const place = (heat: number) => 100 * Math.max(0, Math.min(1, (2 * heat) / most - 1));
  const at = place(first ?? most);
  return (
    <div className="tempscale" role="img" aria-label={`${of}: blue is ${most / 2} C or colder, red is ${most} C`}>
      {now === undefined && <b>{of}</b>}
      <div style={{ background: `linear-gradient(to right, ${QUARTERS.map((k) => colorOf((most / 2) * (1 + k), most)).join(', ')})` }}>
        <i style={{ left: `${at}%` }} />
        <i style={{ left: '100%' }} />
        {now !== undefined && <em style={{ left: `${place(now)}%` }} />}
      </div>
      <p style={{ gridTemplateColumns: `minmax(max-content, ${at}%) minmax(max-content, 1fr)` }}>
        {first !== undefined && <span>{`${names[0]} ${Math.round(first)}`}</span>}
        <span>{`${names[1]} ${Math.round(most)} C`}</span>
      </p>
    </div>
  ); // prettier-ignore
}
/** A line over time that has at each height the color of its temperature. `y`: how high that is drawn. */
export const TempLine = ({ id, d, y, limit = LIMIT }: { id: string; d: string; y: (heat: number) => number; limit?: number }) => (
  <>
    <linearGradient id={id} gradientUnits="userSpaceOnUse" x1="0" x2="0" y1={y(limit / 2)} y2={y(limit)}>
      {QUARTERS.map((k) => (
        <stop key={k} offset={k} stopColor={colorOf((limit / 2) * (1 + k), limit)} />
      ))}
    </linearGradient>
    <path className="templine" d={d} stroke={`url(#${id})`} />
  </>
); // prettier-ignore
