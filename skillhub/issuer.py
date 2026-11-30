"""Operator-side key generation and generic collection packaging."""
from __future__ import annotations

import argparse
import os
import secrets
import stat
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat, PublicFormat, NoEncryption

from .core import MAX_FILE, MAX_FILES, MAX_TOTAL, Pack, PackError, canonical, b64, create_pack, parse, safe_path, unb64, validate_manifest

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

def package(manifest_path, source, signing_key, content_key, out):
    content_key, out, source = Path(content_key), Path(out), Path(source).absolute()
    if content_key.resolve() == out.resolve() or content_key.exists() or out.exists():
        raise PackError("output already exists or overlaps")
    if out.resolve().is_relative_to(source.resolve()) or content_key.resolve().is_relative_to(source.resolve()):
        raise PackError("pack outputs must be outside the skill source tree")
    manifest = validate_manifest(parse(_read(Path(manifest_path), MAX_MANIFEST)))
    files = read_sources(source, manifest)
    key = secrets.token_bytes(32)
    raw = create_pack(manifest, files, read_key(signing_key), key)
    _new_file(content_key, b64(key).encode("ascii") + b"\n", True)
    try:
        _new_file(out, raw)
    except Exception:
        content_key.unlink()
        raise

def main(argv=None):
    parser = argparse.ArgumentParser(prog="skillhub-issuer")
    subs = parser.add_subparsers(dest="subcommand", required=True)
    gen = subs.add_parser("keygen")
    gen.add_argument("--private", required=True)
    gen.add_argument("--public", required=True)
    pack = subs.add_parser("pack")
    for arg in ("manifest", "source", "signing-key", "content-key", "out"):
        pack.add_argument("--" + arg, required=True)
    inspect = subs.add_parser("inspect")
    inspect.add_argument("--pack", required=True)
    inspect.add_argument("--public-key", required=True)
    args = parser.parse_args(argv)
    try:
        if args.subcommand == "keygen":
            keygen(args.private, args.public)
        elif args.subcommand == "pack":
            package(args.manifest, args.source, args.signing_key, args.content_key, args.out)
        else:
            collection = Pack.load(args.pack, read_key(args.public_key))
            sys.stdout.buffer.write(canonical({"digest": collection.digest, "manifest": collection.manifest}) + b"\n")
    except (PackError, OSError, UnicodeError) as e:
        print(f"issuer: {e}", file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
