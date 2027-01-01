// Settings: six groups. In a wide window they are tabs; in a narrow one Settings is a list of the six, each with its state.
import { type ReactNode, useSyncExternalStore } from 'react';
import { api } from '../../robot/api.ts';
import { upper } from '../../robot/words.ts';
import { type App, useApp } from '../../ui/app.ts';
import { useAsked } from '../../ui/asked.ts';
import { DRIVING, kept } from '../../ui/look.ts';
import { GROUPS, type Group } from '../../ui/screens.ts';
import { Tabs } from '../../ui/tabs.tsx';
import { askSession, Device } from './device.tsx';
import { askCheck, Maintenance, problems } from './maintenance.tsx';
import { RobotGroup } from './robot.tsx';
import { Safety } from './safety.tsx';
import { keysText, Security } from './security.tsx';
import { askUpdate, newer, SystemGroup } from './system.tsx';
import './settings.css';

const SHOW: Record<Group, () => ReactNode> = {
  device: () => <Device />,
  robot: () => <RobotGroup />,
  safety: () => <Safety />,
  system: () => <SystemGroup />,
  security: () => <Security />,
  maintenance: () => <Maintenance />,
};
const NAMES = Object.entries(GROUPS) as [Group, string][];
const narrow = matchMedia('(max-width: 759px)');
const useNarrow = () =>
  useSyncExternalStore(
    (tell) => {
      narrow.addEventListener('change', tell);
      return () => narrow.removeEventListener('change', tell);
    },
    () => narrow.matches,
  );

/** `group`: from the address; empty for Settings itself. */
export function Settings({ group }: { group: Group | '' }) {
  const { go } = useApp();
  const list = useNarrow();
  const [update] = useAsked(askUpdate);
  const mark = newer(update) && 'Update available';
  if (list && !group) return <List mark={mark} />;
  const now = group || 'device';
  return (
    <div className="settings">
      {list ? (
        <div className="grouphead">
          <button type="button" className="b back" aria-label="Settings" title="Settings" onClick={() => go('/settings')}>
            <i className="chev" />
          </button>
          <h1>{GROUPS[now]}</h1>
        </div>
      ) : (
        <>
          <h1>Settings</h1>
          <Tabs
            label="Settings"
            list={NAMES.map(([value, text]) => ({ value, text, mark: value === 'system' ? mark : undefined }))}
            now={now}
            choose={(value) => go(`/settings/${value}`)}
          />
        </>
      )}
      <div className="groups" key={now}>
        {SHOW[now]()}
      </div>
    </div>
  );
} // prettier-ignore

const askKeys = () => api.keys();
const askComputer = () => api.computer();
/** One line of each group's state; empty while it is not known. */
function useStates({ info, view }: App): Record<Group, string> {
  const [session] = useAsked(askSession);
  const [update] = useAsked(askUpdate);
  const [computer] = useAsked(askComputer);
  const [keys] = useAsked(askKeys);
  const [check] = useAsked(askCheck);
  const controls = info.actions.includes('walk') && upper(kept('controls', DRIVING.controls));
  const warning = info.battery?.warning;
  const all = (...parts: (string | false | undefined)[]) => parts.filter(Boolean).join(', ');
  const found = check && problems(check);
  return {
    device: all(session?.computer ?? view.hello?.name, controls),
    robot: all(warning !== undefined && `Battery warning ${warning}%`, `lies down after ${info.lie_down_after} s`),
    safety: 'Rules and limits, about STOP',
    system: all(
      update?.running,
      update && (newer(update) ? 'update available' : false),
      computer?.network?.name && `Wi-Fi ${computer.network.name}`,
    ),
    security: all('Password', keys && keysText(keys.length)),
    maintenance: found === undefined ? 'Checking...' : `Last check: ${found ? `${found} found` : 'no problems'}`,
  };
}
function List({ mark }: { mark: ReactNode }) {
  const app = useApp();
  const states = useStates(app);
  return (
    <div className="settings">
      <h1>Settings</h1>
      <div className="lines rows">
        {NAMES.map(([group, name]) => (
          <button type="button" className="line" key={group} onClick={() => app.go(`/settings/${group}`)}>
            <span>
              <b>{name}</b> {group === 'system' && mark && <i className="news">{mark}</i>}
              <small>{upper(states[group])}</small>
            </span>
            <i className="chev" />
          </button>
        ))}
      </div>
    </div>
  );
}
