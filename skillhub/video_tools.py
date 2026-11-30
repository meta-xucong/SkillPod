"""Curated per-user Windows video runtime for the signed video SKU."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from .core import PackError

BUNDLE = Path(__file__).with_name("video_runtime")
NODE_FOLDER = "node-v22.22.2-win-x64"
NODE = (f"https://nodejs.org/dist/v22.22.2/{NODE_FOLDER}.zip",
        "7c93e9d92bf68c07182b471aa187e35ee6cd08ef0f24ab060dfff605fcc1c57c")
PYTHON = ("https://www.python.org/ftp/python/3.13.12/python-3.13.12-embed-amd64.zip",
          "76f238f606250c87c6beac75dccd35ee99070a13490555936abb6cb64ecce3d0")
FFMPEG_FOLDER = "ffmpeg-9.1-essentials_build"
FFMPEG = ("https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
          "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd")
RUNTIME_FOLDER = "video-runtime-v1"
CHROME_FOLDER = "chrome-headless-shell-win64"
BROWSER = ("https://storage.googleapis.com/chrome-for-testing-public/158.0.8127.88/win64/"
           "chrome-headless-shell-win64.zip",
           "e935ea2d4633495b5e9ab7bc66bcd982806329c0ee9ecbafc1ac9596a3b34cdb")


def invoke(args, *, cwd, env, timeout=45):
    try:
        result = subprocess.run([str(a) for a in args], cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", timeout=timeout,
                                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except (OSError, subprocess.SubprocessError) as error:
        raise PackError(f"视频环境准备失败：{Path(args[0]).name} 无法完成。{type(error).__name__}") from None
    if result.returncode:
        tail = (result.stderr.strip() or result.stdout.strip())[-330:]
        raise PackError(f"视频环境准备失败：{Path(args[0]).name} 返回 {result.returncode}。{tail}")
    return result.stdout.strip()


def fetch_archive(spec, temporary, destination, *, max_mib=100):
    url, digest = spec
    try:
        with urllib.request.urlopen(url, timeout=35) as net, temporary.open("xb") as output:
            limit = max_mib * 1024 * 1024
            sha = hashlib.sha256()
            while data := net.read(128 * 1024):
                limit -= len(data)
                if limit < 0:
                    raise PackError("视频运行时下载大小不符合预期。")
                output.write(data)
                sha.update(data)
        if sha.hexdigest() != digest:
            raise PackError("视频运行时下载校验失败，未解压执行。")
        with zipfile.ZipFile(temporary) as archive:
            archive.extractall(destination)  # Bytes already matched the frozen official distribution.
    except (OSError, zipfile.BadZipFile):
        raise PackError("未能下载或解压视频运行时；请检查网络与磁盘后重试。") from None


def bin_path(root, exe):
    return root / FFMPEG_FOLDER / "bin" / exe


def environment(root, browser):
    env = dict(os.environ)
    env.update(SKILLPOD_VIDEO_RUNTIME=str(root), SKILLPOD_VIDEO_BROWSER=str(browser),
               HYPERFRAMES_BROWSER_PATH=str(browser), PRODUCER_HEADLESS_SHELL_PATH=str(browser),
               HYPERFRAMES_SKIP_SKILLS="1", HYPERFRAMES_NO_UPDATE_CHECK="1",
               HYPERFRAMES_STANDALONE_CLI_VERSION="0.9.106",
               NODE_PATH=str(root / "node_modules"), DO_NOT_TRACK="1", HYPERFRAMES_NO_TELEMETRY="1")
    ffmpeg = bin_path(root, "ffmpeg.exe")
    # Put this session's binaries first, leaving the user's global PATH untouched.
    dirs = (root / NODE_FOLDER, root / "python", root / "node_modules/.bin", ffmpeg.parent)
    env["PATH"] = os.pathsep.join([*(str(d) for d in dirs), env.get("PATH", "")])
    return env


def required_files(root):
    return [root / NODE_FOLDER / "node.exe", root / "python/python.exe",
            root / "node_modules/.bin/remotion.cmd", root / "node_modules/.bin/hyperframes.cmd",
            bin_path(root, "ffmpeg.exe"), bin_path(root, "ffprobe.exe")]


def local_cli(root, name, *, node=None):
    package = root / "node_modules" / name
    bins = json.loads((package / "package.json").read_text(encoding="utf-8"))["bin"]
    script = bins if isinstance(bins, str) else bins[name.split("/")[-1] if name != "@remotion/cli" else "remotion"]
    return node or root / NODE_FOLDER / "node.exe", package / script


def render_trial(root, browser, env, *, node=None, ffprobe=None, keep_outputs=None):
    # The sample is local and has no account, credentials, external media or remote API calls.
    node = node or root / NODE_FOLDER / "node.exe"
    ffprobe = ffprobe or bin_path(root, "ffprobe.exe")
    with tempfile.TemporaryDirectory(prefix="first-export-", dir=root) as temp:
        trial = Path(temp)
        shutil.copyfile(BUNDLE / "remotion.jsx", trial / "remotion.jsx")
        comp = trial / "hyperframes"
        comp.mkdir()
        shutil.copyfile(BUNDLE / "index.html", comp / "index.html")
        shutil.copyfile(root / "node_modules/gsap/dist/gsap.min.js", comp / "gsap.min.js")
        r, h = trial / "remotion.mp4", trial / "hyperframes.mp4"
        invoke([*local_cli(root, "@remotion/cli", node=node), "render", trial / "remotion.jsx", "DeskLamp", r,
                f"--browser-executable={browser}", "--concurrency=1"], cwd=root, env=env, timeout=270)
        invoke([*local_cli(root, "hyperframes", node=node), "render", comp, "--output", h, "--strict", "--no-best-effort",
                "--workers", "1", "--quality", "draft"], cwd=root, env=env, timeout=270)
        for output in (r, h):
            probe = json.loads(invoke([ffprobe, "-v", "error", "-select_streams", "v:0", "-count_frames",
                                       "-show_entries", "stream=width,height,nb_read_frames",
                                       "-of", "json", output], cwd=root, env=env))
            tracks = probe.get("streams", [])
            if len(tracks) != 1 or (tracks[0].get("width"), tracks[0].get("height"),
                                    tracks[0].get("nb_read_frames")) != (192, 320, "72"):
                raise PackError("视频环境验证失败：本地试渲染的画幅或帧数不符合预期。")
        if keep_outputs is not None:
            for output in (r, h):
                shutil.copyfile(output, keep_outputs / output.name)


def install(root):
    src_node = root / NODE_FOLDER
    python = root / "python"
    fetch_archive(NODE, root / "node.zip", root)
    fetch_archive(PYTHON, root / "python.zip", python)
    (root / "node.zip").unlink()
    (root / "python.zip").unlink()
    # The embedded distribution is inside our private tree. Allow current-directory modules
    # so the pinned Video Workflow Kit can run as 'python -m product_video'.
    (python / "python313._pth").unlink()
    for name in ("package.json", "package-lock.json"):
        shutil.copyfile(BUNDLE / name, root / name)
    env = environment(root, "")
    for name in ("HYPERFRAMES_BROWSER_PATH", "PRODUCER_HEADLESS_SHELL_PATH"):
        env.pop(name, None)
    # npm scripts are deliberately disabled; the explicit pinned browser step runs below.
    invoke([src_node / "node.exe", src_node / "node_modules/npm/bin/npm-cli.js", "ci", "--ignore-scripts",
            "--no-audit", "--no-fund", "--cache", root / "npm-cache", "--registry",
            "https://registry.npmjs.org"], cwd=root, env=env, timeout=720)
    fetch_archive(FFMPEG, root / "ffmpeg.zip", root, max_mib=160)
    (root / "ffmpeg.zip").unlink()
    for path in required_files(root):
        if not path.is_file():
            raise PackError(f"视频环境安装不完整：{path.name}。")
    fetch_archive(BROWSER, root / "browser.zip", root, max_mib=225)
    (root / "browser.zip").unlink()
    browser = root / CHROME_FOLDER / "chrome-headless-shell.exe"
    if not browser.is_absolute() or not browser.is_file():
        raise PackError("视频环境安装不完整：找不到渲染浏览器。")
    invoke([python / "python.exe", "--version"], cwd=root, env=env)
    invoke([bin_path(root, "ffmpeg.exe"), "-version"], cwd=root, env=env)
    render_trial(root, browser, environment(root, browser))
    shutil.rmtree(root / "npm-cache", ignore_errors=True)
    return browser


def current(root):
    try:
        marker = json.loads((root / "ready.json").read_text(encoding="utf-8"))
        browser = Path(marker["browser"])
        if marker["complete"] is True and browser == root / CHROME_FOLDER / "chrome-headless-shell.exe" and browser.is_file() and all(
            path.is_file() for path in required_files(root)
        ):
            return browser
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass
    return None


def ensure(state):
    if os.name != "nt":
        raise PackError("视频完整版自动配置需要 Windows x64。")
    import platform
    if platform.machine().casefold() not in {"amd64", "x86_64"}:
        raise PackError("此版视频运行时仅支持 Windows x64。")
    return ensure_at(state)


def ensure_at(state, *, install_runtime=install):
    from .commercial import _session_lock, _cleanup
    from .launcher import _plain
    # Use a separate process lock for the once-per-PC install, not the Codex session lock.
    container = state / RUNTIME_FOLDER
    container.mkdir(exist_ok=True)
    _plain(container, directory=True)
    root = container / "files"
    with _session_lock(container):
        try:
            _plain(root, directory=True)
        except FileNotFoundError:
            pass
        browser = current(root)
        if browser is None:
            _cleanup(root)
            root.mkdir()
            try:
                browser = install_runtime(root)
                (root / "ready.json").write_text(json.dumps({"complete":True,"browser":str(browser)}), encoding="utf-8")
            except BaseException:
                _cleanup(root)
                raise
        return environment(root, browser)
