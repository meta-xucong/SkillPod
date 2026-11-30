import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from skillhub import commercial, issuer, launcher
from skillhub.core import LOCAL_COMMERCIAL, Pack, PackError, b64, canonical, parse
from types import SimpleNamespace

APPROVED = {"video-demo": {"skillpod-video-demo": ["SKILL.md", "references/timing.md"]}}
MANIFEST = dict(id="video-demo", title="Test only", summary="Synthetic only", version="1.0.0",
                protection=LOCAL_COMMERCIAL,
                skills=[dict(id="skillpod-video-demo", title="Video", summary="Synthetic", clients=["codex"])])
MARKER = b"synthetic-demo-content-1e3681ca95"
SKILL = b"---\nname: skillpod-video-demo\ndescription: Synthetic pacing test only.\n---\n" + MARKER


DISK_A = "a"*64
DISK_B = "b"*64


class CommercialTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        src = self.root / "source"
        skill = src / "skillpod-video-demo"
        (skill / "references").mkdir(parents=True)
        (skill / "SKILL.md").write_bytes(SKILL)
        (skill / "references" / "timing.md").write_bytes(b"Timing fixture")
        (skill / "references" / "vendored-public.md").write_bytes(b"Excluded even inside approved skill")
        for name in ["remotion", "hyperframes", "legacy-built-in"]:
            (src / name).mkdir()
            (src / name / "SKILL.md").write_bytes(b"Preinstalled/public fixture")
        self.allowlist = self.root / "allow.json"
        self.allowlist.write_bytes(canonical(APPROVED))
        self.manifest = self.root / "manifest.json"
        self.manifest.write_bytes(canonical(MANIFEST))
        self.signer, self.pub = self.root / "signer", self.root / "issuer.pub"
        issuer.keygen(self.signer, self.pub)
        self.output, self.content = self.root / "video.skillpack", self.root / "content.key"
        self.source = src
        self.pack = self.package()
        self.a = self.root / "profile-a"
        self.a.mkdir()
        self.wrap = os.urandom(32)
        self.wrap_file = self.root / "distribution.key"
        self.wrap_file.write_text(b64(self.wrap), encoding="ascii")
        self.issuer_pub = issuer.read_key(self.pub)

    def package(self):
        issuer.package(self.manifest, self.source, self.signer, self.content, self.output,
                       commercial_allowlist=self.allowlist)
        return Pack.load(self.output, issuer.read_key(self.pub))

    def grant(self):
        return commercial.issue_usb_grant(self.pack, issuer.read_key(self.content), DISK_A, self.wrap, issuer.read_key(self.signer))

    def open_grant(self, pack):
        return commercial.unlock_usb_grant(pack, self.grant(), DISK_A, self.wrap, self.issuer_pub)

    def version(self, version, *, name="video-demo"):
        self.manifest.write_bytes(canonical(dict(MANIFEST, id=name, version=version)))
        pack, key = self.root / f"{name}-{version}.skillpack", self.root / f"{name}-{version}.key"
        allow = self.root / f"{name}-approved.json"
        allow.write_bytes(canonical({name: APPROVED["video-demo"]}))
        issuer.package(self.manifest, self.source, self.signer, key, pack, commercial_allowlist=allow)
        return pack, key

    def staged_disk(self):
        disk = self.root / "USB"
        inbox = disk / "skillpod" / "incoming"
        inbox.mkdir(parents=True)
        return disk, inbox

    def stage_and_sign(self, disk, inbox, entries):
        for pack, _ in entries:
            shutil.copyfile(pack, inbox / pack.name)
        return issuer.sign_staged(disk, [(pack.name, key) for pack, key in entries],
                                  self.signer, self.wrap_file, observe=lambda _: SimpleNamespace(id=DISK_A))

    def test_copy_in_then_sign_explicit_purchases_in_one_run(self):
        disk, inbox = self.staged_disk()
        alternate = self.version("2.0.0", name="office-demo")
        not_purchased, _ = self.version("3.0.0")
        shutil.copyfile(not_purchased, inbox / not_purchased.name)
        agent = disk / "AGENT-preinstalled"
        agent.write_bytes(b"leave unchanged")
        choices = [(self.output, self.content), alternate]
        wanted = [("video-demo", "1.0.0"), ("office-demo", "2.0.0")]
        self.assertEqual(self.stage_and_sign(disk, inbox, choices), wanted)
        self.assertEqual(self.stage_and_sign(disk, inbox, choices), wanted)
        for name, version in wanted:
            self.assertEqual(self.disk_vault(disk, name, version).read("skillpod-video-demo", "SKILL.md"), SKILL)
        with self.assertRaises(FileNotFoundError):
            self.disk_vault(disk, version="3.0.0")
        self.assertEqual(agent.read_bytes(), b"leave unchanged")
        self.assertEqual({p.suffix for p in inbox.iterdir()}, {".skillpack"})

    def test_staged_input_preflight_rejects_bad_key_before_any_grant(self):
        disk, inbox = self.staged_disk()
        alternate, alternate_key = self.version("2.0.0", name="office-demo")
        with self.assertRaises(PackError):
            self.stage_and_sign(disk, inbox, [(self.output, self.content), (alternate, self.content)])
        self.assertFalse((disk / "skillpod" / "licenses").exists())
        copied_key = disk / "do-not-copy.key"
        shutil.copyfile(alternate_key, copied_key)
        with self.assertRaisesRegex(PackError, "off the target USB"):
            self.stage_and_sign(disk, inbox, [(alternate, copied_key)])
        self.assertFalse((disk / "skillpod" / "licenses").exists())

    def test_staging_rejects_filename_traversal_and_duplicate_release(self):
        disk, inbox = self.staged_disk()
        observe = lambda _: SimpleNamespace(id=DISK_A)
        with self.assertRaises(PackError):
            issuer.sign_staged(disk, [("../copy.skillpack", self.content)], self.signer, self.wrap_file, observe=observe)
        with self.assertRaisesRegex(PackError, "more than once"):
            self.stage_and_sign(disk, inbox, [(self.output, self.content)] * 2)
        self.assertFalse((disk / "skillpod" / "licenses").exists())

    def public_pack(self):
        from skillhub.core import create_pack
        manifest = dict(MANIFEST, public_dependencies=[dict(id="hyperframes", requires=["references/render.md"])])
        public = {"hyperframes": {"SKILL.md": b"---\nname: hyperframes\ndescription: Temporary public test skill.\n---\n",
                                 "references/render.md": b"Fallback: render instructions"}}
        owned = {"skillpod-video-demo": {"SKILL.md": SKILL}}
        raw = create_pack(manifest, owned, issuer.read_key(self.signer), issuer.read_key(self.content), public_files=public)
        return raw, public

    def test_publish_failure_never_leaves_partial_visible_package_and_can_retry(self):
        root = self.root / "USB"
        root.mkdir()
        with patch.object(issuer.os, "fsync", side_effect=OSError("simulated interruption")):
            with self.assertRaisesRegex(OSError, "interruption"):
                self.sign_to(root)
        self.assertFalse(list(root.rglob("*.skillpack")))
        self.assertFalse(list(root.rglob("*.grant")))
        self.assertFalse(list(root.rglob("*.pending")))
        self.sign_to(root)
        self.assertEqual(self.disk_vault(root).read("skillpod-video-demo", "SKILL.md"), SKILL)

    def test_no_dependencies_still_checks_collision_when_running_real_discovery_path(self):
        original = self.source / "skillpod-video-demo" / "SKILL.md"
        rows = [{"name":"skillpod-video-demo", "path":str(original), "enabled":True}]
        with self.assertRaisesRegex(PackError, "同名"):
            with commercial.native_project(self.a, self.pack, self.open_grant, discover=lambda _: rows):
                self.fail("must not silently mask preinstalled skill with dependency-free pack")
        self.assertEqual(original.read_bytes(), SKILL)

    def test_workspace_handoff_has_durable_output_location_and_never_deletes_it(self):
        output = self.root / "永久项目"
        output.mkdir()
        with commercial.native_project(self.a, self.pack, self.open_grant, workspace=output) as project:
            self.assertIn(str(output), (project / "AGENTS.md").read_text(encoding="utf-8"))
            (output / "video.txt").write_text("rendered")
        self.assertFalse(project.exists())
        self.assertEqual((output / "video.txt").read_text(), "rendered")

    def test_public_fallback_is_signed_but_not_in_encrypted_payload(self):
        raw, expected = self.public_pack()
        self.assertEqual(parse(raw)["public"]["hyperframes"]["references/render.md"],
                         b64(expected["hyperframes"]["references/render.md"]))
        pack = Pack.from_bytes(raw, self.issuer_pub)
        self.assertEqual(pack.public_files(), expected)
        with self.assertRaises(PackError):
            self.open_grant_for(pack).paths("hyperframes")
        tampered = parse(raw)
        tampered["public"]["hyperframes"]["references/render.md"] = b64(b"substituted")
        with self.assertRaisesRegex(PackError, "signature"):
            Pack.from_bytes(canonical(tampered), self.issuer_pub)

    def test_public_source_is_separate_and_must_contain_required_files(self):
        raw, expected = self.public_pack()
        self.manifest.write_bytes(canonical(parse(raw)["manifest"]))
        source = self.root / "third-party"
        for path, data in expected["hyperframes"].items():
            target = source / "hyperframes" / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        args = (self.manifest, self.source, self.signer, self.root / "new.key", self.root / "new.skillpack")
        with self.assertRaisesRegex(PackError, "separate"):
            issuer.package(*args, commercial_allowlist=self.allowlist, public_source=self.source)
        missing = source / "hyperframes" / "references/render.md"
        missing.unlink()
        with self.assertRaisesRegex(PackError, "required resource"):
            issuer.package(*args, commercial_allowlist=self.allowlist, public_source=source)
        missing.write_bytes(expected["hyperframes"]["references/render.md"])
        issuer.package(*args, commercial_allowlist=self.allowlist, public_source=source)
        self.assertEqual(Pack.load(args[4], self.issuer_pub).public_files(), expected)

    def open_grant_for(self, pack):
        grant = commercial.issue_usb_grant(pack, issuer.read_key(self.content), DISK_A, self.wrap, issuer.read_key(self.signer))
        return commercial.unlock_usb_grant(pack, grant, DISK_A, self.wrap, self.issuer_pub)

    def test_incompatible_or_disabled_preinstall_is_never_replaced(self):
        raw, _ = self.public_pack()
        pack = Pack.from_bytes(raw, self.issuer_pub)
        original = self.root / "built-in" / "SKILL.md"
        original.parent.mkdir()
        original.write_text("original", encoding="utf-8")
        active = self.a.with_name(self.a.name + "-run") / "active-project"
        for enabled in (True, False):
            discover = lambda _: [{"name":"hyperframes", "path":str(original), "enabled":enabled}]
            with self.assertRaisesRegex(PackError, "未覆盖"):
                with commercial.native_project(self.a, pack, self.open_grant_for, discover=discover):
                    self.fail("incompatible dependency must not be silently shadowed")
            self.assertFalse(active.exists())
            self.assertEqual(original.read_text(encoding="utf-8"), "original")

    def test_dependency_probe_failure_stops_and_cleans_instead_of_installing(self):
        raw, _ = self.public_pack()
        pack = Pack.from_bytes(raw, self.issuer_pub)
        def failed(_):
            raise PackError("probe failure")
        with self.assertRaisesRegex(PackError, "probe failure"):
            with commercial.native_project(self.a, pack, self.open_grant_for, discover=failed):
                self.fail("failed probe must not install fallback")
        self.assertFalse((self.a.with_name(self.a.name + "-run") / "active-project").exists())

    def test_release_recipe_keeps_operator_and_customer_outputs_separate(self):
        from tools import build_commercial
        dist = self.root / "dist"
        commands, trust_files = [], []
        def build(argv, **kwargs):
            commands.append(argv)
            config = [x for x in argv if x.endswith("commercial-trust.json:skillhub")]
            if config:
                trust = Path(config[0].rsplit(":", 1)[0])
                self.assertEqual(parse(trust.read_bytes()),
                                 {"issuer": b64(self.issuer_pub), "wrap": b64(self.wrap)})
                trust_files.append(trust)
        with (patch.object(build_commercial.sys, "argv", ["build", "--public-key", str(self.pub),
                    "--wrap-key", str(self.wrap_file), "--dist", str(dist)]),
              patch.object(build_commercial.subprocess, "run", side_effect=build)):
            build_commercial.main()
        self.assertEqual(len(commands), 2)
        self.assertIn(str(dist / "runtime"), commands[0])
        self.assertIn(str(dist / "operator"), commands[1])
        self.assertNotIn("--add-data", commands[1])
        self.assertNotIn(str(self.signer), "".join(arg for command in commands for arg in command))
        self.assertFalse(trust_files[0].exists())

    def test_only_explicit_files_are_encrypted_and_packaged(self):
        self.assertNotIn(MARKER, self.output.read_bytes())
        self.assertNotIn(issuer.read_key(self.content), self.output.read_bytes())
        opened = self.pack.unlock(issuer.read_key(self.content))
        self.assertEqual(opened.paths("skillpod-video-demo"), ["SKILL.md", "references/timing.md"])
        for other in ("remotion", "hyperframes", "legacy-built-in"):
            with self.assertRaises(PackError):
                opened.paths(other)
            self.assertEqual((self.source / other / "SKILL.md").read_bytes(), b"Preinstalled/public fixture")

    def test_unapproved_skill_rejected_before_any_source_read(self):
        expanded = dict(MANIFEST, skills=MANIFEST["skills"] + [
            dict(id="remotion", title="R", summary="R", clients=["codex"])])
        self.manifest.write_bytes(canonical(expanded))
        with patch.object(issuer, "read_approved", side_effect=AssertionError("should not read")):
            with self.assertRaisesRegex(PackError, "unapproved"):
                issuer.package(self.manifest, self.source, self.signer, self.root / "bad.key",
                               self.root / "bad.skillpack", commercial_allowlist=self.allowlist)
        for file in ("bad.key", "bad.skillpack"):
            self.assertFalse((self.root / file).exists())

    def test_commercial_classification_cannot_use_generic_packer(self):
        with self.assertRaisesRegex(PackError, "pack-commercial"):
            issuer.package(self.manifest, self.source, self.signer, self.root / "bad.key",
                           self.root / "bad.skillpack")

    def sign_to(self, root, disk=DISK_A, package=None, content_key=None, signer=None):
        return issuer.sign_usb(root, package or self.output, content_key or self.content,
                               signer or self.signer, self.wrap_file,
                               observe=lambda root: SimpleNamespace(id=disk))

    def disk_vault(self, root, name="video-demo", version="1.0.0", disk=DISK_A):
        _, pack, key = commercial.open_on_disk(root, name, version, self.issuer_pub, self.wrap,
                observe=lambda root: SimpleNamespace(id=disk), read_grant=Path.read_bytes)
        return key(pack)

    def test_separate_issuer_signs_unsigned_generic_usb_no_agent_layout(self):
        root = self.root / "plain USB"
        root.mkdir()
        agent_file = root / "existing-optional-agent-file"
        agent_file.write_bytes(b"leave unchanged")
        self.assertEqual(self.sign_to(root), ("video-demo", "1.0.0"))
        self.assertEqual(self.sign_to(root), ("video-demo", "1.0.0"))
        self.assertEqual(self.disk_vault(root).read("skillpod-video-demo", "SKILL.md"), SKILL)
        self.assertEqual(sorted(p.name for p in root.iterdir()), [agent_file.name, "skillpod"])
        self.assertEqual(agent_file.read_bytes(), b"leave unchanged")
        with self.assertRaises(FileNotFoundError):
            self.disk_vault(root, name="not-purchased")
        with self.assertRaises(FileNotFoundError):
            self.disk_vault(root, version="2.0.0")
        root.rename(self.root / "same disk another letter")
        self.assertEqual(self.disk_vault(self.root / "same disk another letter").read(
                                 "skillpod-video-demo", "SKILL.md"), SKILL)

    def test_copy_fails_on_other_disk_but_can_sign_other_version_separately(self):
        a, b = self.root / "disk A", self.root / "disk B"
        a.mkdir()
        self.sign_to(a)
        shutil.copytree(a, b)
        with self.assertRaisesRegex(PackError, "当前 U 盘"):
            self.disk_vault(b, disk=DISK_B)
        self.output.unlink()
        self.content.unlink()
        self.manifest.write_bytes(canonical(dict(MANIFEST, version="2.0.0")))
        self.package()
        self.sign_to(b, DISK_B)
        self.assertEqual(self.disk_vault(b, version="2.0.0", disk=DISK_B).read(
                                 "skillpod-video-demo", "SKILL.md"), SKILL)
        with self.assertRaises(FileNotFoundError):
            self.disk_vault(a, version="2.0.0")

    def test_grant_rejects_tampering_unsigned_and_bad_wrap(self):
        raw = self.grant()
        with self.assertRaises(PackError):
            commercial.unlock_usb_grant(self.pack, raw, DISK_A, os.urandom(32), self.issuer_pub)
        with self.assertRaisesRegex(PackError, "授权签名"):
            commercial.unlock_usb_grant(self.pack, canonical(dict(parse(raw), nonce="bad")), DISK_A, self.wrap,
                                        self.issuer_pub)
        unrelated = self.root / "unrelated-issuer.key"
        issuer.keygen(unrelated, self.root / "unrelated.pub")
        disk = self.root / "blank disk"
        disk.mkdir()
        with self.assertRaises(PackError):
            self.sign_to(disk, signer=unrelated)
        self.assertEqual(list(disk.iterdir()), [])

    def test_legacy_scan_ignores_only_independent_protected_mode(self):
        root = self.root / "legacy"
        folder = root / "skill-hub" / "packs"
        folder.mkdir(parents=True)
        shutil.copyfile(self.output, folder / "video-demo.skillpack")
        with patch.object(launcher, "read_public_key", return_value=self.issuer_pub):
            self.assertEqual(launcher.scan_packs(root)[0], {})

    def test_signing_does_not_overwrite_existing_version_and_split_commit_can_retry(self):
        root = self.root / "retry disk"
        root.mkdir()
        self.sign_to(root)
        path = commercial.grant_path(root, "video-demo", "1.0.0")
        path.unlink()
        self.sign_to(root)
        previous = path.read_bytes()
        self.output.unlink()
        self.content.unlink()
        self.package()  # New signed bytes with the same visible version are not an upgrade.
        with self.assertRaisesRegex(PackError, "already occupied"):
            self.sign_to(root)
        self.assertEqual(path.read_bytes(), previous)

    def test_native_launch_scoped_paths_cleanup_on_exit_and_failure(self):
        original = self.root / "workspace"
        original.mkdir()
        legacy = original / "SKILL.md"
        legacy.write_bytes(b"leave unchanged")
        base = self.a.with_name(self.a.name + "-run")
        stale = base / "active-project"
        stale.mkdir(parents=True)
        (stale / "stale.md").write_text("discard")
        def start(argv, cwd):
            self.assertEqual(cwd, stale)
            self.assertEqual(argv, ["codex", "--add-dir", str(original)])
            self.assertFalse((cwd / "stale.md").exists())
            self.assertFalse((cwd.parent / "identity.dpapi").exists())
            docs = cwd / ".agents/skills"
            self.assertEqual([d.name for d in docs.iterdir()], ["skillpod-video-demo"])
            self.assertEqual((docs / "skillpod-video-demo/SKILL.md").read_bytes(), SKILL)
            with self.assertRaises(PackError):
                with commercial.native_project(self.a, self.pack, self.open_grant):
                    pass
            raise OSError("test process launch failure")
        with self.assertRaises(OSError):
            commercial.run_codex(self.a, self.pack, self.open_grant, "codex", original, start=start, discover_skills=None)
        self.assertFalse(stale.exists())
        self.assertEqual(legacy.read_bytes(), b"leave unchanged")
        with commercial.native_project(self.a, self.pack, self.open_grant) as project:
            self.assertTrue(project.exists())
        self.assertFalse(stale.exists())

    def test_cleanup_without_disk_only_touches_staging(self):
        with commercial.native_project(self.a, self.pack, self.open_grant) as project:
            with self.assertRaises(PackError):
                commercial.clear_runtime(self.a)
            self.assertTrue(project.exists())
        project.mkdir()
        (project / "interrupted.md").write_text("fixture", encoding="utf-8")
        original = project.parent / "not-managed.md"
        original.write_text("preserve", encoding="utf-8")
        commercial.clear_runtime(self.a)
        commercial.clear_runtime(self.a)
        self.assertFalse(project.exists())
        self.assertEqual(original.read_text(encoding="utf-8"), "preserve")
        self.assertEqual(self.open_grant(self.pack).read("skillpod-video-demo", "SKILL.md"), SKILL)

    def test_ctrl_c_stops_child_before_cleaning(self):
        calls = []
        class Child:
            def __init__(self, cwd):
                self.cwd = cwd
            def __enter__(self):
                return self
            def __exit__(self, *args):
                self.assert_staged()
            def assert_staged(self):
                if not self.cwd.exists():
                    raise AssertionError("removed live workspace")
            def wait(self, timeout=None):
                self.assert_staged()
                calls.append(timeout)
                if len(calls) == 1:
                    raise KeyboardInterrupt
                if timeout:
                    raise subprocess.TimeoutExpired("codex", timeout)
            def poll(self):
                return None
            def kill(self):
                calls.append("killed")
        with self.assertRaises(KeyboardInterrupt):
            commercial.run_codex(self.a, self.pack, self.open_grant, "codex",
                                 start=lambda argv, cwd: Child(cwd), discover_skills=None)
        self.assertEqual(calls, [None, 3, "killed", None])
        self.assertFalse((self.a.with_name(self.a.name + "-run") / "active-project").exists())

    def test_disk_removed_after_selection_rejects_before_staging(self):
        root = self.root / "initial disk"
        root.mkdir()
        self.sign_to(root)
        readings = iter((DISK_A, DISK_B))
        _, pack, open_vault = commercial.open_on_disk(root, "video-demo", "1.0.0", self.issuer_pub,
                self.wrap, observe=lambda _: SimpleNamespace(id=next(readings)), read_grant=Path.read_bytes)
        with self.assertRaisesRegex(PackError, "移除或更换"):
            with commercial.native_project(self.a, pack, open_vault):
                self.fail("staging must not start")
        self.assertFalse((self.a.with_name(self.a.name + "-run") / "active-project").exists())

    def test_missing_grant_never_stages_plaintext(self):
        def denied(pack):
            raise PackError("not authorized")
        with self.assertRaises(PackError):
            with commercial.native_project(self.a, self.pack, denied):
                self.fail("unauthorized workspace")
        self.assertFalse((self.a.with_name(self.a.name + "-run") / "active-project").exists())


if __name__ == "__main__":
    unittest.main()
