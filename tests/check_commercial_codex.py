"""Real local Codex discovery; no model requests and no use of the user's profile."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from skillhub import commercial
from skillhub.core import Pack, PackError
from skillhub.discovery import codex_skills
from test_commercial import CommercialTest


def check(codex):
    fixture = CommercialTest()
    fixture.setUp()
    try:
        home = fixture.root / "home"
        profile = fixture.root / "simulated-usb-codex-home"
        home.mkdir()
        profile.mkdir()
        env = dict(os.environ, HOME=str(home), USERPROFILE=str(home), CODEX_HOME=str(profile))
        env.pop("OPENAI_API_KEY", None)
        raw, public = fixture.public_pack()
        pack = Pack.from_bytes(raw, fixture.issuer_pub)

        def discover(cwd):
            return codex_skills(codex, cwd, env=env)

        def locations(cwd, name):
            return [Path(row["path"]) for row in discover(cwd) if row["name"] == name and row["enabled"]]

        original = profile / "skills/hyperframes/SKILL.md"
        original.parent.mkdir(parents=True)
        original_text = b"---\nname: hyperframes\ndescription: USB profile public test skill.\n---\nLeave unchanged.\n"
        original.write_bytes(original_text)
        required = original.parent / "references/render.md"
        required.parent.mkdir()
        required.write_bytes(b"Preinstalled: render instructions")
        assert locations(fixture.root, "hyperframes") == [original]
        assert not locations(fixture.root, "skillpod-video-demo")

        with commercial.native_project(fixture.a, pack, fixture.open_grant_for, discover=discover) as project:
            assert locations(project, "hyperframes") == [original]
            assert locations(project, "skillpod-video-demo") == [project / ".agents/skills/skillpod-video-demo/SKILL.md"]
            assert not (project / ".agents/skills/hyperframes").exists()
        assert not project.exists()
        assert original.read_bytes() == original_text
        assert required.read_bytes() == b"Preinstalled: render instructions"

        required.unlink()
        try:
            with commercial.native_project(fixture.a, pack, fixture.open_grant_for, discover=discover):
                raise AssertionError("incompatible preinstall must not be shadowed")
        except PackError as error:
            assert "未覆盖" in str(error), error
        assert original.read_bytes() == original_text
        original.unlink()

        with commercial.native_project(fixture.a, pack, fixture.open_grant_for, discover=discover) as project:
            fallback = project / ".agents/skills/hyperframes/SKILL.md"
            assert locations(project, "hyperframes") == [fallback]
            assert fallback.read_bytes() == public["hyperframes"]["SKILL.md"]
        assert not project.exists()
        assert not locations(fixture.root, "hyperframes")
        assert not locations(fixture.root, "skillpod-video-demo")
        print("Real Codex: reused HyperFrames from the selected CODEX_HOME; rejected incompatible preinstall; exposed signed fallback only in session when absent.")
    finally:
        fixture.doCleanups()


if __name__ == "__main__":
    check(sys.argv[1])
