// Choosing a Wi-Fi: in the first setup and in the settings.
import type { ReactNode } from 'react';
import type { JoinWifi, WifiNetwork } from '../contract/http.ts';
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
/** As the robot's own computer calls it (web/computer.py), and how many of the four bars that are. */
export const strength = (dBm: number): [bars: number, word: string] =>
  dBm >= -60 ? [4, 'Strong'] : dBm >= -67 ? [3, 'Good'] : dBm >= -75 ? [2, 'Fair'] : [1, 'Weak'];

export const listed = (wanted: Wanted): JoinWifi => ({
  network: wanted.network === OTHER ? wanted.other : wanted.network,
  password: wanted.password,
});
export const wifiMistake = (wanted: Wanted) => {
  const { network, password } = listed(wanted);
  if (!network) return wanted.network ? 'Enter the name of the Wi-Fi' : 'Choose a Wi-Fi';
  return password.length < 8 ? 'A Wi-Fi password has at least 8 characters' : '';
};

const Bars = ({ of: [level, word] }: { of: [number, string] }) => (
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
          { head: 'Wi-Fi strength', of: (n) => <Bars of={strength(n.signal)} /> },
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
            label={chosen ? `Password of "${chosen}"` : 'Wi-Fi password'}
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
