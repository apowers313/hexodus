// "Install this page": part of This computer in the settings. Nobody is asked to do it, and it goes away once it is done.
import { type ReactNode, useState } from 'react';
import { Button } from '../ui/buttons.tsx';
import { useInstall } from '../ui/install.ts';

const GUIDE =
  'https://github.com/apowers313/rospider-os/blob/main/docs/how-to/setup-file.md#let-the-browser-trust-the-robot';

/** What a person does in this browser; nothing where the browser cannot do it. */
function steps(): string[] {
  const { userAgent } = navigator;
  if (userAgent.includes('Firefox/'))
    return userAgent.includes('Windows')
      ? ['In the address bar, click the web apps icon.', 'Click "Add to taskbar".']
      : [];
  if (userAgent.includes('Edg/')) return ['In the address bar, click the icon "App available".', 'Click "Install".'];
  if (userAgent.includes('Chrome/'))
    return ['Open the menu with the three dots.', 'Choose "Cast, save, and share", then "Install page as app".'];
  return ['In the menu bar, open "File" and choose "Add to Dock".', 'Click "Add".'];
}

export function Install() {
  const install = useInstall();
  const [open, setOpen] = useState(false);
  if (install === 'installed') return null;
  const list = steps();
  let how: ReactNode = null;
  if (install !== 'by-hand') how = <Button act={install}>Install...</Button>;
  else if (!open) how = <Button act={() => setOpen(true)}>Show how</Button>;
  else if (!list.length)
    how = <p>Firefox can do this only on Windows. Use Chrome, Edge or Safari, or make a bookmark.</p>;
  else
    how = (
      <ol>
        <li>
          Did the browser warn about the robot's certificate? Then{' '}
          <a href={GUIDE} target="_blank" rel="noreferrer">
            make the browser trust it
          </a>{' '}
          first.
        </li>
        {list.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
    );
  return (
    <>
      <h2>Install this page</h2>
      <p>It gets an icon and a window of its own.</p>
      {how}
    </>
  );
}
