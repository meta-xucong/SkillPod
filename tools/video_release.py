"""Assemble the actual signed standalone video pack from pinned primary sources."""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from examples.assemble_collections import HYPER_SKILLS, exact_source, files_from_git, git, video_sources
from skillhub.core import LOCAL_COMMERCIAL, PackError, canonical
from skillhub.issuer import package

REMOTION_REPO = "https://github.com/remotion-dev/agent-plugin.git"
REMOTION_SHA = "f93f39472a6177e84c5194655a05eb55936757b8"
HYPER_EXTRA = ("reverse-any-video", "style-sampling", "remotion-to-hyperframes")
SKU = "video-workflow-full"

GUIDE = """## SkillPod runtime entry

This is the full video workflow, not the legacy MCP sample. The Video Workflow Kit
files are under `kit` beside this SKILL.md. Use that directory as the checkout
root. The rendering environment is provided by the signed bundle: find the
persistent project directory in the session AGENTS.md, then save all useful
outputs there. Do not write final files into this temporary skill directory.

Run Kit checks from its bundled kit directory using the provided Python runtime
(`python -m product_video validate ... --check-assets`, then `check-export`).
Use the configured `hyperframes` / `remotion` commands rather than installing new
versions globally. For HyperFrames use the included browser configuration. For
Remotion, use the provisioned browser path and create the local composition
under a persistent project. See `SKILLPOD-RENDER.md` beside this file. No cloud
rendering, remote asset submission, credentials, or publication by default.
"""

def pinned_remotion(local, scratch):
    if local is None:
        repo = scratch / "remotion-agent-plugin"
        repo.mkdir()
        git(repo, "init", "-q")
        git(repo, "fetch", "--depth=1", REMOTION_REPO, REMOTION_SHA)
        ref = "FETCH_HEAD^{commit}"
    else:
        repo = local.resolve(strict=True)
        ref = f"{REMOTION_SHA}^{{commit}}"
    if git(repo, "rev-parse", "--verify", ref).decode().strip() != REMOTION_SHA:
        raise PackError("unexpected Remotion Agent Plugin source")
    license_text = git(repo, "show", f"{REMOTION_SHA}:LICENSE")
    metadata = json.loads(git(repo, "show", f"{REMOTION_SHA}:plugin.json"))
    if metadata.get("license") != "MIT" or not license_text.startswith(b"MIT License"):
        raise PackError("official plugin MIT notice not found")
    names = git(repo, "ls-tree", "-d", "--name-only", f"{REMOTION_SHA}:skills").decode().splitlines()
    if not {"remotion-best-practices", "remotion-create", "remotion-markup", "remotion-render", "remotion-captions"} <= set(names):
        raise PackError("upstream Remotion skill set is incomplete")
    public = {}
    for name in names:
        prefix = f"skills/{name}/"
        public[name] = files_from_git(repo, REMOTION_SHA, prefix, strip=prefix)
        public[name]["UPSTREAM-LICENSE.txt"] = license_text
    return public

def assemble(args, scratch):
    manifest, all_files = video_sources(args, scratch, False)
    owned = {"product-video-pipeline": all_files.pop("product-video-pipeline")}
    docs = owned["product-video-pipeline"]
    docs.pop("START-HERE.md", None)
    docs["SKILL.md"] += ("\n\n" + GUIDE).encode("utf-8")
    docs["SKILLPOD-RENDER.md"] = Path(__file__).resolve().parents[1].joinpath("docs/VIDEO-RUNTIME-SKILL.md").read_bytes()
    # The pinned Kit imports local modules; include project support files too.
    kit, kit_sha = exact_source("kit", args.kit or scratch / "kit", scratch)
    for prefix in ("references/", "README.md", "INTEGRATION_CONTRACT.md"):
        docs.update({"kit/" + n: b for n, b in files_from_git(kit, kit_sha, prefix).items()})
    # HyperFrames entry points required by this workflow and referenced by the upstream router.
    hyper, sha = exact_source("hyperframes", args.hyperframes or scratch / "hyperframes", scratch)
    license_text = git(hyper, "show", f"{sha}:LICENSE")
    for name in HYPER_EXTRA:
        prefix = f"skills/{name}/"
        all_files[name] = files_from_git(hyper, sha, prefix, strip=prefix)
        all_files[name]["UPSTREAM-LICENSE.txt"] = license_text
        if git(hyper, "ls-tree", sha, "--", "NOTICE"):
            all_files[name]["UPSTREAM-NOTICE.txt"] = git(hyper, "show", f"{sha}:NOTICE")
    all_files.update(pinned_remotion(args.remotion_plugin, scratch))
    manifest.update(id=SKU, version=args.version, protection=LOCAL_COMMERCIAL, runtime="video-v1",
                    skills=[dict(manifest["skills"][0], clients=["codex"])],
                    public_dependencies=[{"id":name, "requires": sorted(path for path in all_files[name]
                        if path.startswith(("references/", "scripts/")) or path.endswith("/REFERENCE.md"))[:32]}
                        for name in sorted(all_files)])
    return manifest, owned, all_files

def _write(root, files):
    for skill, rows in files.items():
        for name, data in rows.items():
            path = root / skill / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("kit", "hyperframes", "remotion-plugin"):
        parser.add_argument("--" + name, type=Path, help="preread pinned repository (offline issuer option)")
    parser.add_argument("--version", default="1.0.0")
    for name in ("out", "content-key", "signing-key"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        with tempfile.TemporaryDirectory(prefix="skillpod-video-build-") as d:
            work = Path(d)
            manifest, owned, public = assemble(args, work)
            (work / "manifest.json").write_bytes(canonical(manifest))
            (work / "owned.json").write_bytes(canonical({SKU:{k:sorted(v) for k,v in owned.items()}}))
            _write(work / "owned", owned)
            _write(work / "public", public)
            package(work / "manifest.json", work / "owned", args.signing_key, args.content_key,
                    args.out, commercial_allowlist=work / "owned.json", public_source=work / "public")
        print(f"Signed {SKU} {args.version}: {len(owned)} protected workflow, {len(public)} real public Skills")
        print(args.out)
    except (OSError, PackError, UnicodeError) as error:
        print(f"video release: {error}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
