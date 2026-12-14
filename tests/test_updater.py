"""core/updater 镜像回退的单测（标准库 unittest，不依赖 Qt/pytest）。

跑法（仓库根目录）：python3 tests/test_updater.py
"""
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import updater


def _json_response(payload):
    resp = mock.MagicMock()
    resp.read.return_value = json.dumps(payload).encode("utf-8")
    resp.__enter__.return_value = resp
    resp.__exit__.return_value = False
    return resp


def _api_payload(tag="v1.0.10"):
    return {
        "tag_name": tag,
        "body": "notes",
        "assets": [
            {
                "name": "ManggoProClient-Setup.exe",
                "browser_download_url": (
                    f"https://github.com/{updater.REPO}/releases/download/{tag}/"
                    "ManggoProClient-Setup.exe"
                ),
            },
        ],
    }


def _gitee_payload(tag="v1.0.10"):
    """Gitee 的 Release 形状：与 GitHub 同字段，但 assets 里混着源码包。"""
    return {
        "tag_name": tag,
        "body": "notes",
        "assets": [
            {
                "name": f"{tag}.zip",
                "browser_download_url": (
                    "https://gitee.com/JingRuirui/manggo-pro-client"
                    f"/archive/refs/tags/{tag}.zip"
                ),
            },
            {
                "name": "ManggoProClient-Setup.exe",
                "browser_download_url": (
                    "https://gitee.com/JingRuirui/manggo-pro-client"
                    f"/releases/download/{tag}/ManggoProClient-Setup.exe"
                ),
            },
        ],
    }


class CandidatesTest(unittest.TestCase):
    def test_direct_url_expands_to_proxies(self):
        direct = "https://github.com/x/y/releases/download/v1.0.10/f.exe"
        self.assertEqual(
            updater._download_candidates(direct),
            [
                direct,
                "https://gh-proxy.com/" + direct,
                "https://ghfast.top/" + direct,
            ],
        )

    def test_proxied_url_tries_proxy_first_then_direct(self):
        direct = "https://github.com/x/y/releases/download/v1.0.10/f.exe"
        proxied = "https://gh-proxy.com/" + direct
        self.assertEqual(
            updater._download_candidates(proxied),
            [proxied, direct, "https://ghfast.top/" + direct],
        )

    def test_gitee_url_not_wrapped_by_github_proxies(self):
        """gh-proxy 只转发 GitHub，给 Gitee 链接加前缀只会 404。"""
        url = (
            "https://gitee.com/JingRuirui/manggo-pro-client"
            "/releases/download/v1.0.10/ManggoProClient-Setup.exe"
        )
        self.assertEqual(updater._download_candidates(url), [url])


class FetchTest(unittest.TestCase):
    def test_gitee_is_primary_source(self):
        with mock.patch(
            "urllib.request.urlopen",
            return_value=_json_response(_gitee_payload()),
        ) as m:
            release = updater.fetch_latest()
        self.assertEqual(release["version"], "1.0.10")
        self.assertEqual(release["via"], "Gitee")
        self.assertEqual(release["download_base"], updater.GITEE_DOWNLOAD_BASE)
        self.assertEqual(m.call_count, 1)
        # 源码包不是安装包，必须被剔掉，否则 select_asset 可能选中它。
        names = [a["name"] for a in release["assets"]]
        self.assertEqual(names, ["ManggoProClient-Setup.exe"])

    def test_gitee_404_falls_through_to_github(self):
        """Gitee 没发发行版不等于整个更新不可用，必须继续试 GitHub。"""
        calls = []

        def fake_urlopen(request, timeout=None):
            calls.append(request.full_url)
            if "gitee.com" in request.full_url:
                raise urllib.error.HTTPError(
                    request.full_url, 404, "Not Found", None, None
                )
            return _json_response(_api_payload())

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            release = updater.fetch_latest()
        self.assertEqual(release["via"], "GitHub 直连")
        self.assertEqual(release["download_base"], f"https://github.com/{updater.REPO}/releases/download")
        self.assertEqual(len(calls), 2)

    def test_all_sources_404_reports_error(self):
        def fake_urlopen(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", None, None)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen) as m:
            with self.assertRaises(updater.UpdateError):
                updater.fetch_latest()
        # Gitee 404 只是回落，GitHub 直连 404 才是定性结论，共 2 次。
        self.assertEqual(m.call_count, 2)

    def test_jsdelivr_picks_max_version_and_constructs_asset(self):
        def fake_urlopen(request, timeout=None):
            if "data.jsdelivr.com" in request.full_url:
                return _json_response(
                    {"versions": [{"version": "1.0.9"}, {"version": "1.0.10"}]}
                )
            raise urllib.error.URLError("boom")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            release = updater.fetch_latest()
        self.assertEqual(release["version"], "1.0.10")
        self.assertEqual(release["via"], "jsDelivr")
        self.assertEqual(len(release["assets"]), 1)
        # 下载优先走代理。
        self.assertTrue(release["assets"][0]["url"].startswith("https://gh-proxy.com/"))
        if sys.platform.startswith("linux"):
            self.assertEqual(
                release["assets"][0]["name"], "manggo-pro-client_1.0.10_amd64.deb"
            )

    def test_all_sources_fail_reports_tried_sources(self):
        with mock.patch(
            "urllib.request.urlopen", side_effect=urllib.error.URLError("boom")
        ):
            with self.assertRaisesRegex(updater.UpdateError, "已尝试国内源与镜像"):
                updater.fetch_latest()

    def test_sha256sums_follows_release_source(self):
        """校验文件必须与安装包同源，否则 Gitee 的包会去 GitHub 找校验。"""
        self.assertEqual(
            updater.sha256sums_url("v1.0.10", updater.GITEE_DOWNLOAD_BASE),
            f"{updater.GITEE_DOWNLOAD_BASE}/v1.0.10/{updater.SHA256SUMS_NAME}",
        )
        # 不传 base 时保持老行为（GitHub），供老调用点用。
        self.assertTrue(
            updater.sha256sums_url("v1.0.10").startswith(
                f"https://github.com/{updater.REPO}/releases/download/"
            )
        )



class ConstructedAssetTest(unittest.TestCase):
    def test_windows_installer_and_portable(self):
        with mock.patch.object(sys, "platform", "win32"):
            self.assertEqual(
                updater._constructed_asset("v1.0.10", channel="安装版")["name"],
                "ManggoProClient-Setup.exe",
            )
            self.assertEqual(
                updater._constructed_asset("v1.0.10", channel="便携版")["name"],
                "ManggoProClient-Windows-x64.zip",
            )

    def test_macos_arm_and_intel(self):
        with mock.patch.object(sys, "platform", "darwin"):
            with mock.patch.object(updater, "_arch_key", return_value="arm"):
                self.assertEqual(
                    updater._constructed_asset("v1.0.10", channel="安装版")["name"],
                    "ManggoProClient-macOS-AppleSilicon.dmg",
                )
            with mock.patch.object(updater, "_arch_key", return_value="intel"):
                self.assertEqual(
                    updater._constructed_asset("v1.0.10", channel="安装版")["name"],
                    "ManggoProClient-macOS-Intel.dmg",
                )

    def test_linux_deb(self):
        with mock.patch.object(sys, "platform", "linux"):
            asset = updater._constructed_asset("v1.0.10", channel="安装版")
        self.assertEqual(asset["name"], "manggo-pro-client_1.0.10_amd64.deb")
        self.assertIn("/releases/download/v1.0.10/", asset["url"])


class DownloadTest(unittest.TestCase):
    def _ok_response(self, body=b"data"):
        resp = mock.MagicMock()
        resp.headers.get.return_value = str(len(body))
        resp.read.side_effect = [body, b""]
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def test_first_candidate_failure_falls_to_next(self):
        seen = []

        def fake_urlopen(request, timeout=None):
            seen.append(request.full_url)
            if len(seen) == 1:
                raise urllib.error.URLError("boom")
            return self._ok_response()

        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "f.exe")
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                out = updater.download("https://github.com/x/f.exe", dest)
            self.assertEqual(out, dest)
            with open(dest, "rb") as f:
                self.assertEqual(f.read(), b"data")
        self.assertEqual(len(seen), 2)

    def test_404_stops_without_trying_mirrors(self):
        def fake_urlopen(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", None, None)

        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "f.exe")
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen) as m:
                with self.assertRaises(updater.UpdateError):
                    updater.download("https://github.com/x/f.exe", dest)
                self.assertEqual(m.call_count, 1)
            self.assertFalse(os.path.exists(dest))

    def test_all_candidates_fail_removes_partial_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "f.exe")
            with open(dest, "wb") as f:
                f.write(b"stale")
            with mock.patch(
                "urllib.request.urlopen", side_effect=urllib.error.URLError("boom")
            ):
                with self.assertRaises(updater.UpdateError):
                    updater.download("https://github.com/x/f.exe", dest)
            self.assertFalse(os.path.exists(dest))

class IntegrityTest(unittest.TestCase):
    """SHA256 校验、截断检测、读取超时切源（2026-10-28 review 问题3）。"""

    def _resp(self, body, total=None):
        resp = mock.MagicMock()
        resp.headers.get.return_value = str(total if total is not None else len(body))
        resp.read.side_effect = [body, b""]
        resp.__enter__.return_value = resp
        resp.__exit__.return_value = False
        return resp

    def test_parse_two_space_and_star_formats(self):
        text = (
            "a" * 64 + "  ManggoProClient-Setup.exe\n"
            + "b" * 64 + " *ManggoProClient-Windows-x64.zip\n"
        )
        sums = updater.parse_sha256sums(text)
        self.assertEqual(sums["ManggoProClient-Setup.exe"], "a" * 64)
        self.assertEqual(sums["ManggoProClient-Windows-x64.zip"], "b" * 64)

    def test_parse_skips_invalid_lines(self):
        text = "not-a-hash  f.exe\n" + "c" * 64 + "  good.exe\n\n"
        self.assertEqual(updater.parse_sha256sums(text), {"good.exe": "c" * 64})

    def test_truncated_download_fails_and_removes_partial(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "f.exe")
            # 每个候选地址都要给一个全新的响应对象，否则 side_effect
            # 在第一个候选处耗尽，第二个候选会抛 StopIteration。
            with mock.patch(
                "urllib.request.urlopen",
                side_effect=lambda *a, **k: self._resp(b"data", total=100),
            ):
                with self.assertRaises(updater.UpdateError):
                    updater.download("https://github.com/x/f.exe", dest)
            self.assertFalse(os.path.exists(dest))

    def test_read_timeout_in_check_falls_back_to_next_source(self):
        """读取阶段超时（TimeoutError）也要切源，不能直接崩。

        Gitee 是主源，先让它超时，直连再超时，最后 gh-proxy 成功。
        """
        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if "gitee.com" in url or url.startswith("https://api.github.com"):
                resp = mock.MagicMock()
                resp.read.side_effect = TimeoutError("read timed out")
                resp.__enter__.return_value = resp
                resp.__exit__.return_value = False
                return resp
            return _json_response(_api_payload())

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            release = updater.fetch_latest()
        self.assertEqual(release["via"], "gh-proxy")

    def test_read_timeout_in_download_falls_to_next_candidate(self):
        seen = []

        def fake_urlopen(request, timeout=None):
            seen.append(request.full_url)
            if len(seen) == 1:
                resp = mock.MagicMock()
                resp.read.side_effect = TimeoutError("read timed out")
                resp.__enter__.return_value = resp
                resp.__exit__.return_value = False
                return resp
            return self._resp(b"data")

        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "f.exe")
            with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
                out = updater.download("https://github.com/x/f.exe", dest)
            with open(out, "rb") as f:
                self.assertEqual(f.read(), b"data")
        self.assertEqual(len(seen), 2)

    def _verify_setup(self, tmp, sums_text):
        import hashlib

        dest = os.path.join(tmp, "ManggoProClient-Setup.exe")
        digest = hashlib.sha256(b"abc").hexdigest()

        def fake_download(url, dest_path, progress_cb=None):
            with open(dest_path, "wb") as f:
                f.write(b"abc")
            return dest_path

        return dest, digest, fake_download

    def test_verify_success_keeps_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest, digest, fake_download = self._verify_setup(tmp, None)
            sums = digest + "  ManggoProClient-Setup.exe\n"
            with mock.patch.object(updater, "download", side_effect=fake_download):
                with mock.patch.object(
                    updater, "_fetch_text_candidates", return_value=sums
                ):
                    out = updater.download_and_verify(
                        "https://github.com/x/f.exe", dest, "v1.0.15"
                    )
            self.assertEqual(out, dest)
            self.assertTrue(os.path.exists(dest))

    def test_verify_mismatch_deletes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest, digest, fake_download = self._verify_setup(tmp, None)
            sums = "0" * 64 + "  ManggoProClient-Setup.exe\n"
            with mock.patch.object(updater, "download", side_effect=fake_download):
                with mock.patch.object(
                    updater, "_fetch_text_candidates", return_value=sums
                ):
                    with self.assertRaises(updater.UpdateError):
                        updater.download_and_verify(
                            "https://github.com/x/f.exe", dest, "v1.0.15"
                        )
            self.assertFalse(os.path.exists(dest))

    def test_verify_missing_entry_deletes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest, digest, fake_download = self._verify_setup(tmp, None)
            sums = digest + "  something-else.exe\n"
            with mock.patch.object(updater, "download", side_effect=fake_download):
                with mock.patch.object(
                    updater, "_fetch_text_candidates", return_value=sums
                ):
                    with self.assertRaises(updater.UpdateError):
                        updater.download_and_verify(
                            "https://github.com/x/f.exe", dest, "v1.0.15"
                        )
            self.assertFalse(os.path.exists(dest))

    def test_verify_missing_tag_refuses_without_downloading(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, "f.exe")
            with mock.patch.object(updater, "download") as m:
                with self.assertRaises(updater.UpdateError):
                    updater.download_and_verify("https://github.com/x/f.exe", dest, "")
            m.assert_not_called()
            self.assertFalse(os.path.exists(dest))

    def test_sums_direct_404_is_definitive(self):
        def fake_urlopen(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 404, "Not Found", None, None)

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen) as m:
            with self.assertRaises(updater.UpdateError) as cm:
                updater._fetch_text_candidates(
                    "https://github.com/x/y/releases/download/v1.0.15/SHA256SUMS"
                )
            self.assertIn("未附带", str(cm.exception))
        self.assertEqual(m.call_count, 1)


class ReleaseNotesToHtmlTest(unittest.TestCase):
    """release_notes_to_html：更新弹窗的日志富文本转换（纯文本，无 Qt）。"""

    def test_bold_and_compare_link(self):
        out = updater.release_notes_to_html(
            "**Full Changelog**: https://github.com/programmerguohuajing/manggo-pro-client/compare/v1.0.20...v1.0.21"
        )
        self.assertIn("<b>Full Changelog</b>", out)
        self.assertIn(
            '<a href="https://github.com/programmerguohuajing/manggo-pro-client/compare/v1.0.20...v1.0.21">查看完整更新日志</a>',
            out,
        )
        self.assertNotIn("**", out)

    def test_plain_url_kept_as_label(self):
        out = updater.release_notes_to_html("见 https://example.com/a")
        self.assertIn('<a href="https://example.com/a">https://example.com/a</a>', out)

    def test_html_escaped_and_newlines(self):
        out = updater.release_notes_to_html("a<b\nc&d")
        self.assertIn("a&lt;b<br>c&amp;d", out)
        self.assertNotIn("<b\n", out)

    def test_empty(self):
        self.assertEqual(updater.release_notes_to_html(""), "")
        self.assertEqual(updater.release_notes_to_html(None), "")


class SplitVolumeTest(unittest.TestCase):
    """分卷发布：Gitee 免费版单附件 100MB，便携版 zip 只能拆开上传。

    桌面更新器必须能在整包附件缺席时按序收集分卷、拼回整包、用整包的
    SHA256 校验。任何一环出错都要删掉半成品并报错，绝不放行。
    """

    BASE = "https://gitee.com/JingRuirui/manggo-pro-client/releases/download"
    TAG = "v1.0.50"
    ZIP = "ManggoProClient-Windows-x64.zip"

    def _asset(self, name):
        return {"name": name, "url": f"{self.BASE}/{self.TAG}/{name}"}

    def _release(self, part_names):
        return {
            "version": "1.0.50",
            "tag": self.TAG,
            "body": "",
            "assets": [self._asset(n) for n in part_names],
            "download_base": self.BASE,
        }

    def _fake_urlopen(self, mapping):
        def fake(request, timeout=None):
            url = request.full_url
            if url not in mapping:
                raise urllib.error.HTTPError(url, 404, "Not Found", None, None)
            body = mapping[url]
            resp = mock.MagicMock()
            resp.headers.get.return_value = str(len(body))
            resp.read.side_effect = [body, b""]
            resp.__enter__.return_value = resp
            resp.__exit__.return_value = False
            return resp

        return fake

    def test_part_naming_is_lexicographic(self):
        self.assertEqual(updater.split_part_name("a.zip", 0), "a.zip.part.aa")
        self.assertEqual(updater.split_part_name("a.zip", 25), "a.zip.part.az")
        # 26 之后进到 ba：字典序仍然等于拼接顺序，sort 不会错位。
        self.assertEqual(updater.split_part_name("a.zip", 26), "a.zip.part.ba")
        self.assertLess(
            updater.split_part_name("a.zip", 25), updater.split_part_name("a.zip", 26)
        )

    def test_collect_sorts_and_ignores_other_files(self):
        release = {
            "assets": [
                self._asset(self.ZIP + ".part.ab"),
                self._asset(self.ZIP + ".part.aa"),
                self._asset(self.ZIP),
                self._asset(self.ZIP + ".part.aa.bak"),
                self._asset("ManggoProClient-Setup.exe"),
                self._asset("other.zip.part.aa"),
            ]
        }
        names = [a["name"] for a in updater.collect_split_parts(release, self.ZIP)]
        self.assertEqual(names, [self.ZIP + ".part.aa", self.ZIP + ".part.ab"])

    def test_select_split_asset_for_portable(self):
        release = self._release([self.ZIP + ".part.aa", self.ZIP + ".part.ab"])
        with mock.patch.object(updater.sys, "platform", "win32"):
            split = updater.select_split_asset(release, channel="便携版")
        self.assertIsNotNone(split)
        self.assertEqual(split["name"], self.ZIP)
        self.assertEqual(len(split["parts"]), 2)

    def test_no_split_asset_returns_none(self):
        release = self._release(["ManggoProClient-Setup.exe"])
        with mock.patch.object(updater.sys, "platform", "win32"):
            self.assertIsNone(updater.select_split_asset(release, channel="便携版"))

    def test_merge_and_verify_success(self):
        import hashlib

        full = b"A" * 100 + b"B" * 60
        p1, p2 = full[:100], full[100:]
        release = self._release(
            [self.ZIP + ".part.aa", self.ZIP + ".part.ab"]
        )
        sums = (
            f"{hashlib.sha256(full).hexdigest()}  {self.ZIP}\n"
            f"{hashlib.sha256(p1).hexdigest()}  {self.ZIP}.part.aa\n"
            f"{hashlib.sha256(p2).hexdigest()}  {self.ZIP}.part.ab\n"
        )
        mapping = {
            f"{self.BASE}/{self.TAG}/{self.ZIP}.part.aa": p1,
            f"{self.BASE}/{self.TAG}/{self.ZIP}.part.ab": p2,
            f"{self.BASE}/{self.TAG}/SHA256SUMS": sums.encode("utf-8"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, self.ZIP)
            with mock.patch(
                "urllib.request.urlopen", side_effect=self._fake_urlopen(mapping)
            ):
                updater.download_and_verify_split(
                    release["assets"], dest, self.TAG, None, self.BASE
                )
            with open(dest, "rb") as f:
                self.assertEqual(f.read(), full)
            # 分卷暂存目录必须清掉，别在用户数据目录里留下两倍体积。
            self.assertFalse(os.path.exists(os.path.join(tmp, ".parts")))

    def test_progress_never_goes_backwards(self):
        import hashlib

        full = b"x" * 300
        parts = [full[:100], full[100:200], full[200:]]
        names = [self.ZIP + ".part.aa", self.ZIP + ".part.ab", self.ZIP + ".part.ac"]
        release = self._release(names)
        sums = f"{hashlib.sha256(full).hexdigest()}  {self.ZIP}\n"
        mapping = {f"{self.BASE}/{self.TAG}/{n}": p for n, p in zip(names, parts)}
        mapping[f"{self.BASE}/{self.TAG}/SHA256SUMS"] = sums.encode("utf-8")
        seen = []
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch(
                "urllib.request.urlopen", side_effect=self._fake_urlopen(mapping)
            ):
                updater.download_and_verify_split(
                    release["assets"],
                    os.path.join(tmp, self.ZIP),
                    self.TAG,
                    seen.append,
                    self.BASE,
                )
        self.assertTrue(seen)
        self.assertEqual(seen, sorted(seen))
        self.assertGreaterEqual(seen[-1], 60)

    def test_hash_mismatch_removes_assembled_file(self):
        full = b"A" * 100 + b"B" * 60
        names = [self.ZIP + ".part.aa", self.ZIP + ".part.ab"]
        release = self._release(names)
        sums = f"{'0' * 64}  {self.ZIP}\n"
        mapping = {
            f"{self.BASE}/{self.TAG}/{names[0]}": full[:100],
            f"{self.BASE}/{self.TAG}/{names[1]}": full[100:],
            f"{self.BASE}/{self.TAG}/SHA256SUMS": sums.encode("utf-8"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            dest = os.path.join(tmp, self.ZIP)
            with mock.patch(
                "urllib.request.urlopen", side_effect=self._fake_urlopen(mapping)
            ):
                with self.assertRaises(updater.UpdateError):
                    updater.download_and_verify_split(
                        release["assets"], dest, self.TAG, None, self.BASE
                    )
            self.assertFalse(os.path.exists(dest))

    def test_part_count_mismatch_fails_with_clear_message(self):
        import hashlib

        full = b"A" * 100 + b"B" * 60
        names = [self.ZIP + ".part.aa", self.ZIP + ".part.ab"]
        release = self._release(names)
        # 清单登记了 3 卷（发布侧漏传一卷的典型症状），不能白拼一遍。
        sums = (
            f"{hashlib.sha256(full).hexdigest()}  {self.ZIP}\n"
            f"{'a' * 64}  {self.ZIP}.part.aa\n"
            f"{'b' * 64}  {self.ZIP}.part.ab\n"
            f"{'c' * 64}  {self.ZIP}.part.ac\n"
        )
        mapping = {
            f"{self.BASE}/{self.TAG}/{names[0]}": full[:100],
            f"{self.BASE}/{self.TAG}/{names[1]}": full[100:],
            f"{self.BASE}/{self.TAG}/SHA256SUMS": sums.encode("utf-8"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch(
                "urllib.request.urlopen", side_effect=self._fake_urlopen(mapping)
            ):
                with self.assertRaises(updater.UpdateError) as cm:
                    updater.download_and_verify_split(
                        release["assets"],
                        os.path.join(tmp, self.ZIP),
                        self.TAG,
                        None,
                        self.BASE,
                    )
            self.assertIn("分卷数量不符", str(cm.exception))

    def test_prepare_update_falls_back_to_split(self):
        """整包附件缺席时，备包流程要自己走分卷，并解压暂存便携版。"""
        import hashlib
        import io
        import zipfile

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("ManggoProClient/ManggoProClient.exe", b"MZ")
        full = buf.getvalue()
        cut = len(full) // 2
        names = [self.ZIP + ".part.aa", self.ZIP + ".part.ab"]
        release = self._release(names)
        sums = f"{hashlib.sha256(full).hexdigest()}  {self.ZIP}\n"
        mapping = {
            f"{self.BASE}/{self.TAG}/{names[0]}": full[:cut],
            f"{self.BASE}/{self.TAG}/{names[1]}": full[cut:],
            f"{self.BASE}/{self.TAG}/SHA256SUMS": sums.encode("utf-8"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(updater.sys, "platform", "win32"), \
                mock.patch.object(updater, "update_cache_dir", return_value=tmp), \
                mock.patch("core.version.get_channel", return_value="便携版"), \
                mock.patch(
                    "urllib.request.urlopen", side_effect=self._fake_urlopen(mapping)
                ):
                meta = updater.prepare_update(release)
            self.assertEqual(meta["split_parts"], 2)
            self.assertEqual(meta["asset_name"], self.ZIP)
            self.assertEqual(meta["kind"], "win_portable")
            self.assertTrue(os.path.isfile(meta["path"]))
            self.assertTrue(
                os.path.isfile(os.path.join(meta["staged"], "ManggoProClient.exe"))
            )


if __name__ == "__main__":
    unittest.main()
