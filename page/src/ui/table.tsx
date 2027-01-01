// How values are laid out: what is compared stands in a table, facts about one thing are labels with one value each, and a
// result is a sign and a word. docs/page-design.md says when which.
import type { ReactNode } from 'react';
import type { Sign as SignName } from '../robot/words.ts';
import { Sign } from './signs.tsx';
import './table.css';

/** A value that is missing is a dash in its place, never a gap. */
const orDash = (value: ReactNode) =>
  value === undefined || value === null || value === false || value === '' ? '-' : value;

export interface Column<Row> {
  /** with the unit in brackets, which then stands in no cell: "Rate (Hz)" */
  head: string;
  of: (row: Row) => ReactNode;
  /** numbers and their head stand at the right */
  number?: boolean;
}
interface TableProps<Row> {
  label: string;
  /** the first one names the row */
  columns: Column<Row>[];
  /** rows of one kind; a text is the name of the group under it */
  rows: readonly (Row | string)[];
  keyOf: (row: Row) => string;
  /** the whole row is pressed */
  pick?: (row: Row) => void;
  /** cannot be pressed, and a cell of it says why */
  dim?: (row: Row) => boolean;
  /** the key of the row that was pressed */
  chosen?: string;
}
export function Table<Row extends object>({ label, columns, rows, keyOf, pick: press, dim, chosen }: TableProps<Row>) {
  return (
    <div className="tbl">
      <table className="t" aria-label={label}>
        <thead>
          <tr>
            {columns.map(({ head, number }) => (
              <th key={head} scope="col" className={number ? 'n' : undefined}>
                {head}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => {
            if (typeof row === 'string')
              return (
                <tr key={row} className="grp">
                  <th colSpan={columns.length} scope="colgroup">
                    {row}
                  </th>
                </tr>
              );
            const key = keyOf(row);
            const dimmed = dim?.(row) === true;
            const pick = dimmed ? undefined : press;
            return (
              <tr
                key={key}
                className={dimmed ? 'dim' : pick && 'press'}
                aria-current={pick && key === chosen ? 'true' : undefined}
                onClick={pick && (() => pick(row))}
              >
                {columns.map(({ head, of, number }, i) => {
                  const value = orDash(of(row));
                  const side = number ? 'n' : undefined;
                  if (i) return <td key={head} className={side}>{value}</td>; // prettier-ignore
                  // the button is for the keyboard and a screen reader: its click goes to the row
                  return (
                    <th key={head} scope="row" className={side}>
                      {pick ? <button type="button">{value}</button> : value}
                    </th>
                  );
                })}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Facts about one thing: each a label and one value. */
export const Facts = ({ list }: { list: readonly (readonly [label: string, value: ReactNode])[] }) => (
  <dl className="kv">
    {list.map(([label, value]) => (
      <div key={label}>
        <dt>{label}</dt>
        <dd>{orDash(value)}</dd>
      </div>
    ))}
  </dl>
);

const RESULTS = {
  OK: ['', 'check'],
  Passed: ['', 'check'],
  Warning: ['warn', 'warning'],
  Failed: ['fail', 'cross'],
  'In progress': ['', 'spin'],
  'Not checked': ['dim', 'minus'],
} as const satisfies Record<string, [look: string, sign: SignName]>;
/** Reads the same in black and white. */
export const Result = ({ word }: { word: keyof typeof RESULTS }) => (
  <span className={`res ${RESULTS[word][0]}`}>
    <Sign name={RESULTS[word][1]} />
    {word}
  </span>
);

/** What is dangerous stands at the far end of its row, 24 or more from what is pressed every day. */
export const FarEnd = ({ children }: { children: ReactNode }) => <span className="far">{children}</span>;

/** When it was: "14:05", or with its day. */
export const timeText = (at: number) => {
  const day = new Date(at);
  const today = new Date().toDateString() === day.toDateString();
  const time = day.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', hour12: false });
  return today ? time : `${day.toLocaleDateString([], { weekday: 'long' })} ${time}`;
};
