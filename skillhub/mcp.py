"""Collection-scoped Model Context Protocol server over stdio."""
from __future__ import annotations

import sys
import unicodedata

from .core import CLIENTS, PackError, b64, canonical, parse

MAX_REQUEST = 256 * 1024
MAX_READ = 64 * 1024
VERSIONS = {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"}
CURRENT = "2025-11-25"
TOOLS = [
    {"name": "list_skills", "description": "List the selected collection's skills for this client.",
     "inputSchema": {"type": "object", "additionalProperties": False}},
    {"name": "list_skill_resources", "description": "List the packaged files for a selected skill.",
     "inputSchema": {"type": "object", "properties": {"skill_id": {"type": "string"}},
                     "required": ["skill_id"], "additionalProperties": False}},
    {"name": "read_skill_resource", "description": "Read a packaged skill resource without extracting it. Start with SKILL.md. Continue when next_offset is not null.",
     "inputSchema": {"type": "object", "properties": {"skill_id": {"type": "string"}, "path": {"type": "string"},
                                                      "offset": {"type": "integer", "minimum": 0}},
                     "required": ["skill_id", "path"], "additionalProperties": False}},
]

class RPCError(Exception):
    def __init__(self, code, message):
        self.code, self.message = code, message

def _tool_text(data, error=False):
    return {"content": [{"type": "text", "text": canonical(data).decode("utf-8")}], "isError": error}

class Bridge:
    def __init__(self, pack, vault, client, guard):
        if client not in CLIENTS or pack.digest != vault.digest or not callable(guard):
            raise PackError("invalid bridge context")
        self.skills = {s["id"]: s for s in pack.manifest["skills"] if client in s["clients"]}
        self.vault = vault
        self.guard = guard
        self.initialized = False
        self.negotiated = False

    def assert_access(self):
        try:
            value = self.guard()
        except (PackError, OSError):
            value = False
        if value is not True:
            # Permanently lock this process after an authorization failure; reopening creates a new lease.
            self.vault = None
            raise PackError("collection session is no longer authorized")

    def call(self, params):
        if self.vault is None:
            raise PackError("collection session is closed")
        self.assert_access()
        if set(params) - {"name", "arguments", "_meta"}:
            raise PackError("invalid tool parameters")
        name, args = params.get("name"), params.get("arguments", {})
        if not isinstance(args, dict):
            raise PackError("invalid arguments")
        if name == "list_skills" and not args:
            return _tool_text(list(self.skills.values()))
        sid = args.get("skill_id")
        if not isinstance(sid, str) or sid not in self.skills:
            raise PackError("skill unavailable for this client")
        if name == "list_skill_resources" and set(args) == {"skill_id"}:
            return _tool_text(self.vault.paths(sid))
        if name == "read_skill_resource" and {"skill_id", "path"} <= set(args) <= {"skill_id", "path", "offset"}:
            data = self.vault.read(sid, args["path"])
            offset = args.get("offset", 0)
            if type(offset) is not int or not 0 <= offset <= len(data):
                raise PackError("invalid offset")
            end = min(offset + MAX_READ, len(data))
            # Preserve well-formed UTF-8 when a chunk boundary falls inside a code point.
            while end < len(data) and end > offset and data[end] & 0xC0 == 0x80:
                end -= 1
            if end == offset and end < len(data):
                end = min(offset + MAX_READ, len(data))
            chunk = data[offset:end]
            try:
                content, encoding = chunk.decode("utf-8"), "utf-8"
            except UnicodeDecodeError:
                content, encoding = b64(chunk), "base64"
            return _tool_text({"offset": offset, "next_offset": end if end < len(data) else None,
                               "encoding": encoding, "data": content})
        raise PackError("unknown tool or invalid arguments")

    def dispatch(self, method, params, request):
        if method == "initialize":
            if not request or self.negotiated:
                raise RPCError(-32600, "Invalid initialize request")
            requested = params.get("protocolVersion")
            if not isinstance(requested, str):
                raise RPCError(-32602, "Invalid protocol version")
            self.negotiated = True
            return {"protocolVersion": requested if requested in VERSIONS else CURRENT,
                    "capabilities": {"tools": {}}, "serverInfo": {"name": "agent-skill-hub", "version": "0.1.0"},
                    "instructions": "Use list_skills and read_skill_resource to activate protected skills in this collection."}
        if method == "ping":
            return {}
        if method == "notifications/initialized":
            if self.negotiated and not request:
                self.initialized = True
            return None
        if not request:
            return None
        if not self.initialized:
            raise RPCError(-32002, "Server not initialized")
        if method == "tools/list":
            return {"tools": TOOLS}
        if method == "tools/call":
            try:
                return self.call(params)
            except PackError as e:
                return _tool_text({"error": str(e)}, True)
        raise RPCError(-32601, "Method not found")

    def process(self, raw):
        response = {"jsonrpc": "2.0", "id": None}
        is_notification = False
        try:
            try:
                msg = parse(raw)
            except PackError:
                raise RPCError(-32700, "Parse error") from None
            if (not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0"
                    or not isinstance(msg.get("method"), str)):
                raise RPCError(-32600, "Invalid request")
            if "id" in msg:
                if (type(msg["id"]) not in (int, str) or (isinstance(msg["id"], str)
                        and any(unicodedata.category(c) == "Cs" for c in msg["id"]))):
                    raise RPCError(-32600, "Invalid request identifier")
                response["id"] = msg["id"]
            else:
                is_notification = True
            params = msg.get("params", {})
            if not isinstance(params, dict):
                raise RPCError(-32602, "Invalid parameters")
            response["result"] = self.dispatch(msg["method"], params, not is_notification)
        except RPCError as e:
            response["error"] = {"code": e.code, "message": e.message}
        return None if is_notification else response

def serve(pack, vault, client, guard, source=None, sink=None):
    server = Bridge(pack, vault, client, guard)
    del vault
    source = sys.stdin.buffer if source is None else source
    sink = sys.stdout.buffer if sink is None else sink
    while True:
        line = source.readline(MAX_REQUEST + 1)
        if not line:
            break
        if len(line) > MAX_REQUEST:
            # Avoid synchronizing on fragments of an oversized request.
            break
        if not line.strip():
            continue
        response = server.process(line)
        if response is not None:
            sink.write(canonical(response) + b"\n")
            sink.flush()
