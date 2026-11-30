"""Build the customer runtime and standalone operator tool in private release CI."""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

from skillhub.core import b64, canonical
from skillhub.issuer import read_key


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--public-key", required=True)
    cli.add_argument("--wrap-key", required=True)
    cli.add_argument("--dist", required=True)
    args = cli.parse_args()
    dist = Path(args.dist).resolve()
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="skillpod-build-") as folder:
        work = Path(folder)
        trust = work / "commercial-trust.json"
        trust.write_bytes(canonical({"issuer": b64(read_key(args.public_key)), "wrap": b64(read_key(args.wrap_key))}))
        for name, source, extras in (
                ("SkillPod", "skillhub/entry.py",
                 ["--add-data", f"{trust}:skillhub", "--add-data", "skillhub/web:skillhub/web",
                  "--add-data", "skillhub/video_runtime:skillhub/video_runtime"]),
                ("SkillPodSigner", "skillhub/signer_entry.py", [])):
            # No private signing seed is an input to a build. The operator and
            # customer executables are separated so they cannot ship together by accident.
            output = dist / ("runtime" if name == "SkillPod" else "operator")
            subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onefile",
                            "--name", name, "--distpath", str(output), "--specpath", str(work),
                            "--workpath", str(work / name), "--paths", str(root), *extras, source],
                           cwd=root, check=True)


if __name__ == "__main__":
    main()
