// Tabs: parts of one screen, of which one shows.
import type { ReactNode } from 'react';
import './tabs.css';

interface Tab<T> {
  value: T;
  text: string;
  /** beside the name: how many, or that something waits */
  mark?: ReactNode;
}
export function Tabs<T extends string>(props: {
  label: string;
  list: readonly Tab<T>[];
  now: T;
  choose: (value: T) => void;
  /** the names stand in the place of the screen's title */
  title?: boolean;
}) {
  return (
    <div className={`tabs ${props.title ? 'title' : ''}`} role="tablist" aria-label={props.label}>
      {props.list.map(({ value, text, mark }) => (
        <button
          type="button"
          key={value}
          role="tab"
          aria-selected={props.now === value}
          onClick={() => props.choose(value)}
        >
          {text}
          {mark !== undefined && <i>{mark}</i>}
        </button>
      ))}
    </div>
  );
}
