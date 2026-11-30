"""Opt-in, offline delivery and native Codex loading for owned commercial skills."""
from __future__ import annotations

import argparse
import os
import re
import secrets
import threading
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .core import LOCAL_COMMERCIAL, Pack, PackError, VERSION, b64, canonical, identifier, parse, safe_path, unb64


def approved_paths(manifest, allowlist):
    """Default-deny: approved exact pack, skill and resource names only."""
    if not isinstance(allowlist, dict) or manifest.get("protection") != LOCAL_COMMERCIAL:
        raise PackError("commercial allowlist or pack classification missing")
    approved = allowlist.get(manifest["id"])
    if not isinstance(approved, dict):
        raise PackError("pack is not approved for commercial protection")
    result = {}
    for item in manifest["skills"]:
        sid = item["id"]
        paths = approved.get(sid)
        if not isinstance(paths, list) or not paths or item["clients"] != ["codex"]:
            raise PackError("commercial pack includes an unapproved or non-Codex skill")
        files = [safe_path(path) for path in paths]
        if "SKILL.md" not in files or len({path.casefold() for path in files}) != len(files):
            raise PackError("allowlist needs SKILL.md and unique file names")
        result[sid] = files
    return result


def _assert_commercial(pack):
    manifest = pack.manifest
    if (manifest.get("protection") != LOCAL_COMMERCIAL or
            any(item["clients"] != ["codex"] for item in manifest["skills"])):
        raise PackError("只接受明确标记为本地商业保护的 Codex 技能包。")


def _disk(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise PackError("SkillPod U 盘指纹无效。")
    return value


def _grant_header(pack, disk):
    return dict(format=1, disk=_disk(disk), id=pack.manifest["id"],
                version=pack.manifest["version"], digest=pack.digest)


def _grant_aad(header):
    return b"skillpod:usb-entitlement:aes-gcm:1\x00" + canonical(header)


def _grant_signature(record):
    return b"skillpod:usb-entitlement:ed25519:1\x00" + canonical(record)


def issue_usb_grant(pack, content_key, disk, wrap_key, signing_seed):
    _assert_commercial(pack)
    pack.unlock(content_key)
    header = _grant_header(pack, disk)
    nonce = secrets.token_bytes(12)
    ciphertext = AESGCM(wrap_key).encrypt(nonce, content_key, _grant_aad(header))
    record = dict(header=header, nonce=b64(nonce), ciphertext=b64(ciphertext))
    signature = Ed25519PrivateKey.from_private_bytes(signing_seed).sign(_grant_signature(record))
    return canonical(dict(record, signature=b64(signature)))


def grant_key(pack, blob, disk, wrap_key, issuer_pub):
    _assert_commercial(pack)
    data = parse(blob)
    if not isinstance(data, dict) or set(data) != {"header", "nonce", "ciphertext", "signature"}:
        raise PackError("SkillPod 授权文件格式不正确。")
    signature = unb64(data.pop("signature"), 64)
    try:
        Ed25519PublicKey.from_public_bytes(issuer_pub).verify(signature, _grant_signature(data))
    except InvalidSignature:
        raise PackError("SkillPod 授权签名不正确。") from None
    expected = _grant_header(pack, disk)
    if canonical(data["header"]) != canonical(expected):
        raise PackError("此 Skill 包或版本没有授权给当前 U 盘。")
    try:
        key = AESGCM(wrap_key).decrypt(unb64(data["nonce"], 12), unb64(data["ciphertext"], 48),
                                       _grant_aad(expected))
    except InvalidTag:
        raise PackError("SkillPod 授权与此发行版不匹配。") from None
    return key


def unlock_usb_grant(pack, blob, disk, wrap_key, issuer_pub):
    return pack.unlock(grant_key(pack, blob, disk, wrap_key, issuer_pub))



def _version(value):
    if not isinstance(value, str) or len(value) > 64 or not VERSION.fullmatch(value):
        raise PackError("Skill 包版本格式不正确。")
    # Versions become Windows directory names; reject aliases and trailing dots.
    return safe_path(value)


def _product_paths(root, namespace, name, version):
    from .launcher import _plain
    name, version = identifier(name), _version(version)
    addon = root / "skillpod"
    folder = addon / namespace / name
    for item in (root, addon, folder.parent, folder):
        _plain(item, directory=True)
    return folder, version


def distribution_trust():
    # The build pins trust inside the runtime, never in an editable USB-side
    # issuer.pub and never through an environment variable at launch.
    from .launcher import small
    file = Path(__file__).with_name("commercial-trust.json")
    try:
        data = parse(small(file, 512))
        if not isinstance(data, dict) or set(data) != {"issuer", "wrap"}:
            raise PackError("invalid trust fields")
        return unb64(data["issuer"], 32), unb64(data["wrap"], 32)
    except (OSError, PackError):
        raise PackError("这个 SkillPod 构建没有配置独立商业发行密钥。") from None


def _state():
    from .launcher import _plain
    if os.name != "nt":
        raise PackError("本地商业技能加载需要 Windows。")
    value = os.environ.get("LOCALAPPDATA")
    if not value or not Path(value).is_absolute():
        raise PackError("找不到 Windows 本机配置目录。")
    path = Path(value) / "SkillPodCommercial"
    path.mkdir(mode=0o700, exist_ok=True)
    _plain(path, directory=True)
    return path


def collection(root, name, version, issuer_pub):
    from .launcher import _plain
    folder, version = _product_paths(root, "packs", name, version)
    file = folder / (version + ".skillpack")
    _plain(file)
    pack = Pack.load(file, issuer_pub)
    _assert_commercial(pack)
    manifest = pack.manifest
    if (manifest["id"], manifest["version"]) != (name, version):
        raise PackError("技能包路径和已签名的包标识或版本不一致。")
    return pack


def grant_path(root, name, version):
    folder, version = _product_paths(root, "licenses", name, version)
    return folder / (version + ".grant")


def catalog(root, issuer_pub, wrap, *, observe, read_grant):
    """Only current-disk purchases belong in the commercial storefront."""
    from .launcher import _plain
    folder = root / "skillpod" / "packs"
    for item in (folder.parent, folder):
        _plain(item, directory=True)
    disk = observe(root)
    groups = {}
    ignored = 0
    budget = 256 * 1024 * 1024
    scanned = 0
    for group in sorted(folder.iterdir()):
        try:
            name = identifier(group.name)
            _plain(group, directory=True)
        except (PackError, OSError):
            ignored += 1
            continue
        for path in sorted(group.glob("*.skillpack")):
            scanned += 1
            if scanned > 128:
                raise PackError("此盘商业技能包超过目录上限，请联系发行方整理。")
            try:
                size = _plain(path).st_size
                if size > budget:
                    raise PackError("目录读取预算已用完。")
                budget -= size
                version = _version(path.stem)
                pack = collection(root, name, version, issuer_pub)
                grant_key(pack, read_grant(grant_path(root, name, version)), disk.id, wrap, issuer_pub)
            except (OSError, PackError, UnicodeError):
                ignored += 1
                continue
            groups.setdefault(name, []).append(dict(pack.manifest, revision=pack.digest, commercial=True))
    if observe(root).id != disk.id:
        raise PackError("读取技能库时 U 盘已移除或更换。")
    for rows in groups.values():
        rows.sort(key=lambda row: (tuple(int(n) for n in re.match(r"[0-9]+\.[0-9]+\.[0-9]+",
            row["version"]).group().split(".")), "-" not in row["version"].split("+", 1)[0], row["version"]),
            reverse=True)
    return groups, ignored


@contextmanager
def _session_lock(state):
    """Process lock serializes run and stale-session cleanup on this Windows profile."""
    lock = state / "session.lock"
    with lock.open("a+b") as file:
        if not file.tell():
            file.write(b"\0")
            file.flush()
        file.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise PackError("已有本地商业 Skill 会话在运行，请先关闭它。") from None
        yield


def _cleanup(project):
    from .launcher import _plain
    try:
        _plain(project, directory=True)
    except FileNotFoundError:
        return
    shutil.rmtree(project)


def _runtime_project(state, *, create):
    from .launcher import _plain
    runtime = state.with_name(state.name + "-run")
    if create:
        runtime.mkdir(mode=0o700, exist_ok=True)
    try:
        _plain(runtime, directory=True)
    except FileNotFoundError:
        return None
    return runtime / "active-project"


def clear_runtime(state):
    """Recover a stale commercial project without any drive, pack or activation file."""
    with _session_lock(state):
        project = _runtime_project(state, create=False)
        if project is not None:
            _cleanup(project)


def _public_plan(dependencies, rows):
    plan = {}
    for dep in dependencies:
        sid = dep["id"]
        matches = [row for row in rows if str(row.get("name", "")).casefold() == sid]
        if not matches:
            plan[sid] = None
            continue
        try:
            candidates = {Path(row["path"]).resolve(strict=True) for row in matches
                          if row.get("enabled") is True}
            if len(candidates) != 1 or any(row.get("enabled") is not True for row in matches):
                raise ValueError
            entry = candidates.pop()
            if (not entry.is_file() or entry.name.casefold() != "skill.md"
                    or any(not (entry.parent / relative).is_file() for relative in dep["requires"])):
                raise ValueError
            plan[sid] = entry
        except (KeyError, TypeError, ValueError, OSError):
            raise PackError(f"已存在同名技能 {sid}，但未启用、存在重名或缺少工作流必需文件。未覆盖预装技能，请检查 Codex 配置。") from None
    return plan


def _write_skill(store, sid, rows):
    for relative, data in rows.items():
        target = store / sid / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as out:
            out.write(data)


@contextmanager
def native_project(state, pack, open_vault, *, discover=None, workspace=None):
    """Expose only the authorized collection plus any missing public dependencies."""
    with _session_lock(state):
        project = _runtime_project(state, create=True)
        _cleanup(project)
        _assert_commercial(pack)
        vault = open_vault(pack)
        manifest = pack.manifest
        dependencies = manifest.get("public_dependencies", [])
        selected = [s["id"] for s in manifest["skills"]]
        try:
            store = project / ".agents" / "skills"
            store.mkdir(parents=True, mode=0o700)
            if workspace is not None:
                (project / "AGENTS.md").write_text(
                    "# SkillPod session workspace\n"
                    "This project directory is temporary and deleted when Codex exits. "
                    "Save deliverables and project changes under this user-selected persistent directory instead:\n"
                    f"{workspace}\n"
                    + ("\nUse only the provisioned local video commands and browser. "
                       "Do not run upstream usage beacons, send media to cloud services, "
                       "install global skills, or fetch another renderer without user authorization.\n"
                       if manifest.get("runtime") == "video-v1" else ""), encoding="utf-8")
            if dependencies and discover is None:
                raise PackError("必须用同一个 Codex 配置检测预装技能。")
            if discover is not None:
                rows = discover(project)
                names = {str(row.get("name", "")).casefold() for row in rows}
                if names.intersection(selected):
                    raise PackError("已存在与商业包同名的技能，未覆盖原技能。")
                plan = _public_plan(dependencies, rows)
                if any(path is None for path in plan.values()):
                    fallback = pack.public_files()
                    for sid, existing in plan.items():
                        if existing is None:
                            _write_skill(store, sid, fallback[sid])
            for sid in selected:
                _write_skill(store, sid, {relative: vault.read(sid, relative) for relative in vault.paths(sid)})
            if discover is not None:
                actual = _public_plan(dependencies + [{"id": sid, "requires": []} for sid in selected],
                                      discover(project))
                expected = {sid: path or (store / sid / "SKILL.md").resolve() for sid, path in plan.items()}
                expected.update({sid: (store / sid / "SKILL.md").resolve() for sid in selected})
                if actual != expected:
                    raise PackError("Codex 未按预期加载工作流或其依赖，未启动会话。")
            yield project
        finally:
            _cleanup(project)


def run_codex(state, pack, vault, exe, workspace=None, *, codex_home=None, start=subprocess.Popen, discover_skills=..., runtime_env=None):
    from .discovery import codex_skills
    extra = ["--add-dir", str(workspace)] if workspace else []
    env = {"env": dict(runtime_env or os.environ)} if runtime_env is not None or codex_home is not None else {}
    if codex_home is not None:
        env["env"]["CODEX_HOME"] = str(codex_home)
    if discover_skills is ...:
        discover_skills = codex_skills
    def discover(project):
        return discover_skills(exe, project, env=env.get("env"))
    if discover_skills is None:
        discover = None
    with native_project(state, pack, vault, discover=discover, workspace=workspace) as project:
        with start([str(exe), *extra], cwd=project, **env) as child:
            try:
                return child.wait()
            except KeyboardInterrupt:
                # The console may signal both processes. Give Codex a chance to exit;
                # don't remove its live project until it has actually stopped.
                try:
                    child.wait(timeout=3)
                except (subprocess.TimeoutExpired, KeyboardInterrupt):
                    if child.poll() is None:
                        child.kill()
                    child.wait()
                raise


def add_parser(subs):
    parent = subs.add_parser("commercial", help="独立签发、随盘使用的自研 Skill")
    actions = parent.add_subparsers(dest="commercial_action", required=True)
    actions.add_parser("cleanup", help="只清理遗留商业 Skill 临时项目")
    run = actions.add_parser("run", help="在当前 U 盘打开已购买的指定版本")
    run.add_argument("--root", type=Path)
    run.add_argument("--collection", required=True)
    run.add_argument("--version", required=True)
    run.add_argument("--codex", type=Path)
    run.add_argument("--codex-home", type=Path)
    run.add_argument("--workspace", type=Path)


def _codex_path(value):
    from .launcher import _plain
    if value is None:
        value = shutil.which("codex.exe")
        if not value:
            raise PackError("找不到 Codex CLI，请安装后重试，或用 --codex 指定现有 codex.exe。")
        value = Path(value)
    value = value.resolve(strict=True)
    if value.name.casefold() != "codex.exe":
        raise PackError("请指定现有原生 Codex CLI 的 codex.exe。")
    _plain(value)
    return value


def open_on_disk(root, name, version, issuer_pub, wrap, *, observe, read_grant):
    probe = observe(root)
    pack = collection(root, name, version, issuer_pub)
    ticket = read_grant(grant_path(root, name, version))
    def open_for_disk(item):
        if observe(root).id != probe.id:
            raise PackError("签发盘已移除或更换。")
        return unlock_usb_grant(item, ticket, probe.id, wrap, issuer_pub)
    return probe, pack, open_for_disk


def use(root, name, version, *, codex=None, codex_home=None, workspace=None,
        expected_digest=None, notify=None):
    import ctypes
    from .device import inspect_commercial as inspect
    from .launcher import small
    state = _state()
    if ctypes.WinDLL("shell32").IsUserAnAdmin():
        raise PackError("请以普通 Windows 用户运行 SkillPod。")
    issuer_pub, wrap = distribution_trust()
    try:
        probe, pack, open_vault = open_on_disk(root, name, version, issuer_pub, wrap,
            observe=inspect, read_grant=lambda file: small(file, 8192))
    except FileNotFoundError:
        raise PackError("找不到已购买的 Skill 包或这个版本的本盘授权。") from None
    if expected_digest is not None and pack.digest != expected_digest:
        raise PackError("包已更新，请刷新目录后重新选择。")
    exe = _codex_path(codex)
    try:
        profile = Path(codex_home).resolve(strict=True) if codex_home else None
        workspace = Path(workspace).resolve(strict=True) if workspace else None
    except OSError:
        raise PackError("所选工作目录或 Codex 配置目录不存在。") from None
    if any(value and not value.is_dir() for value in (profile, workspace)):
        raise PackError("请选择已存在的工作目录或 Codex 配置目录。")
    if workspace is None:
        workspace = Path.home() / "SkillPod-Output"
        workspace.mkdir(exist_ok=True)
        workspace = workspace.resolve(strict=True)
    runtime = state.with_name(state.name + "-run").resolve()
    if any(path and path.is_relative_to(runtime) for path in (workspace, profile)):
        raise PackError("工作目录和 Codex 配置不能放在即将清理的临时会话目录。")

    def spawn(argv, **kwargs):
        # Dependency discovery can take seconds; recheck immediately before launching.
        if inspect(root).id != probe.id:
            raise PackError("签发盘已移除或更换。")
        if notify:
            kwargs["creationflags"] = subprocess.CREATE_NEW_CONSOLE
        child = subprocess.Popen(argv, **kwargs)
        done = threading.Event()

        def monitor():
            while not done.wait(2):
                try:
                    present = inspect(root).id == probe.id
                except (PackError, OSError):
                    present = False
                if not present:
                    if not done.is_set() and child.poll() is None:
                        child.terminate()
                    return

        class GuardedChild:
            def __enter__(self):
                child.__enter__()
                threading.Thread(target=monitor, daemon=True).start()
                if notify:
                    try:
                        child.wait(timeout=.7)
                    except subprocess.TimeoutExpired:
                        notify(child)
                    else:
                        done.set()
                        child.__exit__(None, None, None)
                        raise PackError("Codex 启动后立即退出，请检查该客户端是否能单独运行。")
                return child

            def __exit__(self, *exc):
                done.set()
                return child.__exit__(*exc)

        return GuardedChild()
    runtime_env = None
    if pack.manifest.get("runtime") == "video-v1":
        from .video_tools import ensure
        # Never fetch dependencies for an unlicensed or replaced disk.
        open_vault(pack)
        runtime_env = ensure(state)
    return run_codex(state, pack, open_vault, exe, workspace, codex_home=profile, start=spawn,
                     runtime_env=runtime_env)


def start_in_console(root, name, version, workspace, digest, **client):
    from concurrent.futures import Future
    ready = Future()

    def supervise():
        try:
            use(root, name, version, workspace=workspace, expected_digest=digest,
                notify=ready.set_result, **client)
        except Exception as error:
            if not ready.done():
                ready.set_exception(error)
            else:
                # Startup already returned to the browser; cleanup failures must not disappear.
                import sys
                print(f"SkillPod commercial session: {error}", file=sys.stderr)

    threading.Thread(target=supervise, name="SkillPod Codex session", daemon=False).start()
    return ready.result()


def main(args, default_root):
    if args.commercial_action == "cleanup":
        clear_runtime(_state())
        print("已清理遗留的商业 Skill 临时项目。")
        return 0
    root = (args.root or Path(default_root.anchor)).resolve(strict=True)
    return use(root, args.collection, args.version, codex=args.codex, codex_home=args.codex_home,
               workspace=args.workspace)
