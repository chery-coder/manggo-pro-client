const fs = require('fs');
const path = require('path');

const src = path.join(__dirname, 'manggo-pro-desktop-design.html');
const dest = path.join(__dirname, 'manggo-pro-desktop-dark.html');

let content = fs.readFileSync(src, 'utf8');
content = content.replace('<body class="platform-mac">', '<body class="platform-mac theme-dark">');
content = content.replace('let isDark = false;', 'let isDark = true;');
content = content.replace('<span>🌙 深色极客模式</span>', '<span>☀️ 浅色优雅模式</span>');

fs.writeFileSync(dest, content, 'utf8');
console.log('Successfully generated desktop-ui-mockups/manggo-pro-desktop-dark.html');
