// 跑在 Rex 分栏里的渲染器：盯住一个 markdown 文件，每次改动后把"刚改的那一段"连同所在小节标题
// 用 KaTeX 排版、本机无头 Chrome 截图，再用 kitty 图形协议画满当前分栏。全程本地，不联网。
// 一般不直接跑它，用同目录的 katex-pane start 开分栏。
// 用法：node render.js <markdown 文件>
// 环境变量：KATEX_PANE_ZOOM  每列多少 CSS 像素，越小字越大（默认 7）
//           KATEX_PANE_CHROME 浏览器可执行文件路径（默认找本机 Google Chrome）
//           KATEX_PANE_LOG   排查用：把尺寸、渲染耗时、错误按行写进这个文件
const fs = require('fs');
const os = require('os');
const path = require('path');
const { execFileSync } = require('child_process');
const katex = require('katex');
const MarkdownIt = require('markdown-it');
const { chromium } = require('playwright-core');
const { isHeading, changedSlice, lastSection, protectMath, restoreMath, fitWidth } = require('./text');

const file = path.resolve(process.argv[2] || '');
if (!process.argv[2] || !fs.existsSync(file)) {
  console.error('用法：node render.js <markdown 文件>');
  process.exit(2);
}
const ZOOM = Number(process.env.KATEX_PANE_ZOOM) || 7;
const DPR = 2;
const KATEX_CSS = 'file://' + require.resolve('katex/dist/katex.min.css');
// 每个进程一份临时 HTML，退出时删掉；KaTeX 的字体按相对路径加载，所以必须落成 file:// 页面
const TMP_HTML = path.join(os.tmpdir(), `zephyr-katex-pane-${process.pid}.html`);
const md = MarkdownIt({ html: true });

// 日志只为排查；写不进（比如日志目录被清掉）不能拖垮渲染：停掉日志，原因放到状态栏
let logPath = process.env.KATEX_PANE_LOG;
let logError = '';
function log(event, data) {
  if (!logPath) return;
  const line = JSON.stringify({ t: new Date().toISOString(), pid: process.pid, file, event, ...data });
  try {
    fs.appendFileSync(logPath, line + '\n');
  } catch (e) {
    logError = `⚠ 日志已停：${e.code || e.message} `;
    logPath = '';
  }
}

function renderMarkdown(src) {
  const { body, math } = protectMath(src, (tex, displayMode) => {
    try {
      return katex.renderToString(tex, { displayMode, throwOnError: true });
    } catch (e) {
      return `<span class="err">KaTeX 出错：${e.message.replace(/</g, '&lt;')}</span>`;
    }
  });
  return restoreMath(md.render(body), math);
}

// 启动时没有"旧版本"可比：拿最近一次改到这个文件的 commit 之前的版本来比，显示那次加的内容
function initialSlice(text) {
  try {
    const dir = path.dirname(file);
    const git = (args) => execFileSync('git', ['-C', dir, ...args], { encoding: 'utf8', maxBuffer: 64 << 20 });
    const rel = git(['ls-files', '--full-name', file]).trim();
    const hash = rel && git(['log', '-1', '--format=%H', '--', file]).trim();
    if (hash) {
      // 旧版本不能 trim：去掉末尾换行后最后一行对不上，会把整个文件后半截都当成改动
      const slice = changedSlice(git(['show', `${hash}~1:${rel}`]), text);
      if (slice) return slice;
    }
  } catch (e) {
    log('initial-slice-fallback', { error: e.message }); // 不在 git 里、或文件是第一次提交：退回显示末尾一节
  }
  return lastSection(text);
}

// 终端尺寸：CSI 16 t 问字符格子多少像素，CSI 18 t 问文本区多少行多少列。
// 新分栏刚建好时 ioctl 给的行列可能还是默认值，以终端的回答为准；回答可能晚到，所以随时收。
const SIZE_QUERY = '\x1b[16t\x1b[18t';
function parseSize(text, term) {
  const c = text.match(/\x1b\[6;(\d+);(\d+)t/);
  const t = text.match(/\x1b\[8;(\d+);(\d+)t/);
  let changed = false;
  if (c && (+c[1] !== term.cellH || +c[2] !== term.cellW)) { term.cellH = +c[1]; term.cellW = +c[2]; changed = true; }
  if (t && (+t[1] !== term.rows || +t[2] !== term.cols)) { term.rows = +t[1]; term.cols = +t[2]; changed = true; }
  return { matched: !!(c || t), changed };
}

// 先删掉本程序画过的图、清屏，再画状态栏和这一页。c/r 让终端把图缩放到正好 cols 列 × rows 行。
function showImage(png, cols, rows, status) {
  const b64 = png.toString('base64');
  let out = '\x1b_Ga=d,d=A,q=2\x1b\\\x1b[2J\x1b[3J\x1b[H';
  out += `\x1b[2m${status}\x1b[0m\r\n`;
  for (let i = 0; i < b64.length; i += 4096) {
    const more = i + 4096 < b64.length ? 1 : 0;
    const chunk = b64.slice(i, i + 4096);
    out += i === 0
      ? `\x1b_Ga=T,f=100,q=2,c=${cols},r=${rows},C=1,m=${more};${chunk}\x1b\\`
      : `\x1b_Gm=${more};${chunk}\x1b\\`;
  }
  process.stdout.write(out);
}

async function launchBrowser() {
  const exe = process.env.KATEX_PANE_CHROME;
  try {
    return await chromium.launch(exe ? { executablePath: exe } : { channel: 'chrome' });
  } catch (e) {
    throw new Error(`启动浏览器失败（${e.message.split('\n')[0]}）。请安装 Google Chrome，或设 KATEX_PANE_CHROME=浏览器路径`);
  }
}

function pageHtml(slice, cssWidth) {
  return `<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="${KATEX_CSS}">
<style>
html,body{margin:0;background:#fff}
body{padding:10px 14px;color:#1d1d1f;font:15px/1.65 "PingFang SC","Helvetica Neue",sans-serif;box-sizing:border-box;width:${cssWidth}px}
h1,h2,h3,h4{margin:.3em 0 .5em;line-height:1.3} h3{font-size:18px} h4{font-size:16px}
table{border-collapse:collapse;margin:.6em 0} td,th{border:1px solid #ccc;padding:3px 8px}
code{background:#f3f3f3;padding:0 3px;border-radius:3px} pre{background:#f3f3f3;padding:8px;white-space:pre-wrap}
.katex-display{margin:.6em 0;overflow:hidden} .err{color:#c00}
</style><body>${renderMarkdown(slice)}</body>`;
}

async function main() {
  if (process.stdin.isTTY) process.stdin.setRawMode(true);
  process.stdin.resume();
  const term = { cellW: 8, cellH: 16, cols: process.stdout.columns || 80, rows: process.stdout.rows || 24 };
  const browser = await launchBrowser();
  const page = await browser.newPage({ deviceScaleFactor: DPR });

  let last = fs.readFileSync(file, 'utf8');
  let current = null; // 当前显示的那段 markdown，尺寸变了要按它重排
  let pages = []; // 长内容按分栏高度切页：[{ png, rows }]
  let idx = 0;
  let title = '';
  let notice = ''; // 读文件失败之类的提示，下次渲染成功就清掉
  let busy = false;
  let pending = null;

  function draw() {
    if (!pages.length) return;
    const nav = pages.length > 1 ? `[${idx + 1}/${pages.length} j/k翻页] ` : '';
    showImage(pages[idx].png, term.cols, pages[idx].rows, fitWidth(`${logError}${notice}${nav}${title}`, term.cols - 1));
  }

  async function render(slice) {
    if (busy) { pending = slice; return; }
    busy = true;
    const started = Date.now();
    try {
      current = slice;
      const cssWidth = Math.round(term.cols * ZOOM);
      const rowCss = (ZOOM * term.cellH) / term.cellW; // 终端一行对应多少 CSS 像素
      const pageCss = Math.floor(Math.max(4, term.rows - 1) * rowCss); // 留一行给状态栏
      fs.writeFileSync(TMP_HTML, pageHtml(slice, cssWidth));
      await page.setViewportSize({ width: cssWidth, height: pageCss });
      await page.goto('file://' + TMP_HTML);
      await page.evaluate(() => document.fonts.ready);
      const total = await page.evaluate(() => document.documentElement.scrollHeight);
      const next = [];
      for (let y = 0; y < total; y += pageCss) {
        const h = Math.min(pageCss, total - y);
        const png = await page.screenshot({ fullPage: true, clip: { x: 0, y, width: cssWidth, height: h } });
        next.push({ png, rows: Math.max(1, Math.round(h / rowCss)) });
      }
      pages = next;
      idx = 0;
      notice = '';
      title = `${new Date().toLocaleTimeString()}  ${(slice.split('\n').find(isHeading) || '').replace(/^#+ /, '')}`;
      log('rendered', { term: { ...term }, pages: next.length, ms: Date.now() - started }); // 先记日志：写失败的提示要在这次画出来
      draw();
    } catch (e) {
      log('render-failed', { error: e.message, term: { ...term } });
      process.stdout.write(`\r\n渲染失败：${e.message}\r\n`);
    } finally {
      busy = false;
      if (pending) { const p = pending; pending = null; render(p); }
    }
  }

  let quitting = false;
  async function quit() {
    if (quitting) return;
    quitting = true;
    fs.unwatchFile(file);
    fs.rmSync(TMP_HTML, { force: true });
    if (process.stdin.isTTY) process.stdin.setRawMode(false);
    process.stdout.write('\x1b_Ga=d,d=A,q=2\x1b\\');
    await browser.close().catch((e) => log('browser-close-failed', { error: e.message }));
    process.exit(0);
  }
  // 分栏被关掉时收到 SIGHUP；不处理的话无头 Chrome 可能留成孤儿进程
  for (const sig of ['SIGHUP', 'SIGTERM', 'SIGINT']) process.on(sig, quit);

  // raw 模式下 Ctrl-C 不发信号，要自己认；终端对尺寸查询的回答也从这里进来
  process.stdin.on('data', (d) => {
    const k = d.toString('latin1');
    const size = parseSize(k, term);
    if (size.matched) { if (size.changed && current) render(current); return; }
    if (k === '\x03' || k === 'q') quit();
    else if (k === ' ' || k === 'j' || k === '\x1b[B' || k === '\x1b[6~') { if (idx < pages.length - 1) { idx++; draw(); } }
    else if (k === 'k' || k === '\x1b[A' || k === '\x1b[5~') { if (idx > 0) { idx--; draw(); } }
    else if (k === 'g') { idx = 0; draw(); }
  });

  // 拖动分栏改大小时不一定收得到 SIGWINCH，所以每 2 秒也问一次
  process.on('SIGWINCH', () => process.stdout.write(SIZE_QUERY));
  setInterval(() => process.stdout.write(SIZE_QUERY), 2000);
  process.stdout.write(SIZE_QUERY);
  await new Promise((r) => setTimeout(r, 300)); // 给终端一点时间回答尺寸，免得第一张按默认尺寸排

  await render(initialSlice(last));

  fs.watchFile(file, { interval: 400 }, () => {
    let now;
    try {
      now = fs.readFileSync(file, 'utf8');
    } catch (e) {
      // 编辑器"写临时文件再改名"保存时会短暂读不到，提示在状态栏，等下次改动
      log('read-failed', { error: e.message });
      notice = `⚠ 读不到文件：${e.code || e.message} `;
      draw();
      return;
    }
    if (now === last) return;
    const slice = changedSlice(last, now);
    last = now;
    if (slice) render(slice);
  });
}

// 出错直接退出的话分栏会立刻关掉，人看不到原因：先把错误留在屏幕上，按任意键再关
main().catch((e) => {
  log('fatal', { error: e.message });
  fs.rmSync(TMP_HTML, { force: true });
  process.stdout.write(`\r\nKaTeX 预览启动失败：${e.message}\r\n按任意键关闭\r\n`);
  if (process.stdin.isTTY) process.stdin.setRawMode(true);
  process.stdin.resume();
  process.stdin.once('data', () => process.exit(1));
});
