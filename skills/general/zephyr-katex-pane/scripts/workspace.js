// 讲稿的生命周期，像一次垃圾回收：
//   每个预览分栏在 root 下有且只有一个工作目录 block-<分栏 id>/，里面只有四样东西：
//   讲稿 note.md、渲染用的 page.html、无头 Chrome 的配置目录 chrome/、主人进程号 owner。
//   分栏进程启动时 create、退出时 remove；进程被强杀来不及删的，sweep 按"主人进程已经不在"回收，
//   连同还挂在 chrome/ 上的浏览器进程一起结束（主人被强杀时浏览器不会跟着退，实测会留下 4 个进程）。
//   工作目录之外不产生任何文件，所以"删掉这个目录"就等于"这次预览从没存在过"。
// 不碰 Rex、终端和讲稿内容，可以单独测试（见 workspace.test.js）。
const fs = require('fs');
const { execFileSync } = require('child_process');
const os = require('os');
const path = require('path');

const ROOT = path.join(os.tmpdir(), 'zephyr-katex-pane');
const BLOCK_ID = /^block:[0-9a-z-]+$/i;
const DIR_NAME = /^block-[0-9a-z-]+$/i;
// 刚建好、还没写 owner 的目录给一点宽限，免得和正在启动的分栏抢
const GRACE_MS = 60_000;

function paths(root, blockId) {
  if (!BLOCK_ID.test(blockId)) throw new Error(`不是合法的分栏 id：${blockId}`);
  const dir = path.join(root, blockId.replace(':', '-'));
  return {
    dir,
    note: path.join(dir, 'note.md'),
    page: path.join(dir, 'page.html'),
    chrome: path.join(dir, 'chrome'),
    owner: path.join(dir, 'owner'),
  };
}

function create(root, blockId, pid = process.pid) {
  const p = paths(root, blockId);
  fs.mkdirSync(p.dir, { recursive: true });
  fs.writeFileSync(p.owner, String(pid));
  fs.writeFileSync(p.note, '');
  return p;
}

function remove(root, blockId) {
  fs.rmSync(paths(root, blockId).dir, { recursive: true, force: true });
}

function readNote(root, blockId) {
  const p = paths(root, blockId);
  if (!fs.existsSync(p.dir)) throw new Error('讲稿目录不存在：预览分栏没开，或已经关了');
  return fs.readFileSync(p.note, 'utf8');
}

// 整份替换讲稿：先写同目录临时文件再改名，分栏不会读到写了一半的内容，旧讲稿随改名消失
function writeNote(root, blockId, text) {
  const p = paths(root, blockId);
  if (!fs.existsSync(p.dir)) throw new Error('讲稿目录不存在：预览分栏没开，或已经关了');
  const tmp = `${p.note}.${process.pid}.tmp`;
  fs.writeFileSync(tmp, text);
  fs.renameSync(tmp, p.note);
  return p.note;
}

function isAlive(pid) {
  try {
    process.kill(pid, 0);
    return true;
  } catch (e) {
    return e.code === 'EPERM'; // 进程在、只是不归我们管，也算活着
  }
}

function readOwner(dir) {
  try {
    const pid = Number(fs.readFileSync(path.join(dir, 'owner'), 'utf8'));
    return Number.isInteger(pid) && pid > 0 ? pid : null;
  } catch (e) {
    if (e.code === 'ENOENT') return null; // 还没写 owner：交给宽限期判断
    throw e;
  }
}

// 结束配置目录指向 chromeDir 的浏览器进程（主进程和各个子进程都带这个参数），返回结束了几个。
// 只认完整的 --user-data-dir=<路径> 参数，命令行里只是提到这个路径的进程不碰。
function reapBrowsers(chromeDir) {
  const flag = `--user-data-dir=${chromeDir}`;
  const out = execFileSync('ps', ['-Ao', 'pid=,command='], { encoding: 'utf8', maxBuffer: 64 << 20 });
  const pids = out.split('\n')
    .map((line) => line.trim().match(/^(\d+)\s+(.*)$/))
    .filter((m) => m && ` ${m[2]} `.includes(` ${flag} `))
    .map((m) => Number(m[1]));
  for (const pid of pids) {
    try {
      process.kill(pid, 'SIGKILL');
    } catch (e) {
      if (e.code !== 'ESRCH') throw e; // 已经自己退了不算错
    }
  }
  return pids.length;
}

// 回收主人已经不在的工作目录，返回 [{ name, browsers }]。不认识的文件和目录一律不碰。
function sweep(root, { now = Date.now() } = {}) {
  if (!fs.existsSync(root)) return [];
  const removed = [];
  for (const name of fs.readdirSync(root)) {
    const dir = path.join(root, name);
    if (!DIR_NAME.test(name) || !fs.statSync(dir).isDirectory()) continue;
    const pid = readOwner(dir);
    const garbage = pid ? !isAlive(pid) : now - fs.statSync(dir).mtimeMs > GRACE_MS;
    if (!garbage) continue;
    const browsers = reapBrowsers(path.join(dir, 'chrome'));
    fs.rmSync(dir, { recursive: true, force: true });
    removed.push({ name, browsers });
  }
  return removed;
}

module.exports = { ROOT, GRACE_MS, paths, create, remove, readNote, writeNote, sweep };
