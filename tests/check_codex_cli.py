"""No model, login, or global CLI config changes; functional app-server discovery."""
import json
import os
import selectors
import subprocess
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from skillhub.launcher import client_argv


def bridge():
    from skillhub.core import Pack, create_pack
    from skillhub.mcp import serve
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key, content_key = Ed25519PrivateKey.generate(), os.urandom(32)
    m = {"id":"check","title":"Test","summary":"Synthetic","version":"1.0.0",
         "skills":[{"id":"sample","title":"Sample","summary":"Synthetic","clients":["codex","claude"]}]}
    p = Pack.from_bytes(create_pack(m,{"sample":{"SKILL.md":b"test only"}},key.private_bytes_raw(),content_key),
                        key.public_key().public_bytes_raw())
    serve(p,p.unlock(content_key),"codex",guard=lambda: True)


def check(codex):
    with tempfile.TemporaryDirectory(prefix="skillhub-codex-") as run:
        wd = Path(run)
        (wd / "home").mkdir()
        args = client_argv("codex",codex,sys.executable,[str(Path(__file__).resolve()),"--bridge"],wd/"ignored")
        env = dict(os.environ,CODEX_HOME=str(wd/"home"),PYTHONPATH=str(Path.cwd()))
        # Avoid reading the user profile or invoking any model/provider.
        proc = subprocess.Popen(args+["app-server","--listen","stdio://"], cwd=wd, env=env,
                                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=None)
        def emit(request):
            proc.stdin.write(json.dumps(request).encode()+b"\n")
            proc.stdin.flush()
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(proc.stdout, selectors.EVENT_READ)
                def receive(rid):
                    raw = b""
                    while selector.select(8):
                        data = os.read(proc.stdout.fileno(), 65536)
                        if not data:
                            break
                        raw += data
                        while b"\n" in raw:
                            line, raw = raw.split(b"\n",1)
                            packet = json.loads(line)
                            if packet.get("id") == rid:
                                assert "result" in packet, packet
                                return packet["result"]
                    raise AssertionError("Codex response absent")
                emit({"id":1,"method":"initialize","params":{"clientInfo":{"name":"skillhub-check","version":"0.1.0"}}})
                receive(1)
                emit({"method":"initialized","params":{}})
                emit({"id":2,"method":"mcpServerStatus/list","params":{"limit":20,"serverName":"agent_skill_hub","detail":"toolsAndAuthOnly"}})
                found = receive(2)
                text = json.dumps(found)
                for name in ("agent_skill_hub","list_skills","list_skill_resources","read_skill_resource"):
                    assert name in text, found
                print("Actual Codex app-server discovered all three Skill Hub stdio tools (isolated profile).")
        finally:
            proc.terminate()
            proc.wait(timeout=10)


if __name__ == "__main__":
    if sys.argv[1] == "--bridge":
        bridge()
    else:
        check(sys.argv[1])
