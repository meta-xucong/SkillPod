import copy
import hashlib
import io
import json
import secrets
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from skillhub import core, issuer, lease, mcp


class PackTests(unittest.TestCase):
    def setUp(self):
        self.sk = Ed25519PrivateKey.generate()
        self.secret = self.sk.private_bytes_raw()
        self.public = self.sk.public_key().public_bytes_raw()
        self.key = secrets.token_bytes(32)
        self.manifest = {"id": "office", "title": "办公室", "summary": "通用技能", "version": "0.1.0", "skills": [
            {"id": "notes", "title": "整理会议记录", "summary": "一份纪要", "clients": ["codex"]},
            {"id": "text", "title": "阅读", "summary": "整理材料", "clients": ["claude"]},
        ]}
        self.files = {"notes": {"SKILL.md": "受保护的正文".encode(), "references/规则.txt": b"reference",
                                "assets/raw.bin": b"\xff\x00"}, "text": {"SKILL.md": b"other client"}}
        self.raw = core.create_pack(self.manifest, self.files, self.secret, self.key)
        self.pack = core.Pack.from_bytes(self.raw, self.public)

    def test_roundtrip_generic_collection(self):
        self.assertEqual(self.pack.manifest, self.manifest)
        self.assertNotIn(self.files["notes"]["SKILL.md"], self.raw)
        self.assertNotIn(core.b64(self.files["notes"]["SKILL.md"]).encode(), self.raw)
        for sid, files in self.files.items():
            self.assertEqual(self.pack.unlock(self.key).paths(sid), sorted(files))
            for path, blob in files.items():
                self.assertEqual(self.pack.unlock(self.key).read(sid, path), blob)

    def test_signed_public_cases_are_optional_and_preserved(self):
        with_cases = dict(self.manifest, cases=[dict(title="方案", scenario="给出会议记录", result="输出行动清单")])
        payload = core.create_pack(with_cases, self.files, self.secret, self.key)
        self.assertEqual(core.Pack.from_bytes(payload, self.public).manifest, with_cases)
        self.assertNotIn("cases", self.pack.manifest)
        changed = json.loads(payload)
        changed["manifest"]["cases"][0]["result"] = "modified"
        with self.assertRaisesRegex(core.PackError, "signature"):
            core.Pack.from_bytes(core.canonical(changed), self.public)
        with self.assertRaises(core.PackError):
            core.validate_manifest(dict(self.manifest, cases=[dict(title="only-title")]))

    def test_wrong_signer_and_wrong_key(self):
        with self.assertRaisesRegex(core.PackError, "signature"):
            core.Pack.from_bytes(self.raw, secrets.token_bytes(32))
        with self.assertRaisesRegex(core.PackError, "collection key"):
            self.pack.unlock(secrets.token_bytes(32))

    def test_catalog_and_ciphertext_tampering(self):
        for f in ("manifest", "ciphertext", "nonce"):
            with self.subTest(f=f):
                obj = json.loads(self.raw)
                if f == "manifest":
                    obj[f]["title"] = "changed"
                else:
                    raw = bytearray(core.unb64(obj[f]))
                    raw[0] ^= 1
                    obj[f] = core.b64(raw)
                with self.assertRaisesRegex(core.PackError, "signature"):
                    core.Pack.from_bytes(core.canonical(obj), self.public)

    def test_malformed_paths_and_casefold_collision(self):
        for path in ("../foo", "C:/file", "/abs", "scripts/COM1.txt", "CON .txt",
                     "reference/aux", "two\\three", "notes.txt.", "e\u0301.txt", "safe:ads"):
            with self.subTest(path=path), self.assertRaises(core.PackError):
                f = copy.deepcopy(self.files)
                f["notes"][path] = b"content"
                core.create_pack(self.manifest, f, self.secret, self.key)
        with self.assertRaises(core.PackError):
            f = copy.deepcopy(self.files)
            f["notes"]["skill.md"] = b"collision"
            core.create_pack(self.manifest, f, self.secret, self.key)

    def test_duplicate_keys_version_and_unpaired_surrogate(self):
        with self.assertRaises(core.PackError):
            core.Pack.from_bytes(b'{"format":1,"format":2}', self.public)
        for key, val in (("version", "abc"), ("summary", "bad\ud800"), ("id", "../")):
            manifest = dict(self.manifest, **{key: val})
            with self.subTest(key=key), self.assertRaises(core.PackError):
                core.create_pack(manifest, self.files, self.secret, self.key)

    def test_issuer_generic_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            source = d / "source"
            for sid, files in self.files.items():
                for name, blob in files.items():
                    f = source / sid / name
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_bytes(blob)
            manifest = d / "manifest.json"
            manifest.write_bytes(core.canonical(self.manifest))
            private, public = d / "private", d / "pub"
            issuer.keygen(private, public)
            out, keyfile = d / "office.shpack", d / "content-key"
            issuer.package(manifest, source, private, keyfile, out)
            blob = out.read_bytes()
            with self.assertRaises(core.PackError):
                issuer.package(manifest, source, private, keyfile, out)
            self.assertEqual(blob, out.read_bytes())
            self.assertEqual(core.Pack.load(out, issuer.read_key(public)).unlock(issuer.read_key(keyfile))
                             .read("notes", "references/规则.txt"), b"reference")

    def test_issuer_refuses_symlink_sources(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "source"
            (root / "notes").mkdir(parents=True)
            (root / "text").mkdir()
            (root / "notes" / "SKILL.md").write_bytes(b"text")
            (root / "text" / "SKILL.md").write_bytes(b"text")
            external = base / "external.txt"
            external.write_bytes(b"outside root")
            try:
                (root / "notes" / "link").symlink_to(external)
            except OSError:
                self.skipTest("test environment cannot create symlinks")
            with self.assertRaisesRegex(core.PackError, "symlink"):
                issuer.read_sources(root, self.manifest)

    def test_mcp_chunks_preserve_text_and_binary_bytes(self):
        files = copy.deepcopy(self.files)
        text = "a" * (mcp.MAX_READ - 1) + "测" * 700
        files["notes"]["SKILL.md"] = text.encode()
        raw_multi = b"\xff" * (mcp.MAX_READ + 3)
        files["notes"]["assets/raw.bin"] = raw_multi
        pack = core.Pack.from_bytes(core.create_pack(self.manifest, files, self.secret, self.key), self.public)
        server = mcp.Bridge(pack, pack.unlock(self.key), "codex", lambda: True)

        def read_all(path):
            offset, restored = 0, bytearray()
            while offset is not None:
                response = server.call({"name":"read_skill_resource","arguments":{
                    "skill_id":"notes","path":path,"offset":offset}})
                value = json.loads(response["content"][0]["text"])
                restored.extend(value["data"].encode() if value["encoding"] == "utf-8" else core.unb64(value["data"]))
                offset = value["next_offset"]
            return bytes(restored)

        self.assertEqual(read_all("SKILL.md"), text.encode())
        self.assertEqual(read_all("assets/raw.bin"), raw_multi)

    def test_mcp_oversized_request_does_not_desynchronize(self):
        out = io.BytesIO()
        request = b"x" * (mcp.MAX_REQUEST + 1) + b'\n{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
        mcp.serve(self.pack, self.pack.unlock(self.key), "claude", lambda: True, io.BytesIO(request), out)
        self.assertEqual(out.getvalue(), b"")

    def test_mcp_session_scope_and_permanent_guard_failure(self):
        enabled = True
        reads = []
        def guard():
            reads.append(enabled)
            return enabled
        server = mcp.Bridge(self.pack, self.pack.unlock(self.key), "codex", guard)
        def request(method, params=None, n=1):
            obj = {"jsonrpc": "2.0", "method": method}
            if params is not None:
                obj["params"] = params
            if n is not None:
                obj["id"] = n
            return server.process(core.canonical(obj))
        self.assertEqual(request("tools/list")["error"]["code"], -32002)
        self.assertEqual(request("initialize", {"protocolVersion": "2025-03-26"})["result"]["protocolVersion"], "2025-03-26")
        self.assertIsNone(request("notifications/initialized", n=None))
        items = request("tools/call", {"name":"list_skills"})["result"]
        self.assertEqual([x["id"] for x in json.loads(items["content"][0]["text"])], ["notes"])
        op = {"name":"read_skill_resource","arguments":{"skill_id":"notes","path":"SKILL.md"}}
        self.assertFalse(request("tools/call", op)["result"]["isError"])
        denied = dict(op, arguments={"skill_id":"text","path":"SKILL.md"})
        self.assertTrue(request("tools/call", denied)["result"]["isError"])
        enabled = False
        self.assertTrue(request("tools/call", op)["result"]["isError"])
        enabled = True
        self.assertTrue(request("tools/call", op)["result"]["isError"])
        self.assertEqual(reads, [True, True, True, False])

    def test_stdio_json_messages(self):
        steps = [b'{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}}',
                 b'{"jsonrpc":"2.0","method":"notifications/initialized"}',
                 b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}', b'not json']
        out = io.BytesIO()
        mcp.serve(self.pack, self.pack.unlock(self.key), "claude", lambda: True,
                  io.BytesIO(b"\n".join(steps)), out)
        responses = [json.loads(x) for x in out.getvalue().splitlines()]
        self.assertEqual(len(responses), 3)
        self.assertEqual(responses[1]["result"]["tools"][0]["name"], "list_skills")
        self.assertEqual(responses[2]["error"]["code"], -32700)

    def test_online_lease_binding_revocation_and_network_boundary(self):
        token = core.b64(secrets.token_bytes(32))
        identity = "demo-USB.1"
        entry = {"token_sha256": hashlib.sha256(token.encode()).hexdigest(),
                 "device_id": identity, "packs": [self.pack.digest], "enabled": True}
        config = {"signing_key": core.b64(self.secret), "packs":{self.pack.digest: core.b64(self.key)},
                  "grants":[entry]}
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "authority.json"
            p.write_bytes(core.canonical(config))
            with ThreadingHTTPServer(("127.0.0.1",0), lease.handler_for(p)) as server:
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                url = f"http://127.0.0.1:{server.server_port}/v1/unlock"
                arguments = {"activation_token":token, "device_id":identity, "pack_digest":self.pack.digest,
                             "public_key": self.public}
                try:
                    with self.assertRaisesRegex(core.PackError, "requires"):
                        lease.unlock(url, **arguments)
                    got = lease.unlock(url, **arguments, allow_loopback=True)
                    got.assert_valid()
                    self.assertEqual(got.key, self.key)
                    with self.assertRaisesRegex(core.PackError, "denied"):
                        lease.unlock(url, **dict(arguments, device_id="other"), allow_loopback=True)
                    with self.assertRaisesRegex(core.PackError, "denied"):
                        lease.unlock(url, **dict(arguments, pack_digest="a"*64), allow_loopback=True)
                    with self.assertRaisesRegex(core.PackError, "denied"):
                        lease.unlock(url, **dict(arguments, activation_token=core.b64(secrets.token_bytes(32))),
                                     allow_loopback=True)
                    with self.assertRaisesRegex(core.PackError, "signature"):
                        lease.unlock(url, **dict(arguments, public_key=secrets.token_bytes(32)), allow_loopback=True)
                    entry["enabled"] = False
                    p.write_bytes(core.canonical(config))
                    with self.assertRaisesRegex(core.PackError, "denied"):
                        lease.unlock(url, **arguments, allow_loopback=True)
                    with patch("skillhub.lease.time.monotonic", return_value=got.monotonic_until):
                        with self.assertRaisesRegex(core.PackError, "expired"):
                            got.assert_valid()
                finally:
                    server.shutdown()
                    thread.join(timeout=10)

if __name__ == "__main__":
    unittest.main()
