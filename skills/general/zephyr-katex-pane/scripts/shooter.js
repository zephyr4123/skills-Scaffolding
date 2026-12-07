// 截图：无头浏览器把一页 HTML 按固定宽度切成若干张等高的 PNG。
// 浏览器默认用 Playwright 配套的 chrome-headless-shell（katex-pane 装在本 skill 的缓存目录，经 PLAYWRIGHT_BROWSERS_PATH 指过来），
// 不借用本机 Google Chrome：macOS 会把借用的无头进程登记成"Google Chrome"这个 App，用户点 Dock 图标只会激活它，看起来打不开。
// 只管 HTML → 图片，不知道讲稿、终端和 Rex。页面文件和浏览器配置目录都用调用方给的路径（工作目录里），
// 随工作目录一起回收；浏览器进程因此也能按配置目录认领（见 workspace.sweep）。
const fs = require('fs');
const { chromium } = require('playwright-core');
const { pageRanges } = require('./paging');

const DPR = 2;

async function openShooter(pagePath, profileDir) {
  const exe = process.env.KATEX_PANE_CHROME;
  let context;
  try {
    context = await chromium.launchPersistentContext(profileDir, {
      ...(exe ? { executablePath: exe } : {}), // 不指定时 Playwright 在无头模式下用 chrome-headless-shell
      deviceScaleFactor: DPR,
    });
  } catch (e) {
    throw new Error(`启动浏览器失败（${e.message.split('\n')[0]}）。浏览器由 katex-pane 首次使用时下载到 ~/.cache/zephyr-katex-pane/browsers，删掉该目录再开会重下；也可设 KATEX_PANE_CHROME=浏览器路径`);
  }
  const page = context.pages()[0] || (await context.newPage());
  return {
    // breakSelector：匹配到的元素处强制换页（讲稿用分隔线分节）；每张图带上它属于第几节
    async shoot(html, cssWidth, pageCss, breakSelector) {
      fs.writeFileSync(pagePath, html);
      await page.setViewportSize({ width: cssWidth, height: pageCss });
      await page.goto('file://' + pagePath);
      await page.evaluate(() => document.fonts.ready);
      const { total, breaks } = await page.evaluate((sel) => ({
        total: document.documentElement.scrollHeight,
        breaks: sel ? [...document.querySelectorAll(sel)].map((el) => Math.floor(el.getBoundingClientRect().top + window.scrollY)) : [],
      }), breakSelector);
      const shots = [];
      for (const { y, height, section } of pageRanges(total, pageCss, breaks)) {
        shots.push({ png: await page.screenshot({ fullPage: true, clip: { x: 0, y, width: cssWidth, height } }), heightCss: height, section });
      }
      return shots;
    },
    close: () => context.close(),
  };
}

module.exports = { openShooter };
