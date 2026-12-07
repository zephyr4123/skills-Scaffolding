// 跑在 Rex 预览分栏里的进程，也是讲稿工作目录的唯一主人：启动时建，任何方式退出都删。
// 盯住讲稿，每次被整份替换就重新排版、截图、画满分栏；讲稿长于一屏就按分栏高度分页。
// 由 katex-pane start 启动：node pane.js <工作区根目录>（分栏 id 取自 Rex 注入的 REX_BLOCK）
// 环境变量：KATEX_PANE_ZOOM   每列多少 CSS 像素，越小字越大（默认 7）
//           KATEX_PANE_CHROME 浏览器可执行文件路径（默认用 katex-pane 下载的 chrome-headless-shell）
//           KATEX_PANE_LOG    排查用：每次渲染、出错各写一行 JSON 到这个文件
const fs = require('fs');
const workspace = require('./workspace');
const { firstHeading } = require('./text');
const { createScreen } = require('./screen');

const root = process.argv[2];
const blockId = process.env.REX_BLOCK;
if (!root || !blockId) {
  console.error('pane.js 由 katex-pane start 在 Rex 分栏里启动（需要工作区根目录参数和 REX_BLOCK）');
  process.exit(2);
}
const ZOOM = Number(process.env.KATEX_PANE_ZOOM) || 7;
const ws = workspace.create(root, blockId);
// 兜底：不管从哪条路退出都同步删掉工作目录。无头浏览器经管道挂在本进程上，本进程一退它也退
process.on('exit', () => workspace.remove(root, blockId));

// 日志只为排查；写不进（比如日志目录被清掉）不能拖垮渲染：停掉日志，原因放到状态栏
let logPath = process.env.KATEX_PANE_LOG;
let logError = '';
function log(event, data = {}) {
  if (!logPath) return;
  try {
    fs.appendFileSync(logPath, JSON.stringify({ t: new Date().toISOString(), pane: blockId, event, ...data }) + '\n');
  } catch (e) {
    logError = `⚠ 日志已停：${e.code || e.message} `;
    logPath = '';
  }
}

let cleanup = () => {}; // 打开了什么资源，就在这里登记怎么关
let quitting = false;
async function shutdown(code, message) {
  if (quitting) return;
  quitting = true;
  fs.unwatchFile(ws.note);
  await cleanup();
  workspace.remove(root, blockId);
  if (!message) process.exit(code);
  // 出错直接退出的话分栏会立刻关掉、人看不到原因：先把错误留在屏幕上，按任意键再关
  log('fatal', { error: message });
  process.stdout.write(`\r\nKaTeX 讲稿出错：${message}\r\n按任意键关闭\r\n`);
  if (process.stdin.isTTY) process.stdin.setRawMode(true);
  process.stdin.resume();
  process.stdin.once('data', () => process.exit(code));
}
// 分栏被关会收到 SIGHUP；正在等按键时再收到信号就直接退
for (const sig of ['SIGHUP', 'SIGTERM', 'SIGINT']) process.on(sig, () => (quitting ? process.exit(0) : shutdown(0)));
process.on('uncaughtException', (e) => shutdown(1, e.message));
process.on('unhandledRejection', (e) => shutdown(1, (e && e.message) || String(e)));

async function main() {
  // 第三方依赖在这里才加载：缺依赖时也能走到上面的出错显示
  const { toHtml } = require('./typeset');
  const { openShooter } = require('./shooter');

  let screen = null;
  let shooter = null; // 浏览器还没起来时终端的尺寸回答已经会到，refresh 要等它
  let pages = []; // [{ png, rows }]
  let idx = 0;
  let title = '';
  let rendering = false;
  let again = false;

  const draw = () => {
    const nav = pages.length > 1 ? `[${idx + 1}/${pages.length} j/k翻页] ` : '';
    screen.showImage(pages[idx].png, pages[idx].rows, `${logError}${nav}${title}`);
  };
  const onKey = (k) => {
    if (k === 'q' || k === '\x03') shutdown(0);
    else if (!pages.length) return;
    else if (k === ' ' || k === 'j' || k === '\x1b[B' || k === '\x1b[6~') { if (idx < pages.length - 1) { idx++; draw(); } }
    else if (k === 'k' || k === '\x1b[A' || k === '\x1b[5~') { if (idx > 0) { idx--; draw(); } }
    else if (k === 'g') { idx = 0; draw(); }
  };

  // 讲稿每次都整份重读、整份重画；上一版的图随 pages 被替换而丢弃，终端里的旧图画新图前先删
  // 终端答过尺寸才排版；终端一直不答（不支持这类查询）就等满 3 秒按默认尺寸排
  const startedAt = Date.now();
  const SIZE_WAIT_MS = 3000;
  async function refresh() {
    if (!shooter) return;
    if (!screen.term.known && Date.now() - startedAt < SIZE_WAIT_MS) return;
    if (rendering) { again = true; return; }
    rendering = true;
    try {
      do {
        again = false;
        const text = fs.readFileSync(ws.note, 'utf8');
        if (!text.trim()) {
          pages = [];
          screen.showText(`${logError}KaTeX 讲稿`, ['', '  讲稿还是空的：agent 用 katex-pane show 写进来，这里就会显示。']);
          continue;
        }
        const { term } = screen;
        const cssWidth = Math.round(term.cols * ZOOM);
        const rowCss = (ZOOM * term.cellH) / term.cellW; // 终端一行对应多少 CSS 像素
        const pageCss = Math.floor(Math.max(4, term.rows - 1) * rowCss); // 留一行给状态栏
        const started = Date.now();
        const shots = await shooter.shoot(toHtml(text, cssWidth), cssWidth, pageCss, 'hr');
        pages = shots.map((s) => ({ png: s.png, rows: Math.max(1, Math.round(s.heightCss / rowCss)), section: s.section }));
        // 停在最新一节的第一页：追加一节后直接看到新内容，往前翻还能看到前面的
        const latest = pages[pages.length - 1].section;
        idx = pages.findIndex((p) => p.section === latest);
        // 标题取最新一节的：讲稿是一节节追加的，状态栏该说现在讲到哪
        title = `${new Date().toLocaleTimeString()}  ${firstHeading(text.slice(text.lastIndexOf('\n---\n') + 1))}`;
        log('rendered', { term: { ...term }, pages: pages.length, ms: Date.now() - started });
        draw();
      } while (again);
    } catch (e) {
      log('render-failed', { error: e.message });
      screen.showText(`${logError}KaTeX 讲稿`, ['', `  渲染失败：${e.message}`]);
    } finally {
      rendering = false;
    }
  }

  screen = createScreen({ onKey, onResize: refresh });
  cleanup = () => screen.restore();
  shooter = await openShooter(ws.page, ws.chrome);
  cleanup = async () => {
    screen.restore();
    await shooter.close().catch((e) => log('browser-close-failed', { error: e.message }));
  };

  setTimeout(() => { if (!pages.length) refresh(); }, SIZE_WAIT_MS); // 兜底：终端一直不答尺寸也要显示
  await refresh();
  fs.watchFile(ws.note, { interval: 300 }, refresh);
}

main().catch((e) => shutdown(1, e.message));
