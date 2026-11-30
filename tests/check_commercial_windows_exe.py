"""Frozen EXE smoke: an unconfigured public runtime must not unlock commercial Skills."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path


def check(exe):
    if os.name != "nt":
        raise SystemExit("This check must run on Windows.")
    with tempfile.TemporaryDirectory(prefix="skillpod-frozen-") as directory:
        appdata = Path(directory)
        env = dict(os.environ, LOCALAPPDATA=str(appdata))
        result = subprocess.run([str(exe), "commercial", "run", "--collection", "video-demo",
                                 "--version", "1.0.0"],
                                input=b"", capture_output=True, env=env, timeout=45)
        assert result.returncode == 1, result
        assert not (appdata / "SkillPodCommercial-run" / "active-project").exists()
        abandoned = appdata / "SkillPodCommercial-run" / "active-project"
        abandoned.mkdir(parents=True)
        (abandoned / "stale.md").write_text("synthetic", encoding="utf-8")
        subprocess.run([str(exe), "commercial", "cleanup"], check=True, env=env, timeout=45)
        assert not abandoned.exists()
        print("Windows frozen EXE rejects missing embedded commercial trust and can clean stale plaintext.")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(strict=True))
