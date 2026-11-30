"""Authenticated key delivery. Loopback service is intended behind a trusted TLS proxy."""
from __future__ import annotations

import argparse
import hashlib
import hmac
import ipaddress
import re
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .core import PackError, _fields, _key, b64, canonical, parse, unb64

MAX_BODY = 8192
MAX_CONFIG = 2 * 1024 * 1024
TTL = 300
CLOCK_SKEW = 30
_DIGEST = re.compile(r"[a-f0-9]{64}\Z")
_DEVICE = re.compile(r"[A-Za-z0-9_.:-]{1,160}\Z")
_DOMAIN = b"agent-skill-hub:lease:1\x00"


class LeaseDenied(PackError):
    pass


class LeaseUnavailable(PackError):
    pass

def _matches(regex, data):
    return isinstance(data, str) and regex.fullmatch(data) is not None

def _validate_request(body):
    _fields(body, "device_id pack_digest challenge")
    if not _matches(_DEVICE, body["device_id"]) or not _matches(_DIGEST, body["pack_digest"]):
        raise PackError("invalid lease request")
    unb64(body["challenge"], 24)

@dataclass(frozen=True)
class Lease:
    key: bytes = field(repr=False)
    expires_at: int
    monotonic_until: float

    def assert_valid(self):
        if time.time() >= self.expires_at or time.monotonic() >= self.monotonic_until:
            raise PackError("collection authorization expired")

def _validate_response(receipt, request, public_key):
    _fields(receipt, "signature lease")
    entry = receipt["lease"]
    _fields(entry, "version device_id pack_digest challenge issued_at expires_at key")
    signature = unb64(receipt["signature"], 64)
    try:
        Ed25519PublicKey.from_public_bytes(_key(public_key)).verify(signature, _DOMAIN + canonical(entry))
    except InvalidSignature:
        raise PackError("invalid lease signature") from None
    if (type(entry["version"]) is not int or entry["version"] != 1
            or any(entry[k] != v for k, v in request.items())):
        raise PackError("lease is not for this request")
    now = time.time()
    iat, exp = entry["issued_at"], entry["expires_at"]
    if (type(iat) is not int or type(exp) is not int or not 0 < exp - iat <= TTL
            or iat > now + CLOCK_SKEW or now >= exp):
        raise PackError("collection authorization expired or has invalid time bounds")
    return Lease(unb64(entry["key"], 32), exp, time.monotonic() + min(TTL, exp - now))

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def unlock(url, *, activation_token, device_id, pack_digest, public_key, timeout=5, allow_loopback=False):
    unb64(activation_token, 32)
    try:
        dest = urllib.parse.urlsplit(url)
        _ = dest.port
    except (ValueError, TypeError):
        raise PackError("invalid authorization endpoint") from None
    try:
        loopback = dest.hostname is not None and ipaddress.ip_address(dest.hostname).is_loopback
    except ValueError:
        loopback = dest.hostname == "localhost"
    if (not dest.hostname or dest.username is not None or dest.password is not None
            or dest.path != "/v1/unlock" or dest.query or dest.fragment
            or dest.scheme != "https" and not (allow_loopback is True and dest.scheme == "http" and loopback)):
        raise PackError("authorization requires the configured HTTPS /v1/unlock endpoint")
    body = {"device_id": device_id, "pack_digest": pack_digest, "challenge": b64(secrets.token_bytes(24))}
    _validate_request(body)
    # Ignore ambient proxy variables so the activation token follows only the configured TLS connection.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    request = urllib.request.Request(url, data=canonical(body), headers={"Content-Type": "application/json",
                                    "Authorization": "Bearer " + activation_token})
    try:
        with opener.open(request, timeout=timeout) as response:
            result = response.read(MAX_BODY + 1)
            if len(result) > MAX_BODY:
                raise PackError("authorization response exceeds size limit")
    except urllib.error.HTTPError as e:
        if e.code == 403:
            raise LeaseDenied("device or collection authorization denied") from None
        raise LeaseUnavailable("authorization service unavailable") from None
    except (OSError, ValueError, urllib.error.URLError):
        raise LeaseUnavailable("authorization service unavailable") from None
    return _validate_response(parse(result), body, public_key)

def issue(config, token, body, now=None):
    _validate_request(body)
    unb64(token, 32)
    _fields(config, "signing_key packs grants")
    digest = hashlib.sha256(token.encode("ascii")).hexdigest()
    permission = False
    if not isinstance(config["grants"], list) or not isinstance(config["packs"], dict):
        raise PackError("invalid lease authority configuration")
    for grant in config["grants"]:
        _fields(grant, "token_sha256 device_id packs enabled")
        if (not _matches(_DIGEST, grant["token_sha256"]) or not _matches(_DEVICE, grant["device_id"])
                or type(grant["enabled"]) is not bool or not isinstance(grant["packs"], list)
                or any(not _matches(_DIGEST, d) for d in grant["packs"])):
            raise PackError("invalid lease authorization entry")
        if (hmac.compare_digest(grant["token_sha256"], digest) and grant["enabled"] is True
                and grant["device_id"] == body["device_id"] and body["pack_digest"] in grant["packs"]):
            permission = True
    key_value = config["packs"].get(body["pack_digest"])
    if not permission or key_value is None:
        raise PackError("device or collection authorization denied")
    unb64(key_value, 32)
    timestamp = int(time.time()) if now is None else now
    entry = {"version": 1, **body, "issued_at": timestamp, "expires_at": timestamp + TTL, "key": key_value}
    sk = Ed25519PrivateKey.from_private_bytes(unb64(config["signing_key"], 32))
    return {"lease": entry, "signature": b64(sk.sign(_DOMAIN + canonical(entry)))}

def handler_for(config_path):
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *_):
            # Authorization secrets, device details and keys never go to access logs.
            pass

        def reply(self, status, payload):
            data = canonical(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            if self.path != "/v1/unlock":
                self.reply(404, {"error": "not found"})
                return
            bearer = self.headers.get("Authorization", "")
            try:
                n = int(self.headers.get("Content-Length", ""))
                if (not 0 < n <= MAX_BODY or self.headers.get("Transfer-Encoding") is not None
                        or self.headers.get_content_type() != "application/json" or not bearer.startswith("Bearer ")):
                    raise PackError("invalid request")
                body = parse(self.rfile.read(n))
            except (ValueError, OSError):
                self.reply(400, {"error": "invalid request"})
                return
            try:
                with Path(config_path).open("rb") as stream:
                    data = stream.read(MAX_CONFIG + 1)
                if len(data) > MAX_CONFIG:
                    raise PackError("invalid configuration")
                receipt = issue(parse(data), bearer[7:], body)
            except PackError:
                self.reply(403, {"error": "authorization denied"})
                return
            except OSError:
                self.reply(503, {"error": "authorization unavailable"})
                return
            self.reply(200, receipt)

    return Handler

def main():
    p = argparse.ArgumentParser(prog="skillhub-lease")
    p.add_argument("--config", required=True)
    p.add_argument("--port", type=int, default=8879)
    args = p.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler_for(args.config)) as server:
        print(f"SkillPod lease authority: 127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()

if __name__ == "__main__":
    main()
