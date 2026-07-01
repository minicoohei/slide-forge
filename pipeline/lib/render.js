// 汎用: 任意のデッキHTMLの各 .slide / 各 .frame を 1536x1080 PNG にレンダ。
// 使い方: node render.js <html_path> <out_dir> [selector] [w] [h]
//   例) node render.js OUT/deck_master.html OUT/render .slide 1536 1024
// http.server を内部起動せず、file:// で開く（依存最小）。相対アセットは html と同階層基準。
const { chromium } = require("playwright");
const path = require("path");

(async () => {
  const [htmlPath, outDir, selector = ".slide", w = "1536", h = "1024"] = process.argv.slice(2);
  if (!htmlPath || !outDir) {
    console.error("usage: node render.js <html> <out_dir> [selector] [w] [h]");
    process.exit(2);
  }
  const fs = require("fs");
  fs.mkdirSync(outDir, { recursive: true });
  const url = "file://" + path.resolve(htmlPath);
  const browser = await chromium.launch({ args: ["--no-sandbox"] });
  const page = await browser.newPage({
    viewport: { width: parseInt(w), height: parseInt(h) + 80 },
    deviceScaleFactor: 2,
  });
  await page.goto(url, { waitUntil: "networkidle" });
  await page.waitForTimeout(500);
  const els = await page.$$(selector);
  console.log("slides:", els.length);
  for (let i = 0; i < els.length; i++) {
    const n = String(i + 1).padStart(2, "0");
    await els[i].scrollIntoViewIfNeeded();
    await page.waitForTimeout(100);
    await els[i].screenshot({ path: path.join(outDir, `p${n}.png`) });
  }
  await browser.close();
  console.log("done:", outDir);
})();
