// Choosing a Wi-Fi: in the first setup and in the settings.
import type { ReactNode } from 'react';
import type { JoinWifi, WifiNetwork } from '../contract/http.ts';
import { Refused } from '../robot/api.ts';
import { signalOf } from '../robot/live.ts';
import { PasswordField } from '../ui/password.tsx';
import { Table } from '../ui/table.tsx';
import './wifi.css';

export interface Wanted {
  /** a name of the list, or OTHER; empty: none was chosen */
  network: string;
  other: string;
  password: string;
}
export const NOTHING: Wanted = { network: '', other: '', password: '' };
const OTHER = '\n'; // no network is called so
const NOT: Record<Exclude<WifiNetwork['kind'], 'password'>, string> = {
  open: 'Open network, not supported',
  user_name: 'Needs a user name',
  other: 'Not supported',
};
/** What the robot says when it joins no Wi-Fi; that it cannot at all is said as anybody would say it. */
export const joinFailed = (error: unknown, other: string) =>
  error instanceof Refused && error.code === 'not_supported' ? "Wi-Fi can't be changed on this robot." : other;
export const listed = (wanted: Wanted): JoinWifi => ({
  network: wanted.network === OTHER ? wanted.other : wanted.network,
  password: wanted.password,
});
export const wifiMistake = (wanted: Wanted) => {
  const { network, password } = listed(wanted);
  if (!network) return wanted.network ? 'Enter the network name' : 'Choose a network';
  return password.length < 8 ? 'Wi-Fi passwords have at least 8 characters' : '';
};

/** In the words of Signal in the strip, without its latency. */
const Bars = ({ of: { level, word } }: { of: { level: number; word: string } }) => (
  <span className="res">
    <i className="bars" data-level={level} aria-hidden="true">
      <b />
      <b />
      <b />
      <b />
    </i>
    {word}
  </span>
);

interface Props {
  networks: WifiNetwork[];
  wanted: Wanted;
  want: (wanted: Wanted) => void;
  /** the Wi-Fi the robot is in */
  now?: string;
  /** what is wrong with the choice, told under the password */
  wrong?: string;
}
export function WifiChoice({ networks, wanted, want, now, wrong }: Props): ReactNode {
  const chosen = listed(wanted).network;
  const choose = (network: string) => want({ ...wanted, network, password: '' });
  const asks = wanted.network !== '' && wanted.network !== now;
  return (
    <div className="wifi">
      <Table<WifiNetwork>
        label="Wi-Fi networks"
        columns={[
          { head: 'Network', of: (n) => n.name },
          { head: 'Wi-Fi strength', of: (n) => <Bars of={signalOf({ link: 'on', delay: 0 }, n.signal)} /> },
          {
            head: 'State',
            of: (n) =>
              n.name === now ? 'Connected' : n.kind !== 'password' ? NOT[n.kind] : n.name === wanted.network ? 'Chosen' : '',
          },
        ]}
        rows={networks}
        keyOf={(n) => n.name}
        pick={(n) => choose(n.name)}
        dim={(n) => n.kind !== 'password' && n.name !== now}
        chosen={wanted.network || now}
      />
      <button type="button" className="line" aria-current={wanted.network === OTHER ? 'true' : undefined} onClick={() => choose(OTHER)}>
        Other network...
      </button>
      {asks && (
        <div className="asks">
          {wanted.network === OTHER && (
            <label>
              Network name
              <input
                value={wanted.other}
                maxLength={32}
                autoComplete="off"
                autoCapitalize="none"
                spellCheck={false}
                onChange={(e) => want({ ...wanted, other: e.target.value })}
              />
            </label>
          )}
          <PasswordField
            label={chosen ? `Password for "${chosen}"` : 'Wi-Fi password'}
            autoComplete="off"
            value={wanted.password}
            set={(password) => want({ ...wanted, password })}
            wrong={wrong}
          />
        </div>
      )}
    </div>
  );
} // prettier-ignore
