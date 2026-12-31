// The page as an app of this computer: the service worker, and what the browser says about installing.
import { useSyncExternalStore } from 'react';

/** Chrome and Edge only, so TypeScript does not know it. */
interface InstallEvent extends Event {
  prompt: () => Promise<unknown>;
}

let offered: InstallEvent | undefined;
/** In an ordinary tab only the note of an earlier installation tells. Without it the offer is there once too often. */
let installed = matchMedia('(display-mode: standalone)').matches || localStorage.getItem('installed') === 'yes';
const watchers = new Set<() => void>();
const tell = () => {
  for (const watcher of watchers) watcher();
};

/** Called once, before the page is drawn: the browser makes its offer early, and only once. */
export function prepareInstall() {
  // Refused where the browser does not trust the certificate, or has no such thing. The page works without it.
  if (import.meta.env.PROD && 'serviceWorker' in navigator)
    navigator.serviceWorker.register('/worker.js').catch(() => undefined);
  addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault(); // no banner; the offer stands in the settings
    offered = event as InstallEvent;
    installed = false; // it may have been removed since
    localStorage.removeItem('installed');
    tell();
  });
  addEventListener('appinstalled', () => {
    installed = true;
    localStorage.setItem('installed', 'yes');
    tell();
  });
}

/** Installed; or a function that shows the browser's own question; or nothing but the browser's menu. */
export function useInstall(): 'installed' | 'by-hand' | (() => void) {
  return useSyncExternalStore(
    (watcher) => {
      watchers.add(watcher);
      return () => watchers.delete(watcher);
    },
    () => (installed ? 'installed' : offered ? ask : 'by-hand'),
  );
}
function ask() {
  void offered?.prompt();
  offered = undefined; // it can be asked once; the browser makes a new offer after a "no"
  tell();
}
