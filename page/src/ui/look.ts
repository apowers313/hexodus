// Light, dark, contrast and text size of this device, and what its window is like. As delivered the page follows the computer's own choice.
import { useCallback, useSyncExternalStore } from 'react';

export interface Look {
  theme: 'auto' | 'light' | 'dark';
  contrast: boolean;
  text: 'normal' | 'large';
}
export function look(): Look {
  const theme = localStorage.getItem('theme');
  return {
    theme: theme === 'light' || theme === 'dark' ? theme : 'auto',
    contrast: localStorage.getItem('contrast') === 'on',
    text: localStorage.getItem('text') === 'large' ? 'large' : 'normal',
  };
}
/** What this computer chose of a few; the first one is how it is delivered. */
export const kept = <T extends string>(key: string, list: readonly T[]): T =>
  list.find((value) => value === localStorage.getItem(key)) ?? (list[0] as T);
/** The controls of Drive, by the name under which this computer keeps them. */
export const DRIVING = {
  controls: ['joysticks', 'keyboard'],
  walkJoystick: ['left', 'right'],
  armJoysticks: ['show', 'hide'],
} as const;
export function setLook({ theme, contrast, text }: Look) {
  localStorage.setItem('theme', theme);
  localStorage.setItem('contrast', contrast ? 'on' : 'off');
  localStorage.setItem('text', text);
  showLook();
}
export function showLook() {
  const { theme, contrast, text } = look();
  document.documentElement.dataset.look = contrast ? 'contrast' : theme;
  document.documentElement.dataset.text = text;
}
/** Whether the screen stays awake while this browser is in control. */
export const awakeOn = () => localStorage.getItem('awake') !== 'off';
export const setAwake = (on: boolean) => localStorage.setItem('awake', on ? 'on' : 'off');
/** Whether the window is as `query` says, and again when that changes. */
export function useMedia(query: string): boolean {
  const tells = useCallback(
    (tell: () => void) => {
      const list = matchMedia(query);
      list.addEventListener('change', tell);
      return () => list.removeEventListener('change', tell);
    },
    [query],
  );
  return useSyncExternalStore(tells, () => matchMedia(query).matches);
}
