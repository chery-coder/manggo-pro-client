const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright-core');

const dir = 'D:/codex/manggo-pro-client/mobile-ui-mockups';
const EXEC = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const slugs = ['translate','language','history','vocab','settings','ocr'];
const platforms = ['ios','android','harmonyos'];

(async () => {
  const browser = await chromium.launch({
    executablePath: EXEC,
    headless: true,
    args: ['--no-sandbox','--disable-gpu','--force-color-profile=srgb']
  });

  for (const theme of ['light','dark']) {
    const outDir = path.join(dir, 'png', theme);
    fs.mkdirSync(outDir, { recursive: true });
    for (const plat of platforms) {
      const file = theme === 'light' ? `${plat}-manggo-pro.html` : `${plat}-manggo-pro-dark.html`;
      const url = 'file://' + path.join(dir, file);
      const ctx = await browser.newContext({ viewport: { width: 1280, height: 1500 }, deviceScaleFactor: 3, colorScheme: theme === 'dark' ? 'dark' : 'light' });
      const page = await ctx.newPage();
      await page.goto(url, { waitUntil: 'networkidle' });
      await page.waitForTimeout(350);

      // board overview
      await page.screenshot({ path: path.join(outDir, `${plat}-board.png`), fullPage: true });

      const devices = await page.$$('.device');
      for (let i = 0; i < devices.length; i++) {
        const el = devices[i];
        const slug = slugs[i] || String(i + 1);
        await el.screenshot({ path: path.join(outDir, `${plat}-${slug}.png`) });
      }
      console.log(theme, plat, 'devices:', devices.length);
      await ctx.close();
    }
  }
  await browser.close();
  console.log('DONE');
})().catch(e => { console.error(e); process.exit(1); });
