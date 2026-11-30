"""Check real Codex config discovery without models or a real account."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from skillhub.desktop import write_project


def run(codex: str):
    with TemporaryDirectory(prefix="skillpod-desktop-codex-") as directory:
        root = Path(directory)
        parent = root / "技舱 中文"
        parent.mkdir()
        project = write_project(parent, "codex", sys.executable, ["-V"], {})
        untrusted = write_project(parent, "codex", sys.executable, ["-V"], {})
        home, profile = root / "home", root / "profile"
        home.mkdir()
        profile.mkdir()
        (profile / "config.toml").write_text(
            "[projects." + json.dumps(str(project), ensure_ascii=False) + "]\n"
            'trust_level = "trusted"\n', encoding="utf-8")
        env = dict(os.environ, CODEX_HOME=str(profile), HOME=str(home))
        if os.name == "nt":
            env["USERPROFILE"] = str(home)
        def get(path):
            raw = subprocess.check_output([codex, "mcp", "list", "--json"], cwd=path, env=env, timeout=15)
            return [x["name"] for x in json.loads(raw)]
        assert get(project) == ["agent_skill_hub"]
        assert get(untrusted) == []
        assert get(home) == []
        print("Codex accepted the generated project config; unrelated and untrusted directories saw no bridge.")


if __name__ == "__main__":
    run(sys.argv[1])
