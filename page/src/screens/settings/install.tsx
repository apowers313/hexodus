// "Install as an app": one row of This device, and one behind the three dots of Home. Nobody is asked to do it.
import { useApp } from '../../ui/app.ts';
import { Button } from '../../ui/buttons.tsx';
import { Row } from '../../ui/form.tsx';
import { useInstall } from '../../ui/install.ts';

const GUIDE =
  'https://github.com/apowers313/hexodus/blob/main/docs/how-to/setup-file.md#let-the-browser-trust-the-robot';

/** What a person does in this browser; nothing where the browser cannot do it. */
function steps(): string[] {
  const { userAgent, maxTouchPoints } = navigator;
  // an iPad calls itself a Mac, and no Mac has a touch screen
  if (/iPhone|iPad/.test(userAgent) || (userAgent.includes('Mac') && maxTouchPoints > 1))
    return ['Tap the Share button of the browser.', 'Choose "Add to Home Screen", then "Add".'];
  if (userAgent.includes('Android')) return ['Open the menu of the browser.', 'Choose "Install" or "Add to Home screen".'];
  if (userAgent.includes('Firefox/'))
    return userAgent.includes('Windows')
      ? ['In the address bar, click the web apps icon.', 'Click "Add to taskbar".']
      : [];
  if (userAgent.includes('Edg/')) return ['In the address bar, click the icon "App available".', 'Click "Install".'];
  if (userAgent.includes('Chrome/'))
    return ['Open the menu with the three dots.', 'Choose "Cast, save, and share", then "Install page as app".'];
  return ['In the menu bar, open "File" and choose "Add to Dock".', 'Click "Add".'];
} // prettier-ignore

function How() {
  const list = steps();
  return (
    <>
      <h2>Install as an app</h2>
      {list.length ? (
        <ol className="steps">
          <li>
            If the browser warned about the robot's certificate,{' '}
            <a href={GUIDE} target="_blank" rel="noreferrer">
              trust the certificate
            </a>{' '}
            first.
          </li>
          {list.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
      ) : (
        <p>Firefox supports this only on Windows. Use Chrome, Edge or Safari, or add a bookmark.</p>
      )}
    </>
  );
}

const how = { near: null, ask: false, label: 'Install as an app', body: <How /> };

/** Behind the three dots of Home. Not where it is an app already. */
export function InstallLine() {
  const { pop } = useApp();
  const install = useInstall();
  if (install === 'installed') return null;
  const byHand = install === 'by-hand';
  return (
    <button type="button" className="line" onClick={() => { pop(byHand ? how : null); if (!byHand) install(); }}>
      <span>Install app</span>
      {byHand && <i className="chev" />}
    </button>
  );
} // prettier-ignore

export function InstallRow() {
  const { pop } = useApp();
  const install = useInstall();
  return (
    <Row name="Install as an app">
      {install === 'installed' ? (
        <span>Installed</span>
      ) : install === 'by-hand' ? (
        <Button act={(near) => pop({ ...how, near })}>How to install</Button>
      ) : (
        <Button act={install}>Install...</Button>
      )}
    </Row>
  ); // prettier-ignore
}
