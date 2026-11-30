import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from skillhub.core import PackError
from skillhub.video_tools import CHROME_FOLDER, RUNTIME_FOLDER, ensure_at, required_files
from test_commercial import MANIFEST
from skillhub.core import validate_manifest


class VideoRuntimeTests(unittest.TestCase):
    def test_runtime_request_only_supported_on_commercial_pack(self):
        m = dict(MANIFEST, runtime="video-v1")
        self.assertEqual(validate_manifest(m)["runtime"], "video-v1")
        for bad in (dict(m, runtime="unknown"), {k:v for k,v in m.items() if k != "protection"}):
            with self.assertRaises(PackError):
                validate_manifest(bad)

    def test_failed_install_not_reused_healthy_install_reused_no_global_changes(self):
        calls = []
        with tempfile.TemporaryDirectory() as name:
            state = Path(name)
            def synthetic_install(root):
                calls.append(root)
                (root / "partial").touch()
                if len(calls) == 1:
                    raise PackError("test failure")
                for dest in required_files(root):
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.touch()
                browser = root / CHROME_FOLDER / "chrome-headless-shell.exe"
                browser.parent.mkdir()
                browser.touch()
                return browser
            with self.assertRaisesRegex(PackError, "test failure"):
                ensure_at(state, install_runtime=synthetic_install)
            self.assertFalse((state / RUNTIME_FOLDER / "files").exists())
            inherited = os.environ.get("PATH")
            with patch.dict(os.environ, {"CODEX_HOME": "existing-profile"}):
                ready = ensure_at(state, install_runtime=synthetic_install)
                reuse = ensure_at(state, install_runtime=synthetic_install)
                self.assertEqual(ready, reuse)
                self.assertEqual(len(calls), 2)
                self.assertEqual(os.environ.get("PATH"), inherited)
                self.assertEqual(reuse["CODEX_HOME"], "existing-profile")
                self.assertEqual(reuse["HYPERFRAMES_SKIP_SKILLS"], "1")
                self.assertIn("video-runtime-v1", reuse["SKILLPOD_VIDEO_RUNTIME"])
