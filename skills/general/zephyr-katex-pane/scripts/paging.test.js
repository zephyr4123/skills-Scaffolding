// 跑法：node --test skills/general/zephyr-katex-pane/scripts/paging.test.js
const test = require('node:test');
const assert = require('node:assert');
const { pageRanges } = require('./paging');

test('没有分节：从头按页高切，最后一页取剩下的', () => {
  assert.deepStrictEqual(pageRanges(250, 100), [
    { y: 0, height: 100, section: 0 },
    { y: 100, height: 100, section: 0 },
    { y: 200, height: 50, section: 0 },
  ]);
});

test('有分节：分隔线处强制换页，新一节从页顶开始', () => {
  assert.deepStrictEqual(pageRanges(250, 100, [120]), [
    { y: 0, height: 100, section: 0 },
    { y: 100, height: 20, section: 0 },
    { y: 120, height: 100, section: 1 },
    { y: 220, height: 30, section: 1 },
  ]);
});

test('重复、乱序、越界的分节位置不影响结果', () => {
  assert.deepStrictEqual(pageRanges(250, 100, [999, 120, 0, 120]), pageRanges(250, 100, [120]));
});

test('页高不合法直接报错，空页面没有截图', () => {
  assert.throws(() => pageRanges(250, 0), /页高必须大于 0/);
  assert.deepStrictEqual(pageRanges(0, 100), []);
});
