// 跑法：node --test skills/general/zephyr-katex-pane/scripts/text.test.js
const test = require('node:test');
const assert = require('node:assert');
const { protectMath, restoreMath, firstHeading, fitWidth } = require('./text');
const { parseSize } = require('./screen');

test('protectMath：行内与独立公式交给渲染函数，下划线不留给 markdown', () => {
  const calls = [];
  const { body, math } = protectMath('设 $a_1$ 与\n$$\\sum_k x_k$$', (tex, display) => {
    calls.push([tex, display]);
    return `<M${calls.length}>`;
  });
  assert.deepStrictEqual(calls, [['a_1', false], ['\\sum_k x_k', true]]);
  assert.strictEqual(body, '设 @@MATH0@@ 与\n@@MATH1@@');
  assert.strictEqual(restoreMath(`<p>${body}</p>`, math), '<p>设 <M1> 与\n<M2></p>');
});

test('protectMath：代码块和行内代码里的 $ 不当公式', () => {
  const src = '`echo $A $B` 和\n```\necho $PATH $x$\n```\n真公式 $y$';
  const { body, math } = protectMath(src, (tex) => `[${tex}]`);
  assert.deepStrictEqual(math, ['[y]']);
  assert.strictEqual(body, '`echo $A $B` 和\n```\necho $PATH $x$\n```\n真公式 @@MATH0@@');
});

test('firstHeading：取第一个标题；没有标题返回空串', () => {
  assert.strictEqual(firstHeading('前言\n\n### 谱半径 $\\rho(A)$\n\n## 第二个'), '谱半径 $\\rho(A)$');
  assert.strictEqual(firstHeading('只有正文 #不是标题'), '');
});

test('fitWidth：中文占两列，超宽截断', () => {
  assert.strictEqual(fitWidth('ab谱半径', 6), 'ab谱半');
  assert.strictEqual(fitWidth('ab谱半径', 5), 'ab谱');
  assert.strictEqual(fitWidth('abc', 10), 'abc');
});

test('parseSize：认出格子像素与行列回答，只在真变了时报 changed；普通按键不算', () => {
  const term = { cellW: 8, cellH: 16, cols: 80, rows: 24 };
  assert.deepStrictEqual(parseSize('\x1b[6;45;20t\x1b[8;45;81t', term), { matched: true, changed: true });
  assert.deepStrictEqual(term, { cellW: 20, cellH: 45, cols: 81, rows: 45 });
  assert.deepStrictEqual(parseSize('\x1b[8;45;81t', term), { matched: true, changed: false });
  assert.deepStrictEqual(parseSize('j', term), { matched: false, changed: false });
});
