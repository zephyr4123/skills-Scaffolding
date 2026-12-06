// 跑法：node --test skills/general/zephyr-katex-pane/scripts/workspace.test.js
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn, spawnSync } = require('child_process');
const ws = require('./workspace');

const ID = 'block:01a24c14-2b67-76e5-8183-e8521979bad1';
const freshRoot = () => fs.mkdtempSync(path.join(os.tmpdir(), 'katex-pane-test-'));
const deadPid = () => spawnSync(process.execPath, ['-e', 'process.stdout.write(String(process.pid))']).stdout.toString() | 0;

test('create：工作目录里只有讲稿、主人进程号两样，讲稿为空；chrome/ 与 page.html 的位置也在目录内', () => {
  const root = freshRoot();
  const p = ws.create(root, ID, 4242);
  assert.deepStrictEqual(fs.readdirSync(p.dir).sort(), ['note.md', 'owner']);
  assert.strictEqual(fs.readFileSync(p.note, 'utf8'), '');
  assert.strictEqual(fs.readFileSync(p.owner, 'utf8'), '4242');
  assert.strictEqual(path.dirname(p.dir), root);
  for (const k of ['note', 'page', 'chrome', 'owner']) assert.strictEqual(path.dirname(p[k]), p.dir);
  fs.rmSync(root, { recursive: true });
});

test('writeNote：整份替换，不留临时文件；目录不在就报错', () => {
  const root = freshRoot();
  const p = ws.create(root, ID);
  ws.writeNote(root, ID, '第一版');
  ws.writeNote(root, ID, '第二版 $x$');
  assert.strictEqual(fs.readFileSync(p.note, 'utf8'), '第二版 $x$');
  assert.deepStrictEqual(fs.readdirSync(p.dir).sort(), ['note.md', 'owner']);
  ws.remove(root, ID);
  assert.throws(() => ws.writeNote(root, ID, '没地方写'), /讲稿目录不存在/);
  fs.rmSync(root, { recursive: true });
});

test('readNote：读到当前讲稿；目录不在就报错', () => {
  const root = freshRoot();
  ws.create(root, ID);
  assert.strictEqual(ws.readNote(root, ID), '');
  ws.writeNote(root, ID, '第一节');
  assert.strictEqual(ws.readNote(root, ID), '第一节');
  ws.remove(root, ID);
  assert.throws(() => ws.readNote(root, ID), /讲稿目录不存在/);
  fs.rmSync(root, { recursive: true });
});

test('remove：整个目录消失，重复删不报错', () => {
  const root = freshRoot();
  const p = ws.create(root, ID);
  fs.writeFileSync(p.page, '<html>');
  ws.remove(root, ID);
  ws.remove(root, ID);
  assert.strictEqual(fs.existsSync(p.dir), false);
  fs.rmSync(root, { recursive: true });
});

test('非法分栏 id 直接拒绝，路径逃不出 root', () => {
  assert.throws(() => ws.paths('/tmp/r', 'block:../../etc'), /不是合法的分栏 id/);
  assert.throws(() => ws.paths('/tmp/r', 'x'), /不是合法的分栏 id/);
});

test('sweep：主人活着的留下，主人死了的回收，没 owner 的过了宽限期才回收，不认识的不碰', () => {
  const root = freshRoot();
  const live = ws.create(root, 'block:aaa', process.pid);
  const dead = ws.create(root, 'block:bbb', deadPid());
  const young = ws.create(root, 'block:ccc');
  fs.rmSync(young.owner);
  fs.mkdirSync(path.join(root, 'something-else'));
  fs.writeFileSync(path.join(root, 'block-ddd'), '是文件不是目录');

  assert.deepStrictEqual(ws.sweep(root), [{ name: 'block-bbb', browsers: 0 }]);
  assert.ok(fs.existsSync(live.dir) && fs.existsSync(young.dir) && !fs.existsSync(dead.dir));

  assert.deepStrictEqual(ws.sweep(root, { now: Date.now() + ws.GRACE_MS + 1000 }), [{ name: 'block-ccc', browsers: 0 }]);
  assert.deepStrictEqual(fs.readdirSync(root).sort(), ['block-aaa', 'block-ddd', 'something-else']);
  fs.rmSync(root, { recursive: true });
});

test('sweep：root 还不存在时什么也不做', () => {
  assert.deepStrictEqual(ws.sweep(path.join(os.tmpdir(), 'katex-pane-no-such-root')), []);
});

test('sweep：主人被强杀后留下的浏览器进程一并结束；只是命令行提到该路径的进程不碰', async () => {
  const root = freshRoot();
  const p = ws.create(root, 'block:eee', deadPid());
  const hang = ['-e', 'setInterval(() => {}, 1000)', '--']; // -- 之后的参数 node 不当成自己的选项
  const browser = spawn(process.execPath, [...hang, `--user-data-dir=${p.chrome}`], { stdio: 'ignore' });
  const bystander = spawn(process.execPath, [...hang, p.chrome], { stdio: 'ignore' });
  await new Promise((r) => setTimeout(r, 300));
  try {
    assert.deepStrictEqual(ws.sweep(root), [{ name: 'block-eee', browsers: 1 }]);
    await new Promise((r) => setTimeout(r, 300));
    assert.strictEqual(browser.exitCode === null && browser.signalCode === null, false, '残留浏览器应被结束');
    assert.strictEqual(bystander.exitCode, null, '无关进程不该被结束');
    assert.strictEqual(fs.existsSync(p.dir), false);
  } finally {
    browser.kill('SIGKILL');
    bystander.kill('SIGKILL');
    fs.rmSync(root, { recursive: true, force: true });
  }
});
