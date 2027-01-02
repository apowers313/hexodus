// The page as an app of this computer: the service worker, and what the browser says about installing.
import { useSyncExternalStore } from 'react';

/** Chrome and Edge only, so TypeScript does not know it. */
interface InstallEvent extends Event {
  prompt: () => Promise<unknown>;
}

let offered: InstallEvent | undefined;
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
    event.preventDefault(); // no banner; the offer stands behind the three dots of Home and in the settings
    offered = event as InstallEvent;
    tell();
  });
  addEventListener('appinstalled', () => {
    offered = undefined;
    tell();
  });
}

/** Shows the browser's own question; undefined where the browser has made no offer, or the page is installed. */
export function useInstall(): (() => void) | undefined {
  return useSyncExternalStore(
    (watcher) => {
      watchers.add(watcher);
      return () => watchers.delete(watcher);
    },
    () => offered && ask,
  );
}
function ask() {
  void offered?.prompt();
  offered = undefined; // it can be asked once; the browser makes a new offer after a "no"
  tell();
}
