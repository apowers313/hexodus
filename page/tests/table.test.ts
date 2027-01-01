import { createElement, type ReactNode } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { Facts, Result, Table } from '../src/ui/table.tsx';

const html = (node: ReactNode) => renderToStaticMarkup(node);
const ROWS = [
  { name: 'Camera', rate: 29.8, last: '' },
  { name: 'Lidar', rate: undefined, last: '1 s' },
];
const columns = [
  { head: 'Sensor', of: (r: (typeof ROWS)[number]) => r.name },
  { head: 'Rate (Hz)', number: true, of: (r: (typeof ROWS)[number]) => r.rate?.toFixed(1) },
  { head: 'Last reading', of: (r: (typeof ROWS)[number]) => r.last },
];

describe('a table', () => {
  it('has numbers and their heads at the right, and a dash for what is missing', () => {
    const made = html(Table({ label: 'Sensors', columns, rows: ROWS, keyOf: (r) => r.name }));
    expect(made).toContain('<th scope="col" class="n">Rate (Hz)</th>');
    expect(made).toContain('<tr><th scope="row">Camera</th><td class="n">29.8</td><td>-</td></tr>');
    expect(made).toContain('<tr><th scope="row">Lidar</th><td class="n">-</td><td>1 s</td></tr>');
  });
  it('keeps a zero, which is no missing value', () => {
    expect(html(Facts({ list: [['Timeouts', 0]] }))).toContain('<dd>0</dd>');
  });
  it('puts the name of a group over its rows', () => {
    const made = html(Table({ label: 'Sensors', columns, rows: ['Pictures', ...ROWS], keyOf: (r) => r.name }));
    expect(made).toContain('<tr class="grp"><th colSpan="3" scope="colgroup">Pictures</th></tr>');
  });
  it('has a button in a row that is pressed, and says which one is chosen', () => {
    const made = html(
      Table({ label: 'Sensors', columns, rows: ROWS, keyOf: (r) => r.name, chosen: 'Lidar', pick: () => undefined }),
    );
    expect(made).toContain('<tr class="press"><th scope="row"><button type="button">Camera</button></th>');
    expect(made).toContain('<tr class="press" aria-current="true"><th scope="row"><button type="button">Lidar');
  });
});

it('a result is a sign and a word, whatever it is', () => {
  for (const word of ['OK', 'Passed', 'Warning', 'Failed', 'In progress', 'Not checked'] as const) {
    const made = html(createElement(Result, { word }));
    expect(made).toContain('<svg');
    expect(made).toContain(`${word}</span>`);
  }
});
