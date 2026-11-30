"""Issuer-side sample assembly. Does not run or install any imported skill."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from skillhub.core import PackError, safe_path, validate_manifest

PINS = {
    "kit": ("https://github.com/meta-xucong/video-workflow-kit.git",
            "97d2d4a910bdfae5f66857602ddfe1a50f3ebef1"),
    "hyperframes": ("https://github.com/heygen-com/hyperframes.git",
                    "c740a5048dc3764bfa0baf5e761d12786a198e54"),
    "remotion": ("https://github.com/remotion-dev/skills.git",
                 "a3f4098a2afd0e13f6a6f8c8760e275f75457ea9"),
}
CLIENTS = ["codex", "claude"]
HYPER_SKILLS = {
    "hyperframes": ("HyperFrames 场景与剪辑", "把 HTML 场景变成可编辑的时间线；使用前检查本地运行时。"),
    "hyperframes-cli": ("HyperFrames 命令行参考", "核对预览、渲染和导出的命令与诊断。"),
    "hyperframes-registry": ("HyperFrames 素材组件参考", "从可追溯来源选择转场、卡片和其他组件。"),
    "media-use": ("HyperFrames 媒体使用参考", "了解语音、素材等前置条件；涉及外部账号或费用时须另行确认。"),
}

def info(skill_id, title, summary):
    return {"id": skill_id, "title": title, "summary": summary, "clients": CLIENTS}

def git(repo, *args):
    try:
        return subprocess.run(
            ["git", "-C", str(repo), *args], check=True, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, timeout=300,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise PackError(f"Git source unavailable for {repo.name} ({args[0]}): {exc}") from exc

def exact_source(label, local, scratch):
    url, sha = PINS[label]
    if local is None:
        repo = scratch / label
        repo.mkdir()
        git(repo, "init", "-q")
        git(repo, "fetch", "--depth=1", url, sha)
        ref = "FETCH_HEAD^{commit}"
    else:
        repo = local.resolve(strict=True)
        ref = f"{sha}^{{commit}}"
    if git(repo, "rev-parse", "--verify", ref).decode("ascii").strip() != sha:
        raise PackError(f"unexpected pinned commit for {label}")
    return repo, sha

def files_from_git(repo, sha, prefix, *, strip=""):
    result = {}
    raw = git(repo, "ls-tree", "-r", "-z", sha, "--", prefix)
    for entry in raw.split(b"\0"):
        if not entry:
            continue
        metadata, rawpath = entry.split(b"\t", 1)
        mode, kind, digest = metadata.decode("ascii").split()
        path = rawpath.decode("utf-8")
        # A subset is intended. Metadata files do not belong in runtime payloads.
        if any(part.startswith(".") for part in path.split("/")):
            continue
        if mode not in {"100644", "100755"} or kind != "blob":
            raise PackError(f"unexpected non-file in pinned source: {path}")
        if not path.startswith(strip):
            raise PackError("source path prefix mismatch")
        name = safe_path(path[len(strip):])
        result[name] = git(repo, "cat-file", "blob", digest)
    if not result:
        raise PackError(f"no tracked source files for {prefix}")
    return result

def video_sources(locals_, scratch, with_remotion):
    kit, kit_sha = exact_source("kit", locals_.kit, scratch)
    hyper, hyper_sha = exact_source("hyperframes", locals_.hyperframes, scratch)
    rows = [info("product-video-pipeline", "产品视频与自动剪辑",
                 "从口播和素材到带字幕的审阅片，保留已确认的构图和节奏。")]
    inputs = {"product-video-pipeline": files_from_git(
        kit, kit_sha, "skills/product-video-pipeline/", strip="skills/product-video-pipeline/",
    )}
    kit_files = inputs["product-video-pipeline"]
    for prefix in ("docs/", "product_video/", "voice_director/", "examples/product-video/"):
        kit_files.update({"kit/" + name: data
                          for name, data in files_from_git(kit, kit_sha, prefix).items()})
    kit_files["START-HERE.md"] = (
        "# 本集合如何使用\n\n"
        "先读 SKILL.md；附属 kit/ 文件通过同一个桥接读取。"
        "对于实际渲染，请使用已核验的上游 Video Workflow Kit 工作副本："
        f" {PINS['kit'][0]} @ {kit_sha}。资源读取不会安装软件、物化完整包或执行脚本。\n\n"
        "产品流程决定主镜头停留、口播时间和字幕样式；Remotion 做适合的图形动画，"
        "HyperFrames 做 HTML 时间线，最终用 Kit 的 paced review 复核本地输出。"
        "引擎没安装、授权未确认或缺少原始素材时明确报出，不能声称已出片。\n"
    ).encode("utf-8")
    for skill_id, (title, summary) in HYPER_SKILLS.items():
        prefix = "skills/" + skill_id + "/"
        rows.append(info(skill_id, title, summary))
        inputs[skill_id] = files_from_git(hyper, hyper_sha, prefix, strip=prefix)
        inputs[skill_id]["UPSTREAM-LICENSE.txt"] = git(hyper, "show", f"{hyper_sha}:LICENSE")
        if git(hyper, "ls-tree", hyper_sha, "--", "NOTICE"):
            inputs[skill_id]["UPSTREAM-NOTICE.txt"] = git(hyper, "show", f"{hyper_sha}:NOTICE")
    if with_remotion:
        remotion, remotion_sha = exact_source("remotion", locals_.remotion, scratch)
        prefix = "skills/remotion-best-practices/"
        rows.append(info("remotion-best-practices", "Remotion 动画制作参考",
                         "使用官方 Remotion 技能与内附主题文档规划动效和图形；渲染引擎另行配置。"))
        inputs["remotion-best-practices"] = files_from_git(
            remotion, remotion_sha, prefix, strip=prefix,
        )
    return ({"id": "video-production", "version": "1.0.0",
             "title": "视频编导与剪辑", "summary": "从产品脚本、画面和字幕，到可复查的短视频。",
             "cases": [{"title": "制作一条产品介绍短片",
                        "scenario": "有产品图、口播稿和旁白，需要剪一条带字幕的竖屏片。",
                        "result": "按确认稿编排镜头、字幕和动效，导出可复查的审阅视频。"},
                       {"title": "只重剪画面节奏",
                        "scenario": "已有旁白和字幕，开场产品展示不够清楚。",
                        "result": "按脚本调整镜头时长，不改已经确认的配音和字幕。"}],
             "skills": rows}, inputs)

def office_sources():
    files = {"meeting-brief": {
        "SKILL.md": """---
name: meeting-brief
description: 把用户提供的会议摘记整理成已确认决定、待办和待确认项。
---

先读 references/checklist.md。只依据用户提供的材料。保留事实、决定与意见之间的区别。
输出 Markdown。若缺少负责人或期限，标记未定，不自行分派、不发送、不创建会议。
""".encode("utf-8"),
        "references/checklist.md": (
            "输出三栏：决定｜下一步与负责人｜待确认。"
            "冲突或未确定的信息列入第三栏，不写入决定。\n"
        ).encode("utf-8"),
    }}
    return ({"id": "office-starter", "version": "1.0.0", "title": "办公整理",
             "summary": "把分散的开会笔记变成清楚的决定与待办。",
             "cases": [{"title": "会后交接", "scenario": "输入会议摘记和上下文。",
                        "result": "区分决定、待办与待确认项，不自行分派或发送。"}],
             "skills": [info("meeting-brief", "会议纪要", "按决定、待办和待确认事项整理已有会议记录。")]}, files)

def write_source(directory, manifest, files):
    validate_manifest(manifest)
    directory.mkdir(mode=0o700, parents=False, exist_ok=False)
    (directory / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                             encoding="utf-8")
    for skill, resources in files.items():
        for relative, data in resources.items():
            path = directory / "source" / skill / safe_path(relative)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind", choices=("video", "office"))
    parser.add_argument("--out", type=Path, required=True, help="new private issuer output directory")
    parser.add_argument("--kit", type=Path, help="pre-fetched pinned repository, offline")
    parser.add_argument("--hyperframes", type=Path, help="pre-fetched pinned repository, offline")
    parser.add_argument("--remotion", type=Path, help="pre-fetched pinned repository, offline")
    parser.add_argument("--locally-authorized-remotion", action="store_true",
                        help="local evaluation or redistribution already cleared; does not grant rights")
    args = parser.parse_args()
    if args.remotion is not None and not args.locally_authorized_remotion:
        parser.error("--remotion also requires --locally-authorized-remotion")
    if args.kind == "office" and any((args.kit, args.hyperframes, args.remotion,
                                       args.locally_authorized_remotion)):
        parser.error("office does not use video source options")
    try:
        with tempfile.TemporaryDirectory(prefix="skill-hub-src-") as scratch:
            values = (office_sources() if args.kind == "office" else video_sources(
                args, Path(scratch).resolve(), args.locally_authorized_remotion,
            ))
        write_source(args.out, *values)
    except (OSError, UnicodeError, PackError) as e:
        parser.exit(1, f"{e}\n")
    print(args.out / "manifest.json")

if __name__ == "__main__":
    main()
