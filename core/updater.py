"""在线更新：检查 GitHub Releases、比对版本、按平台选包、下载。

刻意保持 Qt-free（只有标准库），这样版本比对和选包逻辑不用起
Qt 就能单测；界面侧的线程与弹窗在 ui/settings_window.py 里。

更新源（按顺序尝试，全部走匿名请求，仓库公开、无需 token）：
1. Gitee Releases（gitee.com/JingRuirui/manggo-pro-client）——2026-11-05
   起主源。起因：GitHub 仓库账号被停用（API 403 suspended），GitHub
   侧整体不可用，发布与更新一起切到 Gitee；
2. GitHub Releases 直连（匿名调用限额 60 次/小时/IP，手动检查够用）；
   账号恢复后这一源仍然可用，逻辑保留，不做删除；
3. gh-proxy.com 代理的同一 Releases 接口（实测可用）；
4. jsDelivr data API 查版本（实测与 GitHub 最新 tag 一致），下载地址
   按发行版附件命名规则构造，下载时优先走代理。
Gitee 侧只有 404 不算定性结论（可能只是没发发行版），换下一源；
GitHub 直连 404 仍是定性结论，直接报错。网络失败、403/5xx、
解析失败都换下一个源。Actions Artifacts 30 天过期，不能当更新源，
所以发布走 Release（见工作流的 publish-release job）。

国内直连 GitHub 常常失败，所以检查与下载都有镜像回退：检查走
上面的源链，下载对每个地址再展开直连 + 各代理的候选顺序。
CNB 镜像目前不存在（cnb.cool 上查不到同名仓库），建好镜像后
再接 CNB 源；ghfast.top 只代理下载、不代理 API，所以只进下载候选。

分卷（2026-11-05 起）：Gitee 免费版单附件上限 100MB，Windows 便携版
zip 打不进这个限制，发布时按 90MiB 切成 `<附件名>.part.aa`、`.part.ab`…
客户端在整包附件不存在时自动按序收集分卷，下载后拼回整包再按整包
SHA256 校验（见 download_and_verify_split）。1.0.50 之前的老客户端
不认识分卷，便携版用户需要手动下载一次。

不做增量更新。更新流程（1.0.47 起按用户要求改静默式）：
检查到新版即在后台把安装包备好（下载 + SHA256 校验 + 平台预
处理，落到数据目录的 updates/<版本>/，见 prepare_update），
弹窗只在备好之后出现；用户点“立即更新”即静默安装——应用退
出，一个独立脚本完成安装并把应用重新打开：
- Windows 安装版：PowerShell 脚本静默跑 Inno 安装器
  （/VERYSILENT；安装器需管理员权限时由其自身清单弹一次 UAC，
  这是 Windows 机制，绕不开）；
- Windows 便携版：解压暂存后由脚本 robocopy 覆盖程序目录
  （数据文件不在包内，不会被动）；
- macOS：运行在可写 .app 内时走自替换（ditto 暂存 → 交换
  脚本换包，旧版留 .bak、失败自动恢复）；磁盘映像里运行则
  回退到打开 DMG 手动拖放；
- Linux：bash 脚本走 pkexec dpkg -i（一次系统密码确认），
  无 pkexec 时回退打开安装包。

完整性（2026-10-28 review 问题3）：
- 每个 Release 附带 SHA256SUMS（CI 在 publish 时生成，第 9 个附件），
  下载后按文件名比对 SHA256，不一致或缺失都删文件并拒绝安装。
- 同时核对 Content-Length：实收字节与声明不符视为截断，换下一个镜像。
- 读取阶段的超时（TimeoutError / OSError）与连接失败一样，都会切到
  下一个源，不会直接崩掉整个更新。
- 信任模型说清楚：校验文件优先走 GitHub 直连（小文件，直连成功时
  校验是强的）；只有代理可用时，校验只能防损坏/截断，防不住代理
  本身同时伪造安装包与校验文件。Authenticode 签名需要代码签名证书，
  目前没有证书，先不做，等拿到证书再给安装器加签。
"""

import hashlib
import html
import shutil
import zipfile
import json
import os
import platform
import re
import shlex
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

REPO = "programmerguohuajing/manggo-pro-client"
API_LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
# 主更新源（2026-11-05 起因 GitHub 账号停用切过来）。Gitee 的 Release
# 对象与 GitHub 同构：tag_name / body / assets[].browser_download_url，
# 所以解析函数可以共用一套字段名，只有"哪个域名"不同。
GITEE_REPO = "JingRuirui/manggo-pro-client"
GITEE_API_LATEST = f"https://gitee.com/api/v5/repos/{GITEE_REPO}/releases/latest"
GITEE_DOWNLOAD_BASE = f"https://gitee.com/{GITEE_REPO}/releases/download"
# 实测可用的加速源（2026-10-28 沙箱验证）：
# - gh-proxy.com：API 与下载都能代理；
# - ghfast.top：只能代理下载，API 返回的不是 JSON，只进下载候选；
# - jsDelivr data API：版本与 GitHub 最新 tag 一致，但只能提供仓库
#   文件、不能提供 Release 附件，所以只做版本源。
# mirror.ghproxy.com / ghproxy.net / proxy.ghproxy.com 同期实测不可用，
# 不放进默认链。
PROXY_PREFIXES = ("https://gh-proxy.com/", "https://ghfast.top/")
JSDELIVR_DATA = f"https://data.jsdelivr.com/v1/packages/gh/{REPO}"


class UpdateError(Exception):
    pass


class _Fallback(Exception):
    """该源不可用，换下一个源；不是最终错误。"""


class _DefinitiveDownloadError(UpdateError):
    """下载地址定性不存在（404），换镜像也没有意义，直接报错。"""


def parse_version(text):
    """把 "v1.2.3" / "1.2" 解析成 (1, 2, 3)；解析不了返回 None。

    预发布后缀（如 1.0.1-beta）只比数字部分：后缀不参与比较，
    因为 Releases 的 /latest 本来就不返回预发布。
    """
    if not text:
        return None
    text = str(text).strip()
    if text.startswith("v"):
        text = text[1:]
    core = text.split("-")[0].split("+")[0]
    parts = core.split(".")
    if not parts or any(not p.isdigit() for p in parts):
        return None
    nums = [int(p) for p in parts]
    while len(nums) < 3:
        nums.append(0)
    return tuple(nums[:3])


def is_newer(remote_version, local_version) -> bool:
    """远程版是否比本地版新；任一解析失败都返回 False（不误报）。"""
    remote = parse_version(remote_version)
    local = parse_version(local_version)
    if remote is None or local is None:
        return False
    return remote > local


def release_notes_to_html(notes) -> str:
    """把 Release 正文转成更新弹窗可用的富文本（纯文本处理，不依赖 Qt）。

    - 先转义 HTML，防止正文里的 < > & 被当成标签；
    - **加粗** → <b>；
    - URL → 可点链接；compare 链接显示为“查看完整更新日志”，其余显示原地址；
    - 换行 → <br>。
    调用方（更新弹窗）把返回串交给 QTextBrowser 显示，链接由它打开浏览器。
    """
    text = html.escape(notes or "")
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)

    def _link(m):
        url = m.group(0)
        # url 来自已转义文本（& 已是 &amp;），直接放进 href 与文案都安全，
        # 不要二次转义（否则 &amp; 会显示成字面 &amp;）。
        label = "查看完整更新日志" if "/compare/" in url else url
        return f'<a href="{url}">{label}</a>'

    text = re.sub(r"https?://[^\s<>\"']+", _link, text)
    return text.replace("\n", "<br>")


def _fetch_api_release(url, timeout):
    """从一个 Releases /latest 接口取 Release；不可用时报 _Fallback。

    只有 404 是定性结论（确实没有 Release，或者仓库是私有的——
    GitHub 对匿名用户隐藏私有仓库，一律返回 404，两者无法区分，
    所以文案不把话说死），直接报 UpdateError；网络失败、403/5xx、
    解析失败都只是该源不可用，交给调用方换下一个源。
    """
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "ManggoProClient-Updater",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("无法读取公开的 Release 信息（可能暂无 Release，或仓库未公开）")
        raise _Fallback(f"HTTP {e.code}")
    except (urllib.error.URLError, OSError) as e:
        # OSError 含 TimeoutError：读取阶段的超时不走 URLError 包装，
        # 直接以 TimeoutError 抛出，不捕获它就切不到下一个源。
        raise _Fallback(f"网络请求失败：{getattr(e, 'reason', e)}")
    except (ValueError, KeyError) as e:
        raise _Fallback(f"更新信息解析失败：{e}")
    assets = [
        {"name": a.get("name", ""), "url": a.get("browser_download_url", "")}
        for a in data.get("assets", [])
        if a.get("browser_download_url")
    ]
    return {
        "version": (data.get("tag_name") or "").lstrip("v"),
        "tag": data.get("tag_name") or "",
        "body": data.get("body") or "",
        "assets": assets,
    }


def _fetch_gitee_release(timeout):
    """从 Gitee 的 Releases /latest 接口取最新发行版。

    与 GitHub 的差别只有两处：
    - 404 不当定性结论。Gitee 上"没发发行版"和"仓库私有"同样返回 404，
      而 GitHub 侧可能还有历史 Release，所以这里报 _Fallback 让调用方
      继续试下一源，不要一上来就给用户报错；
    - assets 里混着 Gitee 自动生成的源码包（.../archive/refs/tags/*.zip），
      它不是安装包，按 URL 特征剔掉，免得 select_asset 选错。
    """
    request = urllib.request.Request(
        GITEE_API_LATEST,
        headers={
            "Accept": "application/json",
            "User-Agent": "ManggoProClient-Updater",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise _Fallback("Gitee 上暂无发行版")
        raise _Fallback(f"HTTP {e.code}")
    except (urllib.error.URLError, OSError) as e:
        raise _Fallback(f"网络请求失败：{getattr(e, 'reason', e)}")
    except (ValueError, KeyError) as e:
        raise _Fallback(f"更新信息解析失败：{e}")
    assets = []
    for a in data.get("assets", []) or []:
        url = a.get("browser_download_url", "")
        if not url or "/archive/refs/tags/" in url:
            continue
        assets.append({"name": a.get("name", ""), "url": url})
    return {
        "version": (data.get("tag_name") or "").lstrip("v"),
        "tag": data.get("tag_name") or "",
        "body": data.get("body") or "",
        "assets": assets,
        "download_base": GITEE_DOWNLOAD_BASE,
    }


def _constructed_asset(tag, channel=None):
    """按发行版附件命名规则，给当前平台构造一个附件（jsDelivr 源用）。

    jsDelivr data API 只给版本号，不给附件列表；但附件名是发布工作流
    定的（见 select_asset 的匹配规则），所以能按平台 + 渠道 + 架构
    反推出来。未知平台返回 None，调用方按“没有当前平台的安装包”处理。
    """
    if channel is None:
        from core.version import get_channel

        channel = get_channel()
    version = tag.lstrip("v")
    if sys.platform == "win32":
        name = (
            "ManggoProClient-Setup.exe"
            if channel == "安装版"
            else "ManggoProClient-Windows-x64.zip"
        )
    elif sys.platform == "darwin":
        name = (
            "ManggoProClient-macOS-AppleSilicon.dmg"
            if _arch_key() == "arm"
            else "ManggoProClient-macOS-Intel.dmg"
        )
    elif sys.platform.startswith("linux"):
        name = f"manggo-pro-client_{version}_amd64.deb"
    else:
        return None
    direct = f"https://github.com/{REPO}/releases/download/{tag}/{name}"
    # 走到 jsDelivr 源，说明直连与代理 API 都已失败，下载优先走代理。
    return {"name": name, "url": PROXY_PREFIXES[0] + direct}


def _fetch_jsdelivr_release(timeout):
    """从 jsDelivr data API 取最新版本；返回与 _fetch_api_release 同形的 dict。

    data API 的 versions 按版本号排，但不保证顺序，所以取解析后最大
    的一个；body 拿不到，置空（界面只在有新版时展示它，可空）。
    """
    request = urllib.request.Request(
        JSDELIVR_DATA,
        headers={"User-Agent": "ManggoProClient-Updater"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise _Fallback(f"HTTP {e.code}")
    except (urllib.error.URLError, OSError) as e:
        raise _Fallback(f"网络请求失败：{getattr(e, 'reason', e)}")
    except (ValueError, KeyError) as e:
        raise _Fallback(f"更新信息解析失败：{e}")
    best = None
    for entry in data.get("versions", []) or []:
        parsed = parse_version(entry.get("version", ""))
        if parsed is not None and (best is None or parsed > best[0]):
            best = (parsed, entry["version"])
    if best is None:
        raise _Fallback("jsDelivr 暂无该仓库版本")
    tag = "v" + best[1]
    asset = _constructed_asset(tag)
    return {
        "version": best[1],
        "tag": tag,
        "body": "",
        "assets": [asset] if asset is not None else [],
    }


def fetch_latest(timeout=10):
    """按 Gitee → 直连 → gh-proxy → jsDelivr 的顺序查最新 Release。

    返回 {"version", "tag", "body", "assets": [{"name", "url"}],
    "download_base", "via": 源名}。download_base 是该源的附件根地址，
    校验文件（SHA256SUMS）也要从同一个源取，否则会出现"包从 Gitee 来、
    校验文件从 GitHub 来"的错配，下载慢时还会白等一次超时。
    timeout 是每个源的单次超时（秒），不是总超时；最坏约 40 秒，
    检查跑在界面线程之外，不会冻住界面。
    """
    strategies = [
        ("Gitee", lambda: _fetch_gitee_release(timeout)),
        ("GitHub 直连", lambda: _fetch_api_release(API_LATEST, timeout)),
        ("gh-proxy", lambda: _fetch_api_release(PROXY_PREFIXES[0] + API_LATEST, timeout)),
        ("jsDelivr", lambda: _fetch_jsdelivr_release(timeout)),
    ]
    reasons = []
    for name, fn in strategies:
        try:
            release = fn()
        except UpdateError:
            raise
        except _Fallback as e:
            reasons.append(f"{name}：{e}")
            continue
        release.setdefault("download_base", f"https://github.com/{REPO}/releases/download")
        release["via"] = name
        return release
    raise UpdateError(f"无法连接更新服务器（已尝试国内源与镜像）：{'；'.join(reasons)}")


def _arch_key():
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return "arm"
    return "intel"


def select_asset(release, channel=None):
    """按当前平台 + 渠道选下载包；选不到返回 None。

    channel 影响 Windows：安装版下 Setup 安装器，覆盖安装；
    便携版下便携包 zip（运行中的 exe 锁文件，无法自己覆盖自己，
    只能下载后由用户解压覆盖）。
    """
    if channel is None:
        from core.version import get_channel

        channel = get_channel()
    # Linux 的发行包按 "manggo-pro-client_<版本>_amd64.deb" 前缀匹配，
    # 名字里带版本号，不能写死，所以这里只对 win/mac 取定名。
    wanted = _platform_asset_name(channel)
    for asset in release.get("assets", []):
        name = asset.get("name", "")
        if wanted is not None and name == wanted:
            return asset
        if (
            sys.platform.startswith("linux")
            and name.startswith("manggo-pro-client_")
            and name.endswith("_amd64.deb")
        ):
            return asset
    return None


def download_dir():
    """用户下载目录；没有 Downloads 文件夹时退到系统临时目录。"""
    downloads = os.path.join(os.path.expanduser("~"), "Downloads")
    if os.path.isdir(downloads):
        return downloads
    return tempfile.gettempdir()


# ---------------- 分卷（Gitee 单附件 100MB 上限） ----------------

PART_SUFFIX_RE = re.compile(r"\.part\.[a-z]{2}$")


def split_part_name(name, index):
    """分卷文件名：<name>.part.aa / .ab …（与 tools/release_gitee.py 同规则）。

    两位定长小写字母后缀，保证字典序 == 拼接顺序，最多 676 卷。
    """
    suffix = chr(ord("a") + index // 26) + chr(ord("a") + index % 26)
    return f"{name}.part.{suffix}"


def collect_split_parts(release, base_name):
    """收集 <base_name>.part.xx 形式的附件，按拼接顺序返回；没有返回 []。

    附件列表不带大小，顺序只能靠文件名，所以后缀必须定长两位；
    只认这种形态，避免把旧版残留、备份之类的附件误当分卷。
    """
    prefix = base_name + ".part."
    parts = [
        asset
        for asset in release.get("assets", [])
        if asset.get("name", "").startswith(prefix)
        and PART_SUFFIX_RE.search(asset.get("name", ""))
    ]
    parts.sort(key=lambda a: a.get("name", ""))
    return parts


def _platform_asset_name(channel=None):
    """当前平台 + 渠道对应的整包附件名；Linux 走前缀匹配，返回 None。"""
    if channel is None:
        from core.version import get_channel

        channel = get_channel()
    if sys.platform == "win32":
        return (
            "ManggoProClient-Setup.exe"
            if channel == "安装版"
            else "ManggoProClient-Windows-x64.zip"
        )
    if sys.platform == "darwin":
        return (
            "ManggoProClient-macOS-AppleSilicon.dmg"
            if _arch_key() == "arm"
            else "ManggoProClient-macOS-Intel.dmg"
        )
    return None


def _linux_whole_name(release):
    """Linux 的整包名是 `manggo-pro-client_<版本>_amd64.deb`，名字带版本号，
    没法写死；分卷后附件名是 `<整包名>.part.aa`，所以从分卷名反推整包名。

    没有这条，Linux 的 deb 超过 100MB 被分卷后，`select_split_asset` 会因为
    `_platform_asset_name` 返回 None 而直接放弃 —— 表现是「检查更新永远说没有新版本」。
    """
    pattern = re.compile(r"^(manggo-pro-client_.*_amd64\.deb)\.part\.[a-z]{2}$")
    for asset in release.get("assets", []):
        match = pattern.match(asset.get("name", ""))
        if match:
            return match.group(1)
    return None


def select_split_asset(release, channel=None):
    """整包附件不存在时，找它的分卷组；返回 {"name", "parts"} 或 None。

    分卷只在整包超限时才会出现在发行版里，所以正常情况这里返回 None，
    多走一遍列表没有代价。
    """
    name = _platform_asset_name(channel)
    if not name and sys.platform.startswith("linux") and not sys.platform == "darwin":
        name = _linux_whole_name(release)
    if not name:
        return None
    parts = collect_split_parts(release, name)
    return {"name": name, "parts": parts} if parts else None


def _update_kind(channel=None):
    """备包的安装形态，决定后续解压/安装脚本怎么走。"""
    if channel is None:
        from core.version import get_channel

        channel = get_channel()
    if sys.platform == "win32":
        return "win_setup" if channel == "安装版" else "win_portable"
    if sys.platform == "darwin":
        return "mac_dmg"
    if sys.platform.startswith("linux"):
        return "linux_deb"
    return None


def _download_candidates(url):
    """把一个下载地址展开成候选顺序：原地址优先，其次直连，其次各代理。

    检查走哪个源，下载就优先走哪个源（原地址已经是那个源的形式）；
    原地址失败时再试其他形式。去重，保证每个地址最多试一次。

    只有 GitHub 的地址才展开代理：gh-proxy / ghfast 都是"前缀 + GitHub
    原链接"的转发器，给 Gitee 的链接加前缀只会拿到 404，白等超时。
    """
    base = url
    for prefix in PROXY_PREFIXES:
        if url.startswith(prefix):
            base = url[len(prefix):]
            break
    if "github.com/" not in base and "githubusercontent.com/" not in base:
        return [url] if url else []
    candidates = []
    for candidate in [url, base] + [prefix + base for prefix in PROXY_PREFIXES]:
        if candidate and candidate not in candidates:
            candidates.append(candidate)
    return candidates


def _download_one(url, dest_path, progress_cb=None):
    """从单个地址下载；失败时报 UpdateError（404 则报定性错误）。"""
    request = urllib.request.Request(
        url, headers={"User-Agent": "ManggoProClient-Updater"}
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as resp:
            total = resp.headers.get("Content-Length")
            total = int(total) if total and total.isdigit() else 0
            received = 0
            with open(dest_path, "wb") as f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    received += len(chunk)
                    if total and progress_cb:
                        progress_cb(min(100, received * 100 // total))
            if total and received != total:
                # 截断的下载以前会判成功；现在视为失败，交给调用方换镜像。
                raise UpdateError(
                    f"下载不完整：声明 {total} 字节，实收 {received} 字节：{url}"
                )
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise _DefinitiveDownloadError(f"下载地址不存在（HTTP 404）：{url}")
        raise UpdateError(f"下载失败（HTTP {e.code}）：{url}")
    except (urllib.error.URLError, OSError) as e:
        # 读取阶段的 TimeoutError 不包在 URLError 里，不捕获就切不到下一个镜像。
        raise UpdateError(f"下载失败：{getattr(e, 'reason', e)}")
    return dest_path


SHA256SUMS_NAME = "SHA256SUMS"


def sha256sums_url(tag, download_base=None):
    """某 tag 的 SHA256SUMS 地址（Release 的第 9 个附件）。

    download_base 由 fetch_latest 按命中源给出（Gitee 或 GitHub）；不给时
    退回 GitHub，保持老调用点可用。校验文件必须与安装包同源，否则会出现
    "包从 Gitee 下、校验文件去 GitHub 取"的错配。
    """
    base = (download_base or f"https://github.com/{REPO}/releases/download").rstrip("/")
    return f"{base}/{tag}/{SHA256SUMS_NAME}"


def parse_sha256sums(text):
    """解析 sha256sum 输出：{文件名: 小写 hex}。

    兼容 `hash  name` 与 `hash *name` 两种格式；文件名含空格也能解析
    （hash 固定 64 位 hex，取第一段，余下整段是文件名）。
    非法行跳过。"""
    result = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            continue
        digest, name = parts[0].lower(), parts[1].strip().lstrip("*")
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            continue
        if name:
            result[name] = digest
    return result


def _sha256_of_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _fetch_text_candidates(url, timeout=15):
    """按 [_download_candidates 的顺序] 取一个小文本文件（SHA256SUMS 用）。

    校验文件优先走与安装包相同的源：文件小，同源成功时校验是强的；
    404 说明该版本根本没附校验文件，是定性结论；网络失败才换下一个
    候选（GitHub 地址才会展开代理，见 _download_candidates）。
    全部失败时报 UpdateError（不静默放行）。"""
    candidates = _download_candidates(url)
    errors = []
    for candidate in candidates:
        request = urllib.request.Request(
            candidate, headers={"User-Agent": "ManggoProClient-Updater"}
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as resp:
                return resp.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            if candidate == candidates[0] and e.code == 404:
                raise UpdateError(
                    "该版本未附带 SHA256SUMS 校验文件，拒绝安装"
                    "（请在发行版页面重新下载完整发行包）"
                )
            errors.append(f"{candidate}：HTTP {e.code}")
        except (urllib.error.URLError, OSError) as e:
            errors.append(f"{candidate}：{getattr(e, 'reason', e)}")
    raise UpdateError(f"无法下载 SHA256SUMS 校验文件：{'；'.join(errors)}")


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _load_sums(tag, download_base=None):
    """取该 tag 的 SHA256SUMS 并解析成 {文件名: 摘要}。"""
    return parse_sha256sums(_fetch_text_candidates(sha256sums_url(tag, download_base)))


def _verify_against_sums(dest_path, sums):
    """按文件名比对 SHA256；清单里没有该文件也视为失败（不静默放行）。"""
    name = os.path.basename(dest_path)
    expected = sums.get(name)
    if expected is None:
        raise UpdateError(f"SHA256SUMS 中没有 {name} 的记录，拒绝安装")
    actual = _sha256_of_file(dest_path)
    if actual != expected:
        raise UpdateError(
            "校验失败：下载的文件与发布时的 SHA256 不一致"
            "（可能被篡改或下载不完整），已删除该文件"
        )


def download_and_verify(url, dest_path, tag, progress_cb=None, download_base=None):
    """下载并做 SHA256 校验；任一环节失败都删文件并报错，绝不放行。

    tag 为空时无法定位校验文件，直接拒绝（调用方必须传 Release 的 tag）。
    download_base 是 Release 命中源的附件根地址（见 fetch_latest），
    校验文件从同一源取。
    """
    if not tag:
        raise UpdateError("缺少版本信息，无法校验安装包，拒绝安装")
    download(url, dest_path, progress_cb)
    try:
        _verify_against_sums(dest_path, _load_sums(tag, download_base))
    except UpdateError:
        _remove_quietly(dest_path)
        raise
    return dest_path


def _merge_parts(part_paths, dest_path):
    """按顺序把分卷拼成整包；先写 .merging 再原子改名，不留下半个包。"""
    tmp = dest_path + ".merging"
    try:
        with open(tmp, "wb") as out:
            for path in part_paths:
                with open(path, "rb") as src:
                    shutil.copyfileobj(src, out, 1024 * 1024)
        os.replace(tmp, dest_path)
    except OSError as e:
        _remove_quietly(tmp)
        raise UpdateError(f"合并分卷失败：{e}")
    return dest_path


def download_and_verify_split(
    parts, dest_path, tag, progress_cb=None, download_base=None
):
    """下载全部分卷 → 按序拼接 → 用整包的 SHA256 校验。

    Gitee 免费版单附件上限 100MB，便携版 zip 超限只能分卷发布（见
    tools/release_gitee.py）。分卷本身不做逐卷校验：任何一卷损坏或截断，
    拼接结果都对不上整包摘要，校验一次就够。发布侧在 SHA256SUMS 里同时
    登记了整包与每一卷，这里用"卷数是否与清单一致"提前挡住漏传/多传，
    免得白下载一遍才失败。

    进度：附件列表不给大小，下载前算不出总分母，所以按"第 i/n 卷"均分
    0-100 区间，保证单调、不倒退回 0。
    """
    if not tag:
        raise UpdateError("缺少版本信息，无法校验安装包，拒绝安装")
    if not parts:
        raise UpdateError("分卷列表为空，无法下载安装包")
    name = os.path.basename(dest_path)
    part_dir = os.path.join(os.path.dirname(dest_path) or ".", ".parts")
    shutil.rmtree(part_dir, ignore_errors=True)
    os.makedirs(part_dir, exist_ok=True)
    _remove_quietly(dest_path)
    try:
        count = len(parts)
        span = 100.0 / count
        local_parts = []
        for index, asset in enumerate(parts):
            local = os.path.join(part_dir, os.path.basename(asset["name"]))
            base = index * span

            def _report(percent, base=base, span=span):
                if progress_cb:
                    progress_cb(min(99, int(base + percent * span / 100.0)))

            download(asset["url"], local, _report)
            local_parts.append(local)
        _merge_parts(local_parts, dest_path)
        sums = _load_sums(tag, download_base)
        listed = [k for k in sums if k.startswith(name + ".part.")]
        if listed and len(listed) != count:
            raise UpdateError(
                f"分卷数量不符：发行版有 {count} 卷，校验清单记录 {len(listed)} 卷"
                "（可能漏传或多传），拒绝安装"
            )
        _verify_against_sums(dest_path, sums)
    except UpdateError:
        _remove_quietly(dest_path)
        raise
    finally:
        shutil.rmtree(part_dir, ignore_errors=True)
    return dest_path


def download(url, dest_path, progress_cb=None):
    """按候选顺序下载到 dest_path；progress_cb(percent) 在已知总大小时回调。

    全部候选失败时删掉残缺文件再报错，避免用户拿到一半的安装包。
    """
    errors = []
    for candidate in _download_candidates(url):
        try:
            return _download_one(candidate, dest_path, progress_cb)
        except _DefinitiveDownloadError:
            raise
        except UpdateError as e:
            errors.append(str(e))
    try:
        os.remove(dest_path)
    except OSError:
        pass
    raise UpdateError(f"下载失败（已尝试 {len(errors)} 个地址）：{'；'.join(errors)}")


def select_mac_zip_asset(release):
    """macOS 自替换用的 zip 附件（DMG 不能原地解压替换，必须用 zip）。"""
    wanted = (
        "ManggoProClient-macOS-AppleSilicon.zip"
        if _arch_key() == "arm"
        else "ManggoProClient-macOS-Intel.zip"
    )
    for asset in release.get("assets", []):
        if asset.get("name") == wanted:
            return asset
    return None


def app_bundle_from_executable(executable):
    """.../X.app/Contents/MacOS/<exe> → .../X.app；不匹配返回 None。"""
    path = os.path.abspath(executable or "")
    parts = path.split(os.sep)
    if (
        len(parts) >= 4
        and parts[-3] == "Contents"
        and parts[-2] == "MacOS"
        and parts[-4].endswith(".app")
    ):
        return os.sep.join(parts[:-3])
    return None


def mac_self_update_bundle():
    """当前进程跑在可自替换的 .app 里时返回其路径，否则 None。

    在磁盘映像（/Volumes/...）里运行时不自替换：映像只读，且那是
    便携试运行场景，继续走打开 DMG 的老流程。/Applications 是否
    可写不在这里预判——交换脚本换不动时会自动恢复并重开旧版。
    """
    if sys.platform != "darwin":
        return None
    bundle = app_bundle_from_executable(sys.executable)
    if bundle is None or bundle.startswith("/Volumes/"):
        return None
    return bundle


def stage_mac_update(zip_path, work_dir):
    """用 ditto 解压更新 zip，返回暂存的 .app 路径。

    必须用 ditto 而不是 zipfile：.app 里有符号链接和可执行位，
    zipfile 解压不保这两样，解出来的应用跑不起来。
    """
    stage_dir = os.path.join(work_dir, "stage")
    os.makedirs(stage_dir, exist_ok=True)
    result = subprocess.run(
        ["/usr/bin/ditto", "-x", "-k", zip_path, stage_dir],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise UpdateError(f"解压更新包失败：{(result.stderr or '').strip()[:200]}")
    app = os.path.join(stage_dir, "ManggoProClient.app")
    if not os.path.isdir(app):
        raise UpdateError("更新包里没有 ManggoProClient.app，已放弃自更新")
    return app


def build_mac_swap_script(pid, src_app, dst_app, log_path):
    """交换脚本正文（纯函数，便于单测）。

    等应用退出（最多 30 秒）→ 旧版改名为 .bak → ditto 新版到位 →
    去隔离属性 → 重新打开。备份或覆盖任一步失败：恢复旧版并打开，
    绝不把用户留在没有可用应用的状态。
    """
    q = shlex.quote
    return (
        "#!/bin/bash\n"
        f"exec >>{q(log_path)} 2>&1\n"
        'echo "mac self-update swap: $(date)"\n'
        f"PID={int(pid)}\n"
        f"SRC={q(src_app)}\n"
        f"DST={q(dst_app)}\n"
        'for i in $(seq 1 100); do kill -0 "$PID" 2>/dev/null || break; sleep 0.3; done\n'
        'if kill -0 "$PID" 2>/dev/null; then echo "app did not exit in 30s, abort"; exit 1; fi\n'
        'rm -rf "$DST.bak"\n'
        'if ! mv "$DST" "$DST.bak"; then echo "backup failed, reopening current app"; open "$DST"; exit 1; fi\n'
        'if ! /usr/bin/ditto "$SRC" "$DST"; then echo "ditto failed, restoring backup"; rm -rf "$DST"; mv "$DST.bak" "$DST"; open "$DST"; exit 1; fi\n'
        'xattr -dr com.apple.quarantine "$DST" 2>/dev/null\n'
        'echo "swap done, relaunching"\n'
        'open "$DST"\n'
    )


def write_mac_swap_script(pid, src_app, dst_app, work_dir):
    """把交换脚本写到 work_dir 并加可执行位，返回脚本路径。"""
    script_path = os.path.join(work_dir, "swap.sh")
    log_path = os.path.join(work_dir, "swap.log")
    with open(script_path, "w", encoding="utf-8") as f:
        f.write(build_mac_swap_script(pid, src_app, dst_app, log_path))
    os.chmod(script_path, 0o755)
    return script_path


# ---------------- 静默更新：后台备包 + 一键安装 ----------------


def update_cache_dir():
    """备包缓存目录：数据目录下的 updates/（与 config.json 同处）。

    不用 Downloads 或共享临时目录：安装包会被（提权）执行，包
    必须落在只有当前用户可写的位置；且安装前按 meta 里的
    SHA256 复验（verify_prepared），占位替换过不了这一关。
    """
    from core.paths import data_file

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    base = os.path.dirname(data_file(os.path.join(root, "config.json")))
    path = os.path.join(base, "updates")
    os.makedirs(path, exist_ok=True)
    return path


def _extract_zip_safely(zip_path, dest_dir):
    """解压 zip 到 dest_dir，拒绝穿越路径的条目（zip-slip）。"""
    os.makedirs(dest_dir, exist_ok=True)
    dest_root = os.path.abspath(dest_dir)
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            target = os.path.abspath(os.path.join(dest_root, info.filename))
            if target != dest_root and not target.startswith(dest_root + os.sep):
                raise UpdateError(f"更新包含非法路径条目：{info.filename}")
            zf.extract(info, dest_root)


def _portable_staged_root(extract_dir):
    """便携 zip 解压后定位真正的程序根。

    发布工作流是 Compress-Archive -Path dist/ManggoProClient，
    包里多套一层 ManggoProClient/ 文件夹；若解压根下只有一个
    目录且里面有主程序 exe，程序根就是那一层，否则就是解压根。
    """
    try:
        entries = os.listdir(extract_dir)
    except OSError:
        return extract_dir
    if len(entries) == 1:
        only = os.path.join(extract_dir, entries[0])
        if os.path.isdir(only) and os.path.isfile(
            os.path.join(only, "ManggoProClient.exe")
        ):
            return only
    return extract_dir


def prepare_update(release, progress_cb=None):
    """把某个 Release 的安装包备好并返回 meta（同时落 meta.json）。

    下载 + SHA256 校验 + 平台预处理（mac 自替换先 ditto 暂存，
    Windows 便携版先解压暂存）。已备好的同版本直接返回现成
    meta（幂等：重复检查不重复下载）。其他版本的旧备包会被清
    掉，缓存里只留一个目标版本。
    """
    from core.version import get_channel

    version = (release.get("version") or "").strip()
    if not version:
        raise UpdateError("Release 缺少版本号，无法备包")
    existing = read_prepared()
    if (
        existing
        and existing.get("version") == version
        and os.path.isfile(existing.get("path", ""))
    ):
        return existing

    channel = get_channel()
    bundle = mac_self_update_bundle()
    asset = None
    parts = None
    kind = None
    if sys.platform == "darwin" and bundle is not None:
        asset = select_mac_zip_asset(release)
        if asset is not None:
            kind = "mac_swap"
    if asset is None:
        asset = select_asset(release, channel)
        if asset is None:
            # 整包超过 Gitee 单附件上限时发布侧会分卷（见 tools/release_gitee.py），
            # 这里退回分卷组；两者都没有才算没有当前平台的包。
            split = select_split_asset(release, channel)
            if split is not None:
                asset = {"name": split["name"]}
                parts = split["parts"]
        if asset is not None:
            kind = _update_kind(channel)
    if asset is None:
        raise UpdateError(f"发现新版本 {version}，但没有当前平台的安装包")

    cache = update_cache_dir()
    for entry in os.listdir(cache):
        full = os.path.join(cache, entry)
        if os.path.isdir(full) and entry != version:
            shutil.rmtree(full, ignore_errors=True)
    version_dir = os.path.join(cache, version)
    os.makedirs(version_dir, exist_ok=True)
    dest = os.path.join(version_dir, asset["name"])
    tag = release.get("tag", "")
    base = release.get("download_base")
    if parts:
        download_and_verify_split(parts, dest, tag, progress_cb, base)
    else:
        download_and_verify(asset["url"], dest, tag, progress_cb, base)

    meta = {
        "version": version,
        "tag": tag,
        "body": release.get("body", ""),
        "asset_name": asset["name"],
        "split_parts": len(parts or []),
        "path": dest,
        "sha256": _sha256_of_file(dest),
        "kind": kind,
    }
    if kind == "mac_swap":
        meta["staged_app"] = stage_mac_update(dest, version_dir)
        meta["bundle"] = bundle
    elif kind == "win_portable":
        raw_dir = os.path.join(version_dir, "staged_raw")
        _extract_zip_safely(dest, raw_dir)
        meta["staged"] = _portable_staged_root(raw_dir)
    with open(os.path.join(version_dir, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return meta


def read_prepared():
    """读缓存里已备好的更新（取版本最高且包文件还在的一个）。

    meta 损坏、包被删都跳过；没有返回 None。不做哈希复验（那
    是安装前 verify_prepared 的事），这里只判存在性，供检查
    流程决定是直接弹窗还是重新备包。
    """
    try:
        cache = update_cache_dir()
        entries = os.listdir(cache)
    except OSError:
        return None
    best = None
    for entry in entries:
        try:
            with open(
                os.path.join(cache, entry, "meta.json"), encoding="utf-8"
            ) as f:
                meta = json.load(f)
        except Exception:
            continue
        if not meta.get("path") or not os.path.isfile(meta["path"]):
            continue
        parsed = parse_version(meta.get("version", ""))
        if parsed is None:
            continue
        if best is None or parsed > best[0]:
            best = (parsed, meta)
    return best[1] if best else None


def verify_prepared(meta):
    """安装前复验：包文件还在且 SHA256 与备包时记录一致。"""
    try:
        return bool(
            meta
            and meta.get("sha256")
            and os.path.isfile(meta.get("path", ""))
            and _sha256_of_file(meta["path"]) == meta["sha256"]
        )
    except OSError:
        return False


def discard_prepared(meta):
    """删掉某个备包的整个版本目录（校验不过或已过期时）。"""
    if not meta:
        return
    cache = update_cache_dir()
    target = os.path.join(cache, meta.get("version", ""))
    if os.path.isdir(target):
        shutil.rmtree(target, ignore_errors=True)


def _ps_quote(text):
    """PowerShell 单引号字符串字面量（单引号翻倍转义）。"""
    return "'" + str(text).replace("'", "''") + "'"


def build_windows_setup_script(pid, setup_path, app_exe, log_path, status_path):
    """Windows 安装版静默安装脚本（PowerShell，纯函数便于单测）。

    时序：先等可能还活着的前一个安装器实例退出（Inno Setup 有
    全局互斥，前一次安装没跑完时新实例会在 /VERYSILENT 下静默
    退出——这是历史上"点更新没反应"的主要根因）→ 等应用退出
    （最多 120 秒；安装器自带 CloseApplications 兜底）→ /VERYSILENT
    静默覆盖安装（/LOG 把安装器日志落盘，ExitCode 落盘到
    status_path，失败无据可查的问题就此闭环；ExitCode 非 0 重试
    一次）→ 重新打开应用。安装器的 [Run] 带 skipifsilent，静默
    模式下不会自己拉起应用，所以重启必须由这里做。
    """
    q = _ps_quote
    # 安装器启动参数：/LOG= 让 Inno Setup 把安装过程日志写到
    # 备包目录，静默模式下安装器侧的任何失败都留痕。
    # /LOG= 项必须在值外再包一层双引号：PS 5.1 的 Start-Process
    # -ArgumentList 只按空格拼接各项、不给含空格的项自动加内层
    # 引号，安装目录是 C:\Program Files 时路径会被裂成两个参数。
    # （Windows 路径不可能含双引号，这里的引号包法是安全的。）
    setup_args = "'/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART'," + q(
        '"/LOG=' + str(log_path) + '"'
    )
    # 启动安装器并等待结束；ExitCode 非 0（例如文件被占用等瞬时
    # 冲突）时歇 5 秒再试一次，两次都失败才认输。
    launch = (
        f"$p = Start-Process -FilePath {q(setup_path)} "
        f"-ArgumentList {setup_args} -Wait -PassThru\n"
    )
    retry = (
        "if ($p.ExitCode -ne 0) {\n"
        "  Start-Sleep -Seconds 5\n"
        f"  $p = Start-Process -FilePath {q(setup_path)} "
        f"-ArgumentList {setup_args} -Wait -PassThru\n"
        "}\n"
    )
    # 最终退出码落盘：上层排障时能直接看到安装结果，不用翻日志猜。
    status = (
        f"Set-Content -Path {q(status_path)} "
        "-Value \"exit=$($p.ExitCode)\"\n"
    )
    return (
        # 防互斥竞争：前一次安装的 Setup 实例可能还在解压（lzma2
        # 解 258MB 要 1-2 分钟），等它退出（最多 600 秒）再继续。
        "Get-Process -Name 'ManggoProClient-Setup' -ErrorAction SilentlyContinue "
        "| Wait-Process -Timeout 600 -ErrorAction SilentlyContinue\n"
        f"Wait-Process -Id {int(pid)} -Timeout 120 -ErrorAction SilentlyContinue\n"
        f"{launch}{retry}{status}"
        f"Start-Process -FilePath {q(app_exe)}\n"
    )


def build_windows_portable_script(pid, staged_dir, install_dir, app_exe):
    """Windows 便携版覆盖脚本（PowerShell，纯函数便于单测）。

    等应用退出后 robocopy 把暂存的新版文件覆盖进程目录：在原地
    覆盖而不是整目录换名，因为便携版的数据文件（config.json、
    历史库）就住在程序目录里、且不在更新包内——robocopy 只动
    包里有的文件，数据原样保留。
    """
    q = _ps_quote
    exe_name = os.path.basename(app_exe)
    return (
        f"Wait-Process -Id {int(pid)} -Timeout 120 -ErrorAction SilentlyContinue\n"
        f"robocopy {q(staged_dir)} {q(install_dir)} /E /NFL /NDL /NJH /NJS | Out-Null\n"
        f"if (Test-Path {q(os.path.join(install_dir, exe_name))}) "
        f"{{ Start-Process -FilePath {q(app_exe)} }}\n"
    )


def build_linux_install_script(pid, deb_path, app_exe, log_path):
    """Linux 静默安装脚本（bash，纯函数便于单测）。

    等应用退出 → pkexec dpkg -i（一次系统密码确认，deb 安装
    绕不开 root）→ 重新打开应用；没有 pkexec 时回退为打开安
    装包走系统安装器，至少不静默失败。
    """
    q = shlex.quote
    return (
        "#!/bin/bash\n"
        f"exec >>{q(log_path)} 2>&1\n"
        'echo "linux silent install: $(date)"\n'
        f"PID={int(pid)}\n"
        "for i in $(seq 1 100); do kill -0 \"$PID\" 2>/dev/null || break; sleep 0.3; done\n"
        f"DEB={q(deb_path)}\n"
        f"APP={q(app_exe)}\n"
        'if command -v pkexec >/dev/null 2>&1; then\n'
        '  pkexec dpkg -i "$DEB" || { echo "dpkg failed, opening package"; xdg-open "$DEB"; exit 1; }\n'
        "else\n"
        '  echo "no pkexec, opening package"; xdg-open "$DEB"; exit 0\n'
        "fi\n"
        'nohup "$APP" >/dev/null 2>&1 &\n'
    )


def write_install_script(content, work_dir, filename):
    """把安装脚本写到 work_dir 并返回路径。

    .ps1 必须带 BOM（utf-8-sig）：Windows PowerShell 5.1 无 BOM
    时按 ANSI 解析，脚本里的中文路径（用户名等）会乱码。
    """
    path = os.path.join(work_dir, filename)
    encoding = "utf-8-sig" if filename.endswith(".ps1") else "utf-8"
    with open(path, "w", encoding=encoding) as f:
        f.write(content)
    if not filename.endswith(".ps1"):
        try:
            os.chmod(path, 0o755)
        except OSError:
            pass
    return path
