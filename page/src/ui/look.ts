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
export function setLook({ theme, contrast }: Look) {
  localStorage.setItem('theme', theme);
  localStorage.setItem('contrast', contrast ? 'on' : 'off');
  showLook();
}
export function showLook() {
  const { theme, contrast } = look();
  document.documentElement.dataset.look = contrast ? 'contrast' : theme;
}
