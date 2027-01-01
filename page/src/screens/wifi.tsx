// Choosing a Wi-Fi: in the first setup and in the settings.
import { useState } from 'react';
import type { JoinWifi, WifiNetwork } from '../contract/http.ts';
import './wifi.css';

export interface Wanted {
  /** a name of the list, or OTHER */
  network: string;
  other: string;
  password: string;
}
const OTHER = '\n'; // no network is called so
const NOT: Record<Exclude<WifiNetwork['kind'], 'password'>, string> = {
  open: 'has no password: not supported',
  user_name: 'needs a user name: not supported',
  other: 'not supported',
};
/** As the robot's own computer calls it (web/computer.py). */
const strength = (dBm: number) => (dBm >= -60 ? 'strong' : dBm >= -67 ? 'good' : dBm >= -75 ? 'fair' : 'weak');

export const listed = (wanted: Wanted): JoinWifi => ({
  network: wanted.network === OTHER ? wanted.other : wanted.network,
  password: wanted.password,
});
export const wifiMistake = (wanted: Wanted) => {
  const { network, password } = listed(wanted);
  if (!network) return wanted.network ? 'Type the name of the Wi-Fi.' : 'Choose a Wi-Fi.';
  return password.length < 8 ? 'The password of a Wi-Fi has at least 8 characters.' : '';
};

export function WifiChoice(props: { networks: WifiNetwork[]; wanted: Wanted; want: (wanted: Wanted) => void }) {
  const { networks, wanted, want } = props;
  const [show, setShow] = useState(false);
  const chosen = listed(wanted).network;
  const choose = (network: string) => want({ ...wanted, network, password: '' });
  return (
    <fieldset className="wifi" aria-label="Wi-Fi">
      {networks.map(({ name, signal, kind }) => (
        <label key={name} className={kind === 'password' ? '' : 'off'}>
          <input
            type="radio"
            name="network"
            checked={wanted.network === name}
            disabled={kind !== 'password'}
            onChange={() => choose(name)}
          />
          <b>{name}</b>
          <span>{kind === 'password' ? strength(signal) : NOT[kind]}</span>
        </label>
      ))}
      <label>
        <input type="radio" name="network" checked={wanted.network === OTHER} onChange={() => choose(OTHER)} />
        <b>Another network</b>
      </label>
      {wanted.network === OTHER && (
        <label className="field">
          Name of the Wi-Fi
          <input
            value={wanted.other}
            maxLength={32}
            autoComplete="off"
            spellCheck={false}
            onChange={(e) => want({ ...wanted, other: e.target.value })}
          />
        </label>
      )}
      {wanted.network && (
        <label className="field">
          {chosen ? `Password of "${chosen}"` : 'Password of the Wi-Fi'}
          <span className="pw">
            <input
              type={show ? 'text' : 'password'}
              autoComplete="off"
              spellCheck={false}
              value={wanted.password}
              onChange={(e) => want({ ...wanted, password: e.target.value })}
            />
            <button type="button" className="b" onClick={() => setShow(!show)}>
              <b>{show ? 'Hide' : 'Show'}</b>
            </button>
          </span>
        </label>
      )}
    </fieldset>
  );
}
