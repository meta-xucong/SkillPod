"""Authenticated, portable collection format. No content is extracted on read."""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
import secrets
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from cryptography.exceptions import InvalidSignature, InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

LOCAL_COMMERCIAL = "local-commercial"
MAX_PACK = 48 * 1024 * 1024
MAX_TOTAL = 24 * 1024 * 1024
MAX_FILE = 4 * 1024 * 1024
MAX_FILES = 2048
CLIENTS = {"codex", "claude"}
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,63}\Z")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:[-+][a-zA-Z0-9.-]+)?\Z")
RESERVED = {"con", "prn", "aux", "nul", "conin$", "conout$"} | {
    prefix + digit for prefix in ("com", "lpt") for digit in "123456789¹²³"
}

class PackError(ValueError):
    """Invalid data or unauthorized access."""

def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")

def unb64(data: str, length: int | None = None) -> bytes:
    if not isinstance(data, str):
        raise PackError("invalid encoding")
    try:
        value = base64.b64decode(data, validate=True)
    except (ValueError, binascii.Error):
        raise PackError("invalid encoding") from None
    if b64(value) != data or (length is not None and len(value) != length):
        raise PackError("invalid encoded length or representation")
    return value

def canonical(data) -> bytes:
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")

def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise PackError("duplicate JSON field")
        result[k] = v
    return result

def _nonfinite(_):
    raise PackError("non-finite JSON value")

def parse(data):
    try:
        return json.loads(data, object_pairs_hook=_unique, parse_constant=_nonfinite)
    except (UnicodeError, ValueError, RecursionError) as e:
        if isinstance(e, PackError):
            raise
        raise PackError("invalid JSON") from None

def _fields(data, names):
    if not isinstance(data, dict) or set(data) != set(names.split()):
        raise PackError("invalid object fields")

def identifier(value):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise PackError("invalid identifier")
    return value

def _text(value, maximum):
    if (not isinstance(value, str) or not value.strip() or len(value) > maximum
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value)):
        raise PackError("invalid catalog text")

def validate_manifest(manifest):
    required = {"id", "title", "summary", "version", "skills"}
    if not isinstance(manifest, dict) or not required <= set(manifest) <= required | {"cases", "protection", "public_dependencies", "runtime"}:
        raise PackError("invalid object fields")
    if "protection" in manifest and manifest["protection"] != LOCAL_COMMERCIAL:
        raise PackError("invalid protection mode")
    if "runtime" in manifest and (manifest["runtime"] != "video-v1" or manifest.get("protection") != LOCAL_COMMERCIAL):
        raise PackError("unknown or unauthorized runtime")
    if "cases" in manifest:
        cases = manifest["cases"]
        if not isinstance(cases, list) or len(cases) > 12:
            raise PackError("invalid case count")
        for case in cases:
            _fields(case, "title scenario result")
            _text(case["title"], 120)
            _text(case["scenario"], 600)
            _text(case["result"], 600)
    identifier(manifest["id"])
    v = manifest["version"]
    if not isinstance(v, str) or len(v) > 64 or not VERSION.fullmatch(v):
        raise PackError("invalid version")
    _text(manifest["title"], 120)
    _text(manifest["summary"], 600)
    skills = manifest["skills"]
    if not isinstance(skills, list) or not 1 <= len(skills) <= 128:
        raise PackError("invalid skill count")
    ids = set()
    for item in skills:
        _fields(item, "id title summary clients")
        sid = identifier(item["id"])
        if sid in ids:
            raise PackError("duplicate skill identifier")
        ids.add(sid)
        _text(item["title"], 120)
        _text(item["summary"], 600)
        c = item["clients"]
        if (not isinstance(c, list) or not c or len(c) > len(CLIENTS)
                or any(not isinstance(x, str) or x not in CLIENTS for x in c)
                or len(set(c)) != len(c)):
            raise PackError("invalid client compatibility")
    if "public_dependencies" in manifest:
        deps = manifest["public_dependencies"]
        if manifest.get("protection") != LOCAL_COMMERCIAL or not isinstance(deps, list) or not 1 <= len(deps) <= 32:
            raise PackError("invalid public dependencies")
        for dep in deps:
            _fields(dep, "id requires")
            sid = identifier(dep["id"])
            if sid in ids:
                raise PackError("dependency overlaps another skill")
            ids.add(sid)
            names = dep["requires"]
            if not isinstance(names, list) or len(names) > 32:
                raise PackError("invalid dependency requirements")
            paths = [safe_path(name).casefold() for name in names]
            if len(set(paths)) != len(paths):
                raise PackError("duplicate dependency requirement")
    return manifest

def safe_path(value):
    if not isinstance(value, str) or len(value) > 384 or unicodedata.normalize("NFC", value) != value:
        raise PackError("invalid resource path")
    for part in value.split("/"):
        if (not part or len(part) > 120 or part in {".", ".."} or part[-1] in ". "
                or part[0] in ". " or part.split(".")[0].rstrip(" ").casefold() in RESERVED
                or any(c in '\\:<>"|?*' or unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in part)):
            raise PackError("invalid resource path")
    return value

def _validate_files(manifest, files):
    if not isinstance(files, dict) or set(files) != {s["id"] for s in manifest["skills"]}:
        raise PackError("payload does not match manifest")
    size = count = 0
    for entries in files.values():
        if not isinstance(entries, dict) or "SKILL.md" not in entries:
            raise PackError("skill requires SKILL.md")
        seen = set()
        for path, raw in entries.items():
            name = safe_path(path).casefold()
            if name in seen or not isinstance(raw, bytes) or len(raw) > MAX_FILE:
                raise PackError("invalid or duplicate resource")
            seen.add(name)
            count += 1
            size += len(raw)
            if count > MAX_FILES or size > MAX_TOTAL:
                raise PackError("payload exceeds collection limits")
        if any(any("/".join(name.split("/")[:i]) in seen for i in range(1, name.count("/") + 1)) for name in seen):
            raise PackError("resource path overlaps a directory")
        try:
            if not entries["SKILL.md"].decode("utf-8").strip():
                raise PackError("empty SKILL.md")
        except UnicodeDecodeError:
            raise PackError("SKILL.md must be UTF-8") from None

def _aad(manifest):
    return b"agent-skill-hub:aes-gcm:1\x00" + canonical(manifest)

def _signed(header):
    return b"agent-skill-hub:ed25519:1\x00" + canonical(header)

def _key(key):
    if not isinstance(key, bytes) or len(key) != 32:
        raise PackError("expected a 32-byte key")
    return key

@dataclass(frozen=True)
class Vault:
    _files: MappingProxyType
    digest: str

    def paths(self, skill_id):
        identifier(skill_id)
        if skill_id not in self._files:
            raise PackError("skill unavailable")
        return sorted(self._files[skill_id])

    def read(self, skill_id, relative_path):
        identifier(skill_id)
        safe_path(relative_path)
        try:
            return self._files[skill_id][relative_path]
        except KeyError:
            raise PackError("resource unavailable") from None

@dataclass(frozen=True)
class Pack:
    _manifest: bytes
    _nonce: bytes
    _ciphertext: bytes
    digest: str
    _public: bytes = b"{}"

    @property
    def manifest(self):
        return parse(self._manifest)

    @classmethod
    def load(cls, path, public_key):
        try:
            with Path(path).open("rb") as stream:
                raw = stream.read(MAX_PACK + 1)
        except OSError:
            raise PackError("cannot read pack") from None
        return cls.from_bytes(raw, public_key)

    @classmethod
    def from_bytes(cls, raw, public_key):
        if not isinstance(raw, bytes) or len(raw) > MAX_PACK:
            raise PackError("pack exceeds size limit")
        doc = parse(raw)
        fields = "format manifest nonce ciphertext signature"
        version = doc.get("format") if isinstance(doc, dict) else None
        if type(version) is not int or version not in (1, 2):
            raise PackError("unsupported pack format")
        _fields(doc, fields + (" public" if version == 2 else ""))
        manifest = validate_manifest(doc["manifest"])
        if (version == 2) != bool(manifest.get("public_dependencies")):
            raise PackError("public dependency envelope does not match manifest")
        signature = unb64(doc.pop("signature"), 64)
        nonce = unb64(doc["nonce"], 12)
        ciphertext = unb64(doc["ciphertext"])
        if not 16 <= len(ciphertext) <= MAX_PACK:
            raise PackError("invalid ciphertext length")
        try:
            Ed25519PublicKey.from_public_bytes(_key(public_key)).verify(signature, _signed(doc))
        except InvalidSignature:
            raise PackError("pack signature verification failed") from None
        pack = cls(canonical(manifest), nonce, ciphertext, hashlib.sha256(raw).hexdigest(),
                   canonical(doc.get("public", {})))
        if version == 2:
            pack.public_files()
        return pack

    def public_files(self):
        deps = self.manifest.get("public_dependencies", [])
        files = _decode_files(parse(self._public))
        _validate_public(deps, files)
        return files

    def unlock(self, key):
        manifest = self.manifest
        try:
            raw = AESGCM(_key(key)).decrypt(self._nonce, self._ciphertext, _aad(manifest))
        except InvalidTag:
            raise PackError("invalid collection key") from None
        files = _decode_files(parse(raw))
        _validate_files(manifest, files)
        return Vault(MappingProxyType({sid: MappingProxyType(rows) for sid, rows in files.items()}), self.digest)


def _decode_files(payload):
    if not isinstance(payload, dict):
        raise PackError("invalid pack payload")
    files = {}
    count = size = 0
    for sid, rows in payload.items():
        if not isinstance(rows, dict):
            raise PackError("invalid skill payload")
        files[sid] = {}
        for path, encoded in rows.items():
            if not isinstance(encoded, str) or len(encoded) > ((MAX_FILE + 2) // 3) * 4:
                raise PackError("resource exceeds size limit")
            value = unb64(encoded)
            count += 1
            size += len(value)
            if count > MAX_FILES or size > MAX_TOTAL:
                raise PackError("payload exceeds collection limits")
            files[sid][path] = value
    return files


def _validate_public(deps, files):
    _validate_files({"skills": deps}, files)
    for dep in deps:
        if not set(dep["requires"]) <= set(files[dep["id"]]):
            raise PackError("bundled public dependency lacks a required resource")


def _encode_files(files):
    return {sid: {path: b64(raw) for path, raw in rows.items()} for sid, rows in files.items()}


def create_pack(manifest, files, signing_key, key, *, public_files=None):
    manifest = validate_manifest(manifest)
    _validate_files(manifest, files)
    deps = manifest.get("public_dependencies", [])
    public_files = {} if public_files is None else public_files
    _validate_public(deps, public_files)
    body = canonical(_encode_files(files))
    nonce = secrets.token_bytes(12)
    doc = {"format": 1, "manifest": manifest, "nonce": b64(nonce),
           "ciphertext": b64(AESGCM(_key(key)).encrypt(nonce, body, _aad(manifest)))}
    if deps:
        doc["format"] = 2
        doc["public"] = _encode_files(public_files)  # Signed, deliberately not encrypted.
    doc["signature"] = b64(Ed25519PrivateKey.from_private_bytes(_key(signing_key)).sign(_signed(doc)))
    raw = canonical(doc)
    if len(raw) > MAX_PACK:
        raise PackError("pack exceeds size limit")
    return raw
