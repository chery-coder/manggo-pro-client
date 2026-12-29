"""macOS Accessibility (AX) 静默文本通道：不发按键、不动剪贴板，
直接读写当前焦点元素的文本。

为什么需要它：剪贴板流程靠合成 Cmd+C / Cmd+A / Cmd+V 驱动目标
应用，这些都是菜单快捷键——macOS 会让对应的「编辑」菜单随每一个
快捷键闪烁一次，一次替换要发近十个，菜单栏全程闪个不停（用户
1.0.37 视频反馈，文本编辑与 Typora 皆然）。AX 路径直接读焦点
元素的 AXValue / 选区、把选区设到目标区段、写入译文，全程没有
一个组合键，也完全不碰剪贴板（顺带不再覆盖用户剪贴板内容）。

支持度如实说明：AX 在不同应用上的可写性参差不齐（原生
NSTextView 最稳，Electron/Chromium 看版本）。所以本模块只做
「尝试 + 回读校验」：写完必须回读全文与预期逐字一致才算成功，
选区写入不达标再试整值写入，两者都不行就返回 False，由调用方
完整回退到剪贴板流程——行为最差也与没有本模块时一致。

索引约定：AX 的文本范围是 UTF-16 码元下标，本模块内部用 Python
字符下标计算区段；当目标文本前文含非 BMP 字符（emoji 等）时
选区写入的下标可能偏移——回读校验会拦下这种不一致并转整值
写入（整值写入只认字符串本身，与下标单位无关），不会写错。

签名纪律（与 hook_macos 同规矩）：每个带指针参数的函数都在实际
使用的句柄实例上声明 argtypes/restype；声明不跨 CDLL 实例共享。
本模块只在 macOS 被调用方 import 使用，其他平台 import 不崩。
"""

import ctypes
import ctypes.util
import os
import subprocess
import sys
import time
from typing import Callable, Optional

from core.logging import debug as _log_debug, info as _log_info

_AXVALUE_CF_RANGE = 4  # kAXValueTypeCFRange
_KCF_UTF8 = 0x08000100  # kCFStringEncodingUTF8
_AX_OK = 0

_ATTR_FOCUSED = "AXFocusedUIElement"
_ATTR_VALUE = "AXValue"
_ATTR_SELECTED_RANGE = "AXSelectedTextRange"
_ATTR_SELECTED_TEXT = "AXSelectedText"
_ATTR_SELECTED_MARKER_RANGE = "AXSelectedTextMarkerRange"
_ATTR_STRING_FOR_MARKER_RANGE = "AXStringForTextMarkerRange"
_ATTR_PARENT = "AXParent"

# AX 读写会让个别 Electron 应用崩溃（用户实测：在飞书输入框里
# 触发就地转译后飞书崩溃）。崩溃报告定性之前，这些应用整体跳过
# AX（含读选区），一律回退剪贴板流程——慢一点，但不碰它的 AX
# 实现。进程名取可执行文件基名（飞书国际版叫 Lark）。
_AX_APP_DENYLIST = {"Feishu", "Lark"}

# try_replace_focused 的第四种返回：混合粘贴失败且自动撤销也没能
# 恢复原文——文档状态未确认，调用方必须整体停止（绝不能再走剪贴板
# 流程在一份状态不明的文档上继续操作），并提示用户检查文档。
RESULT_ABORT = "abort"

_KIND_CACHE = {}


_PROC_LIB = None
_PROC_LOADED = False


def _proc_pidpath(pid) -> str:
    """libproc.proc_pidpath 直取可执行文件全路径，避免 fork /bin/ps（~20ms/次）。

    AX 三次空格路径每次会查两次进程名（_app_name + detect_app_kind），
    用原生调用把这两次固定开销压到 <0.01ms；失败时回退 subprocess。
    """
    global _PROC_LIB, _PROC_LOADED
    if not pid or sys.platform != "darwin":
        return ""
    if not _PROC_LOADED:
        _PROC_LOADED = True
        try:
            path = ctypes.util.find_library("proc") or "/usr/lib/libproc.dylib"
            lib = ctypes.CDLL(path)
            lib.proc_pidpath.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
            lib.proc_pidpath.restype = ctypes.c_int
            _PROC_LIB = lib
        except Exception:
            _PROC_LIB = None
    if _PROC_LIB is not None:
        try:
            buf = ctypes.create_string_buffer(4096)
            if _PROC_LIB.proc_pidpath(int(pid), buf, len(buf)) > 0:
                return buf.value.decode("utf-8", errors="replace")
        except Exception:
            pass
    return ""


def _ps_comm(pid) -> str:
    """pid -> 可执行文件全路径；优先 libproc，失败回退 ps comm；再失败返回空串。"""
    if not pid:
        return ""
    path = _proc_pidpath(pid)
    if path:
        return path
    try:
        import subprocess
        out = subprocess.run(
            ["/bin/ps", "-p", str(pid), "-o", "comm="],
            capture_output=True, text=True, timeout=2,
        )
        return (out.stdout or "").strip()
    except Exception:
        return ""


def _kind_for_exe_path(path: str) -> str:
    """按可执行文件路径判应用类型：沿路径检查所在 .app（含嵌套 Helper.app
    的外层宿主 .app）的 Frameworks 里有 Electron / CEF 框架就是 'electron'，
    否则 'native'。不靠应用名单——新出的 Electron 应用及 Renderer 进程也自动覆盖。"""
    if not path:
        return "native"
    if path in _KIND_CACHE:
        return _KIND_CACHE[path]
    kind = "native"
    # 沿路径向上找所有 .app 包（Antigravity Helper (Renderer).app 位于
    # Antigravity.app/Contents/Frameworks/ 下，必须检查到外层宿主 .app）。
    cur = path
    while ".app/" in cur:
        idx = cur.rfind(".app/")
        app_root = cur[: idx + 4]
        frameworks = os.path.join(app_root, "Contents", "Frameworks")
        for name in ("Electron Framework.framework",
                     "Chromium Embedded Framework.framework"):
            if os.path.isdir(os.path.join(frameworks, name)):
                kind = "electron"
                break
        if kind == "electron":
            break
        cur = app_root[:-4]
    _KIND_CACHE[path] = kind
    return kind


def detect_app_kind(pid) -> str:
    """前台应用类型：'electron' 走混合模式（见 try_replace_focused）。"""
    return _kind_for_exe_path(_ps_comm(pid))
_ATTR_ROLE = "AXRole"


def _load(name):
    path = ctypes.util.find_library(name)
    if not path:
        return None
    try:
        return ctypes.CDLL(path)
    except Exception:
        return None


class _CFRange(ctypes.Structure):
    _fields_ = [("location", ctypes.c_long), ("length", ctypes.c_long)]


def _services():
    lib = _load("ApplicationServices")
    if lib is None:
        return None
    lib.AXUIElementCreateSystemWide.restype = ctypes.c_void_p
    lib.AXUIElementCreateSystemWide.argtypes = []
    lib.AXUIElementCopyAttributeValue.restype = ctypes.c_int
    lib.AXUIElementCopyAttributeValue.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)
    ]
    lib.AXUIElementCopyParameterizedAttributeValue.restype = ctypes.c_int
    lib.AXUIElementCopyParameterizedAttributeValue.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    lib.AXUIElementSetAttributeValue.restype = ctypes.c_int
    lib.AXUIElementSetAttributeValue.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p
    ]
    lib.AXUIElementGetPid.restype = ctypes.c_int
    lib.AXUIElementGetPid.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
    lib.AXValueCreate.restype = ctypes.c_void_p
    lib.AXValueCreate.argtypes = [ctypes.c_int, ctypes.c_void_p]
    lib.AXValueGetValue.restype = ctypes.c_bool
    lib.AXValueGetValue.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
    return lib


def _cf():
    lib = _load("CoreFoundation")
    if lib is None:
        return None
    lib.CFStringCreateWithCString.restype = ctypes.c_void_p
    lib.CFStringCreateWithCString.argtypes = [
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32
    ]
    lib.CFStringGetLength.restype = ctypes.c_long
    lib.CFStringGetLength.argtypes = [ctypes.c_void_p]
    lib.CFStringGetCString.restype = ctypes.c_bool
    lib.CFStringGetCString.argtypes = [
        ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_uint32
    ]
    lib.CFGetTypeID.restype = ctypes.c_ulong
    lib.CFGetTypeID.argtypes = [ctypes.c_void_p]
    lib.CFStringGetTypeID.restype = ctypes.c_ulong
    lib.CFStringGetTypeID.argtypes = []
    lib.CFRelease.argtypes = [ctypes.c_void_p]
    return lib


class _Ax:
    """一次 AX 会话：持有框架句柄与全部自有 CF 引用，close 时统一释放。"""

    def __init__(self):
        self.ax = _services()
        self.cf = _cf()
        if self.ax is None or self.cf is None:
            raise RuntimeError("AX frameworks unavailable")
        self._owned = []

    def own(self, ref):
        if ref:
            self._owned.append(ref)
        return ref

    def close(self):
        for ref in reversed(self._owned):
            try:
                self.cf.CFRelease(ref)
            except Exception:
                pass
        self._owned = []

    def cfstr(self, text: str):
        return self.own(
            self.cf.CFStringCreateWithCString(None, text.encode("utf-8"), _KCF_UTF8)
        )

    def to_str(self, ref) -> Optional[str]:
        if not ref:
            return None
        try:
            if self.cf.CFGetTypeID(ref) != self.cf.CFStringGetTypeID():
                return None
            size = int(self.cf.CFStringGetLength(ref)) * 4 + 2
            buf = ctypes.create_string_buffer(size)
            if not self.cf.CFStringGetCString(ref, buf, size, _KCF_UTF8):
                return None
            return buf.value.decode("utf-8", errors="replace")
        except Exception:
            return None

    def get_attr(self, element, name):
        """返回 (err, value_ref)；value_ref 归本会话持有。"""
        out = ctypes.c_void_p()
        err = self.ax.AXUIElementCopyAttributeValue(
            element, self.cfstr(name), ctypes.byref(out)
        )
        if err != _AX_OK or not out.value:
            return err, None
        return err, self.own(out.value)

    def get_param_attr(self, element, name, param_ref):
        """读取带参数的 AX 属性（如 AXStringForTextMarkerRange）。"""
        out = ctypes.c_void_p()
        err = self.ax.AXUIElementCopyParameterizedAttributeValue(
            element, self.cfstr(name), param_ref, ctypes.byref(out)
        )
        if err != _AX_OK or not out.value:
            return err, None
        return err, self.own(out.value)

    def set_attr(self, element, name, value_ref) -> int:
        return self.ax.AXUIElementSetAttributeValue(
            element, self.cfstr(name), value_ref
        )

    def focused(self):
        system = self.own(self.ax.AXUIElementCreateSystemWide())
        if not system:
            return None
        err, el = self.get_attr(system, _ATTR_FOCUSED)
        return el if err == _AX_OK else None

    def get_range(self, element):
        err, ref = self.get_attr(element, _ATTR_SELECTED_RANGE)
        if err != _AX_OK or not ref:
            return None
        rng = _CFRange()
        if not self.ax.AXValueGetValue(ref, _AXVALUE_CF_RANGE, ctypes.byref(rng)):
            return None
        return int(rng.location), int(rng.length)

    def make_range(self, loc, length):
        return self.own(
            self.ax.AXValueCreate(_AXVALUE_CF_RANGE, ctypes.byref(_CFRange(loc, length)))
        )

    def get_pid(self, element) -> int:
        pid = ctypes.c_int(0)
        try:
            if self.ax.AXUIElementGetPid(element, ctypes.byref(pid)) == _AX_OK:
                return int(pid.value)
        except Exception:
            pass
        return 0

    def read_role(self, element) -> Optional[str]:
        err, ref = self.get_attr(element, _ATTR_ROLE)
        return self.to_str(ref) if err == _AX_OK else None

    def read_value(self, element) -> Optional[str]:
        err, ref = self.get_attr(element, _ATTR_VALUE)
        if err != _AX_OK:
            return None
        return self.to_str(ref)

    def reread_equals(self, element, expected: str) -> bool:
        # 个别应用应用 AX 写入略有延迟，给三次短轮询。
        for i in range(3):
            if self.read_value(element) == expected:
                return True
            if i < 2:
                time.sleep(0.03)
        return False


def _app_name(pid) -> str:
    """pid -> 进程名（日志归因用，如 Typora/TextEdit）；失败给 '?'。"""
    path = _ps_comm(pid)
    return path.rsplit("/", 1)[-1] if path else "?"


def _element_chain(s, el, max_hops=4):
    """焦点元素及其 AXParent 链（近到远）。Electron/Chromium 应用
    的焦点元素常是编辑区的子节点，全文与选区挂在上层元素上，
    只看焦点元素本身会误判“读不到”。"""
    chain = [el]
    cur = el
    for _ in range(max_hops):
        err, parent = s.get_attr(cur, _ATTR_PARENT)
        if err != _AX_OK or not parent:
            break
        chain.append(parent)
        cur = parent
    return chain


# macOS 系统默认开启「按两下空格键插入句号」（NSAutomaticPeriodSubstitutionEnabled）：
# 触发三次空格时，前两次空格（或首下提交输入法候选 + 后两下空格）会被系统替换成
# 句号「。」（中文输入法）或「. 」（英文输入法），导致原文末尾多出一个意外句号
# （实机日志 2026-12-29：飞书输入「撞车」连按三次空格被抓成 '撞车。' -> 'Crash.'）。
_AUTO_PERIOD_CACHE: tuple[float, bool] = (0.0, True)
_AUTO_PERIOD_TTL_S = 30.0
_PREV_PUNCT_FOR_PERIOD = frozenset(".。…?!？！,，、;；:：")


def is_mac_auto_period_enabled() -> bool:
    """读取 macOS 全局「连按两次空格插入句号」开关（默认开启，30s 缓存）。"""
    global _AUTO_PERIOD_CACHE
    if sys.platform != "darwin":
        return False
    now = time.monotonic()
    cached_at, cached_val = _AUTO_PERIOD_CACHE
    if cached_at > 0 and now - cached_at < _AUTO_PERIOD_TTL_S:
        return cached_val
    enabled = True  # macOS 未显式写入该键时系统默认为开启
    try:
        out = subprocess.run(
            ["defaults", "read", "NSGlobalDomain", "NSAutomaticPeriodSubstitutionEnabled"],
            capture_output=True, text=True, timeout=0.5,
        )
        if out.returncode == 0:
            val = out.stdout.strip().lower()
            if val in ("0", "false", "no"):
                enabled = False
            elif val in ("1", "true", "yes"):
                enabled = True
    except Exception:
        pass
    _AUTO_PERIOD_CACHE = (now, enabled)
    return enabled


def _has_web_area_ancestor(s, el, max_hops: int = 16) -> bool:
    """判断焦点元素是否位于 AXWebArea 内（WKWebView / Tauri / Chromium / Safari 等）。

    Web 富文本/React/Lexical/ProseMirror 编辑器不认裸 AXValue / AXSelectedText
    写入（即使回读短暂一致，JS 受控状态也会吞掉或回弹），必须走真实 Cmd+V 粘贴链路。
    """
    for node in _element_chain(s, el, max_hops=max_hops):
        if s.read_role(node) == "AXWebArea":
            return True
    return False


def strip_mac_double_space_period(
    raw_text: str,
    *,
    auto_period_enabled: Optional[bool] = None,
) -> str:
    """清理 macOS 三次空格触发时被系统「双击空格出句号」插入的末尾假句号。

    判定依据：
    - 若系统关闭了双击空格插入句号，原样 strip 返回；
    - 若末尾句号（「。」或「.」）后仍跟着 >= 3 个普通空格（如「你好。   」/「hello.   」），
      说明三次空格都未被系统替换，该句号是用户主动输入的，保留；
    - 若末尾单个句号后只有 0~2 个空格（如中文输入法首下上屏+后两下变「撞车。」、
      「撞车。 」、「撞车 。」，或英文输入法变「hello.  」/「hello. 」），
      且句号前不是省略号/标点，则该句号是双击空格副作用，剥离后再 strip。
    """
    if not raw_text:
        return ""
    cleaned = raw_text.strip()
    if not cleaned:
        return ""
    enabled = is_mac_auto_period_enabled() if auto_period_enabled is None else bool(auto_period_enabled)
    if not enabled:
        return cleaned

    body = raw_text.rstrip(" ")
    trailing_spaces = len(raw_text) - len(body)
    if trailing_spaces >= 3:
        return cleaned
    if len(body) >= 2 and body[-1] == "。":
        prefix = body[:-1].rstrip(" ")
        if prefix and prefix[-1] not in _PREV_PUNCT_FOR_PERIOD:
            stripped = prefix.strip()
            if stripped:
                return stripped
    elif len(body) >= 2 and body[-1] == ".":
        prev = body[-2]
        if not prev.isspace() and prev not in _PREV_PUNCT_FOR_PERIOD:
            stripped = body[:-1].strip()
            if stripped:
                return stripped
    return cleaned


def plan_replace(value: str, sel_loc: int, sel_len: int,
                 contains_chinese: Callable[[str], bool],
                 *, auto_period_enabled: Optional[bool] = None):
    """纯逻辑：决定替换区段与待译文本（与剪贴板流程同语义）。

    优先全文（短于 2000 字且含中文时整段替换，与剪贴板流程的最终
    偏好一致）；否则用光标所在行（行首到光标）。替换区段包含区段
    内的空格与 macOS 双击空格可能插入的末尾句号，替换时会被译文
    一并顶掉；clean 字段剥离该假句号后再送去翻译。无中文可译时返回 None。
    """
    caret = sel_loc + max(sel_len, 0)
    caret = min(max(caret, 0), len(value))
    if len(value) < 2000 and contains_chinese(value):
        start, length, text = 0, len(value), value
    else:
        line_start = value.rfind("\n", 0, caret) + 1
        start, length = line_start, caret - line_start
        text = value[line_start:caret]
    clean = strip_mac_double_space_period(text, auto_period_enabled=auto_period_enabled)
    if not clean or not contains_chinese(clean):
        return None
    return {"start": start, "length": length, "clean": clean}


def read_focused_selection() -> Optional[str]:
    """读焦点元素的选中文本（划选翻译的静默抓取）；失败返回 None。"""
    try:
        s = _Ax()
    except Exception:
        return None
    try:
        el = s.focused()
        if el is None:
            return None
        if _app_name(s.get_pid(el)) in _AX_APP_DENYLIST:
            _log_debug("AX", "read_focused_selection skipped: denylisted app")
            return None
        # 焦点元素与其父链逐个试：Electron 应用的选区文本常挂在
        # 上层元素上，只问焦点元素本身会漏。
        for node in _element_chain(s, el, max_hops=3):
            err, ref = s.get_attr(node, _ATTR_SELECTED_TEXT)
            text = s.to_str(ref) if err == _AX_OK else None
            if text:
                return text
            # WebKit / Chromium / 部分原生富文本视图通过 TextMarkerRange 暴露选区。
            m_err, m_range = s.get_attr(node, _ATTR_SELECTED_MARKER_RANGE)
            if m_err == _AX_OK and m_range:
                s_err, s_ref = s.get_param_attr(
                    node, _ATTR_STRING_FOR_MARKER_RANGE, m_range
                )
                m_text = s.to_str(s_ref) if s_err == _AX_OK else None
                if m_text:
                    return m_text
            # 退而求其次：全文 + 选区范围切片。
            sel = s.get_range(node)
            value = s.read_value(node)
            if sel is not None and value is not None and sel[1] > 0:
                piece = value[sel[0]:sel[0] + sel[1]]
                if piece:
                    return piece
        return None
    except Exception as e:
        _log_debug("AX", f"read_focused_selection failed: {e}")
        return None
    finally:
        s.close()


def _hybrid_paste(s, el, start, length, translated, original_value,
                  expected, app):
    """Electron 混合写入（用户 2026-10-29 拍板的 B 方案）。

    AX 只做读与设选区——绝不用 AX 写文本（Chromium 的 AX 文本
    写入是最脆弱的一档，飞书疑似就栽在这里）；真正的写入是把
    译文放上剪贴板、发一次 Cmd+V（整轮只闪一次菜单）。写后 AX
    回读对账：一致才算成功；不一致先 Cmd+Z 撤销并回读确认文档
    回到原文，确认干净才返回 False 让剪贴板流程接管；撤销都
    恢复不了则返回 RESULT_ABORT，整体停止，不在状态不明的
    文档上继续操作。动剪贴板前先备份，失败退出时还原。
    """
    import pyperclip

    from core.hook_macos import post_cmd_key

    range_ref = s.make_range(start, length)
    if not range_ref:
        return False
    err = s.set_attr(el, _ATTR_SELECTED_RANGE, range_ref)
    if err != _AX_OK:
        _log_info("AX", f"ax hybrid: selection set failed err={err} (app={app})")
        return False
    try:
        saved_clip = pyperclip.paste() or ""
    except Exception:
        saved_clip = ""
    try:
        pyperclip.copy(translated)
    except Exception as e:
        _log_info("AX", f"ax hybrid: clipboard write failed: {e}")
        return False
    time.sleep(0.03)
    post_cmd_key("V")
    time.sleep(0.1)
    if s.reread_equals(el, expected):
        _log_info("AX", f"ax hybrid replaced {length} chars with "
                        f"{len(translated)} chars (electron: AX read+select, one Cmd+V)")
        return True
    # 粘贴没落准：撤销一次，回读确认文档回到原文才敢交棒。
    post_cmd_key("Z")
    time.sleep(0.08)
    if s.reread_equals(el, original_value):
        try:
            pyperclip.copy(saved_clip)
        except Exception:
            pass
        _log_info("AX", f"ax hybrid paste unverified, undone cleanly (app={app}); clipboard flow takes over")
        return False
    _log_info("AX", f"ax hybrid FAILED unrecoverably: app={app} "
                    f"field={s.read_value(el)!r:.60} expected={expected!r:.60}")
    return RESULT_ABORT


def try_replace_focused(translate_func: Callable[[str], str],
                        contains_chinese: Callable[[str], bool]):
    """AX 静默替换，三态返回：

    - True：已替换且回读校验通过；
    - None：焦点字段可读、但没有可译内容（无中文，或译文为空 /
      与原文相同）。剪贴板流程抓到的必然是同一份文本、同样会
      放弃，调用方应直接结束——不要再走一遍只会白闪菜单栏的
      剪贴板流程（1.0.38 真机：译完后再次触发，先闪一轮 Cmd+A/C
      才报 aborted，正是这种空转）；
    - False：读不到值 / 选区，或写入不被目标应用接受，调用方
      回退剪贴板流程。
    - RESULT_ABORT：Electron 混合粘贴失败且自动撤销未能恢复
      原文，文档状态未确认；调用方必须整体停止并提示用户。

    应用分层（B 方案）：原生应用走全 AX（读 + 写）；Electron
    应用只用 AX 读与设选区，写入走一次 Cmd+V 的混合模式
    （_hybrid_paste）；黑名单应用（飞书）完全不碰 AX。

    失败与空转的原因一律 INFO 打出（应用名、元素角色、AX 错误
    码），不再埋进 DEBUG——1.0.38 的日志只看得到“not applicable”，
    分不清是读不到、没选区还是写不进。
    """
    try:
        s = _Ax()
    except Exception:
        return False
    try:
        el0 = s.focused()
        if el0 is None:
            _log_info("AX", "ax not applicable: no focused element")
            return False
        app = _app_name(s.get_pid(el0))
        if app in _AX_APP_DENYLIST:
            _log_info("AX", f"ax skipped: app={app} on denylist, clipboard flow")
            return False
        picked = None
        roles = []
        for el in _element_chain(s, el0):
            roles.append(s.read_role(el) or "?")
            value = s.read_value(el)
            if value:
                picked = (el, value)
                break
            if value == "" and picked is None:
                # 先记下空值元素；链上再没有带文本的就用它（空字段
                # 本来就无可译内容，走 None 空转出口）。
                picked = (el, "")
        if picked is None:
            _log_info("AX", f"ax not applicable: value unreadable (app={app}, roles={roles})")
            return False
        el, value = picked
        sel = s.get_range(el)
        if sel is None:
            # 全文计划（<2000 字且含中文）根本不需要选区参与——
            # plan_replace 在该分支只用全文。选区读不到不再一票
            # 否决短文档；长文档仍回退（行计划离不开真实光标）。
            if len(value) < 2000 and contains_chinese(value):
                sel = (len(value), 0)
            else:
                _log_info("AX", f"ax not applicable: selection range unreadable "
                                f"(app={app}, value={len(value)} chars)")
                return False
        plan = plan_replace(value, sel[0], sel[1], contains_chinese)
        if plan is None:
            _log_info("AX", f"ax idle: field readable, nothing to translate "
                            f"(app={app}, value={len(value)} chars)")
            return None
        translated = translate_func(plan["clean"])
        if not translated or translated == plan["clean"]:
            _log_info("AX", "ax idle: translation empty or identical")
            return None
        start, length = plan["start"], plan["length"]
        expected = value[:start] + translated + value[start + length:]
        app_kind = detect_app_kind(s.get_pid(el0))
        is_web = _has_web_area_ancestor(s, el0)
        if app_kind == "electron" or is_web:
            return _hybrid_paste(
                s, el, start, length, translated, value, expected, app)
        # 写入一：把选区设到目标区段，再写 AXSelectedText（等价于对
        # 选区打字，不经剪贴板、不发组合键）。
        ok = False
        err_sel = None
        range_ref = s.make_range(start, length)
        if range_ref:
            err = s.set_attr(el, _ATTR_SELECTED_RANGE, range_ref)
            if err == _AX_OK:
                text_ref = s.cfstr(translated)
                if text_ref:
                    err_sel = s.set_attr(el, _ATTR_SELECTED_TEXT, text_ref)
                    if err_sel == _AX_OK:
                        ok = s.reread_equals(el, expected)
            else:
                err_sel = err
        err_val = None
        if not ok:
            # 写入二：整值写入（有些应用只认 AXValue 可写）。
            value_ref = s.cfstr(expected)
            if value_ref:
                err_val = s.set_attr(el, _ATTR_VALUE, value_ref)
                if err_val == _AX_OK:
                    ok = s.reread_equals(el, expected)
        if not ok:
            _log_info("AX", f"ax write failed: app={app} roles={roles} "
                            f"seltext_err={err_sel} value_err={err_val}")
            return False
        # 光标放到译文末尾（尽力而为，失败不影响替换结果）。
        caret_ref = s.make_range(start + len(translated), 0)
        if caret_ref:
            s.set_attr(el, _ATTR_SELECTED_RANGE, caret_ref)
        _log_info(
            "AX",
            f"ax replaced {length} chars with {len(translated)} chars (silent, app={app})",
        )
        return True
    except Exception as e:
        if e.__class__.__name__ == "TranslationError":
            raise
        _log_info("AX", f"ax attempt raised: {e}")
        return False
    finally:
        s.close()
