// One scale for every temperature: a color is the same number of degrees wherever it shows, on a servo or in the computer.
// Limits differ from part to part. They are marks on the scale and signs on the part, never the color.
import type { ReactNode } from 'react';
import './temp.css';

type Rgb = readonly [number, number, number];
/** Evenly from the coldest, 20 C, to the hottest, 80 C, where a servo of a leg makes the robot lie down. */
const COLORS: readonly Rgb[] = [
  [44, 95, 168],
  [138, 180, 214],
  [232, 232, 228],
  [238, 160, 128],
  [201, 32, 31],
];
const [COLD, HOT] = [20, 80];
const STEP = (HOT - COLD) / (COLORS.length - 1);
const STOPS = COLORS.map((color, i) => ({ heat: COLD + i * STEP, color: `rgb(${color.join(' ')})` }));

function rgbOf(heat: number): Rgb {
  const at = (Math.min(HOT, Math.max(COLD, heat)) - COLD) / STEP;
  const k = Math.min(COLORS.length - 2, Math.floor(at));
  const [from = [0, 0, 0], to = [0, 0, 0]] = [COLORS[k], COLORS[k + 1]];
  const mix = (i: 0 | 1 | 2) => Math.round(from[i] + (at - k) * (to[i] - from[i]));
  return [mix(0), mix(1), mix(2)];
}
export const colorOf = (heat: number) => `rgb(${rgbOf(heat).join(' ')})`;
/** Black or white, whichever is read better on that color. */
export function inkOf(heat: number): '#000' | '#fff' {
  const [r, g, b] = rgbOf(heat).map((v) => (v <= 10 ? v / 3294.6 : ((v / 255 + 0.055) / 1.055) ** 2.4)) as [number, number, number]; // prettier-ignore
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.18 ? '#000' : '#fff';
}

/** A temperature on its patch. */
export const Temp = ({ heat }: { heat: number }) => (
  <span className="temp" style={{ background: colorOf(heat), color: inkOf(heat) }}>
    {Math.round(heat)} C
  </span>
);
/** A sentence, with every temperature in it on its patch. */
export const temps = (text: string): ReactNode =>
  text.split(/(-?\d+ C\b)/).map((part, i) => (i % 2 ? <Temp key={i} heat={parseFloat(part)} /> : part));

export const TempScale = ({ marks }: { marks: number[] }) => (
  <div className="tempscale" role="img" aria-label={`Blue is ${COLD} C or colder, red is ${HOT} C or hotter`}>
    <div style={{ background: `linear-gradient(to right, ${STOPS.map(({ color }) => color).join(', ')})` }}>
      {marks.map((heat) => (
        <i key={heat} style={{ left: `${(100 * (heat - COLD)) / (HOT - COLD)}%` }} />
      ))}
    </div>
    <p>
      {STOPS.map(({ heat }) => (
        <Temp key={heat} heat={heat} />
      ))}
    </p>
  </div>
);
/** A line over time that has at each height the color of its temperature. `y`: how high that is drawn. */
export const TempLine = ({ id, d, y }: { id: string; d: string; y: (heat: number) => number }) => (
  <>
    <linearGradient id={id} gradientUnits="userSpaceOnUse" x1="0" x2="0" y1={y(COLD)} y2={y(HOT)}>
      {STOPS.map(({ heat, color }, i) => (
        <stop key={heat} offset={i / (STOPS.length - 1)} stopColor={color} />
      ))}
    </linearGradient>
    <path className="templine edge" d={d} />
    <path className="templine" d={d} stroke={`url(#${id})`} />
  </>
);
/** The label of a line in a drawing, on its patch. */
export const TempLabel = ({ heat, x, y, unit = '' }: { heat: number; x: number; y: number; unit?: string }) => (
  <g className="templabel">
    <rect x={x} y={y - 7.5} width={unit ? 34 : 24} height={15} rx={3} fill={colorOf(heat)} />
    <text x={x + (unit ? 17 : 12)} y={y + 4.5} textAnchor="middle" style={{ fill: inkOf(heat) }}>
      {heat}
      {unit}
    </text>
  </g>
);
