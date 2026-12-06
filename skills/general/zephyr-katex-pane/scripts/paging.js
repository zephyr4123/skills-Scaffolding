// 把整页高度切成若干截图区间：每个分节起点（讲稿里的分隔线）强制从新的一页开始，节内按页高切。
// 这样追加一节后，右栏能直接停在新一节的第一页。纯计算，不碰浏览器，单独可测（见 paging.test.js）。
function pageRanges(total, pageCss, breaks = []) {
  if (!(pageCss > 0)) throw new Error(`页高必须大于 0：${pageCss}`);
  const inside = [...new Set(breaks)].filter((y) => y > 0 && y < total).sort((a, b) => a - b);
  const starts = [0, ...inside];
  const ranges = [];
  starts.forEach((start, section) => {
    const end = section + 1 < starts.length ? starts[section + 1] : total;
    for (let y = start; y < end; y += pageCss) ranges.push({ y, height: Math.min(pageCss, end - y), section });
  });
  return ranges;
}

module.exports = { pageRanges };
