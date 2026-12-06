// 截图：本机无头 Chrome 把一页 HTML 按固定宽度切成若干张等高的 PNG。
// 只管 HTML → 图片，不知道讲稿、终端和 Rex。页面文件和浏览器配置目录都用调用方给的路径（工作目录里），
// 随工作目录一起回收；浏览器进程因此也能按配置目录认领（见 workspace.sweep）。
const fs = require('fs');
const { chromium } = require('playwright-core');

const DPR = 2;

async function openShooter(pagePath, profileDir) {
  const exe = process.env.KATEX_PANE_CHROME;
  let context;
  try {
    context = await chromium.launchPersistentContext(profileDir, {
      ...(exe ? { executablePath: exe } : { channel: 'chrome' }),
      deviceScaleFactor: DPR,
    });
  } catch (e) {
    throw new Error(`启动浏览器失败（${e.message.split('\n')[0]}）。请安装 Google Chrome，或设 KATEX_PANE_CHROME=浏览器路径`);
  }
  const page = context.pages()[0] || (await context.newPage());
  return {
    async shoot(html, cssWidth, pageCss) {
      fs.writeFileSync(pagePath, html);
      await page.setViewportSize({ width: cssWidth, height: pageCss });
      await page.goto('file://' + pagePath);
      await page.evaluate(() => document.fonts.ready);
      const total = await page.evaluate(() => document.documentElement.scrollHeight);
      const shots = [];
      for (let y = 0; y < total; y += pageCss) {
        const height = Math.min(pageCss, total - y);
        shots.push({ png: await page.screenshot({ fullPage: true, clip: { x: 0, y, width: cssWidth, height } }), heightCss: height });
      }
      return shots;
    },
    close: () => context.close(),
  };
}

module.exports = { openShooter };
