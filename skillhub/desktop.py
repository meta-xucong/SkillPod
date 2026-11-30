"""Build project-scoped desktop handoffs without touching a client profile."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from .core import PackError


def write_project(parent: Path, client: str, command: str, args: list[str],
                  environment: dict[str, str]) -> Path:
    if client not in {"codex", "claude"}:
        raise PackError("不支持该桌面客户端。")

    # Both JSON and TOML accept these double-quoted, UTF-8 scalar strings.
    def quote(value: str) -> str:
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")

    target = Path(tempfile.mkdtemp(prefix="desktop-", dir=parent))
    try:
        if client == "codex":
            folder = target / ".codex"
            folder.mkdir()
            content = ("[mcp_servers.agent_skill_hub]\n"
                       f"command = {quote(command)}\n"
                       "args = [" + ", ".join(quote(arg) for arg in args) + "]\n"
                       "[mcp_servers.agent_skill_hub.env]\n" +
                       "".join(f"{quote(key)} = {quote(value)}\n" for key, value in environment.items()))
            (folder / "config.toml").write_text(content, encoding="utf-8", newline="\n")
        else:
            config = {"mcpServers": {"agent_skill_hub": {
                "type": "stdio", "command": command, "args": args, "env": environment}}}
            (target / ".mcp.json").write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n",
                                              encoding="utf-8", newline="\n")
        return target
    except BaseException:
        shutil.rmtree(target, ignore_errors=True)
        raise
