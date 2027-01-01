// The line to a fake robot on a clock that the test turns.
import { vi } from 'vitest';
import { Line as AnyLine } from '../fake/line.ts';

export const ROSPIDER = new URL('../../robots/rospider/', import.meta.url);
export const SMALL = new URL('../../tests/robots/small/', import.meta.url);

export class Line extends AnyLine {
  constructor(folder = ROSPIDER, outside: ConstructorParameters<typeof AnyLine>[1] = {}) {
    super(folder, outside);
  }
}
/** That time, and what somebody does later in it. */
export const now = () => Date.now();
export const later = (ms: number, run: () => void) => void setTimeout(run, ms);
/** Time goes on, with everything that is due in it. */
export const pass = (ms: number) => vi.advanceTimersByTimeAsync(ms);
