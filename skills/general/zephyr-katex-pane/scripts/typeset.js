// 排版：讲稿 markdown → 一整页 HTML（KaTeX 公式 + markdown 正文）。只出字符串，不碰文件和浏览器。
const katex = require('katex');
const MarkdownIt = require('markdown-it');
const { protectMath, restoreMath } = require('./text');

const md = MarkdownIt({ html: true });
// KaTeX 字体按 CSS 里的相对路径加载，所以样式表用 file:// 绝对地址引用，页面也必须是 file:// 打开
const KATEX_CSS = 'file://' + require.resolve('katex/dist/katex.min.css');

function renderMath(tex, displayMode) {
  try {
    return katex.renderToString(tex, { displayMode, throwOnError: true });
  } catch (e) {
    return `<span class="err">KaTeX 出错：${e.message.replace(/</g, '&lt;')}</span>`; // 错在哪直接画在讲稿里
  }
}

function toHtml(markdown, cssWidth) {
  const { body, math } = protectMath(markdown, renderMath);
  return `<!doctype html><meta charset="utf-8"><link rel="stylesheet" href="${KATEX_CSS}">
<style>
html,body{margin:0;background:#fff}
body{padding:10px 14px;color:#1d1d1f;font:15px/1.65 "PingFang SC","Helvetica Neue",sans-serif;box-sizing:border-box;width:${cssWidth}px}
h1,h2,h3,h4{margin:.3em 0 .5em;line-height:1.3} h1,h2,h3{font-size:18px} h4{font-size:16px}
table{border-collapse:collapse;margin:.6em 0} td,th{border:1px solid #ccc;padding:3px 8px}
code{background:#f3f3f3;padding:0 3px;border-radius:3px} pre{background:#f3f3f3;padding:8px;white-space:pre-wrap}
.katex-display{margin:.6em 0;overflow:hidden} .err{color:#c00}
</style><body>${restoreMath(md.render(body), math)}</body>`;
}

module.exports = { toHtml };
