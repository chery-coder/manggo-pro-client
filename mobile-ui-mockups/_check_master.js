const path = require('path');
const { chromium } = require('playwright-core');
const dir = 'D:/codex/manggo-pro-client/mobile-ui-mockups';
const EXEC = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
(async () => {
  const browser = await chromium.launch({ executablePath: EXEC, headless: true, args: ['--no-sandbox', '--disable-gpu'] });
  const ctx = await browser.newContext({ viewport: { width: 1400, height: 1100 }, deviceScaleFactor: 2 });
  const page = await ctx.newPage();
  await page.goto('file://' + path.join(dir, 'manggo-pro-mobile-design.html'), { waitUntil: 'networkidle' });
  await page.waitForTimeout(400);
  const diag = await page.evaluate(() => {
    const darkCol = document.querySelector('.grid3:nth-of-type(2) .pf-ios.dark') || document.querySelectorAll('.pf-ios.dark')[0];
    const dev = darkCol && darkCol.querySelector('.device');
    const cs = dev ? getComputedStyle(dev) : null;
    const h2s = [...document.querySelectorAll('.section-h')].map(e => e.textContent.trim().slice(0, 12));
    return {
      h2s,
      darkContainers: document.querySelectorAll('.pf-ios.dark').length,
      devBg: cs ? cs.background.slice(0, 80) : 'no device',
      scrollH: document.body.scrollHeight,
    };
  });
  console.log(JSON.stringify(diag, null, 1));
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await page.waitForTimeout(300);
  await page.screenshot({ path: path.join(dir, '_check-master-bottom.png') });
  await browser.close();
  console.log('saved');
})().catch((e) => { console.error(e); process.exit(1); });
