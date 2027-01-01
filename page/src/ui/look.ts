// Light, dark and contrast of this computer. As delivered the page follows the computer's own choice.
export interface Look {
  theme: 'auto' | 'light' | 'dark';
  contrast: boolean;
}
export function look(): Look {
  const theme = localStorage.getItem('theme');
  return {
    theme: theme === 'light' || theme === 'dark' ? theme : 'auto',
    contrast: localStorage.getItem('contrast') === 'on',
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
export function setLook({ theme, contrast }: Look) {
  localStorage.setItem('theme', theme);
  localStorage.setItem('contrast', contrast ? 'on' : 'off');
  showLook();
}
export function showLook() {
  const { theme, contrast } = look();
  document.documentElement.dataset.look = contrast ? 'contrast' : theme;
}
