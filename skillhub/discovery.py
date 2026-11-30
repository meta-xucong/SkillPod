"""Read the skills visible to the exact Codex CLI/profile we will launch."""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from pathlib import Path

from .core import PackError


def codex_skills(exe, cwd, *, env):
    with subprocess.Popen(
        [str(exe), "app-server", "--listen", "stdio://"], cwd=cwd, env=env,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    ) as child:
        replies = queue.Queue()

        def reader():
            try:
                for line in child.stdout:
                    message = json.loads(line)
                    if isinstance(message, dict) and "id" in message:
                        replies.put(message)
            except (OSError, ValueError):
                pass
            finally:
                replies.put(None)

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        deadline = time.monotonic() + 15
        failed = "无法读取当前 Codex 配置实际加载的技能，未安装备用技能。"

        def request(method, params, reqid=None):
            message = {"method": method, "params": params}
            if reqid is not None:
                message["id"] = reqid
            child.stdin.write(json.dumps(message) + "\n")
            child.stdin.flush()
            if reqid is None:
                return
            while True:
                reply = replies.get(timeout=max(0, deadline - time.monotonic()))
                if reply is None:
                    raise PackError(failed)
                if reply.get("id") == reqid:
                    if not isinstance(reply.get("result"), dict):
                        raise PackError(failed)
                    return reply["result"]

        try:
            request("initialize", {"clientInfo": {"name": "SkillPod", "version": "1"}}, 1)
            request("initialized", {})
            result = request("skills/list", {"cwds": [str(cwd)], "forceReload": True}, 2)
            groups = result["data"]
            if not isinstance(groups, list) or len(groups) != 1 or Path(groups[0]["cwd"]).resolve() != cwd.resolve():
                raise PackError(failed)
            rows = groups[0]["skills"]
            if (not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows)
                    or groups[0].get("errors")):
                raise PackError(failed)
            return rows
        except (queue.Empty, OSError, ValueError, KeyError, TypeError) as error:
            if isinstance(error, PackError):
                raise
            raise PackError(failed) from None
        finally:
            if child.poll() is None:
                child.kill()
            child.wait()
            thread.join(timeout=2)
