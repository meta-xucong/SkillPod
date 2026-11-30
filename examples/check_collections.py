"""Read two encrypted collections through the MCP protocol and optionally render a trusted offline fixture."""
from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from skillhub.core import Pack, canonical
from skillhub.issuer import keygen, package, read_key
from skillhub.mcp import serve

def rpc(method, id_, params=None):
    item = {"jsonrpc": "2.0", "method": method}
    if id_ is not None:
        item["id"] = id_
    if params is not None:
        item["params"] = params
    return item

def protected_read(pack, vault, client, paths):
    commands = [rpc("initialize", 1, {"protocolVersion": "2025-11-25"}),
                rpc("notifications/initialized", None)]
    for response_id, (name, path) in enumerate(paths, start=2):
        commands.append(rpc("tools/call", response_id, {
            "name": "read_skill_resource", "arguments": {"skill_id": name, "path": path},
        }))
    # The final read is denied after the lease guard changes state.
    commands.append(rpc("tools/call", len(paths) + 2, {
        "name": "read_skill_resource", "arguments": {"skill_id": paths[0][0], "path": paths[0][1]},
    }))
    guard = iter([True] * len(paths) + [False])
    sink = io.BytesIO()
    serve(pack, vault, client, lambda: next(guard), io.BytesIO(
        b"".join(canonical(c) + b"\n" for c in commands),
    ), sink)
    replies = [json.loads(line) for line in sink.getvalue().splitlines()]
    if len(replies) != len(paths) + 2 or replies[0]["result"]["serverInfo"]["name"] != "agent-skill-hub":
        raise RuntimeError("unexpected MCP handshake")
    if not replies[-1]["result"]["isError"]:
        raise RuntimeError("guard change did not lock source")
    return [json.loads(x["result"]["content"][0]["text"])["data"] for x in replies[1:-1]]

def exercise(source, tmp, pack_name, sources):
    contents = tmp / f"{pack_name}.key"
    encrypted = tmp / f"{pack_name}.skillpack"
    package(source / "manifest.json", source / "source", tmp / "issuer", contents, encrypted)
    pack = Pack.load(encrypted, read_key(tmp / "public"))
    vault = pack.unlock(read_key(contents))
    for client in ("codex", "claude"):
        found = protected_read(pack, vault, client, sources)
        for value, (name, path) in zip(found, sources, strict=True):
            raw = (source / "source" / name / path).read_bytes()
            if raw.decode("utf-8") != value or raw in encrypted.read_bytes():
                raise RuntimeError("contents differ or were stored plaintext")
    return len(pack.manifest["skills"])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", type=Path, required=True, help="assemble_collections.py video output")
    parser.add_argument("--office", type=Path, required=True, help="assemble_collections.py office output")
    parser.add_argument("--render-fixture", action="store_true",
                        help="explicitly run trusted upstream Python with local FFmpeg/FFprobe")
    args = parser.parse_args()
    manifest = json.loads((args.video / "manifest.json").read_text(encoding="utf-8"))
    paths = [("product-video-pipeline", "SKILL.md"),
             ("product-video-pipeline", "kit/docs/PACING.md"),
             ("hyperframes", "references/captions.md")]
    if any(x["id"] == "remotion-best-practices" for x in manifest["skills"]):
        paths.append(("remotion-best-practices", "remotion-render/REFERENCE.md"))
    with tempfile.TemporaryDirectory(prefix="hub-example-") as name:
        tmp = Path(name)
        keygen(tmp / "issuer", tmp / "public")
        video = exercise(args.video, tmp, "video", paths)
        office = exercise(args.office, tmp, "office", [("meeting-brief", "SKILL.md"),
                                                      ("meeting-brief", "references/checklist.md")])
    print(json.dumps({"video_skills": video, "office_skills": office,
                      "mcp_profiles": ["codex", "claude"], "lock_after_guard_change": True,
                      "native_clients_launched": False}), flush=True)
    if args.render_fixture:
        path = args.video / "source/product-video-pipeline/kit/examples/product-video/pacing_smoke.py"
        subprocess.run([sys.executable, str(path.resolve())], check=True)

if __name__ == "__main__":
    main()
