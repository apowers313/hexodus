// The lint rule that keeps the clock of the computer out of the tests: what it refuses, and what it lets be.
import { RuleTester } from 'eslint';
import tseslint from 'typescript-eslint';
import { describe, it } from 'vitest';
import rule from '../tools/no-clock.ts';

Object.assign(RuleTester, { describe, it });
const refused: [messageId: string, code: string][] = [
  ['timer', 'await page.waitForTimeout(300)'],
  ['timer', 'await new Promise((done) => setTimeout(done, 400))'],
  ['timer', 'const look = setInterval(ask, 50)'],
  ['timer', 'await page.evaluate(() => new Promise((done) => requestAnimationFrame(done)))'],
  ['timer', 'const soon = window.setTimeout; soon(go, 5)'],
  ['timer', "import timers from 'node:timers/promises'"],
  ['timer', "await tab.value('new Promise((done) => setTimeout(done, 9))')"],
  ['timer', "await page.keyboard.press('w', { delay: 60 })"],
  ['clock', 'expect(performance.now() - begun).toBeLessThan(500)'],
  ['clock', 'while (Date.now() < until) step()'],
  ['clock', 'const { now } = performance'],
  ['clock', 'const begun = new Date()'],
  ['clock', 'const begun = process.hrtime.bigint()'],
  ['clock', 'fetch(address, { signal: AbortSignal.timeout(50) })'],
  ['limit', 'await expect(line).toHaveCount(1, { timeout: 5000 })'],
  ['limit', 'await expect.poll(ask, { intervals: [20] }).toBe(1)'],
  ['limit', "test('it', async () => {}, 30_000)"],
  ['limit', 'export default { test: { testTimeout: 5000 } }'],
  ['limit', 'page.setDefaultTimeout(5000)'],
  ['limit', 'await vi.waitFor(ready)'],
  ['again', 'await expect(press).toPass()'],
  ['again', 'export default { retries: 2 }'],
  ['again', 'test.slow()'],
  ['again', 'for (;;) { await turn(page, what); if (await stands()) return; }'],
  ['again', "do { await page.keyboard.down('w'); } while (!(await walking.count()))"],
  ['again', 'while (await late.isVisible()) await button.click()'],
  ['again', 'await expect.poll(async () => { await button.click(); return robot.status; }).toBe("moving")'],
];
const accepted = [
  'await pass(300)',
  'await expect(line).toHaveCount(1)',
  'await expect.poll(() => robot.status).toBe("ready")',
  'export default { timeout: HANG, expect: { timeout: 0 } }',
  'server.delay = 170',
  'signalOf({ link: "on", delay: 90 })',
  'const day = new Date(file.time)',
  'clock.every(100, () => send(robot.state()))',
  "test('it', async () => {})",
  "for (const key of ['f', 'r']) await page.keyboard.down(key)",
  'for (let i = 0; i < 3; i++) await button.click()',
  'await expect.poll(() => robot.status).toBe("ready"); await button.click()',
];
new RuleTester({ languageOptions: { parser: tseslint.parser } }).run('no-clock', rule, {
  valid: accepted,
  invalid: refused.map(([messageId, code]) => ({ code, errors: [{ messageId }] })),
});
