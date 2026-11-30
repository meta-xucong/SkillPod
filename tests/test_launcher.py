import http.client
import json
import os
import re
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from skillhub.core import PackError, b64, create_pack
from skillhub.launcher import HubServer, client_argv, client_exe, config, packs


class HttpTests(unittest.TestCase):
    def fixture(self, demo, launcher=None, desktop_preparer=None):
        kwargs = {"launcher": launcher} if launcher else {}
        if desktop_preparer:
            kwargs["desktop_preparer"] = desktop_preparer
        self.s = HubServer(Path.cwd(), demo, **kwargs)
        self.t = threading.Thread(target=self.s.serve_forever, daemon=True)
        self.t.start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.t.join, 2)
        self.addCleanup(self.s.shutdown)

    def request(self, method, path, data=None, **headers):
        h = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=4)
        try:
            h.request(method, path, json.dumps(data) if data is not None else None, headers)
            r = h.getresponse()
            return r.status, r.read(), r.headers
        finally:
            h.close()

    def test_demo_and_same_origin(self):
        self.fixture(True)
        code, body, headers = self.request("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(self.s.token.encode(), body)
        self.assertIn("<title>SkillPod · AGENT 技舱</title>", body.decode("utf-8"))
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        self.assertEqual(self.request("GET", "/api/catalog", Host="bad.example")[0],421)
        self.assertEqual(self.request("GET", "/../activation.token")[0],404)
        choices = json.loads(self.request("GET", "/api/catalog")[1])["collections"]
        data = dict(collection=choices[0]["id"], client="codex", workspace="", revision="")
        h = {"Content-Type":"application/json","X-Hub-CSRF":self.s.token}
        self.assertEqual(self.request("POST", "/api/launch", data, **h, Origin="https://elsewhere")[0],403)
        self.assertEqual(self.request("POST", "/api/launch", data, **h)[0],403)
        code, body, _ = self.request("POST", "/api/launch", data, **h, Origin=self.s.origin)
        self.assertEqual((code, json.loads(body)["status"]), (200, "preview"))
        self.assertEqual(self.request("POST", "/api/launch", dict(data, revision="fake"), **h, Origin=self.s.origin)[0],400)
        code, body, _ = self.request("POST", "/api/desktop", data, **h, Origin=self.s.origin)
        self.assertEqual((code, json.loads(body)["status"]), (200, "preview"))
        self.assertNotIn("project", json.loads(body))

    def test_store_detail_route_and_cases(self):
        self.fixture(True)
        code, page, _ = self.request("GET", "/packs/video-editing")
        self.assertEqual(code, 200)
        self.assertIn(self.s.token.encode(), page)
        data = json.loads(self.request("GET", "/api/catalog/video-editing")[1])
        self.assertEqual(data["collection"]["id"], "video-editing")
        self.assertEqual(len(data["collection"]["cases"]), 2)
        self.assertNotIn("collections", data)
        self.assertEqual(self.request("GET", "/api/catalog/does-not-exist")[0], 404)
        self.assertEqual(self.request("GET", "/packs/nested/video-editing")[0], 404)
        self.assertEqual(self.request("GET", "/packs/%2e%2e")[0], 404)

    def test_store_browses_multiple_signed_usb_packs_without_activation(self):
        self.fixture(False)
        with tempfile.TemporaryDirectory() as temp:
            top = Path(temp)
            local = top/"host"/"AgentSkillHub"
            folder = top/"volume"/"skill-hub"/"packs"
            local.mkdir(parents=True)
            folder.mkdir(parents=True)
            self.s.root = top/"volume"
            signer = Ed25519PrivateKey.generate()
            (local/"issuer.pub").write_text(b64(signer.public_key().public_bytes_raw()), encoding="ascii")
            for pid in ("video", "office"):
                manifest = dict(id=pid, title=pid, summary="概览", version="1.0.0",
                                skills=[dict(id=pid, title=pid, summary="技能", clients=["codex"])])
                if pid == "video":
                    manifest["cases"] = [dict(title="样片", scenario="一张产品图", result="示例短片")]
                body = create_pack(manifest, {pid:{"SKILL.md": b"confidential"}},
                                   signer.private_bytes_raw(), os.urandom(32))
                (folder/(pid+".skillpack")).write_bytes(body)
            with patch.dict(os.environ, {"LOCALAPPDATA":str(local.parent)}):
                code, body, _ = self.request("GET", "/api/catalog")
                self.assertEqual(code, 200)
                self.assertEqual({x["id"] for x in json.loads(body)["collections"]}, {"office", "video"})
                self.assertNotIn(b"confidential", body)
                detail = json.loads(self.request("GET", "/api/catalog/video")[1])["collection"]
                self.assertEqual(detail["cases"][0]["title"], "样片")
                older = json.loads(self.request("GET", "/api/catalog/office")[1])["collection"]
                self.assertNotIn("cases", older)

    def test_launch_uses_request_snapshot_and_no_duplicate_process(self):
        calls = []
        class Child:
            def poll(self):
                return None
        def launcher(root, pid, client, workspace, digest):
            calls.append((pid, client, digest))
            return Child()
        self.fixture(False,launcher)
        data = dict(collection="office",client="claude",workspace="",revision="a"*64)
        h = {"Content-Type":"application/json","X-Hub-CSRF":self.s.token,"Origin":self.s.origin}
        self.assertEqual(self.request("POST","/api/launch",data,**h)[0],200)
        self.assertEqual(self.request("POST","/api/launch",dict(data,revision="b"*64),**h)[0],409)
        self.assertEqual(calls,[("office","claude","a"*64)])

    def test_desktop_api_checks_origin_and_returns_prepared_not_opened(self):
        results = []
        def prepare(root, pid, client, workspace, digest):
            results.append((pid, client, workspace, digest))
            return Path("isolated-desktop")
        self.fixture(False, desktop_preparer=prepare)
        headers = {"Content-Type":"application/json","X-Hub-CSRF":self.s.token}
        data = dict(collection="office",client="claude",workspace="",revision="a"*64)
        self.assertEqual(self.request("POST","/api/desktop",data,**headers,Origin="http://bad.invalid")[0],403)
        self.assertEqual(self.request("POST","/api/desktop",dict(data, workspace="existing"),**headers,Origin=self.s.origin)[0],400)
        self.assertEqual(results, [])
        code, payload, _ = self.request("POST","/api/desktop",data,**headers,Origin=self.s.origin)
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(payload)["status"], "prepared")
        self.assertEqual(json.loads(payload)["project"], "isolated-desktop")
        self.assertEqual(results, [("office","claude","","a"*64)])

    def test_catalog_uses_host_trust_not_usb_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            local = parent/"host"/"AgentSkillHub"
            volume = parent/"usb"/"skill-hub"
            (volume/"packs").mkdir(parents=True)
            local.mkdir(parents=True)
            sk = Ed25519PrivateKey.generate()
            pub = sk.public_key().public_bytes_raw()
            (local/"issuer.pub").write_text(b64(pub))
            (volume/"hub.json").write_text('{"lease_url":"https://wrong.example/v1/unlock"}')
            manifest = dict(id="editor",title="剪辑",summary="示例",version="1.0.0",
                            skills=[dict(id="edit",title="剪辑",summary="举例",clients=["codex","claude"])])
            p = volume/"packs"/"something.skillpack"
            p.write_bytes(create_pack(manifest, {"edit":{"SKILL.md": b"encrypted sentinel"}}, sk.private_bytes_raw(), os.urandom(32)))
            with patch.dict(os.environ, {"LOCALAPPDATA":str(local.parent)}):
                # Browsing needs only the issuer key, no activation or lease settings.
                self.assertEqual(packs(volume.parent)["editor"][2],manifest)
                with self.assertRaises(FileNotFoundError):
                    config()
                (local/"lease.pub").write_text(b64(pub))
                (local/"trust.json").write_text('{"lease_url":"https://auth.example/v1/unlock","clients":{"claude":"stale"}}')
                _, endpoint, clients = config()
                self.assertEqual(endpoint, "https://auth.example/v1/unlock")
                with self.assertRaisesRegex(PackError, "客户端设置不正确"):
                    client_exe("claude", volume.parent, clients)
                p.write_bytes(p.read_bytes()[:-1] + b"T")
                with self.assertRaises(PackError):
                    packs(volume.parent)

    def test_command_argv_keeps_paths_as_data_and_no_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp)/"mcp.json"
            args = ["bridge","--root",r"U:\技能库 & 包"]
            codex = client_argv("codex","codex.exe",r"U:\技能库.exe",args,file)
            self.assertEqual(json.loads(codex[-1].split("=",1)[1]),args)
            claude = client_argv("claude","claude.exe","bridge.exe",args,file)
            self.assertEqual(claude,["claude.exe","--mcp-config",str(file)])
            self.assertEqual(json.loads(file.read_text(encoding="utf-8"))["mcpServers"]["agent_skill_hub"]["args"],args)


    def test_client_binary_must_match_pinned_hash(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exe = root / "codex.exe"
            exe.write_bytes(b"known binary bytes")
            clients = {"codex": {"path": exe.name, "sha256": hashlib.sha256(exe.read_bytes()).hexdigest()}}
            clients["claude"] = "unconfigured"
            self.assertEqual(Path(client_exe("codex", root.resolve(), clients)), exe.resolve())
            exe.write_bytes(b"replaced")
            with self.assertRaises(PackError):
                client_exe("codex", root.resolve(), clients)
