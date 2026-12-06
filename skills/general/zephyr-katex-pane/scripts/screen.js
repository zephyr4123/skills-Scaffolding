// 终端这一侧：问分栏尺寸、用 kitty 图形协议画图、读按键、退出时复原终端。
// 只管显示，不知道讲稿、浏览器和 Rex。
const { fitWidth } = require('./text');

// CSI 16 t 问一个字符格子多少像素，CSI 18 t 问文本区多少行多少列。
// 新分栏刚建好时 ioctl 给的还是 80×24 默认值，以终端的回答为准；回答会晚到，所以随时收。
const SIZE_QUERY = '\x1b[16t\x1b[18t';
const CLEAR = '\x1b_Ga=d,d=A,q=2\x1b\\\x1b[2J\x1b[3J\x1b[H'; // 删掉本程序画过的图 + 清屏

// 从一段终端输入里认出尺寸回答，更新 term；返回 { matched, changed }
function parseSize(input, term) {
  const c = input.match(/\x1b\[6;(\d+);(\d+)t/);
  const t = input.match(/\x1b\[8;(\d+);(\d+)t/);
  let changed = false;
  if (c && (+c[1] !== term.cellH || +c[2] !== term.cellW)) { term.cellH = +c[1]; term.cellW = +c[2]; changed = true; }
  if (t && (+t[1] !== term.rows || +t[2] !== term.cols)) { term.rows = +t[1]; term.cols = +t[2]; changed = true; }
  return { matched: !!(c || t), changed };
}

function createScreen({ onKey, onResize }) {
  // known：终端回答过尺寸没有。新分栏刚建好时还没接上显示端，前几次问可能没人答，按默认值排会闪一下错版
  const term = { cellW: 8, cellH: 16, cols: process.stdout.columns || 80, rows: process.stdout.rows || 24, known: false };
  const ask = () => process.stdout.write(SIZE_QUERY);
  if (process.stdin.isTTY) process.stdin.setRawMode(true); // raw 模式：单键翻页；Ctrl-C 也变成普通按键，由 onKey 处理
  process.stdin.resume();
  process.stdin.on('data', (d) => {
    const input = d.toString('latin1');
    const size = parseSize(input, term);
    if (size.matched) {
      const first = !term.known;
      term.known = true;
      if (first) { clearInterval(timer); timer = setInterval(ask, 2000); }
      if (size.changed || first) onResize();
      return;
    }
    onKey(input);
  });
  // 拿到第一次回答前每 0.2 秒问一次；之后拖动分栏改大小不一定收得到 SIGWINCH，所以每 2 秒再问
  process.on('SIGWINCH', ask);
  let timer = setInterval(ask, 200);
  ask();

  const statusLine = (text) => `\x1b[2m${fitWidth(text, term.cols - 1)}\x1b[0m\r\n`;
  return {
    term,
    // 状态栏一行 + 一张图；c/r 让终端把图缩放到正好 cols 列 × rows 行
    showImage(png, rows, status) {
      const b64 = png.toString('base64');
      let out = CLEAR + statusLine(status);
      for (let i = 0; i < b64.length; i += 4096) {
        const more = i + 4096 < b64.length ? 1 : 0;
        const chunk = b64.slice(i, i + 4096);
        out += i === 0
          ? `\x1b_Ga=T,f=100,q=2,c=${term.cols},r=${rows},C=1,m=${more};${chunk}\x1b\\`
          : `\x1b_Gm=${more};${chunk}\x1b\\`;
      }
      process.stdout.write(out);
    },
    showText(status, lines) {
      process.stdout.write(CLEAR + statusLine(status) + lines.map((l) => `${l}\r\n`).join(''));
    },
    restore() {
      clearInterval(timer);
      process.removeListener('SIGWINCH', ask);
      process.stdout.write(CLEAR);
      if (process.stdin.isTTY) process.stdin.setRawMode(false);
    },
  };
}

module.exports = { parseSize, createScreen };
