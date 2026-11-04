const fs = require('fs');
const path = require('path');
const DIR = 'D:/codex/manggo-pro-client/mobile-ui-mockups';

// 8 national flags as SVG symbols (viewBox 0 0 24 16), each with a hairline border
// so white areas stay visible on both light & dark backgrounds.
const FLAGS = {
  'f-cn': '<rect width="24" height="16" fill="#DE2910"/><path fill="#FFDE00" d="M5 2.8l.9 2.6h2.7l-2.2 1.6.8 2.6L5 8l-2.2 1.6.8-2.6-2.2-1.6h2.7z"/><g fill="#FFDE00"><circle cx="9.8" cy="2.4" r=".8"/><circle cx="11.2" cy="4.4" r=".8"/><circle cx="11.2" cy="7" r=".8"/><circle cx="9.8" cy="9" r=".8"/></g>',
  'f-gb': '<rect width="24" height="16" fill="#012169"/><path d="M0 0l24 16M24 0L0 16" stroke="#fff" stroke-width="3.4"/><path d="M0 0l24 16M24 0L0 16" stroke="#C8102E" stroke-width="1.3"/><rect x="9.7" width="4.6" height="16" fill="#fff"/><rect y="5.7" width="24" height="4.6" fill="#fff"/><rect x="10.8" width="2.4" height="16" fill="#C8102E"/><rect y="6.8" width="24" height="2.4" fill="#C8102E"/>',
  'f-jp': '<rect width="24" height="16" fill="#fff"/><circle cx="12" cy="8" r="3.6" fill="#BC002D"/>',
  'f-kr': '<rect width="24" height="16" fill="#fff"/><path d="M8.2 8a3.8 3.8 0 0 1 7.6 0z" fill="#CD2E3A"/><path d="M8.2 8a3.8 3.8 0 0 0 7.6 0z" fill="#0047A0"/><g stroke="#0F1728" stroke-width="1.1" fill="none"><path d="M3.2 3.4l2.8 1.8M3.2 5.2l2.8 1.8M20.8 12.6l-2.8-1.8M20.8 10.8l-2.8-1.8"/></g>',
  'f-fr': '<rect width="24" height="16" fill="#fff"/><rect width="8" height="16" fill="#0055A4"/><rect x="16" width="8" height="16" fill="#EF4135"/>',
  'f-de': '<rect width="24" height="16" fill="#FFCE00"/><rect width="24" height="10.67" fill="#DD0000"/><rect width="24" height="5.33" fill="#000000"/>',
  'f-es': '<rect width="24" height="16" fill="#F1BF00"/><rect width="24" height="4" fill="#AA151B"/><rect y="12" width="24" height="4" fill="#AA151B"/>',
  'f-ru': '<rect width="24" height="16" fill="#D52B1E"/><rect width="24" height="10.67" fill="#0039A6"/><rect width="24" height="5.33" fill="#FFFFFF"/>',
};
const BORDER = '<rect x=".4" y=".4" width="23.2" height="15.2" rx="2.6" fill="none" stroke="rgba(120,120,120,.45)" stroke-width=".8"/>';
const symDefs = Object.entries(FLAGS)
  .map(([id, body]) => `<symbol id="${id}" viewBox="0 0 24 16">${body}${BORDER}</symbol>`)
  .join('\n  ');

const EMOJI = { '🇨🇳': 'f-cn', '🇬🇧': 'f-gb', '🇯🇵': 'f-jp', '🇰🇷': 'f-kr', '🇫🇷': 'f-fr', '🇩🇪': 'f-de', '🇪🇸': 'f-es', '🇷🇺': 'f-ru' };

// per-platform .flag CSS overrides (iOS/HarmonyOS 26px slot, Android 28px slot)
const CSS = {
  ios: '.flag{font-size:21px;flex:0 0 26px;text-align:center}',
  iosNew: '.flag{flex:0 0 26px}\n  .flag svg{width:25px;height:17px;display:block;margin:0 auto;clip-path:inset(0 round 3px)}',
  android: '.flag{font-size:22px;flex:0 0 28px;text-align:center}',
  androidNew: '.flag{flex:0 0 28px}\n  .flag svg{width:27px;height:18px;display:block;margin:0 auto;clip-path:inset(0 round 3.2px)}',
  harmonyos: '.flag{font-size:21px;flex:0 0 26px;text-align:center}',
  harmonyosNew: '.flag{flex:0 0 26px}\n  .flag svg{width:25px;height:17px;display:block;margin:0 auto;clip-path:inset(0 round 3px)}',
};

for (const plat of ['ios', 'android', 'harmonyos']) {
  const file = path.join(DIR, `${plat}-manggo-pro.html`);
  let html = fs.readFileSync(file, 'utf8');
  let changed = 0;

  // 1) append flag symbols after the last </symbol>
  if (!html.includes('id="f-cn"')) {
    html = html.replace(/(<symbol id="i-x"[\s\S]*?<\/symbol>)/, `$1\n  ${symDefs}`);
    changed++;
  }

  // 2) swap .flag CSS
  if (html.includes(CSS[plat])) {
    html = html.replace(CSS[plat], CSS[`${plat}New`]);
    changed++;
  }

  // 3) replace emoji flag spans with svg use
  for (const [emoji, id] of Object.entries(EMOJI)) {
    const re = `<span class="flag">${emoji}</span>`;
    const rep = `<span class="flag"><svg viewBox="0 0 24 16"><use href="#${id}"/></svg></span>`;
    if (html.includes(re)) { html = html.split(re).join(rep); changed++; }
  }

  fs.writeFileSync(file, html);
  const leftover = (html.match(/🇦-🇿]|class="flag">[^<]/g) || []).length;
  console.log(plat, 'edits:', changed, '| emoji flags left:', (html.match(/[\u{1F1E6}-\u{1F1FF}]/gu) || []).length / 2);
}
console.log('DONE');
