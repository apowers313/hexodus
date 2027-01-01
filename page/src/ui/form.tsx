// A form: names in one column and each control directly after its name. A choice acts at once, a typed value has a button.
import { type ComponentProps, type ReactNode, type SubmitEvent, useId, useState } from 'react';
import { useApp } from './app.ts';
import { said } from './asked.ts';
import { Button, Switch } from './buttons.tsx';
import { Sign } from './signs.tsx';
import './form.css';

/** A frame with its title. `wide`: for a table with many columns. */
export const Box = ({ title, wide, children }: { title: string; wide?: boolean; children: ReactNode }) => (
  <section className={`box ${wide ? 'wide' : ''}`} aria-label={title}>
    <h2>{title}</h2>
    {children}
  </section>
);
export const Rows = ({ children }: { children: ReactNode }) => <div className="fr">{children}</div>;
export const Row = ({ name, hint, children }: { name: string; hint?: ReactNode; children: ReactNode }) => (
  <div>
    <span>{name}</span>
    {children}
    {hint && <small>{hint}</small>}
  </div>
);
/** The whole row turns it. */
export const SwitchRow = (props: ComponentProps<typeof Switch>) => (
  <div>
    <Switch {...props} />
  </div>
);
/** An error stands at its field, and says what to do. */
export const Mistake = ({ id, children }: { id?: string; children: ReactNode }) =>
  children ? (
    <span className="err" role="alert" id={id}>
      <Sign name="warning" /> {children}
    </span>
  ) : null;

interface Typed {
  name: string;
  value: string;
  unit?: string;
  hint?: ReactNode;
  /** what is wrong with it; empty when nothing is */
  check: (text: string) => string;
  save: (text: string) => Promise<unknown>;
  button?: string;
  done?: string;
}
/** A value that is typed, with the button that stores it. */
export function TypedRow(props: Typed & Omit<ComponentProps<'input'>, keyof Typed>) {
  const { name, value, unit, hint, check, save, button = 'Save', done = 'Saved', ...input } = props;
  const { live } = useApp();
  const id = useId();
  const [text, setText] = useState<string>();
  const [wrong, setWrong] = useState('');
  const send = (e: SubmitEvent) => {
    e.preventDefault();
    const now = (text ?? value).trim();
    const mistake = check(now);
    setWrong(mistake);
    if (mistake) return;
    save(now).then(
      () => {
        setText(undefined);
        live.note(done);
      },
      (error: unknown) => setWrong(said(error)),
    );
  };
  return (
    <form onSubmit={send} noValidate>
      <label htmlFor={id}>{name}</label>
      <span>
        <input
          id={id}
          {...input}
          value={text ?? value}
          aria-invalid={wrong !== ''}
          aria-describedby={`${id}-hint`}
          onChange={(e) => setText(e.target.value)}
        />
        {unit} <Button submit>{button}</Button>
      </span>
      <small id={`${id}-hint`}>{hint}</small>
      <Mistake>{wrong}</Mistake>
    </form>
  );
}
