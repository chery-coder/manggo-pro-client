const path = require('path');
const { chromium } = require('playwright-core');

const dir = 'D:/codex/manggo-pro-client/mobile-ui-mockups';
const EXEC = 'C:/Program Files/Google/Chrome/Application/chrome.exe';

(async () => {
  const browser = await chromium.launch({
    executablePath: EXEC,
    headless: true,
    args: ['--no-sandbox', '--disable-gpu', '--force-color-profile=srgb'],
  });
  for (const theme of ['light', 'dark']) {
    const url = 'file://' + path.join(dir, `_board-${theme}.html`);
    const ctx = await browser.newContext({
      viewport: { width: 1080, height: 1600 },
      deviceScaleFactor: 3,
      colorScheme: theme === 'dark' ? 'dark' : 'light',
    });
    const page = await ctx.newPage();
    await page.goto(url, { waitUntil: 'networkidle' });
    await page.waitForTimeout(400);
    const out = path.join(dir, 'png', `board-all-${theme}.png`);
    await page.screenshot({ path: out, fullPage: true });
    console.log('rendered', out);
    await ctx.close();
  }
  await browser.close();
  console.log('DONE');
})().catch((e) => { console.error(e); process.exit(1); });
