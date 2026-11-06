# -*- coding: utf-8 -*-
"""P7 / G 共用的按需下载状态机（架构 §3.6），零 Qt、标准库 unittest + mock。

覆盖：下载 → SHA-256 校验 → 缓存目录 → 进度 0→1；校验失败删临时文件并
重试；cancel 生效；未安装 / 未配置下载源显式提示且不静默回退在线通道；
手动放置权重直接启用。

跑法（仓库根目录）：python tests/test_offline_backend.py
"""
import hashlib
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from core import offline_backend as ob

_PAYLOAD = b"manggo-offline-model-weights-0123456789" * 128
_SHA256 = hashlib.sha256(_PAYLOAD).hexdigest()
_BASE = "https://models.example.com/weights"


class _FakeResponse:
    """模拟 ``urlopen`` 响应：支持分块 read / headers / close / 上下文管理。"""

    def __init__(self, chunks, length=None):
        self._chunks = list(chunks)
        self.headers = {"Content-Length": str(length)} if length is not None else {}
        self.closed = False
        self.read_calls = 0

    def read(self, size=-1):
        self.read_calls += 1
        return self._chunks.pop(0) if self._chunks else b""

    def close(self):
        self.closed = True

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
        return False


def _split(payload, parts=3):
    """把字节串切成若干块，验证流式写入。"""
    size = max(1, len(payload) // parts)
    return [payload[i : i + size] for i in range(0, len(payload), size)]


def _spec(filename="ja_PP-OCRv3_rec_infer.onnx"):
    return ob.ModelSpec(
        key="ocr_ja",
        kind="ocr",
        url=filename,
        sha256=_SHA256,
        filename=filename,
    )


class DownloadStateMachineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        self.manager = ob.ModelManager(
            data_dir=self.tmp.name, config={"model_download_base": _BASE}
        )
        self.manager.register(_spec())

    def _part_files(self):
        return [name for name in os.listdir(self.tmp.name) if name.endswith(".part")]

    def test_download_verifies_sha256_caches_and_reports_progress(self):
        statuses = []
        response = _FakeResponse(_split(_PAYLOAD), len(_PAYLOAD))
        with mock.patch.object(ob, "urlopen", return_value=response) as opener:
            path = self.manager.download("ocr_ja", statuses.append, retries=1)

        expected_path = os.path.join(self.tmp.name, "ja_PP-OCRv3_rec_infer.onnx")
        self.assertEqual(path, expected_path)
        self.assertTrue(os.path.isfile(path))
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), _PAYLOAD)
        self.assertEqual(hashlib.sha256(_PAYLOAD).hexdigest(), _SHA256)

        # URL 由下载源 + spec.url 拼成，且只发一次请求。
        opener.assert_called_once()
        self.assertEqual(opener.call_args.args[0], _BASE + "/ja_PP-OCRv3_rec_infer.onnx")
        self.assertTrue(response.closed)

        # 状态机：DOWNLOADING(0.0) → VERIFYING → READY(1.0)。
        states = [item.state for item in statuses]
        self.assertEqual(states[0], ob.DownloadState.DOWNLOADING)
        self.assertEqual(statuses[0].progress, 0.0)
        self.assertIn(ob.DownloadState.VERIFYING, states)
        self.assertEqual(states[-1], ob.DownloadState.READY)
        self.assertEqual(statuses[-1].progress, 1.0)
        self.assertEqual(statuses[-1].local_path, expected_path)
        self.assertTrue(all(0.0 <= item.progress <= 1.0 for item in statuses))
        self.assertTrue(
            all(a.progress <= b.progress + 1e-9 for a, b in zip(statuses, statuses[1:]))
        )
        self.assertEqual(self.manager.status("ocr_ja").state, ob.DownloadState.READY)
        self.assertEqual(self.manager.ensure("ocr_ja"), expected_path)
        self.assertEqual(self._part_files(), [])

    def test_checksum_mismatch_removes_temp_file_and_retries(self):
        corrupt = b"corrupted-weights"
        statuses = []
        good = _FakeResponse(_split(_PAYLOAD), len(_PAYLOAD))
        with mock.patch.object(
            ob, "urlopen", side_effect=[_FakeResponse([corrupt], len(corrupt)), good]
        ) as opener:
            path = self.manager.download("ocr_ja", statuses.append, retries=1)

        self.assertEqual(opener.call_count, 2)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), _PAYLOAD)
        states = [item.state for item in statuses]
        self.assertIn(ob.DownloadState.FAILED, states)
        self.assertIn("SHA-256 校验失败", " ".join(item.message for item in statuses))
        self.assertEqual(states[-1], ob.DownloadState.READY)
        # 第一次失败的临时文件必须删掉，不能残留半截权重。
        self.assertEqual(self._part_files(), [])
        self.assertEqual(
            sorted(os.listdir(self.tmp.name)), ["ja_PP-OCRv3_rec_infer.onnx"]
        )

    def test_retries_exhausted_raises_without_caching_bad_file(self):
        corrupt = b"bad"
        statuses = []
        with mock.patch.object(
            ob,
            "urlopen",
            side_effect=[_FakeResponse([corrupt], len(corrupt)) for _ in range(3)],
        ) as opener:
            with self.assertRaises(ob.ModelNotInstalledError) as ctx:
                self.manager.download("ocr_ja", statuses.append, retries=2)
        self.assertEqual(opener.call_count, 3)  # 首次 + 最多 2 次重试
        self.assertIn("未安装离线模型", str(ctx.exception))
        self.assertEqual(self.manager.status("ocr_ja").state, ob.DownloadState.FAILED)
        self.assertEqual(os.listdir(self.tmp.name), [])
        self.assertEqual(self._part_files(), [])

    def test_cancel_stops_download_and_marks_cancelled(self):
        statuses = []

        def on_progress(status):
            statuses.append(status)
            # 模拟用户在第一次进度回调里点了「取消」。
            if len(statuses) == 1:
                self.manager.cancel("ocr_ja")

        with mock.patch.object(ob, "urlopen", return_value=_FakeResponse(_split(_PAYLOAD), len(_PAYLOAD))):
            with self.assertRaises(ob.ModelNotInstalledError) as ctx:
                self.manager.download("ocr_ja", on_progress, retries=0)

        self.assertIn("取消", str(ctx.exception))
        self.assertIn(ob.DownloadState.CANCELLED, [item.state for item in statuses])
        self.assertEqual(self.manager.status("ocr_ja").state, ob.DownloadState.CANCELLED)
        self.assertEqual(os.listdir(self.tmp.name), [])

    def test_manual_weight_is_enabled_without_network(self):
        path = os.path.join(self.tmp.name, "ja_PP-OCRv3_rec_infer.onnx")
        with open(path, "wb") as handle:
            handle.write(b"user-placed-weights")
        with mock.patch.object(ob, "urlopen") as opener:
            self.assertEqual(self.manager.manual_path("ocr_ja"), path)
            self.assertEqual(self.manager.ensure("ocr_ja"), path)
            self.assertEqual(
                self.manager.download("ocr_ja", lambda status: None), path
            )
            opener.assert_not_called()
        self.assertEqual(self.manager.status("ocr_ja").state, ob.DownloadState.READY)


class MissingModelTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)

    def test_missing_download_source_is_explicit_and_never_falls_back_online(self):
        manager = ob.ModelManager(data_dir=self.tmp.name, config={})
        manager.register(_spec())
        with mock.patch.object(ob, "urlopen") as opener:
            with self.assertRaises(ob.ModelNotInstalledError) as ctx:
                manager.ensure("ocr_ja")
            message = str(ctx.exception)
            self.assertIn("未安装离线模型", message)
            self.assertIn("未配置模型下载源", message)
            self.assertIn("请手动放置权重到", message)
            self.assertIn(self.tmp.name, message)

            with self.assertRaises(ob.ModelNotInstalledError):
                manager.download("ocr_ja", lambda status: None)
            opener.assert_not_called()  # 不静默回退在线通道 / 不偷偷下载
        self.assertEqual(manager.status("ocr_ja").state, ob.DownloadState.FAILED)

    def test_unregistered_key_and_unknown_status_are_safe(self):
        manager = ob.ModelManager(data_dir=self.tmp.name, config={})
        with self.assertRaises(ob.ModelNotInstalledError):
            manager.ensure("not-registered")
        self.assertIsNone(manager.manual_path("not-registered"))
        self.assertEqual(manager.status("unknown").state, ob.DownloadState.NOT_INSTALLED)

    def test_missing_sha256_refuses_to_download(self):
        manager = ob.ModelManager(
            data_dir=self.tmp.name, config={"model_download_base": _BASE}
        )
        spec = _spec()
        spec.sha256 = ""
        manager.register(spec)
        with mock.patch.object(ob, "urlopen") as opener:
            with self.assertRaises(ob.ModelNotInstalledError) as ctx:
                manager.download("ocr_ja", lambda status: None)
            opener.assert_not_called()
        self.assertIn("SHA-256", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
