// Pictures, videos and recordings on the robot, and what is being recorded now.
import type { MediaFile, RecordingState, VideoState } from '../contract/http.ts';
import { api, Refused } from './api.ts';

export interface Recorded extends VideoState {
  /** performance.now() when it was told */
  at: number;
}
/** Asked for as long as somebody is signed in, so that every screen can say that something is being recorded. */
export class Recorder {
  state: Recorded | undefined;
  /** the recording of everything */
  all: (RecordingState & { at: number }) | undefined;
  tellAll(state: RecordingState | undefined) {
    this.all = state && { ...state, at: performance.now() };
  }
  tell(state: VideoState | undefined) {
    this.state = state && { ...state, at: performance.now() };
  }
  ask() {
    const before = this.state;
    const tell = (state: VideoState | undefined) => {
      if (this.state === before) this.tell(state); // else a button has told something newer meanwhile
    };
    // Without an answer of the robot the video goes on, as far as anybody knows.
    const video = api.video().then(tell, (e: unknown) => {
      if (!(e instanceof Refused && e.code === 'no_answer')) tell(undefined);
    });
    const { all } = this;
    const tellAll = (state: RecordingState | undefined) => {
      if (this.all === all) this.tellAll(state);
    };
    const everything = api.recording().then(tellAll, (e: unknown) => {
      if (!(e instanceof Refused && e.code === 'no_answer')) tellAll(undefined);
    });
    return Promise.all([video, everything]);
  }
  /** What is being recorded now, and for how long; a recording of everything holds what a video does, and more. */
  now(): { what: 'everything' | 'video'; seconds: number } | undefined {
    const { recording, at = 0 } = this.all ?? {};
    if (!recording) {
      const seconds = this.seconds();
      return seconds === undefined ? undefined : { what: 'video', seconds };
    }
    const passed = recording.seconds + (performance.now() - at) / 1000;
    return { what: 'everything', seconds: Math.min(recording.longest, passed) };
  }
  /** Seconds that the video is long now; undefined: none is being recorded. */
  seconds(): number | undefined {
    const { video, at = 0 } = this.state ?? {};
    return video && Math.min(video.longest, video.seconds + (performance.now() - at) / 1000);
  }
}

/** 9.4 -> "0:09", 3725 -> "1:02:05" */
export function clock(seconds: number): string {
  const s = Math.floor(seconds);
  const two = (n: number) => String(n).padStart(2, '0');
  const minutes = Math.floor(s / 60);
  return minutes < 60 ? `${minutes}:${two(s % 60)}` : `${Math.floor(minutes / 60)}:${two(minutes % 60)}:${two(s % 60)}`;
}

/** "12 s", "1 min 32 s", "1 h 02 min" */
export function lengthText(seconds: number): string {
  const s = Math.round(seconds);
  const two = (n: number) => String(n).padStart(2, '0');
  const minutes = Math.floor(s / 60);
  if (!minutes) return `${s} s`;
  return minutes < 60 ? `${minutes} min ${two(s % 60)} s` : `${Math.floor(minutes / 60)} h ${two(minutes % 60)} min`;
}

/** "18:40" today, else "Dec 31, 18:40", with the year when it was another one */
export function whenText(time: string | number | undefined): string {
  if (!time) return 'No date';
  const day = new Date(time);
  const now = new Date();
  const hour = day.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  if (now.toDateString() === day.toDateString()) return hour;
  const year = now.getFullYear() === day.getFullYear() ? undefined : 'numeric';
  return `${day.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year })}, ${hour}`;
}
export const fileUrl = (name: string) => `/api/v1/media/${name}`;
export const coverUrl = (name: string) => `/api/v1/media/${name}/cover`;

/** "robot-7f3a 2026-12-31 14-05-09.jpg", in the time of this computer */
export function fileName(robot: string, file: MediaFile): string {
  const ending = file.name.slice(file.name.lastIndexOf('.'));
  const name = robot.replace(/[^\w -]/g, '');
  if (!file.time) return `${name} ${file.name}`;
  const day = new Date(file.time);
  const two = (n: number) => String(n).padStart(2, '0');
  const date = [day.getFullYear(), two(day.getMonth() + 1), two(day.getDate())].join('-');
  const time = [day.getHours(), day.getMinutes(), day.getSeconds()].map(two).join('-');
  return `${name} ${date} ${time}${ending}`;
}
/** Why a video or recording ended that nobody ended. */
export function endedText({ last }: Pick<VideoState, 'last'>): string {
  const what = last?.name.startsWith('recording') ? 'recording' : 'video';
  if (last?.why === 'no_space') return `The last ${what} ended: storage almost full.`;
  if (last?.why === 'failed')
    return `The last ${what} ended because of a fault. What was recorded until then is saved.`;
  return '';
}
