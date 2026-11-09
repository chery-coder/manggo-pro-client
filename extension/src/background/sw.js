/* Chromium Manifest V3 的 module service worker 入口。
 * 共享脚本本身是经典脚本（IIFE 挂 globalThis、无 export），但它们同时也是
 * 合法的 ES module —— 静态 import 只是按依赖顺序求值，不要求任何导出。
 * Firefox MV2/MV3 走 manifest 的 background.scripts 顺序加载同一批文件。
 * 不要在 module worker 里用 importScripts()：会直接抛 TypeError。 */
import '../shared/constants.js';
import '../shared/api.js';
import '../shared/settings.js';
import '../shared/translate.js';
import './core.js';
