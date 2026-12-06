// 纯文本逻辑：保护公式不被 markdown 误解析、取讲稿标题、按终端显示宽度截断。
// 不依赖任何第三方库，可以单独测试（见 text.test.js）。

// markdown-it 不认识公式，会把公式里的 _ * | 当成强调、表格语法。
// 所以先把代码（原样留给 markdown）和公式（交给 renderMath 出 HTML）换成占位符，
// markdown 渲染完再用 restoreMath 把公式 HTML 填回去。
function protectMath(src, renderMath) {
  const code = [];
  const math = [];
  let body = src.replace(/^```[\s\S]*?^```/gm, (m) => `@@CODE${code.push(m) - 1}@@`);
  body = body.replace(/`[^`\n]+`/g, (m) => `@@CODE${code.push(m) - 1}@@`);
  body = body.replace(/\$\$([\s\S]+?)\$\$|\$([^$\n]+?)\$/g, (m, display, inline) =>
    `@@MATH${math.push(renderMath(display || inline, !!display)) - 1}@@`);
  body = body.replace(/@@CODE(\d+)@@/g, (m, k) => code[+k]);
  return { body, math };
}

function restoreMath(html, math) {
  return html.replace(/@@MATH(\d+)@@/g, (m, k) => math[+k]);
}

// 讲稿第一个标题，放进状态栏；公式原样保留（状态栏是纯文字）
function firstHeading(text) {
  const m = text.match(/^#{1,6} +(.+)$/m);
  return m ? m[1].trim() : '';
}

// 终端里中日韩字符占两列。状态栏必须只占一行，折行会把图片往下挤。
function fitWidth(text, width) {
  let w = 0;
  let out = '';
  for (const ch of text) {
    const cw = ch.codePointAt(0) >= 0x2e80 ? 2 : 1;
    if (w + cw > width) break;
    out += ch;
    w += cw;
  }
  return out;
}

module.exports = { protectMath, restoreMath, firstHeading, fitWidth };
