#!/usr/bin/env node
/**
 * Manggo Pro 浏览器插件构建脚本（零 npm 依赖）。
 *
 *   node extension/build.mjs                 # 构建全部目标
 *   node extension/build.mjs --target=firefox
 *   node extension/build.mjs --version=1.0.1
 *   node extension/build.mjs --check-only    # 只做语法与清单校验
 *
 * 一套源码 -> 四份产物：
 *   chromium   Manifest V3 / module service worker（Chrome、Edge、Brave、Opera、Vivaldi、国产 Chromium）
 *   firefox    Manifest V2 / background.scripts（Firefox，兼容性最稳）
 *   firefox-mv3 Manifest V3 / event page（Firefox 实验通道）
 *   safari     与 chromium 同源目录，交给 Xcode 转换器生成原生扩展
 */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFileSync } from 'node:child_process';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const SRC = path.join(HERE, 'src');
const DIST = path.join(HERE, 'dist');
const args = process.argv.slice(2);
const arg = (name, fallback) => {
  const hit = args.find((item) => item.startsWith(`--${name}=`));
  return hit ? hit.slice(name.length + 3) : fallback;
};
const VERSION = arg('version', '1.0.0');
const TARGETS = arg('target', 'all').split(',').map((v) => v.trim()).filter(Boolean);
const CHECK_ONLY = args.includes('--check-only');
const ALL_TARGETS = ['chromium', 'firefox', 'firefox-mv3', 'safari'];

const SHARED = ['constants.js', 'api.js', 'settings.js', 'translate.js', 'ui.css'];
const CONTENT = ['card.js', 'triple-space.js', 'main.js'];
const POPUP = ['popup.html', 'popup.css', 'popup.js'];
const OPTIONS = ['options.html', 'options.css', 'options.js'];
const ICONS = ['16.png', '32.png', '48.png', '128.png'];
const BACKGROUND_SCRIPTS = [
  'shared/constants.js', 'shared/api.js', 'shared/settings.js',
  'shared/translate.js', 'background/core.js'
];
const CONTENT_SCRIPTS = [
  'shared/constants.js', 'shared/api.js', 'shared/settings.js',
  'content/card.js', 'content/triple-space.js', 'content/main.js'
];

const FREE_HOSTS = [
  'https://aidemo.youdao.com/*',
  'https://translate.googleapis.com/*',
  'https://api.mymemory.translated.net/*'
];
const BRIDGE_HOSTS = ['http://127.0.0.1/*', 'http://localhost/*'];
const MATCHES = ['http://*/*', 'https://*/*', 'file:///*'];
const COMMANDS = {
  'manggo-translate-selection': {
    suggested_key: { default: 'Alt+Q', mac: 'MacCtrl+Q' },
    description: '用 Manggo Pro 翻译选中的文字'
  },
  'manggo-toggle-enabled': {
    suggested_key: { default: 'Alt+Shift+M', mac: 'MacCtrl+Shift+M' },
    description: '启用 / 暂停 Manggo Pro'
  }
};

function baseManifest() {
  return {
    name: 'Manggo Pro · 划词翻译',
    short_name: 'Manggo Pro',
    version: VERSION,
    description: '划词翻译、输入框三连空格就地转译；可复用 Manggo Pro 桌面端翻译通道与生词本。',
    author: 'Manggo Pro Client',
    homepage_url: 'https://github.com/programmerguohuajing/manggo-pro-client',
    icons: Object.fromEntries(ICONS.map((size) => [size.replace('.png', ''), `icons/${size}`])),
    permissions: ['storage', 'activeTab', 'contextMenus', 'clipboardWrite'],
    content_scripts: [{
      matches: MATCHES,
      js: CONTENT_SCRIPTS,
      run_at: 'document_idle',
      all_frames: false
    }],
    commands: COMMANDS
  };
}

function chromiumManifest() {
  const manifest = baseManifest();
  return {
    ...manifest,
    manifest_version: 3,
    minimum_chrome_version: '116',
    action: {
      default_popup: 'popup/popup.html',
      default_icon: 'icons/48.png',
      default_title: 'Manggo Pro'
    },
    background: { service_worker: 'background/sw.js', type: 'module' },
    host_permissions: [...FREE_HOSTS, ...BRIDGE_HOSTS],
    optional_host_permissions: ['*://*/*'],
    options_page: 'options/options.html',
    web_accessible_resources: [{ resources: ['icons/*'], matches: ['<all_urls>'] }]
  };
}

function firefoxManifest(mv3) {
  const manifest = baseManifest();
  const permissions = [...manifest.permissions, ...FREE_HOSTS, ...BRIDGE_HOSTS];
  return {
    ...manifest,
    manifest_version: mv3 ? 3 : 2,
    permissions,
    optional_permissions: ['*://*/*'],
    browser_specific_settings: {
      gecko: {
        id: 'manggo-pro@programmerguohuajing.github.io',
        strict_min_version: mv3 ? '121.0' : '78.0'
      }
    },
    [mv3 ? 'action' : 'browser_action']: {
      default_popup: 'popup/popup.html',
      default_icon: 'icons/48.png',
      default_title: 'Manggo Pro'
    },
    background: { scripts: BACKGROUND_SCRIPTS, persistent: false },
    options_ui: { page: 'options/options.html', open_in_tab: true },
    web_accessible_resources: mv3
      ? [{ resources: ['icons/*'], matches: ['<all_urls>'] }]
      : ['icons/*']
  };
}

// Safari Web Extension 支持 MV3；源码与 chromium 共用，Xcode 转换器会补签名与 Info.plist。
function safariManifest() {
  return chromiumManifest();
}

function filesFor(target) {
  const files = [
    ...SHARED.map((f) => `shared/${f}`),
    ...CONTENT.map((f) => `content/${f}`),
    ...POPUP.map((f) => `popup/${f}`),
    ...OPTIONS.map((f) => `options/${f}`),
    ...ICONS.map((f) => `icons/${f}`),
    'background/core.js'
  ];
  if (target === 'chromium' || target === 'safari') files.push('background/sw.js');
  return files;
}

function copySources(target, outDir) {
  for (const rel of filesFor(target)) {
    const from = path.join(SRC, rel);
    const to = path.join(outDir, rel);
    if (!fs.existsSync(from)) throw new Error(`缺少源文件: ${from}`);
    fs.mkdirSync(path.dirname(to), { recursive: true });
    fs.copyFileSync(from, to);
  }
}

function validateSyntax(fileList, outDir) {
  const tmp = fs.mkdtempSync(path.join(HERE, '.syntax-'));
  try {
    for (const rel of fileList.filter((f) => f.endsWith('.js'))) {
      const source = path.join(outDir, rel);
      // sw.js 含静态 import，必须以 module 方式校验，临时改后缀为 .mjs。
      const isModule = rel.endsWith('sw.js');
      const probe = path.join(tmp, rel.replace(/[\\/]/g, '_') + (isModule ? '.mjs' : '.js'));
      fs.copyFileSync(source, probe);
      execFileSync(process.execPath, ['--check', probe], { stdio: 'pipe' });
    }
  } finally {
    fs.rmSync(tmp, { recursive: true, force: true });
  }
}

function validateManifest(manifest, outDir) {
  const required = [
    ...(manifest.icons ? Object.values(manifest.icons) : []),
    ...(manifest.content_scripts || []).flatMap((entry) => entry.js || []),
    ...(manifest.background?.scripts || []),
    ...(manifest.background?.service_worker ? [manifest.background.service_worker] : []),
    manifest.action?.default_popup,
    manifest.browser_action?.default_popup,
    manifest.options_page,
    manifest.options_ui?.page
  ].filter(Boolean);
  const missing = [...new Set(required)].filter((rel) => !fs.existsSync(path.join(outDir, rel)));
  if (missing.length) throw new Error(`manifest 引用了不存在的文件: ${missing.join(', ')}`);
  if (!/^\d+(\.\d+){0,3}$/.test(manifest.version)) {
    throw new Error(`WebExtensions 版本号不合法: ${manifest.version}`);
  }
  if (manifest.manifest_version === 3 && !manifest.background?.service_worker && !manifest.background?.scripts) {
    throw new Error('MV3 缺少 background 配置');
  }
}

// ---- 极简 ZIP（store 模式，零依赖、跨平台） ---------------------------------
const CRC_TABLE = (() => {
  const table = new Uint32Array(256);
  for (let n = 0; n < 256; n += 1) {
    let c = n;
    for (let k = 0; k < 8; k += 1) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
    table[n] = c >>> 0;
  }
  return table;
})();

function crc32(buffer) {
  let c = 0xFFFFFFFF;
  for (let i = 0; i < buffer.length; i += 1) c = CRC_TABLE[(c ^ buffer[i]) & 0xFF] ^ (c >>> 8);
  return (c ^ 0xFFFFFFFF) >>> 0;
}

function dosDateTime(date = new Date()) {
  const time = ((date.getHours() & 0x1F) << 11) | ((date.getMinutes() & 0x3F) << 5) | ((date.getSeconds() / 2) & 0x1F);
  const day = (((date.getFullYear() - 1980) & 0x7F) << 9) | ((date.getMonth() + 1) << 5) | date.getDate();
  return { time, day };
}

function makeZip(entries) {
  const { time, day } = dosDateTime();
  const locals = [];
  const centrals = [];
  let offset = 0;
  for (const entry of entries) {
    const name = Buffer.from(entry.name, 'utf8');
    const data = entry.data;
    const crc = crc32(data);
    const local = Buffer.alloc(30);
    local.writeUInt32LE(0x04034B50, 0);
    local.writeUInt16LE(20, 4);
    local.writeUInt16LE(0x0800, 6); // UTF-8 文件名
    local.writeUInt16LE(0, 8);      // store
    local.writeUInt16LE(time, 10);
    local.writeUInt16LE(day, 12);
    local.writeUInt32LE(crc, 14);
    local.writeUInt32LE(data.length, 18);
    local.writeUInt32LE(data.length, 22);
    local.writeUInt16LE(name.length, 26);
    local.writeUInt16LE(0, 28);
    const localBuf = Buffer.concat([local, name, data]);
    locals.push(localBuf);

    const central = Buffer.alloc(46);
    central.writeUInt32LE(0x02014B50, 0);
    central.writeUInt16LE(20, 4);
    central.writeUInt16LE(20, 6);
    central.writeUInt16LE(0x0800, 8);
    central.writeUInt16LE(0, 10);
    central.writeUInt16LE(time, 12);
    central.writeUInt16LE(day, 14);
    central.writeUInt32LE(crc, 16);
    central.writeUInt32LE(data.length, 20);
    central.writeUInt32LE(data.length, 24);
    central.writeUInt16LE(name.length, 28);
    central.writeUInt16LE(0, 30);
    central.writeUInt16LE(0, 32);
    central.writeUInt16LE(0, 34);
    central.writeUInt16LE(0, 36);
    central.writeUInt32LE(0, 38);
    central.writeUInt32LE(offset, 42);
    centrals.push(Buffer.concat([central, name]));
    offset += localBuf.length;
  }
  const centralBuf = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054B50, 0);
  end.writeUInt16LE(0, 4);
  end.writeUInt16LE(0, 6);
  end.writeUInt16LE(entries.length, 8);
  end.writeUInt16LE(entries.length, 10);
  end.writeUInt32LE(centralBuf.length, 12);
  end.writeUInt32LE(offset, 16);
  end.writeUInt16LE(0, 20);
  return Buffer.concat([...locals, centralBuf, end]);
}

function walk(dir, prefix = '') {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) out.push(...walk(full, rel));
    else out.push({ name: rel, data: fs.readFileSync(full) });
  }
  return out;
}

function build(target) {
  const outDir = path.join(DIST, target);
  fs.rmSync(outDir, { recursive: true, force: true });
  fs.mkdirSync(outDir, { recursive: true });
  copySources(target, outDir);
  const manifest =
    target === 'chromium' ? chromiumManifest()
      : target === 'firefox' ? firefoxManifest(false)
        : target === 'firefox-mv3' ? firefoxManifest(true)
          : safariManifest();
  fs.writeFileSync(path.join(outDir, 'manifest.json'), JSON.stringify(manifest, null, 2) + '\n', 'utf8');
  const files = filesFor(target);
  validateSyntax(files, outDir);
  validateManifest(manifest, outDir);
  if (CHECK_ONLY) {
    console.log(`  [check] ${target}: ${files.length} 个源码文件 + manifest 校验通过`);
    return null;
  }
  // store 模式（无压缩）：纯 JS 生成、跨平台可复现，浏览器均可直接解压加载。
  const entries = walk(outDir);
  const zipPath = path.join(DIST, `manggo-pro-${target}-v${VERSION}.zip`);
  fs.writeFileSync(zipPath, makeZip(entries));
  return { zipPath, bytes: fs.statSync(zipPath).size, files: entries.length };
}

function main() {
  if (!/^\d+(\.\d+){0,3}$/.test(VERSION)) throw new Error(`版本号不合法: ${VERSION}`);
  const targets = TARGETS[0] === 'all' ? ALL_TARGETS : TARGETS;
  for (const target of targets) {
    if (!ALL_TARGETS.includes(target)) throw new Error(`未知目标: ${target}（可选 ${ALL_TARGETS.join(', ')}）`);
  }
  if (!CHECK_ONLY) fs.mkdirSync(DIST, { recursive: true });
  console.log(`Manggo Pro 浏览器插件 v${VERSION} · ${CHECK_ONLY ? '仅校验' : '构建'} ${targets.join(', ')}`);
  for (const target of targets) {
    const result = build(target);
    if (result) console.log(`  [ok] ${target.padEnd(12)} ${result.files} 文件 -> ${path.relative(HERE, result.zipPath)} (${result.bytes} B)`);
  }
  console.log(CHECK_ONLY ? '校验完成。' : `产物目录: ${DIST}`);
}

try {
  main();
} catch (error) {
  console.error(`构建失败: ${error.message}`);
  process.exitCode = 1;
}
