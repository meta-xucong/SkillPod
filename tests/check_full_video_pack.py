"""Real-Codex acceptance for a privately assembled, non-demo video pack."""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from skillhub.commercial import native_project
from skillhub.core import Pack
from skillhub.discovery import codex_skills
from skillhub.issuer import read_key


def check(codex, signed_file, publisher, content_key):
    pack = Pack.load(signed_file, read_key(publisher))
    key = read_key(content_key)
    assets = pack.public_files()
    assert pack.manifest["runtime"] == "video-v1"
    assert len(assets) == 21
    assert len(assets["hyperframes"]) > 10 and len(assets["remotion-best-practices"]) > 10
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        state, home = base / "state", base / "profile"
        state.mkdir()
        home.mkdir()
        profile = home / "codex"
        profile.mkdir()
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(profile))
        env.pop("OPENAI_API_KEY", None)

        def discover(project):
            return codex_skills(codex, project, env=env)

        for preinstalled in (False, True):
            compat = profile / "skills/hyperframes"
            if preinstalled:
                for name, content in assets["hyperframes"].items():
                    path = compat / name
                    path.parent.mkdir(exist_ok=True, parents=True)
                    path.write_bytes(content)
            with native_project(state, pack, lambda item: item.unlock(key), discover=discover) as project:
                seen = {row["name"]: Path(row["path"]) for row in discover(project) if row["enabled"]}
                assert set(assets).union({"product-video-pipeline"}) <= set(seen)
                assert (seen["hyperframes"].parent == compat) == preinstalled
                assert (seen["product-video-pipeline"].parent / "kit/product_video/__main__.py").is_file()
            assert not project.exists()
            if preinstalled:
                assert (compat / "SKILL.md").read_bytes() == assets["hyperframes"]["SKILL.md"]
    print("Real Codex: 22 production Skills visible; bundled and existing HyperFrames both resolved correctly.")


if __name__ == "__main__":
    check(*sys.argv[1:])
