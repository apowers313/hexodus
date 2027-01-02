/**
 * No test of the page decides by the clock of the computer (CONTRIBUTING.md, "Tests do not measure the computer"). A test
 * that sleeps, compares seconds or gives up after a time of its own passes on an idle computer and fails on a slow one.
 * So its files read no clock and start no timer at all. The time of a test is turned by `pass` and `expect` of
 * browser/setup.ts, or by `pass` of tests/line.ts. An exception is an entry in eslint.config.js, with its reason.
 */
import type { Rule } from 'eslint';
import type { Node } from 'estree';

const CLOCKS = ['Date.now', 'performance.now', 'process.hrtime', 'AbortSignal.timeout'];
const TIMERS = ['setTimeout', 'setInterval', 'setImmediate', 'requestAnimationFrame', 'requestIdleCallback', 'waitForTimeout']; // prettier-ignore
const MODULES = /^(node:)?(timers|timers\/promises|perf_hooks)$/;
const LIMITS = /^(timeout|timeoutMs|interval|intervals|(test|hook|action|navigation|teardown|global)Timeout)$/;
const AGAIN = ['retry', 'retries', 'repeats', 'repeatEach'];
const PRESSES = ['click', 'dblclick', 'press', 'pressSequentially', 'type', 'tap'];
/** `down` is a key, a finger or the mouse; the last two are helpers of ours. */
const ACTS = [...PRESSES, 'down', 'turn', 'holdMouse'];
const IN_TEXT = new RegExp(`\\b(${TIMERS.join('|')})\\(|\\b(Date|performance)\\.now\\b`);

/** The last two parts of a name: `performance.now` of `window.performance.now`. */
const named = (node: Node | null | undefined): string => {
  if (node?.type === 'Identifier') return node.name;
  if (node?.type === 'Literal') return String(node.value);
  if (node?.type !== 'MemberExpression') return '';
  return `${named(node.object).split('.').at(-1)}.${named(node.property)}`;
};
/** Inside a loop that goes on until it has worked, or inside a wait, which asks again and again. */
const isRepeated = (node: Rule.Node): boolean => {
  for (let at = node; at.type !== 'Program'; at = at.parent) {
    if (at.type === 'WhileStatement' || at.type === 'DoWhileStatement') return true;
    if (at.type === 'ForStatement' && !at.test) return true;
    const { parent } = at;
    if (parent.type === 'CallExpression' && parent.callee !== at && /(^|\.)(poll|until)$/.test(named(parent.callee)))
      return true;
  }
  return false;
};
const isNone = (node: Node) => node.type === 'Literal' && node.value === 0;

const rule: Rule.RuleModule = {
  meta: {
    type: 'problem',
    schema: [],
    messages: {
      clock: 'A test reads no clock of the computer. Count what happens, or turn the time with `pass`.',
      timer: 'A test starts no timer and counts no frames. Wait with `expect`, or turn the time with `pass`.',
      limit: 'A wait has no limit of its own: HANG of hang.ts is the only one, and it only ends a hang.',
      again: 'A test does nothing again until it works. Find out why it can fail.',
    },
  },
  create(context) {
    const say = (node: Node, messageId: 'clock' | 'timer' | 'limit' | 'again') => context.report({ node, messageId });
    return {
      Identifier(node) {
        if (TIMERS.includes(node.name)) say(node, 'timer');
        if (/^setDefault\w*Timeout$/.test(node.name)) say(node, 'limit');
      },
      MemberExpression(node) {
        if (CLOCKS.includes(named(node))) say(node, 'clock');
        if (['vi.waitFor', 'vi.waitUntil'].includes(named(node))) say(node, 'limit');
      },
      VariableDeclarator({ id, init }) {
        if (id.type !== 'ObjectPattern') return;
        const of = named(init).split('.').at(-1);
        for (const one of id.properties)
          if (one.type === 'Property' && CLOCKS.includes(`${of}.${named(one.key)}`)) say(one, 'clock');
      },
      NewExpression(node) {
        if (named(node.callee) === 'Date' && !node.arguments.length) say(node, 'clock');
      },
      ImportDeclaration(node) {
        if (MODULES.test(String(node.source.value))) say(node, 'timer');
      },
      CallExpression(node) {
        const name = named(node.callee);
        const end = name.split('.').at(-1) ?? '';
        if (end === 'toPass' || name === 'test.slow') say(node, 'again');
        if (ACTS.includes(end || name) && isRepeated(node)) say(node, 'again');
        const limit = node.arguments[2];
        if (/^(test|it)\b/.test(name) && limit?.type === 'Literal' && !isNone(limit)) say(limit, 'limit');
        if (!PRESSES.includes(end)) return;
        for (const given of node.arguments)
          if (given.type === 'ObjectExpression')
            for (const one of given.properties)
              if (one.type === 'Property' && named(one.key) === 'delay') say(one, 'timer');
      },
      Property(node) {
        if (node.parent.type !== 'ObjectExpression' || isNone(node.value)) return;
        if (LIMITS.test(named(node.key)) && named(node.value) !== 'HANG') say(node, 'limit');
        if (AGAIN.includes(named(node.key))) say(node, 'again');
      },
      // a program for the page, as text
      Literal(node) {
        if (typeof node.value === 'string' && IN_TEXT.test(node.value)) say(node, 'timer');
      },
      TemplateElement(node) {
        if (IN_TEXT.test(node.value.raw)) say(node, 'timer');
      },
    };
  },
};
export default rule;
