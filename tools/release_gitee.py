#!/usr/bin/env python3
"""把构建产物发布成 Gitee 发行版（Release），替代原来的 GitHub Release 流程。

为什么要这个脚本：2026-11-05 起 GitHub 仓库账号被停用（API 返回 403
suspended），桌面端与移动端的自动更新主源都切到 Gitee。GitHub Actions
的 publish-release job 用不上，发布会改成本地/构建机执行这个脚本。

用法（token 只从环境变量取，不从命令行传，避免进 shell history）：

    export GITEE_TOKEN=xxxxxxxx
    python tools/release_gitee.py --version 1.0.50 --assets \
        release-assets/*

行为：
1. 按 tag `v<version>`（或用 --tag 指定滚动 tag，如 android-latest）创建发行版，
   已存在则复用，除非 --replace 重建；
2. 逐个上传附件，已存在同名的跳过（Gitee 会拒绝重名，不跳过就得先删）；
3. 自动生成并上传 SHA256SUMS——客户端下载后靠它校验完整性，
   缺了会被更新器直接拒绝安装（见 core/updater.py）；
4. Gitee 单附件上限 100MB（免费版）。超过时默认切成
   `<附件名>.part.aa/.ab/...` 分卷上传，客户端能自动收集并拼回整包
   （core/updater.py 的 download_and_verify_split），不需要人工合并；
   --no-split 则拒绝发布，用来强制先减肥；
5. --android-json 额外生成移动端 version.json（指向本发行版里的 APK），
   移动端「检查更新」靠它。

注意：--replace 会删除同名 tag 的发行版（附件一并消失），不可恢复。
"""

import argparse
import hashlib
import json
import mimetypes
import os
import re
import shutil
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

API = "https://gitee.com/api/v5"
OWNER_REPO = "JingRuirui/manggo-pro-client"

# Gitee 免费版单附件上限 100MB；留 5MB 余量给 multipart 包装与网关开销。
SINGLE_LIMIT = 95 * 1024 * 1024
SPLIT_SIZE = 90 * 1024 * 1024


def die(message, code=1):
    print(f"[ERROR] {message}", file=sys.stderr)
    raise SystemExit(code)


def _request(url, token, method="GET", data=None, headers=None, timeout=120):
    request = urllib.request.Request(url, data=data, method=method)
    request.add_header("User-Agent", "ManggoPro-Release-Script")
    request.add_header("Authorization", f"token {token}")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            body = resp.read()
            return resp.status, body
    except urllib.error.HTTPError as e:
        return e.code, e.read()
    except (urllib.error.URLError, OSError) as e:
        die(f"网络请求失败：{url}：{getattr(e, 'reason', e)}")


def api_get(path, token, params=None):
    url = f"{API}{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params)
    status, body = _request(url, token)
    if status == 404:
        return None
    if status != 200:
        die(f"GET {path} 失败：HTTP {status} {body[:300]!r}")
    return json.loads(body.decode("utf-8"))


def api_post_form(path, token, fields, timeout=180):
    data = urllib.parse.urlencode(fields).encode("utf-8")
    status, body = _request(
        f"{API}{path}",
        token,
        method="POST",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        timeout=timeout,
    )
    if status not in (200, 201):
        die(f"POST {path} 失败：HTTP {status} {body[:300]!r}")
    return json.loads(body.decode("utf-8")) if body else {}


def api_delete(path, token):
    status, body = _request(f"{API}{path}", token, method="DELETE")
    if status not in (200, 204, 404):
        die(f"DELETE {path} 失败：HTTP {status} {body[:300]!r}")


def upload_attachment(release_id, token, file_path, timeout=1800):
    """上传单个附件（multipart/form-data）。

    Gitee 的附件接口只收 multipart；字段名必须是 file，token 作为
    表单字段一起发（放 query 也行，这里统一放字段，避免日志里出现 URL）。
    """
    boundary = "----ManggoPro" + uuid.uuid4().hex
    name = os.path.basename(file_path)
    ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"

    def _field(name_, value):
        return (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{name_}"\r\n\r\n'
            f"{value}\r\n"
        ).encode("utf-8")

    head = _field("access_token", token)
    file_head = (
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'
        f"Content-Type: {ctype}\r\n\r\n"
    ).encode("utf-8")
    tail = f"\r\n--{boundary}--\r\n".encode("utf-8")

    size = os.path.getsize(file_path)
    with open(file_path, "rb") as f:
        body = head + file_head + f.read() + tail

    print(f"    上传 {name}（{size / 1024 / 1024:.1f} MiB）…", flush=True)
    status, resp = _request(
        f"{API}/repos/{OWNER_REPO}/releases/{release_id}/attach_files",
        token,
        method="POST",
        data=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        timeout=timeout,
    )
    if status not in (200, 201):
        die(f"上传 {name} 失败：HTTP {status} {resp[:300]!r}")
    print(f"    完成 {name}", flush=True)


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def split_file(path, out_dir):
    """按 SPLIT_SIZE 切成 .part.aa/.ab/...，返回切片路径列表。

    命名与 core/updater.py 的 split_part_name 严格一致：两位定长小写字母，
    字典序即拼接顺序。分卷落在单独的 staging 目录，不污染产物目录，
    上传完由调用方清理。
    """
    os.makedirs(out_dir, exist_ok=True)
    base = os.path.basename(path)
    parts = []
    index = 0
    with open(path, "rb") as src:
        while True:
            chunk = src.read(SPLIT_SIZE)
            if not chunk:
                break
            suffix = chr(ord("a") + index // 26) + chr(ord("a") + index % 26)
            part_path = os.path.join(out_dir, f"{base}.part.{suffix}")
            with open(part_path, "wb") as out:
                out.write(chunk)
            parts.append(part_path)
            index += 1
    return parts


def collect_assets(paths, allow_split, split_dir):
    """展开输入路径并处理超限文件。

    返回 {"assets": 上传清单, "split": {整包名: (整包路径, 分卷列表)},
    "base_dir": 第一个原始文件所在目录（SHA256SUMS 落这里）}。
    分卷信息要带回给调用方：清单里必须登记整包摘要，否则客户端拼完之后
    对不上任何记录，会直接拒绝安装。
    """
    files = []
    seen = set()
    for entry in paths:
        if os.path.isdir(entry):
            candidates = [
                os.path.join(entry, name) for name in sorted(os.listdir(entry))
            ]
        elif os.path.isfile(entry):
            candidates = [entry]
        else:
            die(f"找不到文件或目录：{entry}")
        for full in candidates:
            # SHA256SUMS 由本脚本生成，目录里出现的那份只可能是上一次运行留下的。
            # 若一起收进 assets，末尾 append 的同名文件就会让它上传两次——而 Gitee
            # **允许同名附件重复**，线上于是出现两份 SHA256SUMS，客户端用固定 URL
            # 取清单时拿到哪一份不确定（其中一份还可能是含已删文件的旧清单）。
            if os.path.basename(full) == "SHA256SUMS":
                print(f"  跳过目录里遗留的 SHA256SUMS（由本脚本重新生成）：{full}")
                continue
            # --android-json 的 APK 往往同时出现在 --assets 里，去重后再上传，
            # 否则同一个包传两遍（Gitee 会直接拒绝重名）。
            key = os.path.realpath(full)
            if os.path.isfile(full) and key not in seen:
                seen.add(key)
                files.append(full)
    if not files:
        die("没有可上传的产物")

    assets = []
    split = {}
    for path in files:
        size = os.path.getsize(path)
        if size <= SINGLE_LIMIT:
            assets.append(path)
            continue
        if not allow_split:
            die(
                f"{os.path.basename(path)} 有 {size / 1024 / 1024:.1f} MiB，"
                f"超过 Gitee 单附件上限（约 100MB）。\n"
                f"  优先考虑减肥（packaging/prune.py 再裁一轮），"
                f"或者去掉 --no-split 让它分卷上传。"
            )
        parts = split_file(path, split_dir)
        print(
            f"  分卷：{os.path.basename(path)} → "
            f"{len(parts)} 个文件（每个 ≤ {SPLIT_SIZE // 1024 // 1024} MiB）"
        )
        split[os.path.basename(path)] = (path, parts)
        assets.extend(parts)
    return {"assets": assets, "split": split, "base_dir": os.path.dirname(files[0]) or "."}


def build_sums(assets, split):
    """SHA256SUMS 正文：普通附件 + 每个整包的整包摘要 + 每一卷的摘要。

    客户端只按整包摘要校验拼接结果；逐卷摘要没有校验用途，但人工下载
    或排查"哪一卷坏了"时需要，顺手一起登记。整包摘要排在前面，
    下载页面上人也看得清。
    """
    part_paths = {p for _, parts in split.values() for p in parts}
    pairs = []
    for path in assets:
        if path in part_paths:
            continue
        name = os.path.basename(path)
        if name == "SHA256SUMS":
            continue
        pairs.append((name, path))
    for name, (whole, _parts) in split.items():
        if all(existing != name for existing, _ in pairs):
            pairs.append((name, whole))
    for path in assets:
        if path in part_paths:
            pairs.append((os.path.basename(path), path))

    seen = set()
    lines = []
    for name, path in pairs:
        if name in seen:
            continue
        seen.add(name)
        lines.append(f"{sha256_of(path)}  {name}")
    return "\n".join(lines) + "\n"


def ensure_release(token, tag, version, notes, replace, title=None):
    existing = api_get(f"/repos/{OWNER_REPO}/releases/tags/{tag}", token)
    if existing and replace:
        print(f"  删除已有发行版 {tag}（id={existing['id']}）…")
        api_delete(f"/repos/{OWNER_REPO}/releases/{existing['id']}", token)
        existing = None
    if existing:
        print(f"  复用已有发行版 {tag}（id={existing['id']}）")
        return existing
    created = api_post_form(
        f"/repos/{OWNER_REPO}/releases",
        token,
        {
            "tag_name": tag,
            "name": title or tag,
            "body": notes or f"Manggo Pro Client {tag} 发行版",
            # 2026-11-06 分支统一为 main，原来写死的 master 已不存在：
            # --replace 重建发行版时 Gitee 会拿这个字段找 ref，找不到就 400，
            # 结果是「删掉了旧发行版，新发行版又建不出来」——附件全丢且不可恢复。
            "target_commitish": "main",
            "prerelease": "false",
        },
    )
    print(f"  已创建发行版 {tag}：{created.get('html_url', '')}")
    return created


def build_android_version_json(apk_path, tag, notes):
    """生成移动端 version.json（移动端「检查更新」的唯一入口）。

    字段名与 .github/workflows/android.yml 的 publish 段保持一致；
    apkUrl 指向 Gitee 本发行版里的 APK，客户端据此拼接下载地址。
    版本号从构建产物名 `ManggoPro-<版本>-<code>-app-release.apk` 解出来，
    与 pubspec 对不上时说明拿错了包，直接拒绝。
    """
    match = re.match(r"^ManggoPro-([0-9]+\.[0-9]+\.[0-9]+)-(\d+)-", os.path.basename(apk_path))
    if not match:
        die(
            f"无法从文件名解析版本：{os.path.basename(apk_path)}\n"
            "  期望形如 ManggoPro-1.0.4-24-app-release.apk"
        )
    name, code = match.group(1), int(match.group(2))
    apk_name = os.path.basename(apk_path)
    return {
        "versionName": name,
        "versionCode": code,
        "minVersionCode": 1,
        "apkName": apk_name,
        "apkUrl": f"https://gitee.com/{OWNER_REPO}/releases/download/{tag}/{apk_name}",
        "size": os.path.getsize(apk_path),
        "sha256": sha256_of(apk_path),
        "publishedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "notes": notes or f"构建 {code}",
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="发布 Gitee 发行版")
    parser.add_argument("--version", required=True, help="版本号，如 1.0.50（不带 v）")
    parser.add_argument("--assets", nargs="+", required=True, help="产物文件或目录")
    parser.add_argument("--notes", default="", help="发行说明正文")
    parser.add_argument(
        "--notes-file", default="", help="从文件读取发行说明（优先于 --notes）"
    )
    parser.add_argument(
        "--tag",
        default="",
        help="覆盖 tag（默认 v<version>）。移动端滚动发布用 android-latest",
    )
    parser.add_argument(
        "--replace", action="store_true", help="同名发行版已存在时删除重建（危险）"
    )
    parser.add_argument(
        "--no-split", action="store_true", help="超过 100MB 时直接失败，不分卷"
    )
    parser.add_argument(
        "--android-json",
        default="",
        metavar="APK",
        help="为该 APK 生成移动端 version.json 并一起上传（配 --tag android-latest）",
    )
    parser.add_argument(
        "--no-sums",
        action="store_true",
        help=(
            "只上传附件，不生成/上传 SHA256SUMS。给「手上只有一部分产物」的场景用"
            "（如云端 macOS 构建机追加 dmg）：校验清单必须由持有全部产物的发版机"
            "统一重建，否则清单会漏掉别的平台的文件，那些平台的自动更新会全部被拒。"
        ),
    )
    parser.add_argument("--dry-run", action="store_true", help="只打印计划，不调接口")
    args = parser.parse_args(argv)

    token = os.environ.get("GITEE_TOKEN", "").strip()
    if not token and not args.dry_run:
        die("缺少 GITEE_TOKEN 环境变量（Gitee 私人令牌，需要 projects 写权限）")

    version = args.version.strip().lstrip("v")
    tag = args.tag.strip() or f"v{version}"
    notes = args.notes
    title = tag
    if args.notes_file:
        with open(args.notes_file, encoding="utf-8") as f:
            notes = f.read()
    if not notes:
        rn_candidates = [
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), f"release-notes-{version}.md"),
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", f"RELEASE-NOTES-{version}.md"),
        ]
        for candidate in rn_candidates:
            if os.path.isfile(candidate):
                with open(candidate, encoding="utf-8") as f:
                    notes = f.read()
                break
    if not notes:
        notes = f"Manggo Pro Client {tag} 桌面端发布"

    if notes:
        first_line = notes.strip().splitlines()[0].strip()
        if first_line.startswith("#"):
            title = first_line.lstrip("#").strip()

    paths = list(args.assets)
    if args.android_json:
        paths.append(args.android_json)
    split_dir = os.path.join(tempfile.gettempdir(), "manggo-release-split")
    shutil.rmtree(split_dir, ignore_errors=True)
    collected = collect_assets(paths, not args.no_split, split_dir)
    assets = collected["assets"]
    split = collected["split"]

    # SHA256SUMS 由脚本统一生成，保证"文件在清单里"这条客户端校验能过。
    # dry-run 下不落盘：只是预演，不该在产物目录里留下野文件。
    # --no-sums 时整段跳过：云端只追加附件，清单留给发版机统一重建。
    sums_text = "" if args.no_sums else build_sums(assets, split)
    sums_path = os.path.join(collected["base_dir"], "SHA256SUMS")
    if not args.dry_run and not args.no_sums:
        with open(sums_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(sums_text)
        assets.append(sums_path)

    if args.android_json and not args.dry_run:
        version_json = build_android_version_json(
            args.android_json, tag, notes or f"构建 {version}"
        )
        vj_path = os.path.join(collected["base_dir"], "version.json")
        with open(vj_path, "w", encoding="utf-8", newline="\n") as f:
            json.dump(version_json, f, ensure_ascii=False, indent=2)
            f.write("\n")
        assets.append(vj_path)
        print(f"  移动端 version.json：{json.dumps(version_json, ensure_ascii=False)}")

    print(f"发布计划：{tag}，{len(assets)} 个附件")
    for path in assets:
        print(f"  - {os.path.basename(path)} ({os.path.getsize(path) / 1024 / 1024:.1f} MiB)")
    if split:
        print(
            f"  分卷说明：{', '.join(f'{n} → {len(p)} 卷' for n, (_, p) in split.items())}"
            f"（客户端自动合并，无需人工处理）"
        )
    if args.dry_run:
        print(f"  - SHA256SUMS（自动生成，{len(sums_text.splitlines())} 条记录）")
        print("dry-run：未调用 Gitee 接口")
        shutil.rmtree(split_dir, ignore_errors=True)
        return 0

    try:
        release = ensure_release(token, tag, version, notes, args.replace, title=title)
        release_id = release["id"]
        attach_files = api_get(f"/repos/{OWNER_REPO}/releases/{release_id}/attach_files", token) or []
        existing_map = {a.get("name"): a.get("id") for a in attach_files}

        for path in assets:
            name = os.path.basename(path)
            if name == "SHA256SUMS" and name in existing_map:
                print(f"    更新 {name}：先删除旧清单（id={existing_map[name]}）…")
                api_delete(f"/repos/{OWNER_REPO}/releases/{release_id}/attach_files/{existing_map[name]}", token)
                time.sleep(0.5)
            elif name in existing_map:
                print(f"    跳过 {name}（已存在）")
                continue
            upload_attachment(release_id, token, path)
            time.sleep(0.5)
    finally:
        # 分卷是临时 staging，别留在磁盘上占一份体积。
        shutil.rmtree(split_dir, ignore_errors=True)

    print(f"\n完成：{release.get('html_url', tag)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
