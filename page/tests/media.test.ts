import { afterEach, expect, it, vi } from 'vitest';
import type { VideoState } from '../src/contract/http.ts';
import { Recorder } from '../src/robot/media.ts';

afterEach(() => vi.unstubAllGlobals());

it('takes what a button has just told before an older answer that comes late', async () => {
  let answer: (response: Response) => void = () => undefined;
  vi.stubGlobal('fetch', () => new Promise<Response>((done) => (answer = done)));
  const recorder = new Recorder();
  const asked = recorder.ask();
  const video = { name: 'video-000001-no-date.webm', seconds: 0, longest: 60, waiting: false };
  recorder.tell({ video } satisfies VideoState);
  answer(Response.json({}));
  await asked;
  expect(recorder.state?.video).toEqual(video);
});
