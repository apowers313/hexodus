// A password that is typed: its label above, Show at the end of the field, and what is wrong with it under it.
import { type ComponentProps, useId, useState } from 'react';
import { Mistake } from './form.tsx';

/** What a password of the robot needs (web/access.py). */
export const SHORTEST = 15;
export const lengthOf = (password: string) => Array.from(password).length;
export const tooShort = (password: string) =>
  lengthOf(password) < SHORTEST ? `Use at least ${SHORTEST} characters` : '';

interface Props {
  label: string;
  value: string;
  set: (value: string) => void;
  wrong?: string;
  /** a new password of the robot: how long it must be, and how long it is */
  counts?: boolean;
  /** it is read while it is typed, until Hide */
  open?: boolean;
  /** offers one, and shows it */
  suggest?: () => string;
}
export function PasswordField(props: Props & Omit<ComponentProps<'input'>, keyof Props>) {
  const { label, value, set, wrong, counts, open = false, suggest, ...input } = props;
  const id = useId();
  const [show, setShow] = useState(open);
  return (
    <div className="secret">
      <label htmlFor={id}>{label}</label>
      <span className="field">
        <input
          id={id}
          autoCapitalize="none"
          spellCheck={false}
          {...input}
          type={show ? 'text' : 'password'}
          value={value}
          aria-invalid={wrong !== undefined && wrong !== ''}
          aria-describedby={`${id}-rule`}
          onChange={(e) => set(e.target.value)}
        />
        <button type="button" onClick={() => setShow(!show)}>
          {show ? 'Hide' : 'Show'}
        </button>
      </span>
      {suggest && (
        <span>
          <button
            type="button"
            className="linkb"
            onClick={() => {
              set(suggest());
              setShow(true);
            }}
          >
            Suggest one
          </button>
        </span>
      )}
      {counts && (
        <small id={`${id}-rule`}>
          <span>At least {SHORTEST} characters</span>
          <span>
            {lengthOf(value)} / {SHORTEST}
          </span>
        </small>
      )}
      <Mistake>{wrong}</Mistake>
    </div>
  );
}
