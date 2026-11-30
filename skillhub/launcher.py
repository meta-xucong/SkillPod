"""Standalone Windows front door and per-session CLI and desktop project adapters."""
from __future__ import annotations

import argparse
import hmac
import hashlib
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import tempfile
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import desktop, device, mcp
from .core import CLIENTS, MAX_PACK, Pack, PackError, identifier, parse, unb64

UI = Path(__file__).with_name("web")
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/styles.css": ("styles.css", "text/css; charset=utf-8"),
         "/style.css": ("style.css", "text/css; charset=utf-8")}
CLIENT_NAMES = {"codex": "Codex", "claude": "Claude Code"}
DOC_TOKEN = "activation.token"


def _plain(path: Path, *, directory: bool = False):
    s = path.lstat()
    if (s.st_file_attributes & 0x400 if hasattr(s, "st_file_attributes") else False) or path.is_symlink():
        raise PackError("不接受符号链接或重解析点。")
    if not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)):
        raise PackError("文件类型不正确。")
    return s


def small(path: Path, size: int) -> bytes:
    _plain(path)
    with path.open("rb") as f:
        blob = f.read(size + 1)
    if len(blob) > size:
        raise PackError("配置文件大小超限。")
    return blob


def local_config() -> Path:
    home = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local" / "share")))
    path = home / "AgentSkillHub"
    _plain(path, directory=True)
    return path


def config(root: Path) -> tuple[Path, bytes, bytes, str, dict]:
    _plain(root, directory=True)
    hub = root / "skill-hub"
    _plain(hub, directory=True)
    _plain(hub / "packs", directory=True)
    trust = local_config()
    data = parse(small(trust / "trust.json", 16384))
    if not isinstance(data, dict) or set(data) - {"lease_url", "clients"} or not isinstance(data.get("lease_url"), str):
        raise PackError("技能库设置不完整。")
    clients = data.get("clients", {})
    if not isinstance(clients, dict) or set(clients) - CLIENTS or not all(
        isinstance(x, dict) and set(x) == {"path", "sha256"} and isinstance(x["path"], str)
        and isinstance(x["sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", x["sha256"])
        for x in clients.values()
    ):
        raise PackError("客户端设置不正确。")
    def key(name):
        return unb64(small(trust / name, 256).decode("ascii").strip(), 32)
    return hub, key("issuer.pub"), key("lease.pub"), data["lease_url"], clients


def packs(root: Path):
    hub, public_key, _, _, _ = config(root)
    budget = 256 * 1024 * 1024
    files = sorted((hub / "packs").glob("*.skillpack"))
    if len(files) > 64:
        raise PackError("集合数量超限。")
    out = {}
    for path in files:
        if _plain(path).st_size > min(budget, MAX_PACK):
            raise PackError("集合总大小超限。")
        budget -= path.stat().st_size
        pack = Pack.load(path, public_key)
        pid = pack.manifest["id"]
        if pid in out:
            raise PackError("同一技能库中发现重复的集合编号。")
        out[pid] = (path, pack.digest, pack.manifest)
    return out


def activation_token() -> str:
    path = local_config() / DOC_TOKEN
    try:
        token = small(path, 256).decode("ascii").strip()
        unb64(token, 32)
        return token
    except (OSError, PackError, UnicodeError):
        raise PackError("本机缺少有效激活凭据，请联系发行方。") from None


def demo_catalog():
    return [
        {"id":"video-editing","title":"视频制作","summary":"从口播文案、素材和配音，到节奏自然、字幕清晰的成片。","skills":[
            {"id":"product-video-pipeline","title":"短视频制作工作流","summary":"组织镜头、字幕和配音，保护确认过的画面与节奏。","clients":["codex","claude"]},
            {"id":"remotion","title":"Remotion 动效","summary":"设计产品镜头、字幕排版与逐帧动效。发行时按授权准备。","clients":["codex","claude"]},
            {"id":"hyperframes","title":"HyperFrames 剪辑","summary":"搭建 HTML 视频场景与合成时间线。","clients":["codex","claude"]}]},
        {"id":"office","title":"办公整理","summary":"把散落的会议内容，整理成清楚、可执行的待办。","skills":[
            {"id":"meeting-actions","title":"会议纪要助手","summary":"从记录提取结论、待办、负责人和日期。","clients":["codex","claude"]}]}
    ]


def packaged_command():
    if getattr(sys, "frozen", False):
        return sys.executable, []
    return sys.executable, [str(Path(__file__).with_name("entry.py"))]


def client_exe(client: str, root: Path, clients: dict) -> str:
    if client not in clients:
        raise PackError(f"尚未配置 {CLIENT_NAMES[client]}。请先完成随盘客户端设置。")
    entry = clients[client]
    value = Path(entry["path"])
    if not value.is_absolute():
        resolved = (root / value).resolve(strict=True)
        if not resolved.is_relative_to(root):
            raise PackError("随盘客户端配置指向盘外。")
    else:
        resolved = value.resolve(strict=True)
    if os.name == "nt" and resolved.suffix.lower() != ".exe":
        raise PackError("请使用原生客户端 EXE；不执行批处理脚本。")
    _plain(resolved)
    with resolved.open("rb") as binary:
        sha = hashlib.file_digest(binary, "sha256").hexdigest()
    if not hmac.compare_digest(sha, entry["sha256"]):
        raise PackError("客户端版本未通过完整性验证，请联系发行方更新配置。")
    return str(resolved)


def client_argv(client, exe, bridge, args, mcp_file, environment=None):
    environment = environment or {}
    if client == "codex":
        prefix = "mcp_servers.agent_skill_hub."
        return [exe, "-c", prefix + "command=" + json.dumps(bridge, ensure_ascii=False),
                *[arg for k, v in environment.items() for arg in ("-c", prefix + "env." + k + "=" + json.dumps(v, ensure_ascii=False))],
                "-c", prefix + "args=" + json.dumps(args, ensure_ascii=False)]
    if client == "claude":
        mcp_file.write_text(json.dumps({"mcpServers": {"agent_skill_hub": {
            "type": "stdio", "command": bridge, "args": args, "env": environment}}}, ensure_ascii=False), encoding="utf-8")
        return [exe, "--mcp-config", str(mcp_file)]
    raise PackError("不支持该客户端。")


def authorized_collection(root, pid, client, expected_digest):
    if client not in CLIENTS:
        raise PackError("不支持该客户端。")
    if os.name != "nt":
        raise PackError("真实会话需在 Windows 上启动。")
    selected = packs(root).get(pid)
    if selected is None or selected[1] != expected_digest:
        raise PackError("技能集合已更新，请刷新技能库后重试。")
    if not any(client in item["clients"] for item in selected[2]["skills"]):
        raise PackError("这个集合尚不支持所选客户端。")
    return device.inspect(root)


def authorized_bridge(root, pid, client, digest, probe, url, lease_pub):
    from .lease import unlock
    unlock(url, activation_token=activation_token(), device_id=probe.id, pack_digest=digest, public_key=lease_pub)
    if not probe.present():
        raise PackError("U 盘已拔出，请插回后重试。")
    bridge, prefix = packaged_command()
    args = prefix + ["bridge", "--root", str(root), "--collection", pid, "--digest", digest,
                     "--client", client, "--device", probe.id]
    env = {"LOCALAPPDATA": str(local_config().parent)}
    if getattr(sys, "frozen", False):
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return bridge, args, env


def prepare_desktop(root: Path, pid, client, workspace, expected_digest):
    if workspace:
        raise PackError("桌面交接使用独立项目目录，不写入现有项目。")
    probe = authorized_collection(root, pid, client, expected_digest)
    _, _, lease_pub, url, _ = config(root)
    bridge, args, env = authorized_bridge(root, pid, client, expected_digest, probe, url, lease_pub)
    # Do not make the credentials directory a parent of a trusted model workspace.
    project_root = local_config().parent / "SkillPodProjects"
    project_root.mkdir(exist_ok=True)
    _plain(project_root, directory=True)
    return desktop.write_project(project_root, client, bridge, args, env)


def start_client(root: Path, pid, client, workspace, expected_digest):
    probe = authorized_collection(root, pid, client, expected_digest)
    _, _, lease_pub, url, clients = config(root)
    try:
        cwd = (Path(workspace).expanduser() if workspace else Path.home() / "Documents").resolve(strict=True)
    except OSError:
        raise PackError("工作目录不存在，请选择你现有的文件夹。") from None
    if not cwd.is_dir():
        raise PackError("请选择现有的工作文件夹。")
    exe = client_exe(client, root, clients)
    bridge, args, bridge_env = authorized_bridge(root, pid, client, expected_digest, probe, url, lease_pub)
    tmp = tempfile.TemporaryDirectory(prefix="agent-skill-hub-")
    try:
        argv = client_argv(client, exe, bridge, args, Path(tmp.name) / "mcp.json",
                           bridge_env)
        env = {k: v for k, v in os.environ.items() if k not in {"AGENT_SKILL_HUB_TOKEN"}}
        if getattr(sys, "frozen", False):
            env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        child = subprocess.Popen(argv, cwd=cwd, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
    except BaseException:
        tmp.cleanup()
        raise

    def wait_client():
        child.wait()
        tmp.cleanup()
    threading.Thread(target=wait_client, daemon=True).start()
    return child


def bridge_session(root: Path, collection: str, digest: str, client: str, expected_device: str):
    from .lease import unlock
    _, pub, lease_pub, url, _ = config(root)
    probe = device.inspect(root)
    if not hmac.compare_digest(probe.id, expected_device):
        raise PackError("启动后 USB 设备发生变化。")
    path, current, _ = packs(root)[identifier(collection)]
    if not hmac.compare_digest(current, digest):
        raise PackError("集合版本变化，请重新开启会话。")
    pack = Pack.load(path, pub)
    if pack.digest != digest or not probe.present():
        raise PackError("集合或 U 盘不再匹配。")
    grant = unlock(url, activation_token=activation_token(), device_id=probe.id,
                   pack_digest=pack.digest, public_key=lease_pub)
    def still_present():
        nonlocal grant
        if not probe.present() or not path.is_file():
            grant = None
            return False
        if grant is None:
            return False
        try:
            grant.assert_valid()
        except PackError:
            previous, grant = grant, None
            if device.inspect(root).id != probe.id:
                return False
            renewed = unlock(url, activation_token=activation_token(), device_id=probe.id,
                             pack_digest=pack.digest, public_key=lease_pub)
            if not hmac.compare_digest(previous.key, renewed.key):
                return False
            grant = renewed
        return probe.present()
    mcp.serve(pack, pack.unlock(grant.key), client, guard=still_present)


class HubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root, demo, launcher=start_client, desktop_preparer=prepare_desktop):
        super().__init__(("127.0.0.1", 0), Handler)
        self.root, self.demo, self.launcher = root, demo, launcher
        self.desktop_preparer = desktop_preparer
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"
        self.token = secrets.token_urlsafe(32)
        self.launch_lock = threading.Lock()
        self.pending = set()
        self.active = {}

    def catalog(self):
        manifest = demo_catalog() if self.demo else [dict(x[2], revision=x[1]) for x in packs(self.root).values()]
        return {"collections": manifest, "mode": "demo" if self.demo else "usb"}


class Handler(BaseHTTPRequestHandler):
    server_version = "AgentSkillHub"
    sys_version = ""

    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(15)

    def reply(self, code, body, mime="application/json; charset=utf-8"):
        if isinstance(body, dict):
            body = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'self'; script-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def valid_host(self):
        if self.headers.get_all("Host") != [self.server.host]:
            self.reply(421, {"error":"无效的本机地址。"})
            return False
        return True

    def do_GET(self):
        if not self.valid_host():
            return
        if self.path == "/api/catalog":
            try:
                self.reply(200, self.server.catalog())
            except (OSError, UnicodeError, PackError):
                self.reply(409, {"error":"无法验证盘内技能库。请检查 U 盘、目录和发行方签名。"})
            return
        if self.path not in FILES:
            self.reply(404, {"error":"页面不存在。"})
            return
        filename, mime = FILES[self.path]
        path = UI / filename
        if not path.is_file():
            self.reply(404, {"error":"页面资源缺失。"})
            return
        payload = path.read_bytes()
        if self.path == "/":
            payload = payload.replace(b"{{HUB_CSRF}}", self.server.token.encode("ascii"))
        self.reply(200, payload, mime)

    def do_POST(self):
        if not self.valid_host():
            return
        if self.path not in {"/api/launch", "/api/desktop"}:
            self.reply(404, {"error":"操作不存在。"})
            return
        desktop_mode = self.path == "/api/desktop"
        csrf = self.headers.get("X-Hub-CSRF", "")
        if self.headers.get_all("Origin") != [self.server.origin] or not hmac.compare_digest(csrf.encode("iso-8859-1"), self.server.token.encode()):
            self.reply(403, {"status":"blocked","message":"页面会话失效，请从技能库重新打开。"})
            return
        try:
            if self.headers.get("Transfer-Encoding") is not None:
                raise PackError("不支持传输编码。")
            lens = self.headers.get_all("Content-Length") or []
            if len(lens) != 1 or not lens[0].isdigit():
                raise PackError("请求长度无效。")
            n = int(lens[0])
            if not 0 < n <= 8192 or self.headers.get_content_type() != "application/json":
                raise PackError("请求大小或类型无效。")
            data = parse(self.rfile.read(n))
            if not isinstance(data, dict) or set(data) != {"collection", "client", "workspace", "revision"}:
                raise PackError("选择项无效。")
            pid = identifier(data["collection"])
            client, workspace, digest = data["client"], data["workspace"], data["revision"]
            if not isinstance(digest, str) or (digest != "" if self.server.demo else not re.fullmatch(r"[0-9a-f]{64}", digest)):
                raise PackError("集合版本无效。")
            if not isinstance(client,str) or client not in CLIENTS or not isinstance(workspace,str) or "\x00" in workspace or len(workspace) > 2048 or (desktop_mode and workspace):
                raise PackError("客户端或工作目录无效。")
        except (OSError, ValueError):
            self.reply(400, {"status":"blocked","message":"请求无效，请重新选择。"})
            return
        if self.server.demo:
            if not any(x["id"] == pid and any(client in s["clients"] for s in x["skills"]) for x in demo_catalog()):
                self.reply(404, {"status":"blocked","message":"没有该集合或客户端。"})
                return
            self.reply(200, {"status":"preview","message": ("演示模式：没有创建桌面项目，也没有解锁技能。" if desktop_mode
                                                             else "演示模式：未打开客户端，也没有解锁技能。")})
            return
        token = (pid, client, desktop_mode)
        with self.server.launch_lock:
            current = self.server.active.get(token)
            if token in self.server.pending or (current is not None and current.poll() is None):
                self.reply(409, {"status":"blocked","message":"该客户端会话正在准备或已打开。"})
                return
            self.server.pending.add(token)
        try:
            if desktop_mode:
                project = self.server.desktop_preparer(self.server.root, pid, client, workspace, digest)
                where = "Codex Desktop" if client == "codex" else "Claude Desktop 的本地 Code 页"
                self.reply(200, {"status":"prepared", "project": str(project),
                                 "message": f"已准备项目。请在 {where} 中打开下方目录，并按客户端提示确认。"})
                return
            child = self.server.launcher(self.server.root, pid, client, workspace, digest)
            with self.server.launch_lock:
                self.server.active[token] = child
            self.reply(200, {"status":"opened","message":f"{CLIENT_NAMES[client]} 已启动。请在客户端确认 agent_skill_hub 已连接，再让它列出当前集合技能。"})
        except PackError as e:
            message = str(e)
            if not message or message.isascii():
                message = "技能未解锁。请确认联网、设备许可和客户端设置后重试。"
            self.reply(409, {"status":"blocked","message":message[:240]})
        except (OSError, UnicodeError, subprocess.SubprocessError):
            self.reply(409, {"status":"blocked","message":"客户端或本机激活凭据不可用，请检查安装和激活状态。"})
        finally:
            with self.server.launch_lock:
                self.server.pending.discard(token)


def app_root() -> Path:
    return (Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()).resolve()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="SkillPod")
    subs = parser.add_subparsers(dest="action")
    ui = subs.add_parser("ui")
    ui.add_argument("--root", type=Path, default=app_root())
    ui.add_argument("--demo", action="store_true")
    ui.add_argument("--no-browser", action="store_true")
    fingerprint = subs.add_parser("fingerprint")
    fingerprint.add_argument("root", type=Path)
    bridge = subs.add_parser("bridge")
    bridge.add_argument("--root", required=True, type=Path)
    bridge.add_argument("--collection", required=True)
    bridge.add_argument("--digest", required=True)
    bridge.add_argument("--client", choices=sorted(CLIENTS), required=True)
    bridge.add_argument("--device", required=True)
    args = parser.parse_args(argv)
    try:
        if args.action == "fingerprint":
            print(device.inspect(args.root.resolve(strict=True)).id)
        elif args.action == "bridge":
            bridge_session(args.root.resolve(strict=True), args.collection, args.digest, args.client, args.device)
        else:
            with HubServer(getattr(args, "root", app_root()).resolve(), getattr(args, "demo", False)) as server:
                print(server.origin, flush=True)
                if not getattr(args, "no_browser", False):
                    webbrowser.open(server.origin)
                server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except (OSError, PackError, KeyError, UnicodeError):
        print("SkillPod 无法打开：请检查 U 盘、激活状态与合集签名。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
