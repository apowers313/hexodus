import { createElement, type ReactElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { expect, it } from 'vitest';
import { type App, AppContext } from '../src/ui/app.ts';
import { Button, Hold, Open, Seg, Switch } from '../src/ui/buttons.tsx';

const nothing = () => undefined;
const html = (made: ReactElement) => renderToStaticMarkup(createElement(AppContext, { value: {} as App }, made));
const kinds = (why: string): Record<string, ReactElement> => ({
  button: createElement(Button, { why, children: 'Go' }),
  hold: createElement(Hold, { why, act: nothing, ask: 'Go', children: 'Go' }),
  link: createElement(Open, { why, to: '/', children: 'Go' }),
  switch: createElement(Switch, { why, on: false, set: nothing, label: 'Go' }),
  choice: createElement(Seg<string>, { why, label: 'Go', now: 'a', choose: nothing, list: [{ value: 'a', text: 'A' }, { value: 'b', text: 'B' }] }),
}); // prettier-ignore

it('every kind of button can be dimmed, and can still be pressed to ask why', () => {
  for (const [kind, made] of Object.entries(kinds('Not now'))) {
    expect(html(made), kind).toMatch(/class="[^"]*\boff\b/);
    expect(html(made), kind).toContain('aria-disabled="true"');
    expect(html(made), kind).not.toContain(' disabled');
  }
  for (const [kind, made] of Object.entries(kinds(''))) expect(html(made), kind).not.toContain('aria-disabled="true"');
});
