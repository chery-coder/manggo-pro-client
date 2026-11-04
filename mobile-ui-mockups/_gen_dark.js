const fs = require('fs');
const path = require('path');
const dir = 'D:/codex/manggo-pro-client/mobile-ui-mockups';

const darkRoot = {
  ios: `:root{
    --primary:#2ECC71;
    --primary-press:#27AE60;
    --primary-deep:#1E8449;
    --on-primary:#FFFFFF;
    --primary-bg:#0E2A1D;
    --primary-soft:#0E2419;
    --accent:#EA580C;
    --accent-bg:#2A1A0E;
    --danger:#FF6B6B;
    --bg:#0F1113;
    --bg-2:#15181B;
    --surface:#1C1E22;
    --surface-2:#262A2F;
    --surface-3:#30353B;
    --sep:rgba(255,255,255,.10);
    --sep-2:rgba(255,255,255,.06);
    --label:#EDEFF1;
    --label-2:rgba(237,240,241,.80);
    --label-3:rgba(237,240,241,.62);
    --radius-lg:24px;
    --radius-md:18px;
    --radius-sm:13px;
    --radius-xs:10px;
    --font:"SF Pro Display","SF Pro Text",-apple-system,BlinkMacSystemFont,"PingFang SC","Helvetica Neue",sans-serif;
    --shadow-card:0 1px 3px rgba(0,0,0,.45),0 6px 18px -10px rgba(0,0,0,.55);
    --shadow-float:0 14px 34px -8px rgba(0,0,0,.6);
    --viewfinder-bg:linear-gradient(160deg,#0E140D,#0A0D09);
    --toggle-off:#30353B;
    --shutter-ring:#3A3F45;
    --dock-bg:rgba(28,30,34,.82);
  }`,
  android: `:root{
    --primary:#2ECC71;
    --primary-press:#27AE60;
    --primary-deep:#1E8449;
    --on-primary:#FFFFFF;
    --primary-bg:#0E2A1D;
    --primary-soft:#0E2419;
    --accent:#EA580C;
    --accent-bg:#2A1A0E;
    --danger:#FF6B6B;
    --bg:#0F1113;
    --bg-2:#15181B;
    --surface:#1C1E22;
    --surface-2:#262A2F;
    --surface-3:#30353B;
    --sep:rgba(255,255,255,.10);
    --sep-2:rgba(255,255,255,.06);
    --label:#EDEFF1;
    --label-2:rgba(237,240,241,.80);
    --label-3:rgba(237,240,241,.62);
    --radius-lg:28px;
    --radius-md:20px;
    --radius-sm:14px;
    --radius-xs:11px;
    --font:"Roboto","Noto Sans SC","Segoe UI",system-ui,"PingFang SC",sans-serif;
    --shadow-card:0 1px 2px rgba(0,0,0,.5),0 3px 8px -3px rgba(0,0,0,.55);
    --shadow-float:0 16px 36px -8px rgba(0,0,0,.65);
    --viewfinder-bg:linear-gradient(160deg,#0E140D,#0A0D09);
    --toggle-off:#30353B;
    --shutter-ring:#3A3F45;
    --dock-bg:rgba(28,30,34,.92);
  }`,
  harmonyos: `:root{
    --primary:#2ECC71;
    --primary-press:#27AE60;
    --primary-deep:#1E8449;
    --on-primary:#FFFFFF;
    --primary-bg:#0E2A1D;
    --primary-soft:#0E2419;
    --accent:#EA580C;
    --accent-bg:#2A1A0E;
    --danger:#FF6B6B;
    --bg:#0F1113;
    --bg-2:#15181B;
    --surface:#1C1E22;
    --surface-2:#262A2F;
    --surface-3:#30353B;
    --sep:rgba(255,255,255,.10);
    --sep-2:rgba(255,255,255,.06);
    --label:#EDEFF1;
    --label-2:rgba(237,240,241,.80);
    --label-3:rgba(237,240,241,.62);
    --radius-lg:24px;
    --radius-md:18px;
    --radius-sm:14px;
    --radius-xs:10px;
    --font:"HarmonyOS Sans","HarmonyOS Sans SC","PingFang SC","Microsoft YaHei",system-ui,sans-serif;
    --shadow-card:0 1px 2px rgba(0,0,0,.45),0 4px 12px -6px rgba(0,0,0,.55);
    --shadow-float:0 14px 34px -10px rgba(0,0,0,.65);
    --viewfinder-bg:linear-gradient(160deg,#0E140D,#0A0D09);
    --toggle-off:#30353B;
    --shutter-ring:#3A3F45;
    --dock-bg:rgba(28,30,34,.88);
  }`
};

// legacy hardcode swaps (kept for safety; most colors now use var())
const common = [
  [/background:#EDEFF2;\s*background-image:radial-gradient\([^;]*\);/g, 'background:#0B0C0E;'],
  [/color:#10131a/g, 'color:#EDEFF1'],
  [/color:#5b626b/g, 'color:#9aa1a8'],
  [/color:#7c828b/g, 'color:#8a9099'],
  [/color:#2b3138/g, 'color:#cfd4d9'],
  [/color:#3b424b/g, 'color:#aeb4ba'],
  [/background:linear-gradient\(180deg,#FBFCFD 0%,#F4F6F7 100%\)/g, 'background:#101216'],
  [/box-shadow:inset 0 0 0 1px rgba\(0,0,0,\.04\)/g, 'box-shadow:inset 0 0 0 1px rgba(255,255,255,.06)'],
  [/background:#fff;border-radius:/g, 'background:#1b1c1f;border-radius:'],
  [/0 26px 55px -18px rgba\(18,28,45,\.30\)/g, '0 26px 55px -18px rgba(0,0,0,.6)'],
  [/0 0 0 2px #e6e9ec,0 0 0 7px #f6f7f9,0 0 0 8px #dfe3e7/g, '0 0 0 2px #2a2c30,0 0 0 7px #141517,0 0 0 8px #1f2124'],
  [/linear-gradient\(160deg,#e9efed,#dde7e3\)/g, 'linear-gradient(160deg,#0E140D,#0A0D09)'],
  [/background:#ffffff;border:1px solid #e3e7ea/g, 'background:#1c1e22;border:1px solid #2a2c30'],
  [/background:#FFFFFF;\s*color:var\(--label\)/g, 'background:#0B0C0E;\n    color:var(--label)'],
  [/background:#FFFFFF;border-radius:/g, 'background:#101216;border-radius:'],
  [/rgba\(255,255,255,\.78\)/g, 'rgba(28,30,34,.82)'],
  [/#C9CFCC/g, '#3A3F45'],
  [/border:5px solid #d7ddda/g, 'border:5px solid #3a3f45'],
  [/#15181B/g, '#EDEFF1'],
];

for (const plat of ['ios','android','harmonyos']) {
  const src = path.join(dir, `${plat}-manggo-pro.html`);
  let html = fs.readFileSync(src, 'utf8');
  const before = html.length;
  html = html.replace(/:root\{[\s\S]*?\n  \}/, darkRoot[plat]);
  for (const [re, rep] of common) html = html.replace(re, rep);
  const out = path.join(dir, `${plat}-manggo-pro-dark.html`);
  fs.writeFileSync(out, html);
  console.log(plat, 'wrote', out, 'len', before, '->', html.length);
}
