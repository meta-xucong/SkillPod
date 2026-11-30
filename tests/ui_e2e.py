"""Smoke browser interaction + responsive mockup captures (Playwright)."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import time
import unittest
import sys
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "skillhub" / "web"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
FIXTURE = [
    {"id": "video", "revision": "a" * 64, "title": "视频剪辑", "cases": [{"title":"产品短片","scenario":"已有旁白","result":"成片"}], "summary": "从口播文案、画面设计到逐帧剪辑，生成带字幕的完整成片。",
     "skills": [
         {"id": "paced", "title": "产品视频工作流", "summary": "保留已经确认的配音与字幕，把产品展示和旁白对齐。", "clients": ["codex", "claude"]},
         {"id": "remotion", "title": "Remotion 动效", "summary": "制作片头、产品卡片和字幕动画。", "clients": ["codex"]},
         {"id": "hyperframes", "title": "HyperFrames 合成", "summary": "组织镜头、时间线与视频输出。", "clients": ["codex", "claude"]},
     ]},
    {"id": "office", "title": "办公处理", "summary": "从会议记录里整理出结论和待办。",
     "skills": [{"id": "notes", "title": "会议整理", "summary": "<img data-injection src=/remote> 提取负责人和时间点。", "clients": ["claude"]}]},
]


class FixtureServer(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def respond(self, status, media_type, data):
        self.send_response(status)
        self.send_header("Content-Type", media_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def json(self, payload, status=200):
        self.respond(status, "application/json; charset=utf-8", json.dumps(payload).encode())

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/catalog" or path.startswith("/api/catalog/"):
            if self.server.bad:
                return self.json({"error": "验签失败，请更换原始技能包。"}, 409)
            if path == "/api/catalog":
                return self.json({"mode": self.server.mode, "collections": self.server.catalog})
            for entry in self.server.catalog:
                if entry["id"] == path.rsplit("/", 1)[1]:
                    extra = {"versions": self.server.versions} if "/commercial/" in path else {}
                    return self.json({"mode": self.server.mode, "collection": entry, **extra})
            return self.json({"error":"这个技能包不在当前目录里。"}, 404)
        if path == "/" or path.startswith("/packs/"):
            raw = (WEB / "index.html").read_text(encoding="utf-8").replace("{{HUB_CSRF}}", "fixture-token")
            return self.respond(200, "text/html; charset=utf-8", raw.encode())
        if path in ("/styles.css", "/app.js"):
            return self.respond(200, "text/css" if path.endswith(".css") else "text/javascript", (WEB / path[1:]).read_bytes())
        return self.respond(404, "text/plain", b"not found")

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.requests.append((self.path, self.headers.get("X-Hub-CSRF"), data))
        time.sleep(self.server.delay)
        payload = {"status": self.server.result, "message": self.server.result_message}
        if self.server.result == "prepared":
            payload["project"] = "C:/SkillPod/项目 中文"
        self.json(payload,
                  409 if self.server.result == "blocked" else 200)


class BrowserTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureServer)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.addClassCleanup(cls.server.server_close)
        cls.addClassCleanup(cls.thread.join, 3)
        cls.addClassCleanup(cls.server.shutdown)
        cls.play = cls.enterClassContext(sync_playwright())
        cdp = os.environ.get("HUB_UI_CDP")
        executable = os.environ.get("HUB_UI_BROWSER")
        cls.browser = (cls.play.chromium.connect_over_cdp(cdp) if cdp else
                       cls.play.chromium.launch(executable_path=executable, args=["--no-sandbox"]))
        cls.addClassCleanup(cls.browser.close)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.screens = os.environ.get("HUB_UI_SCREENSHOTS")
        if cls.screens:
            Path(cls.screens).mkdir(parents=True, exist_ok=True)

    def setUp(self):
        self.server.catalog = FIXTURE
        self.server.bad = False
        self.server.mode = "demo"
        self.server.requests = []
        self.server.delay = 0
        self.server.result = "preview"
        self.server.result_message = "演示完成。"

    def page(self, width, height):
        context = self.browser.new_context(viewport={"width": width, "height": height})
        self.addCleanup(context.close)
        return context.new_page()

    def expect_no_overflow(self, page):
        self.assertEqual(0, page.evaluate("document.documentElement.scrollWidth - innerWidth"))

    def test_commercial_card_selects_purchased_version_and_sends_exact_revision(self):
        recent = dict(FIXTURE[0], title="商业剪辑", commercial=True, version="2.0.0", available_versions=2)
        older = dict(recent, summary="初代版本说明", version="1.0.0", revision="b"*64)
        self.server.mode = "usb"
        self.server.catalog = [recent]
        self.server.versions = [recent, older]
        self.server.result = "process_started"
        self.server.result_message = "已确认此版本的技能可发现。"
        page = self.page(390, 844)
        page.goto(self.url)
        page.get_by_role("link", name="商业剪辑", exact=False).click()
        expect(page.locator("#pack-choice")).to_be_visible()
        page.locator("#pack-choice").select_option("1.0.0")
        expect(page.locator("#detail-summary")).to_have_text("初代版本说明")
        expect(page.locator("#desktop-mode")).to_be_hidden()
        expect(page.locator(".start[data-client=claude]")).to_be_hidden()
        page.locator(".start[data-client=codex]").click()
        expect(page.locator("#launch-status")).to_have_text("已确认此版本的技能可发现。")
        expect(page.locator("#first-use")).to_be_hidden()
        self.assertEqual(self.server.requests, [("/api/commercial/launch", "fixture-token",
            {"collection":"video", "client":"codex", "workspace":"", "version":"1.0.0", "revision":"b"*64})])
        self.expect_no_overflow(page)

    def test_user_flow_1280_and_click_multiplicity(self):
        self.server.delay = .5
        page = self.page(1280, 900)
        page.goto(self.url)
        expect(page.get_by_text("2 个技能包")).to_be_visible()
        expect(page.locator("[data-injection]")).to_have_count(0)
        expect(page.locator(".start").first).not_to_be_visible()
        self.expect_no_overflow(page)
        if self.screens:
            page.screenshot(path=str(Path(self.screens) / "hub-desktop.png"), full_page=True)
        card = page.get_by_role("link", name="视频剪辑", exact=False)
        card.focus()
        page.keyboard.press("Enter")
        expect(page).to_have_url(self.url + "packs/video")
        expect(page.locator("#detail-title")).to_be_focused()
        expect(page.get_by_text("产品短片", exact=True)).to_be_visible()
        expect(page.get_by_role("heading", name="全部技能包")).not_to_be_visible()
        expect(page.get_by_text("Remotion 动效")).to_be_visible()
        if self.screens:
            page.screenshot(path=str(Path(self.screens) / "hub-detail.png"), full_page=True)
        page.get_by_text("选择工作目录（可选）").click()
        page.get_by_label("本机目录路径").fill(r"D:\项目")
        start = page.locator(".start[data-client=codex]")
        start.click()
        expect(start).to_be_disabled()
        expect(page.get_by_text("演示完成。")).to_be_visible()
        self.assertEqual(self.server.requests, [("/api/launch", "fixture-token",
                                                {"collection": "video", "revision": "a" * 64, "client": "codex", "workspace": r"D:\项目"})])
        page.reload()
        expect(page.get_by_text("产品短片", exact=True)).to_be_visible()
        page.get_by_role("link", name="返回全部技能包", exact=False).click()
        expect(page).to_have_url(self.url)
        page.get_by_role("link", name="办公处理", exact=False).click()
        expect(start).to_be_disabled()
        expect(page.get_by_role("button", name="在 Claude Code 中使用")).to_be_enabled()
        expect(page.get_by_text("这个版本尚未附带案例", exact=False)).to_be_visible()
        expect(page.get_by_text("<img data-injection src=/remote>", exact=False)).to_be_visible()
        page.go_back()
        expect(page.get_by_role("heading", name="全部技能包")).to_be_visible()
        expect(page.locator("[data-injection]")).to_have_count(0)

    def test_real_loopback_demo(self):
        from skillhub.launcher import HubServer

        temp = self.enterContext(tempfile.TemporaryDirectory())
        server = HubServer(Path(temp), True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)

        page = self.page(1024, 768)
        issues = []
        page.on("pageerror", lambda error: issues.append(str(error)))
        page.on("console", lambda event: issues.append(event.text) if event.type == "error" else None)
        response = page.goto(server.origin + "/")
        self.assertIsNotNone(response)
        self.assertIn("frame-ancestors 'none'", response.headers["content-security-policy"])
        expect(page.get_by_text("演示模式", exact=True)).to_be_visible()
        page.locator(".card").first.click()
        page.locator(".start:enabled").first.click()
        expect(page.get_by_text("演示模式：未打开客户端，也没有解锁技能。", exact=True)).to_be_visible()
        self.assertFalse([issue for issue in issues if "404" not in issue], issues)

    def test_real_preinstalled_catalog_first_run_and_partial_recovery(self):
        from unittest.mock import patch
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from skillhub.core import b64, create_pack
        from skillhub.launcher import HubServer, demo_catalog

        temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        folder = temp / "usb" / "skill-hub" / "packs"
        folder.mkdir(parents=True)
        home = temp / "host"
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(home)))
        server = HubServer(temp / "usb", False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)

        page = self.page(1100, 800)
        page.goto(server.origin)
        expect(page.get_by_text("此电脑尚未设置 SkillPod", exact=False)).to_be_visible()
        expect(page.locator(".start").first).not_to_be_visible()
        trust = home / "AgentSkillHub"
        trust.mkdir(parents=True)
        key = Ed25519PrivateKey.generate()
        (trust / "issuer.pub").write_text(b64(key.public_key().public_bytes_raw()),encoding="ascii")
        entry = next(x for x in demo_catalog() if x["id"] == "office")
        raw = create_pack(entry, {"meeting-actions":{"SKILL.md":b"Protected synthetic office instructions"}},
                          key.private_bytes_raw(), os.urandom(32))
        (folder / "office.skillpack").write_bytes(raw)
        broken = folder / "video.skillpack"
        broken.write_bytes(b"interrupted copy")
        page.get_by_role("button", name="重试").click()
        expect(page.get_by_text("1 个文件未通过验证",exact=False)).to_be_visible()
        page.get_by_role("link", name="办公整理",exact=False).click()
        expect(page.get_by_text("把会议摘记变成行动清单",exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="在 Codex 中使用")).to_be_enabled()
        expect(page.get_by_label("把这段话复制到已连接的新会话")).not_to_be_visible()
        broken.unlink()
        page.get_by_role("button", name="重试").click()
        expect(page.get_by_text("1 个文件未通过验证",exact=False)).not_to_be_visible()
        expect(page.get_by_text("把会议摘记变成行动清单",exact=True)).to_be_visible()

    def test_desktop_project_is_not_reported_as_launched(self):
        self.server.mode = "usb"
        self.server.result = "prepared"
        self.server.result_message = "已准备项目，尚未打开客户端。"
        page = self.page(320, 900)
        page.goto(self.url)
        page.get_by_role("link", name="视频剪辑", exact=False).click()
        page.get_by_text("使用桌面版（需在客户端打开目录）", exact=True).click()
        page.get_by_role("button", name="准备 Claude 桌面项目").click()
        expect(page.get_by_label("在桌面客户端打开此目录")).to_have_value("C:/SkillPod/项目 中文")
        expect(page.get_by_text("已准备项目，尚未打开客户端。", exact=True)).to_be_visible()
        expect(page.get_by_label("把这段话复制到已连接的新会话")).to_be_visible()
        page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=self.url.rstrip("/"))
        page.get_by_role("button", name="复制", exact=True).click()
        expect(page.get_by_text("已复制项目路径", exact=True)).to_be_visible()
        self.assertEqual(page.evaluate("navigator.clipboard.readText()"), "C:/SkillPod/项目 中文")
        self.expect_no_overflow(page)
        self.assertEqual(self.server.requests, [("/api/desktop", "fixture-token",
                                                {"collection":"video", "revision":"a"*64, "client":"claude", "workspace":""})])

    def test_mobile_and_blocked_message(self):
        self.server.mode = "usb"
        self.server.result = "blocked"
        self.server.result_message = "尚未发现客户端。"
        page = self.page(320, 812)
        page.goto(self.url)
        page.get_by_role("link", name="视频剪辑", exact=False).click()
        expect(page.get_by_role("heading", name="视频剪辑", exact=True)).to_be_visible()
        self.expect_no_overflow(page)
        action_y = page.get_by_role("heading", name="使用此技能包").bounding_box()["y"]
        skills_y = page.get_by_role("heading", name="包内技能").bounding_box()["y"]
        self.assertLess(action_y, skills_y)
        if self.screens:
            page.screenshot(path=str(Path(self.screens) / "hub-mobile.png"), full_page=True)
        page.get_by_role("button", name="在 Claude Code 中使用").click()
        expect(page.get_by_text("尚未发现客户端。")).to_be_visible()
        expect(page.get_by_role("button", name="在 Claude Code 中使用")).to_be_enabled()

    def test_glass_layout_wraps_long_names_and_reduces_motion(self):
        long_name = "特别说明" * 30
        self.server.catalog = [dict(FIXTURE[0], title=long_name)]
        page = self.page(320, 812)
        page.emulate_media(reduced_motion="reduce")
        page.goto(self.url)
        card = page.get_by_role("link", name=long_name, exact=False)
        expect(card).to_be_visible()
        self.expect_no_overflow(page)
        self.assertEqual(card.evaluate("(el) => getComputedStyle(el).transitionDuration"), "0s")
        card.click()
        expect(page.get_by_role("heading", name=long_name, exact=True)).to_be_visible()
        self.expect_no_overflow(page)

    def test_missing_package_keeps_return_link(self):
        page = self.page(800, 600)
        page.goto(self.url + "packs/no-longer-present")
        expect(page.get_by_text("这个技能包不在当前目录里。")).to_be_visible()
        expect(page.locator(".start").first).not_to_be_visible()
        page.get_by_role("link", name="返回全部技能包", exact=False).click()
        expect(page.get_by_role("heading", name="全部技能包")).to_be_visible()

    def test_tampered_retry_then_empty_then_process_started(self):
        self.server.bad = True
        self.server.catalog = []
        page = self.page(1024, 720)
        page.goto(self.url)
        expect(page.get_by_text("验签失败，请更换原始技能包。")).to_be_visible()
        expect(page.locator(".start").first).not_to_be_visible()
        self.server.bad = False
        page.get_by_role("button", name="重试").click()
        expect(page.get_by_text("这只盘还没有可用的技能包。", exact=False)).to_be_visible()
        self.server.catalog = FIXTURE
        self.server.mode = "usb"
        self.server.result = "process_started"
        self.server.result_message = ""
        page.reload()
        page.get_by_role("link", name="视频剪辑", exact=False).click()
        page.get_by_role("button", name="在 Codex 中使用").click()
        expect(page.get_by_text("已启动客户端进程，尚未确认技能连接。")).to_be_visible()
        expect(page.get_by_label("把这段话复制到已连接的新会话")).to_be_visible()


if __name__ == "__main__":
    unittest.main()
