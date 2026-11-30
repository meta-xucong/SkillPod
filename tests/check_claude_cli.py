"""Probe actual Claude Code MCP stdio without model access or personal configuration."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from skillhub.launcher import client_argv


def check(claude):
    with tempfile.TemporaryDirectory(prefix="skillhub-claude-") as run:
        wd = Path(run)
        config = wd / "isolated"
        config.mkdir()
        mcp_file = wd / "mcp.json"
        argv = client_argv("claude", claude, sys.executable,
                           [str(Path(__file__).with_name("check_codex_cli.py")), "--bridge"], mcp_file)
        assert argv[1:] == ["--mcp-config", str(mcp_file)]
        entry = json.loads(mcp_file.read_text(encoding="utf-8"))["mcpServers"]["agent_skill_hub"]
        env = {k:v for k,v in os.environ.items() if k in ("PATH","LANG","SYSTEMROOT","WINDIR","COMSPEC","PATHEXT")}
        env.update(HOME=str(wd), USERPROFILE=str(wd), CLAUDE_CONFIG_DIR=str(config),
                   DISABLE_TELEMETRY="1", DISABLE_AUTOUPDATER="1", DISABLE_ERROR_REPORTING="1",
                   CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
        def run_cmd(*options):
            result=subprocess.run([claude,*options],cwd=wd,env=env,text=True,capture_output=True,timeout=30)
            if result.returncode:
                raise RuntimeError(result.stderr or result.stdout)
            return result.stdout
        help_text=run_cmd("--help")
        assert "--mcp-config" in help_text
        run_cmd("mcp","add-json","--scope","user","agent_skill_hub",json.dumps(entry))
        status=run_cmd("mcp","get","agent_skill_hub")
        assert "Connected" in status, status
        print("Actual Claude Code connected to the generated Skill Hub MCP server in an isolated profile.")
        print("Interactive --mcp-config is calibrated against CLI help, not claimed as a desktop login test.")


if __name__ == "__main__":
    check(sys.argv[1])
