# 本地渲染

- 使用本次 SkillPod 会话提供的 Node、Python、FFmpeg、FFprobe 和浏览器，不联网安装其他版本。
- 使用 AGENTS.md 指明的持久工作目录保存素材、工程和输出。Remotion 项目需使用当前钉住的版本；已有用户项目不覆盖。新项目可在持久目录创建，并从 `SKILLPOD_VIDEO_RUNTIME` 找到默认依赖目录，在需要处链接或安装工程自身声明的匹配版本。
- `hyperframes render <project> --output <output.mp4>` 按 HTML 时间线生成；复杂工程先 lint/预览。
- `remotion render <entry.jsx> <composition> <output.mp4> --browser-executable="<SKILLPOD_VIDEO_BROWSER>"` 按 React 合成生成动态段落。
- 第二行环境变量提供本次会话的真实路径，用 shell 的环境变量语法替换占位符。
- 先用 FFprobe 核对画幅、帧数、音频和长度，再按 Video Workflow Kit 检查字幕、节奏和导出。不要默认调用在线生成、上传素材或发布。
