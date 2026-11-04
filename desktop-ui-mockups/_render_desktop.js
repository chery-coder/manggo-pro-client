const fs = require('fs');
const path = require('path');
const { execSync } = require('child_process');

const CHROME = 'C:/Program Files/Google/Chrome/Application/chrome.exe';
const mockupsDir = path.join(__dirname);
const pngDir = path.join(mockupsDir, 'png');

if (!fs.existsSync(pngDir)) {
  fs.mkdirSync(pngDir, { recursive: true });
}

const renders = [
  {
    name: 'desktop-light-overview.png',
    file: 'manggo-pro-desktop-design.html',
    width: 1440,
    height: 2800
  },
  {
    name: 'desktop-dark-overview.png',
    file: 'manggo-pro-desktop-dark.html',
    width: 1440,
    height: 2800
  },
  {
    name: 'desktop-workbench-focus.png',
    file: 'manggo-pro-desktop-design.html?view=workbench',
    width: 1440,
    height: 1050
  },
  {
    name: 'desktop-settings-focus.png',
    file: 'manggo-pro-desktop-design.html?view=settings',
    width: 1440,
    height: 1050
  },
  {
    name: 'desktop-snipping-focus.png',
    file: 'manggo-pro-desktop-design.html?view=snipping',
    width: 1440,
    height: 1000
  },
  {
    name: 'desktop-float-focus.png',
    file: 'manggo-pro-desktop-design.html?view=float',
    width: 1440,
    height: 980
  }
];

for (const item of renders) {
  const filePath = path.join(mockupsDir, item.file).replace(/\\/g, '/');
  const outPath = path.join(pngDir, item.name).replace(/\\/g, '/');
  const url = `file:///${filePath}`;

  console.log(`Rendering ${item.name}...`);
  const cmd = `"${CHROME}" --headless=new --disable-gpu --hide-scrollbars --window-size=${item.width},${item.height} --screenshot="${outPath}" "${url}"`;
  
  try {
    execSync(cmd, { stdio: 'inherit' });
    if (fs.existsSync(outPath)) {
      const stats = fs.statSync(outPath);
      console.log(`✓ Generated ${item.name} (${Math.round(stats.size / 1024)} KB)`);
    } else {
      console.error(`✕ Failed to generate ${item.name}`);
    }
  } catch (err) {
    console.error(`Error rendering ${item.name}:`, err.message);
  }
}

console.log('All desktop renders completed successfully.');
