const fs = require('fs');
const path = require('path');
const DIR = 'D:/codex/manggo-pro-client/mobile-ui-mockups';

const read = (n) => fs.readFileSync(path.join(DIR, n), 'utf8');
const extractStyle = (h) => { const m = h.match(/<style[^>]*>([\s\S]*?)<\/style>/); return m ? m[1] : ''; };
const extractBody = (h) => { const m = h.match(/<body[^>]*>([\s\S]*?)<\/body>/); return m ? m[1] : ''; };
const extractRootVars = (css) => { let v = []; const re = /:root\s*\{([^}]*)\}/g; let mm; while ((mm = re.exec(css))) v.push(mm[1]); return v.join('\n'); };
const stripRoot = (css) => css.replace(/:root\s*\{[^}]*\}/g, '');

// extract all <symbol id="...">...</symbol> icon definitions (they live outside .device in source bodies)
function extractSymbols(html) {
  const out = []; const re = /<symbol\s+id="([^"]+)"[\s\S]*?<\/symbol>/g; let m;
  while ((m = re.exec(html))) out.push({ id: m[1], tag: m[0] });
  return out;
}

// extract Nth <div class="device">...</div> via tag-stack matching
function extractDevices(bodyHtml) {
  const re = /<div class="device"/g;
  const devs = []; let m;
  while ((m = re.exec(bodyHtml))) {
    const open = bodyHtml.indexOf('<div', m.index);
    let p = open, depth = 0, end = -1;
    while (p < bodyHtml.length) {
      if (bodyHtml.startsWith('<div', p)) { depth++; p = bodyHtml.indexOf('>', p) + 1; }
      else if (bodyHtml.startsWith('</div>', p)) { depth--; p += 6; if (depth === 0) { end = p; break; } }
      else p++;
    }
    if (end > 0) devs.push(bodyHtml.slice(open, end));
  }
  return devs;
}

const platforms = [
  { key: 'iOS', sub: 'Flutter · Apple HIG', cls: 'pf-ios', light: 'ios-manggo-pro.html', dark: 'ios-manggo-pro-dark.html' },
  { key: 'Android', sub: 'Flutter · Material 3', cls: 'pf-and', light: 'android-manggo-pro.html', dark: 'android-manggo-pro-dark.html' },
  { key: 'HarmonyOS', sub: 'ArkTS · ArkUI NEXT', cls: 'pf-hm', light: 'harmonyos-manggo-pro.html', dark: 'harmonyos-manggo-pro-dark.html' },
];

let rootBlocks = '';
let scopeBlocks = '';
const devsCache = {};
const symMap = new Map(); // dedupe icon symbols by id across platforms
for (const p of platforms) {
  const lHtml = read(p.light);
  const dHtml = read(p.dark);
  for (const s of extractSymbols(lHtml)) if (!symMap.has(s.id)) symMap.set(s.id, s.tag);
  for (const s of extractSymbols(dHtml)) if (!symMap.has(s.id)) symMap.set(s.id, s.tag);
  const lCss = extractStyle(lHtml);
  const dCss = extractStyle(dHtml);
  const lVars = extractRootVars(lCss).trim();
  const dVars = extractRootVars(dCss).trim();
  const lRest = stripRoot(lCss).trim();
  const dRest = stripRoot(dCss).trim();
  rootBlocks += `.${p.cls}{\n${lVars}\n}\n`;
  rootBlocks += `.${p.cls}.dark{\n${dVars}\n}\n`;
  // dark scope declared AFTER light scope so it wins the cascade (same specificity)
  scopeBlocks += `@scope (.${p.cls}) {\n${lRest}\n}\n`;
  scopeBlocks += `@scope (.${p.cls}.dark) {\n${dRest}\n}\n`;
  devsCache[p.cls] = {
    light: extractDevices(extractBody(read(p.light))),
    dark: extractDevices(extractBody(read(p.dark))),
  };
}

// ---- master HTML ----
function colHtml(plat, mode) {
  const arr = devsCache[plat.cls][mode];
  return `    <div class="doc-col">
    <div class="doc-col-h">${plat.key}<span>${plat.sub}</span></div>
    <div class="${plat.cls}${mode === 'dark' ? ' dark' : ''}">
      ${arr.join('\n')}
    </div>
  </div>`;
}
const lightCols = platforms.map(p => colHtml(p, 'light')).join('\n');
const darkCols = platforms.map(p => colHtml(p, 'dark')).join('\n');
// hidden svg defs so <use href="#i-..."> resolves inside the merged document
const symDefs = `<svg style="display:none" aria-hidden="true">\n${[...symMap.values()].join('\n')}\n</svg>`;

const master = `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Manggo Pro · 移动端三平台高保真设计稿（合并版）</title>
<style>
  *{box-sizing:border-box}
  body{margin:0;background:#F3F4F6;color:#15181B;font-family:-apple-system,"PingFang SC","Microsoft YaHei",system-ui,sans-serif}
  .wrap{max-width:1320px;margin:0 auto;padding:40px 28px 90px}
  .doc-head{background:#fff;border:1px solid #E6E8EB;border-radius:20px;padding:28px 32px;margin-bottom:36px;box-shadow:0 10px 30px -18px rgba(0,0,0,.25)}
  .doc-head h1{margin:0 0 6px;font-size:26px;letter-spacing:.3px}
  .doc-head p{margin:0;color:#5b6168;font-size:13.5px;line-height:1.7}
  .doc-tokens{display:flex;flex-wrap:wrap;gap:10px;margin-top:18px}
  .doc-chip{display:inline-flex;align-items:center;gap:8px;background:#F6F8F7;border:1px solid #E6E8EB;border-radius:999px;padding:6px 13px;font-size:12px;color:#2a2e33}
  .doc-sw{width:14px;height:14px;border-radius:4px;border:1px solid rgba(0,0,0,.12)}
  .doc-h{font-size:19px;margin:38px 0 18px;display:flex;align-items:center;gap:10px}
  .doc-h .doc-tag{font-size:11px;font-weight:600;padding:3px 10px;border-radius:999px}
  .doc-tag.l{background:#E6F6EE;color:#1c8f5a}
  .doc-tag.d{background:#211f24;color:#cfd2d6}
  .doc-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:26px;align-items:start}
  .doc-col{background:#fff;border:1px solid #E6E8EB;border-radius:18px;padding:18px 14px 26px}
  .doc-col-h{text-align:center;font-size:15px;font-weight:700;margin-bottom:14px}
  .doc-col-h span{display:block;font-size:11px;font-weight:500;color:#8a9099;margin-top:2px}
  /* override platform inner layout to vertical stack */
  .doc-grid .pf-ios,.doc-grid .pf-and,.doc-grid .pf-hm{display:flex;flex-direction:column;align-items:center;gap:20px}
  ${rootBlocks}
  ${scopeBlocks}
</style>
</head>
<body>
${symDefs}
<div class="wrap">
  <header class="doc-head">
    <h1>Manggo Pro · 移动端三平台高保真设计稿</h1>
    <p>单一文件合并 iOS / Android / HarmonyOS NEXT 三端，含「浅色外观」与「深色外观」两套主题。主色统一芒果绿 #2ECC71、辅色芒果橙 #EA580C（与 Manggo Pro 桌面端品牌色一致）；平台差异仅保留组件形状、字体与导航语言（HIG / Material 3 / ArkUI）。每端 6 个核心屏：翻译主页、语言选择、历史、生词本、设置、OCR。还原约束详见 design-spec.html。</p>
    <div class="doc-tokens">
      <span class="doc-chip"><span class="doc-sw" style="background:#2ECC71"></span>Primary 芒果绿 #2ECC71</span>
      <span class="doc-chip"><span class="doc-sw" style="background:#EA580C"></span>Accent 芒果橙 #EA580C</span>
      <span class="doc-chip"><span class="doc-sw" style="background:#FFFFFF;border:1px solid #d8dce0"></span>Light BG #FFFFFF</span>
      <span class="doc-chip"><span class="doc-sw" style="background:#0B0C0E"></span>Dark BG #0B0C0E</span>
      <span class="doc-chip"><span class="doc-sw" style="background:#FFE9D6"></span>Surface Tint</span>
      <span class="doc-chip">字体 · SF Pro / Roboto / HarmonyOS Sans</span>
    </div>
  </header>

  <h2 class="doc-h">浅色外观 Light <span class="doc-tag l">Light</span></h2>
  <div class="doc-grid">
    ${lightCols}
  </div>

  <h2 class="doc-h">深色外观 Dark <span class="doc-tag d">Dark</span></h2>
  <div class="doc-grid">
    ${darkCols}
  </div>
</div>
</body>
</html>`;
fs.writeFileSync(path.join(DIR, 'manggo-pro-mobile-design.html'), master);

// ---- board HTML (3 platforms side by side, same screen per row) ----
function boardHtml(mode) {
  const rows = [];
  const count = devsCache['pf-ios'][mode].length;
  for (let i = 0; i < count; i++) {
    const cells = platforms.map(p => `<div class="${p.cls}${mode === 'dark' ? ' dark' : ''}">${devsCache[p.cls][mode][i]}</div>`).join('\n');
    rows.push(`<div class="cmp-row"><div class="cmp-label">${SCREENS[i]}</div><div class="cmp-cells">${cells}</div></div>`);
  }
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>board</title>
  <style>
    *{box-sizing:border-box}
    body{margin:0;background:${mode === 'dark' ? '#0B0C0E' : '#F3F4F6'};padding:30px}
    .cmp-row{display:flex;flex-direction:column;align-items:center;margin-bottom:26px}
    .cmp-label{color:${mode === 'dark' ? '#cfd2d6' : '#5b6168'};font:600 13px -apple-system,"PingFang SC",sans-serif;margin-bottom:10px;letter-spacing:.4px}
    .cmp-cells{display:flex;gap:18px;justify-content:center}
    ${rootBlocks}
    ${scopeBlocks}
  </style></head><body>${symDefs}
${rows.join('\n')}</body></html>`;
}
const SCREENS = ['翻译主页', '语言选择', '历史记录', '生词本', '设置', 'OCR 拍照/选图'];
fs.writeFileSync(path.join(DIR, '_board-light.html'), boardHtml('light'));
fs.writeFileSync(path.join(DIR, '_board-dark.html'), boardHtml('dark'));

console.log('master + boards generated; devices per platform:', devsCache['pf-ios'].light.length, devsCache['pf-ios'].dark.length);
