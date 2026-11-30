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

from . import commercial, desktop, device, mcp
from .core import CLIENTS, LOCAL_COMMERCIAL, MAX_PACK, Pack, PackError, identifier, parse, unb64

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


def read_public_key(name: str) -> bytes:
    return unb64(small(local_config() / name, 256).decode("ascii").strip(), 32)


def config():
    try:
        data = parse(small(local_config() / "trust.json", 16384))
        if not isinstance(data, dict) or set(data) - {"lease_url", "clients"} or not isinstance(data.get("lease_url"), str):
            raise PackError("invalid local setup")
        return read_public_key("lease.pub"), data["lease_url"], data.get("clients", {})
    except (OSError, PackError, UnicodeError):
        raise PackError("本机尚未完成 SkillPod 授权设置。请用发行方提供的安装器或可信配置完成设置，再重试。") from None


def scan_packs(root: Path, wanted: str | None = None):
    """Return verified metadata and, for one requested ID, its already verified pack."""
    folder = root / "skill-hub" / "packs"
    try:
        _plain(root, directory=True)
    except (OSError, PackError):
        raise PackError("找不到原 U 盘。请插回原盘；如果盘符变了，请从原盘重新打开 SkillPod。") from None
    try:
        for directory in (folder.parent, folder):
            _plain(directory, directory=True)
    except (OSError, PackError):
        raise PackError("当前盘缺少可读取的技能包目录。请从原发行盘启动，或向发行方补领预装包。") from None
    try:
        public_key = read_public_key("issuer.pub")
    except FileNotFoundError:
        raise PackError("此电脑尚未设置 SkillPod。请先运行发行方提供的安装器或按交付说明完成本机设置，再重试。") from None
    except (OSError, PackError, UnicodeError):
        raise PackError("本机发行方公钥不可用。请联系发行方恢复可信配置，不要使用陌生包附带的公钥。") from None
    budget = 256 * 1024 * 1024
    files = sorted(folder.glob("*.skillpack"))
    if len(files) > 64:
        raise PackError("盘内技能包超过 64 个。请联系发行方整理目录后重试。")
    entries, conflicts = {}, set()
    invalid = 0
    selected = None
    for path in files:
        try:
            size = _plain(path).st_size
        except (OSError, PackError):
            invalid += 1
            continue
        if size > MAX_PACK:
            invalid += 1
            continue
        if size > budget:
            raise PackError("盘内技能包总大小超限。请联系发行方整理目录后重试。")
        budget -= size
        try:
            pack = Pack.load(path, public_key)
        except (OSError, PackError, UnicodeError):
            invalid += 1
            continue
        manifest = pack.manifest
        if manifest.get("protection") == LOCAL_COMMERCIAL:
            continue  # Dedicated offline directory/entry point; never use the legacy MCP lane.
        pid = manifest["id"]
        if pid in conflicts:
            continue
        if pid in entries:
            del entries[pid]
            conflicts.add(pid)
            if pid == wanted:
                selected = None
            continue
        entries[pid] = dict(manifest, revision=pack.digest)
        if pid == wanted:
            selected = path, pack
    return entries, conflicts, invalid, selected


def selected_pack(root, pid, digest):
    pid = identifier(pid)
    _, conflicts, _, selected = scan_packs(root, pid)
    if pid in conflicts:
        raise PackError("此技能包有多个版本同时在盘内。请联系发行方保留一个有效版本，再重试。")
    if selected and selected[1].digest == digest:
        return selected
    raise PackError("技能集合已更新或移除。请刷新技能库后重新选择；旧桌面项目需要重新准备。")


def activation_token() -> str:
    try:
        path = local_config() / DOC_TOKEN
        token = small(path, 256).decode("ascii").strip()
        unb64(token, 32)
        return token
    except (OSError, PackError, UnicodeError):
        raise PackError("本机缺少有效激活凭据。请用发行方发给你的凭据完成激活，再重试。") from None


def demo_catalog():
    return [
        {"id":"video-editing","title":"视频编导与剪辑","summary":"从口播文案、素材和配音，到节奏自然、字幕清晰的成片。",
         "version":"1.0.0","cases":[
             {"title":"产品介绍短片","scenario":"已有口播稿、商品图片和旁白，想做一条带字幕的竖屏片。",
              "result":"保留已确认的配音和字幕，输出有片头、产品镜头和卖点段落的审阅视频。"},
             {"title":"重剪节奏和画面","scenario":"已有初剪，但产品一闪而过，字幕来不及看。",
              "result":"重新分配镜头停留时间，核对字幕同步，再导出对比版。"}],"skills":[
            {"id":"product-video-pipeline","title":"短视频制作工作流","summary":"组织镜头、字幕和配音，保护确认过的画面与节奏。","clients":["codex","claude"]},
            {"id":"remotion","title":"Remotion 动效","summary":"设计产品镜头、字幕排版与逐帧动效。发行时按授权准备。","clients":["codex","claude"]},
            {"id":"hyperframes","title":"HyperFrames 剪辑","summary":"搭建 HTML 视频场景与合成时间线。","clients":["codex","claude"]}]},
        {"id":"office","title":"办公整理","summary":"把散落的会议内容，整理成清楚、可执行的待办。",
         "version":"1.0.0","cases":[{"title":"把会议摘记变成行动清单","scenario":"给出一份原始会议记录。",
           "result":"输出已确认决定、待办与待确认项；不自行分派工作。"}],"skills":[
            {"id":"meeting-actions","title":"会议纪要助手","summary":"从记录提取结论、待办、负责人和日期。","clients":["codex","claude"]}]}
    ]


def packaged_command():
    if getattr(sys, "frozen", False):
        return sys.executable, []
    return sys.executable, [str(Path(__file__).with_name("entry.py"))]


def client_exe(client: str, root: Path, clients: dict) -> str:
    if not isinstance(clients, dict):
        raise PackError("客户端设置不正确。")
    entry = clients.get(client)
    if entry is None:
        raise PackError(f"尚未配置 {CLIENT_NAMES[client]}。请先完成随盘客户端设置。")
    if (not isinstance(entry, dict) or set(entry) != {"path", "sha256"}
            or not isinstance(entry["path"], str) or not isinstance(entry["sha256"], str)
            or not re.fullmatch(r"[0-9a-f]{64}", entry["sha256"])):
        raise PackError("客户端设置不正确。")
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
    _, pack = selected_pack(root, pid, expected_digest)
    if not any(client in item["clients"] for item in pack.manifest["skills"]):
        raise PackError("这个集合尚不支持所选客户端。")
    return device.inspect(root)


def request_unlock(probe, digest, url, lease_pub):
    from .lease import LeaseDenied, LeaseUnavailable, unlock
    token = activation_token()
    try:
        return unlock(url, activation_token=token, device_id=probe.id, pack_digest=digest, public_key=lease_pub)
    except LeaseDenied:
        raise PackError("当前激活凭据未获这只 U 盘或此版本技能包的许可。请联系发行方核对授权。") from None
    except LeaseUnavailable:
        raise PackError("暂时连不上授权服务。请检查网络后重试；若仍失败，请联系发行方。") from None
    except PackError:
        raise PackError("授权响应未通过验证。请校对本机时间，或联系发行方检查授权设置。") from None


def authorized_bridge(root, pid, client, digest, probe, url, lease_pub):
    request_unlock(probe, digest, url, lease_pub)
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
    lease_pub, url, _ = config()
    bridge, args, env = authorized_bridge(root, pid, client, expected_digest, probe, url, lease_pub)
    # Do not make the credentials directory a parent of a trusted model workspace.
    project_root = local_config().parent / "SkillPodProjects"
    project_root.mkdir(exist_ok=True)
    _plain(project_root, directory=True)
    return desktop.write_project(project_root, client, bridge, args, env)


def start_client(root: Path, pid, client, workspace, expected_digest):
    probe = authorized_collection(root, pid, client, expected_digest)
    lease_pub, url, clients = config()
    try:
        default = Path.home() / "Documents"
        chosen = Path(workspace).expanduser() if workspace else default if default.is_dir() else Path.home()
        cwd = chosen.resolve(strict=True)
    except OSError:
        raise PackError("工作目录不存在，请选择你现有的文件夹。") from None
    if not cwd.is_dir():
        raise PackError("请选择现有的工作文件夹。")
    try:
        exe = client_exe(client, root, clients)
    except OSError:
        raise PackError(f"找不到或无法读取 {CLIENT_NAMES[client]}。请用发行方提供的安装器检查客户端，再重试。") from None
    bridge, args, bridge_env = authorized_bridge(root, pid, client, expected_digest, probe, url, lease_pub)
    tmp = tempfile.TemporaryDirectory(prefix="agent-skill-hub-")
    try:
        argv = client_argv(client, exe, bridge, args, Path(tmp.name) / "mcp.json",
                           bridge_env)
        env = dict(os.environ, **bridge_env)
        env.pop("AGENT_SKILL_HUB_TOKEN", None)
        child = subprocess.Popen(argv, cwd=cwd, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
        try:
            child.wait(timeout=0.7)
        except subprocess.TimeoutExpired:
            pass
        else:
            raise PackError(f"{CLIENT_NAMES[client]} 启动后立即退出。请先单独打开该客户端确认安装和登录，再重试。")
    except BaseException:
        tmp.cleanup()
        raise

    def wait_client():
        child.wait()
        tmp.cleanup()
    threading.Thread(target=wait_client, daemon=True).start()
    return child


def bridge_session(root: Path, collection: str, digest: str, client: str, expected_device: str):
    probe = device.inspect(root)
    if probe.id != expected_device:
        raise PackError("启动后 USB 设备发生变化。")
    path, pack = selected_pack(root, collection, digest)
    lease_pub, url, _ = config()

    def request_lease():
        return request_unlock(probe, pack.digest, url, lease_pub)

    grant = request_lease()

    def attached():
        return probe.present() and path.is_file()

    if not attached():
        raise PackError("授权期间 U 盘或技能集合已移除。")

    def still_present():
        nonlocal grant
        if not attached():
            return False
        try:
            grant.assert_valid()
            return True
        except PackError:
            if device.inspect(root).id != probe.id:
                return False
            renewed = request_lease()
            if not hmac.compare_digest(grant.key, renewed.key) or not attached():
                return False
            grant = renewed
            return True
    mcp.serve(pack, pack.unlock(grant.key), client, guard=still_present)


class HubServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, root, demo, launcher=start_client, desktop_preparer=prepare_desktop,
                 commercial_launcher=commercial.start_in_console, commercial_client=None):
        super().__init__(("127.0.0.1", 0), Handler)
        self.root, self.demo, self.launcher = root, demo, launcher
        self.desktop_preparer = desktop_preparer
        self.commercial_launcher = commercial_launcher
        self.commercial_client = commercial_client or {}
        self.host = f"127.0.0.1:{self.server_port}"
        self.origin = f"http://{self.host}"
        self.token = secrets.token_urlsafe(32)
        self.launch_lock = threading.Lock()
        self.pending = set()
        self.active = {}

    def catalog(self):
        if self.demo:
            return {"collections": demo_catalog(), "mode": "demo"}
        groups, ignored, commercial_error = {}, 0, ""
        has_commercial_layout = (self.root / "skillpod" / "packs").exists()
        try:
            groups, ignored = self.commercial_catalog()
        except (PackError, OSError) as error:
            commercial_error = str(error) if isinstance(error, PackError) else "无法读取商业技能包目录。"
        entries, legacy_notice = {}, ""
        try:
            if (self.root / "skill-hub").exists() or not has_commercial_layout:
                entries, conflicts, invalid, _ = scan_packs(self.root)
                legacy_notice = pack_warning(conflicts, invalid)
        except PackError as error:
            if not has_commercial_layout:
                raise
            legacy_notice = str(error)
        if not entries and not groups and commercial_error:
            raise PackError(commercial_error)
        warning = " ".join(filter(None, (legacy_notice, commercial_error, commercial_warning(ignored))))
        rows = [dict(versions[0], available_versions=len(versions)) for versions in groups.values()]
        return {"collections": list(entries.values()) + rows, "mode": "usb", "warning": warning}

    def commercial_catalog(self):
        root = self.root
        if not (root / "skillpod" / "packs").exists():
            return {}, 0
        issuer, wrap = commercial.distribution_trust()
        return commercial.catalog(root, issuer, wrap, observe=device.inspect_commercial,
                                  read_grant=lambda path: small(path, 8192))

    def detail(self, pid):
        if self.demo:
            return next((entry for entry in demo_catalog() if entry["id"] == pid), None), ""
        entries, conflicts, invalid, _ = scan_packs(self.root)
        if pid in conflicts:
            raise PackError("此技能包有多个版本同时在盘内。请联系发行方保留一个有效版本，再重试。")
        return entries.get(pid), pack_warning(conflicts, invalid)


def commercial_warning(ignored):
    return f"已跳过 {ignored} 个未授权或损坏的商业包版本。" if ignored else ""


def pack_warning(conflicts, invalid):
    reasons = []
    if invalid:
        reasons.append(f"{invalid} 个文件未通过验证")
    if conflicts:
        reasons.append(f"{len(conflicts)} 个技能包存在版本冲突")
    return ("已跳过" + "、".join(reasons) + "。其他正常技能包可继续使用；请联系发行方恢复异常包。") if reasons else ""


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
        detail_page = self.path.startswith("/packs/")
        detail_api = self.path.startswith("/api/catalog/")
        commercial_page = self.path.startswith("/packs/commercial/")
        commercial_api = self.path.startswith("/api/catalog/commercial/")
        if detail_page or detail_api:
            try:
                pid = identifier(self.path.rsplit("/", 1)[1])
                if self.path.count("/") != (3 if detail_api else 2) + int(commercial_api or commercial_page):
                    raise PackError("invalid route")
            except PackError:
                self.reply(404, {"error":"没有这个技能包。"})
                return
        if self.path == "/api/catalog" or detail_api:
            try:
                if not detail_api:
                    self.reply(200, self.server.catalog())
                elif commercial_api:
                    groups, ignored = self.server.commercial_catalog() if not self.server.demo else ({}, 0)
                    versions = groups.get(pid, [])
                    if not versions:
                        self.reply(404, {"error":"这只盘没有此技能包的有效授权。"})
                    else:
                        self.reply(200, {"collection": versions[0], "versions": versions, "mode": "usb",
                                         "warning": commercial_warning(ignored)})
                else:
                    item, warning = self.server.detail(pid)
                    if item is None:
                        self.reply(409 if warning else 404, {"error":"当前目录中没有这个可用的技能包。" + warning})
                    else:
                        self.reply(200, {"collection": item, "mode": "demo" if self.server.demo else "usb", "warning": warning})
            except PackError as e:
                self.reply(409, {"error": str(e)})
            except (OSError, UnicodeError):
                self.reply(409, {"error":"无法验证盘内技能库。请检查 U 盘、目录和发行方签名。"})
            return
        target = "/" if detail_page else self.path
        if target not in FILES:
            self.reply(404, {"error":"页面不存在。"})
            return
        filename, mime = FILES[target]
        path = UI / filename
        if not path.is_file():
            self.reply(404, {"error":"页面资源缺失。"})
            return
        payload = path.read_bytes()
        if target == "/":
            payload = payload.replace(b"{{HUB_CSRF}}", self.server.token.encode("ascii"))
        self.reply(200, payload, mime)

    def do_POST(self):
        if not self.valid_host():
            return
        if self.path not in {"/api/launch", "/api/desktop", "/api/commercial/launch"}:
            self.reply(404, {"error":"操作不存在。"})
            return
        desktop_mode = self.path == "/api/desktop"
        offline = self.path == "/api/commercial/launch"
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
            fields = {"collection", "client", "workspace", "revision"} | ({"version"} if offline else set())
            if not isinstance(data, dict) or set(data) != fields:
                raise PackError("选择项无效。")
            pid = identifier(data["collection"])
            if offline and (self.server.demo or data["client"] != "codex"):
                raise PackError("商业离线包只支持正式发行版的 Codex CLI。")
            version = commercial._version(data["version"]) if offline else None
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
        token = ("commercial",) if offline else (pid, client, desktop_mode)
        with self.server.launch_lock:
            current = self.server.active.get(token)
            busy = token in self.server.pending or (current is not None and current.poll() is None)
            if not busy:
                self.server.pending.add(token)
        if busy:
            self.reply(409, {"status":"blocked","message":"该客户端会话正在准备或已打开。"})
            return
        try:
            status = 200
            if desktop_mode:
                project = self.server.desktop_preparer(self.server.root, pid, client, workspace, digest)
                where = "Codex Desktop" if client == "codex" else "Claude Desktop 的本地 Code 页"
                payload = {"status":"prepared", "project": str(project),
                           "message": f"已准备项目。请在 {where} 中打开下方目录，并按客户端提示确认。"}
            else:
                child = (self.server.commercial_launcher(self.server.root, pid, version, workspace, digest,
                                                         **self.server.commercial_client) if offline else
                         self.server.launcher(self.server.root, pid, client, workspace, digest))
                if child.poll() is not None:
                    raise PackError(f"{CLIENT_NAMES[client]} 启动后立即退出。请先单独打开该客户端检查，再重试。")
                with self.server.launch_lock:
                    self.server.active[token] = child
                payload = {"status":"process_started","message": (
                    "已打开 Codex 命令行，并确认此版本的技能可发现。请在新窗口开始任务；退出后会清理临时技能。"
                    if offline else
                    f"已启动 {CLIENT_NAMES[client]} 进程，尚未确认技能连接。请在新会话中确认 agent_skill_hub，然后使用下方指令。")}
        except PackError as e:
            message = str(e)
            if not message or message.isascii():
                message = ("商业包未开启。请核对当前 U 盘、购买版本和 Codex 设置。" if offline else
                           "技能未解锁。请确认联网、设备许可和客户端设置后重试。")
            status, payload = 409, {"status":"blocked","message":message[:240]}
        except (OSError, UnicodeError, subprocess.SubprocessError):
            status, payload = 409, {"status":"blocked","message":"客户端或本机激活凭据不可用，请检查安装和激活状态。"}
        finally:
            with self.server.launch_lock:
                self.server.pending.discard(token)
        # A browser can retry as soon as it reads the receipt, even before this handler returns.
        self.reply(status, payload)


def app_root() -> Path:
    return (Path(sys.executable).parent if getattr(sys, "frozen", False) else Path.cwd()).resolve()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="SkillPod")
    subs = parser.add_subparsers(dest="action")
    ui = subs.add_parser("ui")
    ui.add_argument("--root", type=Path)
    ui.add_argument("--codex", type=Path)
    ui.add_argument("--codex-home", type=Path)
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
    commercial.add_parser(subs)
    args = parser.parse_args(argv)
    try:
        if args.action == "commercial":
            return commercial.main(args, app_root())
        if args.action == "fingerprint":
            print(device.inspect(args.root.resolve(strict=True)).id)
        elif args.action == "bridge":
            bridge_session(args.root.resolve(strict=True), args.collection, args.digest, args.client, args.device)
        else:
            root = getattr(args, "root", None) or app_root()
            if getattr(args, "root", None) is None and root.name.casefold() == "skillpod" and os.name == "nt":
                root = Path(root.anchor)
            client = {"codex": getattr(args, "codex", None), "codex_home": getattr(args, "codex_home", None)}
            with HubServer(root.resolve(), getattr(args, "demo", False), commercial_client=client) as server:
                print(server.origin, flush=True)
                if not getattr(args, "no_browser", False):
                    webbrowser.open(server.origin)
                server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except PackError as e:
        message = str(e)
        if message and not message.isascii():
            print(message[:240], file=sys.stderr)
            return 1
        print("SkillPod 无法打开：请检查 U 盘、激活状态与合集签名。", file=sys.stderr)
        return 1
    except (OSError, KeyError, UnicodeError):
        print("SkillPod 无法打开：请检查 U 盘、激活状态与合集签名。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
