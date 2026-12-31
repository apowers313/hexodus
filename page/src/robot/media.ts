// Pictures and videos on the robot, and the video that is being recorded now.
import type { MediaFile, VideoState } from '../contract/http.ts';
import { api, Refused } from './api.ts';

export interface Recorded extends VideoState {
  /** performance.now() when it was told */
  at: number;
}
/** Asked for as long as somebody is signed in, so that every screen can say that a video is being recorded. */
export class Recorder {
  state: Recorded | undefined;
  tell(state: VideoState | undefined) {
    this.state = state && { ...state, at: performance.now() };
  }
  ask() {
    const before = this.state;
    const tell = (state: VideoState | undefined) => {
      if (this.state === before) this.tell(state); // else a button has told something newer meanwhile
    };
    // Without an answer of the robot the video goes on, as far as anybody knows.
    return api.video().then(tell, (e: unknown) => {
      if (!(e instanceof Refused && e.code === 'no_answer')) tell(undefined);
    });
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
export const megabytes = (bytes: number) =>
  bytes < 1e8 ? `${(bytes / 1e6).toFixed(bytes < 1e7 ? 2 : 1)} MB` : `${(bytes / 1e9).toFixed(1)} GB`;

/** "14:05:09" today, else "29 Dec 2026, 14:05:09"; pictures stay for months, so a weekday would mislead */
export function whenText(time: string | undefined): string {
  if (!time) return 'Time not set';
  const day = new Date(time);
  const hour = day.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
  return new Date().toDateString() === day.toDateString()
    ? hour
    : `${day.toLocaleDateString([], { dateStyle: 'medium' })}, ${hour}`;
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
/** Why a video ended that nobody ended. */
export function endedText({ last }: VideoState): string {
  if (last?.why === 'no_space') return "The last video ended: the robot's storage was almost full.";
  if (last?.why === 'failed') return 'The last video ended because of a fault. What was recorded until then is kept.';
  return '';
}
