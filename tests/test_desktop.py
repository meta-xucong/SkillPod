import json
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from skillhub import desktop, launcher, lease
from skillhub.core import PackError


class DesktopProjectTests(unittest.TestCase):
    def test_distinct_projects_preserve_unicode_and_do_not_write_tokens(self):
        with tempfile.TemporaryDirectory() as work:
            parent = Path(work)
            command = r"C:\技舱 & 中文\SkillPod.exe"
            args = ["bridge", "--root", "U:\\", "--collection", "office", "--digest", "a"*64]
            env = {"LOCALAPPDATA": r"C:\项目 中文\Local", "PYINSTALLER_RESET_ENVIRONMENT": "1"}
            self.assertRaises(PackError, desktop.write_project, parent, "unknown", command, args, env)
            self.assertEqual(list(parent.iterdir()), [])
            a = desktop.write_project(parent, "codex", command, args, env)
            b = desktop.write_project(parent, "claude", command, args, env)
            self.assertNotEqual(a, b)
            self.assertEqual(list(a.iterdir()), [a/".codex"])
            actual_a = tomllib.loads((a/".codex"/"config.toml").read_text(encoding="utf-8"))
            actual_b = json.loads((b/".mcp.json").read_text(encoding="utf-8"))
            self.assertEqual(actual_a["mcp_servers"]["agent_skill_hub"], dict(command=command,args=args,env=env))
            self.assertEqual(actual_b["mcpServers"]["agent_skill_hub"], dict(command=command,args=args,env=env,type="stdio"))

    def test_desktop_preflight_requires_lease_and_rejects_user_workspace(self):
        with tempfile.TemporaryDirectory() as work:
            top = Path(work)
            trust = top / "AgentSkillHub"
            trust.mkdir()
            class Device:
                id = "fixture"
                online = True
                def present(self):
                    return self.online
            device = Device()
            with (patch.object(launcher, "authorized_collection", return_value=device) as validate,
                  patch.object(launcher, "config", return_value=(None, None, b"pub", "https://fixture.invalid", {})),
                  patch.object(launcher, "local_config", return_value=trust),
                  patch.object(launcher, "activation_token", return_value="test-token"),
                  patch.object(lease, "unlock") as unlock):
                with self.assertRaises(PackError):
                    launcher.prepare_desktop(trust, "office", "codex", str(trust), "a"*64)
                validate.assert_not_called()
                unlock.side_effect = PackError("fixture denied")
                with self.assertRaises(PackError):
                    launcher.prepare_desktop(trust, "office", "codex", "", "a"*64)
                self.assertEqual(list(top.iterdir()), [trust])
                unlock.side_effect = None
                device.online = False
                with self.assertRaises(PackError):
                    launcher.prepare_desktop(trust, "office", "codex", "", "a"*64)
                self.assertEqual(list(top.iterdir()), [trust])
                device.online = True
                real = launcher.prepare_desktop(trust, "office", "codex", "", "a"*64)
                self.assertEqual(real.parent, top / "SkillPodProjects")
                self.assertEqual(list(trust.iterdir()), [])
                raw = (real/".codex"/"config.toml").read_text(encoding="utf-8")
                self.assertNotIn("test-token", raw)
                self.assertNotIn("fixture.invalid", raw)
                self.assertIn("fixture", raw)
                unlock.assert_called_with("https://fixture.invalid", activation_token="test-token",
                                          device_id="fixture", pack_digest="a"*64, public_key=b"pub")
