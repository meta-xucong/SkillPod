import hashlib
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from skillhub import launcher, lease, mcp
from skillhub.core import Pack, PackError, b64, canonical, create_pack


class BridgeIntegrationTest(unittest.TestCase):
    def test_real_pack_authority_and_simulated_detach(self):
        self.check_exchange(revoke=False)

    def test_real_pack_authority_and_revoked_renewal(self):
        self.check_exchange(revoke=True)

    def test_detach_during_first_lease_never_starts_plaintext_bridge(self):
        self.check_exchange(revoke=False, detach_during_grant=True)

    def check_exchange(self, revoke, detach_during_grant=False):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp)
            root, host = top/"volume", top/"host"
            pack_dir, trust = root/"skill-hub"/"packs", host/"AgentSkillHub"
            pack_dir.mkdir(parents=True)
            trust.mkdir(parents=True)
            pack_sk, auth_sk = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
            content_key, token = os.urandom(32), b64(os.urandom(32))
            (trust/"issuer.pub").write_text(b64(pack_sk.public_key().public_bytes_raw()), encoding="ascii")
            (trust/"lease.pub").write_text(b64(auth_sk.public_key().public_bytes_raw()), encoding="ascii")
            (trust/"activation.token").write_text(token, encoding="ascii")
            manifest = dict(id="office",title="Office",summary="Arbitrary collection",version="1.0.0",
                            skills=[dict(id="minutes",title="Minutes",summary="Draft minutes",clients=["codex","claude"])])
            sample = b"protected instruction retrieved only through MCP"
            raw = create_pack(manifest, {"minutes":{"SKILL.md":sample,"refs/note.md":b"reference"}},
                              pack_sk.private_bytes_raw(), content_key)
            self.assertNotIn(sample, raw)
            (pack_dir/"office.skillpack").write_bytes(raw)
            digest = hashlib.sha256(raw).hexdigest()
            device_id = "physical-stick-fixture"
            grants = [{"token_sha256":hashlib.sha256(token.encode()).hexdigest(),
                       "device_id":device_id,"packs":[digest],"enabled":True}]
            authority = top/"private-authority"
            settings = {"signing_key":b64(auth_sk.private_bytes_raw()),"packs":{digest:b64(content_key)},"grants":grants}
            authority.write_bytes(canonical(settings))
            opened = []
            class Device:
                id = device_id
                online = True
                def present(self):
                    return self.online
            dev = Device()
            original_unlock = lease.unlock
            with ThreadingHTTPServer(("127.0.0.1",0), lease.handler_for(authority)) as backend:
                worker = threading.Thread(target=backend.serve_forever, daemon=True)
                worker.start()
                (trust/"trust.json").write_text(json.dumps({"lease_url":f"http://127.0.0.1:{backend.server_port}/v1/unlock"}))
                before = {p.relative_to(root) for p in root.rglob("*")}
                def actual_bridge(pack, vault, client, guard):
                    b = mcp.Bridge(pack,vault,client,guard)
                    def send(n):
                        msg = {"jsonrpc":"2.0","id":n,"method":"tools/call","params":{
                            "name":"read_skill_resource","arguments":{"skill_id":"minutes","path":"SKILL.md"}}}
                        r = b.process(canonical(msg))["result"]
                        return r["isError"], r["content"][0]["text"]
                    b.process(canonical({"jsonrpc":"2.0","id":0,"method":"initialize",
                                         "params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"test","version":"1"}}}))
                    b.process(canonical({"jsonrpc":"2.0","method":"notifications/initialized"}))
                    opened.append(send(1))
                    if revoke:
                        grants[0]["enabled"] = False
                        authority.write_bytes(canonical(settings))
                        with patch.object(lease.Lease,"assert_valid",side_effect=launcher.PackError("expired")):
                            opened.append(send(2))
                    else:
                        dev.online = False
                        opened.append(send(2))
                        dev.online = True
                    opened.append(send(3))
                def loopback_unlock(*a, **k):
                    grant = original_unlock(*a, **k, allow_loopback=True)
                    if detach_during_grant:
                        dev.online = False
                    return grant
                try:
                    with (patch.dict(os.environ,{"LOCALAPPDATA":str(host)}),
                          patch.object(launcher.device,"inspect",return_value=dev),
                          patch.object(lease,"unlock",side_effect=loopback_unlock) as requests,
                          patch.object(Pack,"load",wraps=Pack.load) as reads,
                          patch.object(mcp,"serve",side_effect=actual_bridge) as serve):
                        if detach_during_grant:
                            with self.assertRaisesRegex(PackError, "授权期间"):
                                launcher.bridge_session(root,"office",digest,"claude",device_id)
                            serve.assert_not_called()
                        else:
                            launcher.bridge_session(root,"office",digest,"claude",device_id)
                        reads.assert_called_once()
                        self.assertEqual(requests.call_count, 2 if revoke else 1)
                finally:
                    backend.shutdown()
                    worker.join(2)
                if detach_during_grant:
                    self.assertEqual(opened, [])
                    return
                self.assertFalse(opened[0][0])
                self.assertIn(sample.decode(),opened[0][1])
                self.assertEqual([x[0] for x in opened],[False,True,True])
                self.assertEqual(before,{p.relative_to(root) for p in root.rglob("*")})
