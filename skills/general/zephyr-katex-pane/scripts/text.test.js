// 跑法：node --test skills/general/zephyr-katex-pane/scripts/
const test = require('node:test');
const assert = require('node:assert');
const { changedSlice, lastSection, protectMath, restoreMath, fitWidth } = require('./text');

const doc = ['# 第 1 课', '', '旧段落', '', '## 小节', '', '第一行', '第二行', ''].join('\n');

test('在小节末尾追加一段：只显示新段落，前面补上小节标题', () => {
  const next = doc.replace('第二行\n', '第二行\n\n新加的 $x^2$\n');
  assert.strictEqual(changedSlice(doc, next), '## 小节\n\n新加的 $x^2$');
});

test('改了段落里某一行：显示整段（向上、向下都扩到空行）', () => {
  assert.strictEqual(changedSlice(doc, doc.replace('第一行', '第一行（改）')), '## 小节\n\n第一行（改）\n第二行');
  assert.strictEqual(changedSlice(doc, doc.replace('第二行', '第二行（改）')), '## 小节\n\n第一行\n第二行（改）');
});

test('改动的就是标题：不重复补标题', () => {
  const next = doc.replace('## 小节', '## 小节（改）');
  assert.strictEqual(changedSlice(doc, next), '## 小节（改）');
});

test('只删不增、完全没变、或只加了空行：返回 null', () => {
  assert.strictEqual(changedSlice(doc, doc.replace('旧段落\n\n', '')), null);
  assert.strictEqual(changedSlice(doc, doc), null);
  assert.strictEqual(changedSlice(doc, doc + '\n\n'), null);
});

test('文件开头、上面没有标题：原样返回改动段', () => {
  assert.strictEqual(changedSlice('', '没有标题的一段'), '没有标题的一段');
});

test('旧版本少了末尾换行：只算真正改动的段落，不把后半截全当改动', () => {
  const tail = ['', '## 后面的小节', '', '没动过的内容', ''].join('\n');
  const next = doc.replace('第二行\n', '第二行\n\n新加的一段\n') + tail;
  assert.strictEqual(changedSlice((doc + tail).trimEnd(), next), '## 小节\n\n新加的一段');
});

test('lastSection 取最后一个标题到末尾', () => {
  assert.strictEqual(lastSection(doc), '## 小节\n\n第一行\n第二行\n');
});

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

test('fitWidth：中文占两列，超宽截断', () => {
  assert.strictEqual(fitWidth('ab谱半径', 6), 'ab谱半');
  assert.strictEqual(fitWidth('ab谱半径', 5), 'ab谱');
  assert.strictEqual(fitWidth('abc', 10), 'abc');
});
