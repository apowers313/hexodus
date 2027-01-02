import { expect, it, vi } from 'vitest';
import { endedText, lengthText, Recorder, whenText } from '../src/robot/media.ts';

it('says how long a video is', () => {
  expect([0.4, 12, 59.7, 92.4, 3725].map(lengthText)).toEqual([
    '0 s',
    '12 s',
    '1 min 00 s',
    '1 min 32 s',
    '1 h 02 min',
  ]);
});
it('says when something was taken: the time alone today, the year only when it was another one', () => {
  vi.useFakeTimers({ now: new Date(2026, 11, 31, 20, 0) });
  const at = (...when: [number, number, number, number, number]) => whenText(new Date(...when).toISOString());
  expect(at(2026, 11, 31, 18, 40)).toBe('18:40');
  expect(at(2026, 11, 30, 0, 5)).toBe('Dec 30, 00:05');
  expect(at(2025, 11, 31, 18, 40)).toBe('Dec 31, 2025, 18:40');
  expect(whenText(undefined)).toBe('No date');
  vi.useRealTimers();
});
it('says what is being recorded: everything before a video', () => {
  const recorder = new Recorder();
  expect(recorder.now()).toBeUndefined();
  recorder.tell({ video: { name: 'video-000001-no-date.webm', seconds: 60, longest: 60, waiting: false } });
  expect(recorder.now()).toEqual({ what: 'video', seconds: 60 });
  const name = 'recording-000002-no-date.mcap';
  recorder.tellAll({
    recording: { name, seconds: 1800, longest: 1800, bytes: 1, pictures: 1, missed: 0, waiting: false },
  });
  expect(recorder.now()).toEqual({ what: 'everything', seconds: 1800 });
  expect(endedText({ last: { name, why: 'no_space' } })).toBe('The last recording ended: storage almost full.');
});
