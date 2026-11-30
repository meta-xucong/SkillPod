"""Operator-side key generation and generic collection packaging."""
from __future__ import annotations

import argparse
import os
import secrets
import stat
import sys
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, PublicFormat, NoEncryption

from .core import LOCAL_COMMERCIAL, MAX_FILE, MAX_FILES, MAX_PACK, MAX_TOTAL, Pack, PackError, canonical, b64, create_pack, parse, safe_path, unb64, validate_manifest

MAX_MANIFEST = 450 * 1024

def _plain(p: Path):
    s = p.lstat()
    if p.is_symlink() or getattr(s, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0):
        raise PackError("symlink or reparse point in source")
    return s

def _read(p, limit):
    if not stat.S_ISREG(_plain(p).st_mode):
        raise PackError("source is not a regular file")
    with p.open("rb") as f:
        value = f.read(limit + 1)
    if len(value) > limit:
        raise PackError("source file exceeds size limit")
    return value

def read_key(path):
    return unb64(_read(Path(path), 128).decode("ascii").strip(), 32)

def _new_file(path, value, private=False):
    mode = 0o600 if private else 0o644
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), mode)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        Path(path).unlink(missing_ok=True)
        raise

def _publish_file(path, value):
    """Stage beside the target; neither a partial file nor an overwrite is published."""
    fd, filename = tempfile.mkstemp(dir=path.parent, prefix=".skillpod-", suffix=".pending")
    pending = Path(filename)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(value)
            stream.flush()
            os.fsync(stream.fileno())
        if os.name == "nt":
            os.rename(pending, path)  # Fails if a target already exists; works on FAT/exFAT.
        else:
            os.link(pending, path)    # Same no-replacement semantics on the cloud test host.
    finally:
        pending.unlink(missing_ok=True)


def keygen(private_path, public_path):
    private_path, public_path = Path(private_path), Path(public_path)
    if private_path.absolute() == public_path.absolute() or private_path.exists() or public_path.exists():
        raise PackError("key output already exists or overlaps")
    private = Ed25519PrivateKey.generate()
    _new_file(private_path, b64(private.private_bytes(Encoding.Raw, PrivateFormat.Raw, NoEncryption())).encode("ascii") + b"\n", True)
    try:
        _new_file(public_path, b64(private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).encode("ascii") + b"\n")
    except Exception:
        private_path.unlink()
        raise

def read_sources(source, manifest):
    source = Path(source)
    if not stat.S_ISDIR(_plain(source).st_mode):
        raise PackError("source must be a collection directory")
    files, count, total, nodes = {}, 0, 0, 0
    for skill in manifest["skills"]:
        sid = skill["id"]
        root = source / sid
        if not stat.S_ISDIR(_plain(root).st_mode):
            raise PackError(f"missing skill directory: {sid}")
        files[sid] = {}
        pending = [root]
        while pending:
            for item in pending.pop().iterdir():
                nodes += 1
                if nodes > MAX_FILES * 2:
                    raise PackError("too many source entries")
                rel = item.relative_to(root).as_posix()
                safe_path(rel)
                s = _plain(item)
                if stat.S_ISDIR(s.st_mode):
                    pending.append(item)
                    continue
                raw = _read(item, MAX_FILE)
                count += 1
                total += len(raw)
                if count > MAX_FILES or total > MAX_TOTAL:
                    raise PackError("collection exceeds source limits")
                files[sid][rel] = raw
    return files

def read_approved(source, approved):
    """Commercial packs do not discover or recursively copy files."""
    if not stat.S_ISDIR(_plain(source).st_mode):
        raise PackError("source must be a dedicated collection directory")
    if sum(map(len, approved.values())) > MAX_FILES:
        raise PackError("collection exceeds file limit")
    files, size = {}, 0
    for sid, paths in approved.items():
        files[sid] = {}
        for relative in paths:
            target = source / sid / relative
            for parent in reversed(list(target.parents)[:len(Path(relative).parts)]):
                if not stat.S_ISDIR(_plain(parent).st_mode):
                    raise PackError("skill resource parent must be a directory")
            value = _read(target, MAX_FILE)
            size += len(value)
            if size > MAX_TOTAL:
                raise PackError("collection exceeds size limit")
            files[sid][relative] = value
    return files


def package(manifest_path, source, signing_key, content_key, out, *, commercial_allowlist=None, public_source=None):
    content_key, out, source = Path(content_key), Path(out), Path(source).absolute()
    if content_key.resolve() == out.resolve() or content_key.exists() or out.exists():
        raise PackError("output already exists or overlaps")
    if out.resolve().is_relative_to(source.resolve()) or content_key.resolve().is_relative_to(source.resolve()):
        raise PackError("pack outputs must be outside the skill source tree")
    manifest = validate_manifest(parse(_read(Path(manifest_path), MAX_MANIFEST)))
    if commercial_allowlist is None:
        if "protection" in manifest:
            raise PackError("use pack-commercial and an explicit owned-skill allowlist")
    else:
        from .commercial import approved_paths
        paths = approved_paths(manifest, parse(_read(Path(commercial_allowlist), MAX_MANIFEST)))
    files = read_sources(source, manifest) if commercial_allowlist is None else read_approved(source, paths)
    deps = manifest.get("public_dependencies", [])
    if bool(deps) != (public_source is not None):
        raise PackError("--public-source is required exactly when public dependencies are declared")
    public_files = None
    if deps:
        public_source = Path(public_source).resolve(strict=True)
        if (public_source.is_relative_to(source.resolve()) or source.resolve().is_relative_to(public_source)
                or any(path.resolve().is_relative_to(public_source) for path in (out, content_key))):
            raise PackError("public dependency source must be separate from the owned source and pack outputs")
        public_files = read_sources(public_source, {"skills": deps})
    key = secrets.token_bytes(32)
    raw = create_pack(manifest, files, read_key(signing_key), key, public_files=public_files)
    _new_file(content_key, b64(key).encode("ascii") + b"\n", True)
    try:
        _new_file(out, raw)
    except Exception:
        content_key.unlink()
        raise

def sign_usb(root, source_pack, content_key, signing_key, wrap_key, *, observe=None):
    """Provision only one selected purchased pack/version, independent of AGENT."""
    return _sign_selected(root, [(source_pack, content_key)], signing_key, wrap_key, observe=observe)[0]


def sign_staged(root, selected, signing_key, wrap_key, *, observe=None):
    """Only sign the operator's explicit selections from the USB inbox."""
    root = Path(root).resolve(strict=True)
    inbox = root / "skillpod" / "incoming"
    for folder in (inbox.parent, inbox):
        if not stat.S_ISDIR(_plain(folder).st_mode):
            raise PackError("SkillPod inbox must be a normal directory")
    releases = []
    for name, key in selected:
        if safe_path(name) != name or "/" in name or not name.lower().endswith(".skillpack"):
            raise PackError("select a .skillpack filename from the inbox, not a path")
        releases.append((inbox / name, key))
    return _sign_selected(root, releases, signing_key, wrap_key, observe=observe)


def _sign_selected(root, releases, signing_key, wrap_key, *, observe=None):
    from .commercial import _assert_commercial, _version, issue_usb_grant
    from .device import inspect_commercial
    observe = observe or inspect_commercial
    root = Path(root).resolve(strict=True)
    disk = observe(root)
    keys = [signing_key, wrap_key, *(key for _, key in releases)]
    if any(Path(key).resolve(strict=True).is_relative_to(root) for key in keys):
        raise PackError("operator keys must be kept off the target USB")
    if not 1 <= len(releases) <= 32:
        raise PackError("select between 1 and 32 packs per issuance")
    seed, wrap = read_key(signing_key), read_key(wrap_key)
    issuer_pub = Ed25519PrivateKey.from_private_bytes(seed).public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    pending = {}
    for source_pack, content_key in releases:
        source = _read(Path(source_pack), MAX_PACK)
        pack = Pack.from_bytes(source, issuer_pub)
        _assert_commercial(pack)
        identity = pack.manifest["id"], _version(pack.manifest["version"])
        if tuple(part.casefold() for part in identity) in pending:
            raise PackError("same pack/version selected more than once")
        grant = issue_usb_grant(pack, read_key(content_key), disk.id, wrap, seed)
        pending[tuple(part.casefold() for part in identity)] = (identity, source, pack, grant)
    if not pending:
        raise PackError("select at least one pack to sign")
    return [_publish(root, identity, source, pack, grant, disk, wrap, issuer_pub, observe)
            for identity, source, pack, grant in pending.values()]


def _publish(root, identity, source, pack, grant, disk, wrap, issuer_pub, observe):
    from .commercial import unlock_usb_grant
    pid, version = identity
    def assert_same_disk():
        if observe(root).id != disk.id:
            raise PackError("selected USB was removed or changed")

    def ensure(path):
        path.mkdir(exist_ok=True)
        if not stat.S_ISDIR(_plain(path).st_mode):
            raise PackError("SkillPod destination is not a normal directory")
        return path

    assert_same_disk()
    addon = ensure(root / "skillpod")
    packs = ensure(ensure(addon / "packs") / pid)
    grants = ensure(ensure(addon / "licenses") / pid)
    package_file, grant_file = packs / (version + ".skillpack"), grants / (version + ".grant")
    assert_same_disk()
    # Idempotent if the exact current bundle was already issued; never replace
    # a different release in place. A version is an immutable artifact.
    if grant_file.exists():
        if _read(package_file, MAX_PACK) != source:
            raise PackError("this version is already occupied by a different pack")
        unlock_usb_grant(pack, _read(grant_file, 8192), disk.id, wrap, issuer_pub)
        return pid, version
    if package_file.exists():
        if _read(package_file, MAX_PACK) != source:
            raise PackError("this version is already occupied by a different pack")
    else:
        _publish_file(package_file, source)
    # Publish the authorization last; an interrupted copy cannot unlock.
    # A retry can reuse an exact staged package without authorization.
    assert_same_disk()
    _publish_file(grant_file, grant)
    unlock_usb_grant(pack, _read(grant_file, 8192), disk.id, wrap, issuer_pub)
    return pid, version


def main(argv=None):
    parser = argparse.ArgumentParser(prog="skillhub-issuer")
    subs = parser.add_subparsers(dest="subcommand", required=True)
    gen = subs.add_parser("keygen")
    gen.add_argument("--private", required=True)
    gen.add_argument("--public", required=True)
    pack = subs.add_parser("pack")
    for arg in ("manifest", "source", "signing-key", "content-key", "out"):
        pack.add_argument("--" + arg, required=True)
    commercial = subs.add_parser("pack-commercial")
    for arg in ("manifest", "source", "signing-key", "content-key", "out", "allowlist"):
        commercial.add_argument("--" + arg, required=True)
    commercial.add_argument("--public-source")
    wrapgen = subs.add_parser("keygen-wrap")
    wrapgen.add_argument("--out", required=True)
    grant = subs.add_parser("sign-usb", help="为当前盘签发一个已购买的 Skill 包/版本")
    for arg in ("root", "pack", "content-key", "signing-key", "wrap-key"):
        grant.add_argument("--" + arg, required=True)
    staged = subs.add_parser("sign-staged", help="签发复制到 skillpod/incoming 的指定购买包")
    for arg in ("root", "signing-key", "wrap-key"):
        staged.add_argument("--" + arg, required=True)
    staged.add_argument("--select", action="append", nargs=2, metavar=("PACK_FILENAME", "CONTENT_KEY"), required=True)
    inspect = subs.add_parser("inspect")
    inspect.add_argument("--pack", required=True)
    inspect.add_argument("--public-key", required=True)
    args = parser.parse_args(argv)
    try:
        if args.subcommand == "keygen":
            keygen(args.private, args.public)
        elif args.subcommand == "pack":
            package(args.manifest, args.source, args.signing_key, args.content_key, args.out)
        elif args.subcommand == "pack-commercial":
            package(args.manifest, args.source, args.signing_key, args.content_key, args.out,
                    commercial_allowlist=args.allowlist, public_source=args.public_source)
        elif args.subcommand == "keygen-wrap":
            _new_file(args.out, b64(secrets.token_bytes(32)).encode("ascii") + b"\n", True)
        elif args.subcommand == "sign-usb":
            pid, ver = sign_usb(args.root, args.pack, args.content_key, args.signing_key, args.wrap_key)
            print(f"SkillPod USB signed: {pid} {ver}")
        elif args.subcommand == "sign-staged":
            for pid, ver in sign_staged(args.root, args.select, args.signing_key, args.wrap_key):
                print(f"SkillPod USB signed: {pid} {ver}")
        else:
            collection = Pack.load(args.pack, read_key(args.public_key))
            sys.stdout.buffer.write(canonical({"digest": collection.digest, "manifest": collection.manifest}) + b"\n")
    except (PackError, OSError, UnicodeError) as e:
        print(f"issuer: {e}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
