"""Run the exact upstream paced review on two synthetic engine exports."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from examples.assemble_collections import PINS, files_from_git, git

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def require(ok, explanation):
    if not ok:
        raise RuntimeError(explanation)

def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("kit", "remotion", "hyperframes", "out"):
        parser.add_argument("--" + arg, required=True, type=Path)
    args = parser.parse_args()
    kit_sha = PINS["kit"][1]
    require(git(args.kit, "rev-parse", "--verify", f"{kit_sha}^{{commit}}").decode().strip() == kit_sha,
            "fetch the pinned Video Workflow Kit version before running")
    out = args.out.resolve()
    require(not args.out.exists() and not args.out.is_symlink(), "use a new review output file")
    with tempfile.TemporaryDirectory(prefix="skill-hub-render-") as cwd:
        cwd = Path(cwd)
        # Execute only pinned upstream code, never the caller checkout's working tree.
        for name, raw in files_from_git(args.kit, kit_sha, "product_video/").items():
            path = cwd / "kit" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(raw)
        app = cwd / "project"
        app.mkdir()
        for source, name in ((args.remotion, "open.mp4"), (args.hyperframes, "body.mp4")):
            shutil.copyfile(source, app / name)
        voice = app / "fixture.wav"
        with wave.open(str(voice), "wb") as f:
            f.setparams((1, 2, 48000, 0, "NONE", "not compressed"))
            # A safe quiet test signal verifies audio stream preservation without any TTS.
            cell = b"".join(struct.pack("<h", 480 if i < 24 else -480) for i in range(48))
            f.writeframes(cell * 6000)
        styles = app / "captions.css"
        styles.write_bytes(b".caption{background:#12233a;color:white;border-radius:9px}")

        def item(name, kind):
            return {"path": name, "kind": kind, "sha256": sha(app / name), "rights": "unverified"}

        caption = [{"start_frame": 0, "end_frame": 72, "text": "Meet the desk lamp. "},
                   {"start_frame": 72, "end_frame": 144, "text": "Read comfortably."}]
        shots = [{"id": name, "start_frame": i, "end_frame": i + 72,
                  "visuals": [name], "claims": [], "proof_visuals": []}
                 for name, i in (("open", 0), ("body", 72))]
        manifest = {"schema_version": 1, "canvas": {"width": 192, "height": 320, "fps": 24,
                    "min_shot_frames": 48},
                    "assets": {"open": item("open.mp4", "graphic"), "body": item("body.mp4", "graphic"),
                               "voice": item("fixture.wav", "voice")},
                    "claims": {}, "shots": shots,
                    "narration": {"fixture": {"start_frame": 0, "end_frame": 144,
                                  "voice": "fixture-test-signal", "audio": "voice",
                                  "text": "".join(c["text"] for c in caption), "captions": caption}}}
        dump(app / "project.json", manifest)
        dump(app / "pacing.json", {"caption_style": {"path": styles.name, "sha256": sha(styles)},
             "opening": {"shot": "open", "visible_frames": 72}, "focus": {},
             "motion": {"open": [{"frame": 0, "phase": 0}, {"frame": 71, "phase": 71}]}})
        dump(app / "cut-brief.json", {"shots": {n: {"candidates": [
            {"asset": n, "mode": "clip", "source_in_frame": 0}]} for n in ("open", "body")}})
        env = {**os.environ, "PYTHONPATH": str(cwd / "kit")}
        script = """from pathlib import Path
import json, sys
from product_video.cli import load
from product_video.cut_plan import atomic_json, verify
from product_video.review import build_review

project, destination = map(Path, sys.argv[1:])
atomic_json(project.parent/'cut-plan.json', verify(project, load(project), ffprobe='ffprobe', make=True))
r = build_review(project, destination, [sys.executable, '-m', 'product_video.render_cut'],
                 ffmpeg='ffmpeg', ffprobe='ffprobe', require_pacing=True)
if not (r['pacing_plan_verified'] and r['full_decode'] and r['total_frames'] == 144):
    raise RuntimeError('unexpected paced review receipt')
print(json.dumps({'frames':r['total_frames'], 'opening_visible_frames':r['opening_visible_frames'],
                  'full_decode':True, 'paced_review':True}))"""
        subprocess.run([sys.executable, "-c", script, str(app / "project.json"), str(out)],
                       check=True, env=env, cwd=cwd)

if __name__ == "__main__":
    main()
