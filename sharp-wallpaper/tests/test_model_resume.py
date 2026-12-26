"""覆盖断点续传的响应边界，无需联网或下载真实模型。"""

import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import qt_model_worker as worker


@unittest.skipUnless(sys.platform == "win32", "模型下载使用 Windows 文件锁")
class ModelResumeTest(unittest.TestCase):
    data = b"small model fixture"

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.target = Path(directory) / "sharp.pt"
        self.part = Path(str(self.target) + ".part")
        self.enterContext(patch.object(worker, "SIZE", len(self.data)))
        self.enterContext(patch.object(worker, "DIGEST", hashlib.sha256(self.data).hexdigest()))
        self.enterContext(patch.object(worker, "report"))

    def response(self, payload, status, content_range=None):
        stream = io.BytesIO(payload)
        stream.status = status
        stream.headers = {"Content-Length": str(len(payload)), "Content-Range": content_range}
        return self.enterContext(patch.object(worker, "urlopen", return_value=stream))

    def test_resume_and_publish(self):
        start = 5
        self.part.write_bytes(self.data[:start])
        end = len(self.data) - 1
        fetch = self.response(self.data[start:], 206, f"bytes {start}-{end}/{len(self.data)}")
        worker.download(self.target)
        self.assertEqual(fetch.call_args.args[0].get_header("Range"), "bytes=5-")
        self.assertEqual(self.target.read_bytes(), self.data)
        self.assertFalse(self.part.exists())

    def test_lama_resumes_in_shared_cache(self):
        from dataclasses import replace
        spec = replace(worker.lama_model(), cache=self.target, size=len(self.data),
                       digest=hashlib.sha256(self.data).hexdigest())
        self.part.write_bytes(self.data[:5])
        fetch = self.response(self.data[5:], 206, f"bytes 5-{len(self.data)-1}/{len(self.data)}")
        events = []
        worker.download(spec.cache, spec, lambda kind, text: events.append((kind, text)))
        self.assertEqual(fetch.call_args.args[0].full_url, spec.url)
        self.assertEqual(fetch.call_args.args[0].get_header("Range"), "bytes=5-")
        self.assertIn(("BYTES", len(self.data)), events)
        self.assertTrue(worker.verified(self.target, spec))

    def test_bad_range_preserves_prefix(self):
        self.part.write_bytes(self.data[:5])
        self.response(self.data[5:], 206, "bytes 0-13/19")
        with self.assertRaisesRegex(ValueError, "范围异常"):
            worker.download(self.target)
        self.assertEqual(self.part.read_bytes(), self.data[:5])
        self.assertFalse(self.target.exists())

    def test_full_response_restarts_from_zero(self):
        self.part.write_bytes(self.data[:5])
        self.response(self.data, 200)
        worker.download(self.target)
        self.assertEqual(self.target.read_bytes(), self.data)

    def test_bad_digest_does_not_publish(self):
        self.target.write_bytes(b"previous file")
        self.response(b"x" * len(self.data), 200)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            worker.download(self.target)
        self.assertFalse(self.part.exists())
        self.assertEqual(self.target.read_bytes(), b"previous file")
