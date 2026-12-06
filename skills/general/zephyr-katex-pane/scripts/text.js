// 纯文本逻辑：找出 markdown 刚改的那一段、保护公式不被 markdown 误解析、按显示宽度截断。
// 不依赖任何第三方库，可以单独测试（见 text.test.js）。

const isHeading = (line) => /^#{1,6} /.test(line);

// 新旧两版逐行比较，取改动的行，向上下扩到空行或标题为界，再在前面补上所在小节的标题。
// 只删不增时返回 null：没有新内容可显示。
function changedSlice(oldText, newText) {
  // 末尾空行、换行的差别不算改动，否则最后一行对不上，会把整个后半截都当成改动
  const a = oldText.trimEnd().split('\n');
  const b = newText.trimEnd().split('\n');
  let top = 0;
  while (top < a.length && top < b.length && a[top] === b[top]) top++;
  let ea = a.length - 1;
  let eb = b.length - 1;
  while (ea >= top && eb >= top && a[ea] === b[eb]) { ea--; eb--; }
  if (eb < top) return null;
  let s = top;
  let e = eb;
  // 改动常连带空行：先跳过首尾空行再向外扩，否则会从空行扩进上一段；只加了空行就当没有新内容
  while (s <= e && b[s].trim() === '') s++;
  while (e >= s && b[e].trim() === '') e--;
  if (s > e) return null;
  while (s > 0 && b[s - 1].trim() !== '' && !isHeading(b[s])) s--;
  while (e < b.length - 1 && b[e + 1].trim() !== '' && !isHeading(b[e + 1])) e++;
  const part = b.slice(s, e + 1);
  if (!isHeading(part[0])) {
    let h = s - 1;
    while (h >= 0 && !isHeading(b[h])) h--;
    if (h >= 0) part.unshift(b[h], '');
  }
  return part.join('\n');
}

// 没有"旧版本"可比时的退路：从最后一个标题到文件末尾
function lastSection(text) {
  const lines = text.split('\n');
  let h = lines.length - 1;
  while (h > 0 && !isHeading(lines[h])) h--;
  return lines.slice(h).join('\n');
}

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

module.exports = { isHeading, changedSlice, lastSection, protectMath, restoreMath, fitWidth };
