// The chimes of a fake robot. It reads notes as the real one does (settings/chimes.py), with fewer words when they are wrong.
import type { Chime, Chimes } from '../src/contract/http.ts';

const SITUATIONS: [name: string, title: string, longest: number, versions: string[]][] = [
  ['ready', 'The robot is ready', 3, ['C6:0.09 E6:0.09 G6:0.09 C7:0.27', 'G6:0.09 C7:0.09 E7:0.09 -:0.06 C7:0.09 E7:0.27']],
  ['sleep', 'It lies down to sleep', 2, ['E7:0.12 D7:0.12 C7:0.15 G6:0.21 -:0.03 C6:0.42', 'C7:0.12 G6:0.15 E6:0.21 C6:0.42']],
  ['about_to_move', 'It is about to move', 0.5, ['G6:0.09 G6:0.09 C7:0.18', 'C7:0.09 -:0.03 C7:0.09 -:0.03 E7:0.18']],
  ['battery_low', 'Battery is low', 3, ['Eb6:0.15 C6:0.24 -:0.24 Eb6:0.15 C6:0.24']],
  ['must_lie_down', 'It has to lie down now', 2, ['C7:0.21 G6:0.21 Eb6:0.21 C6:0.42', 'C7:0.12 A6:0.12 F#6:0.12 Eb6:0.12 C6:0.36']],
  ['something_wrong', 'Something is wrong', 3, ['F6:0.09 B6:0.09 F6:0.09 B6:0.09 F6:0.09 B6:0.18']],
]; // prettier-ignore
const HALF_TONES: Record<string, number> = { C: -9, D: -7, E: -5, F: -4, G: -2, A: 0, B: 2 };

export function readChime(chime: string, situation?: string): Chime {
  const longest = SITUATIONS.find(([name]) => name === situation)?.[2] ?? 3;
  const wrong = (problem: string) => ({ chime, notes: [], seconds: 0, problem });
  if (chime.trim() === 'off') return { chime, notes: [], seconds: 0 };
  const notes: Chime['notes'] = [];
  let at = 0;
  for (const word of chime.split(/\s+/).filter(Boolean)) {
    const [, letter, sign, octave, length] = /^(?:([A-G])([b#]?)(\d)|-):(0?\.\d+)$/.exec(word) ?? [];
    if (!length) return wrong(`This has "${word}", which is neither a note nor a rest.`);
    if (letter) {
      const steps = (HALF_TONES[letter] ?? 0) + (sign === '#' ? 1 : sign === 'b' ? -1 : 0) + 12 * (Number(octave) - 4);
      notes.push([at, Math.round(440 * 2 ** (steps / 12)), Number(length)]);
    }
    at += Number(length) + (letter ? 0.02 : 0);
  }
  const [begin = 0, , last = 0] = notes.at(-1) ?? [];
  if (!notes.length) return wrong('This has no note.');
  if (begin + last > longest)
    return wrong(`This lasts ${(begin + last).toFixed(2)} seconds, and ${longest} are the most here.`);
  return { chime, notes, seconds: begin + last };
}
export function chimes(now: Record<string, string>, next: Record<string, string>, sounds: boolean): Chimes {
  return {
    sounds,
    situations: SITUATIONS.map(([name, title, longest, [original = '']]) => ({
      name,
      title,
      longest,
      now: now[name] ?? original,
      next: readChime(next[name] ?? original),
      original,
    })),
    library: SITUATIONS.flatMap(([, title, , versions]) =>
      versions.map((text, i) => ({ title: `${title}, ${i + 1}`, chime: readChime(text) })),
    ),
  };
}
