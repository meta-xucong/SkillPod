# 视频完整版：组包、签发与一键配置

## 当前包内

- 1 个加密的自研 Video Workflow Kit 流程，含本地合成和检查模块。
- 7 个真实 HyperFrames Skill（含上游路由、CLI、Registry、媒体、逆向分析、风格取样和迁移），来自 0.9.106 对应的 Apache-2.0 源码。
- 14 个真实 Remotion Skill，取自[官方 MIT Agent Plugin](https://github.com/remotion-dev/agent-plugin/tree/f93f39472a6177e84c5194655a05eb55936757b8)，不使用缺少许可证声明的独立 Skills 仓库。包内保留两个项目的许可文本。Remotion 引擎另依[其条款](https://www.remotion.dev/docs/terms)供终端用户使用；本包不出售或转授该引擎的许可。
- 公开 Skill 未加密，但受整包签名覆盖，原配置已有兼容条目就复用，否则仅在该次会话中加载随包副本。

## 私有发行端

从源码根目录运行。使用你已经批准分发的 Video Workflow Kit 源码。已准备三个对照源码 Git 副本时，可传 `--kit`、`--hyperframes`、`--remotion-plugin` 在离线发行端运行；省略时只获取锁定提交。生产不使用测试密钥。

```powershell
python -m tools.video_release --signing-key C:\Secure\issuer.key --content-key C:\Secure\video.key --out C:\Secure\video-workflow-full.skillpack
```

测试附件包含**测试专用**密钥与已签的 22 Skill 包。将附件解压到发行电脑硬盘。不要把整个附件复制到 U 盘或发给客户。发行电脑已有 Python 3.12 时，用测试盘路径执行：

```powershell
.\tools\prepare_video_test_usb.ps1 -Drive 'E:\' -PrivateTestFolder '.\operator-private-test-only'
```

此脚本构建 Windows EXE，向选定 USB 盘签发，且只复制客户版 EXE；不会覆盖已有 SkillPod.exe。测试盘不是生产盘。若用 AGENT 的 CLI 和配置，可同时指定 `-CodexExecutable` 与 `-CodexHome` 直接开启正确入口；换电脑时实际路径必须与那台电脑的 AGENT 配置一致。

## 客户端

标准用户打开盘里的 SkillPod，选完整版视频包，点击「在 Codex 中使用」。要求有原生 `codex.exe`；Codex 登录和模型服务按原账号办理。首次点击需联网：从锁定的上游来源取得 Node 22.22.2、Python 3.13.12、Chrome Headless Shell 158、Gyan FFmpeg/FFprobe 9.1 和按 lockfile 安装的 npm 渲染器，安装到当前用户的 SkillPod 专属位置，不用管理员，不改系统 PATH。它会执行一段本地 Remotion 和一段 HyperFrames 合成，验证各 72 帧、竖屏画幅；成功才写就绪状态并开 Codex。失败不冒充就绪，可重试。之后复用本地运行时。首次安装不是全离线，但公共 Skill 本身已在签发包内。

Skill 文档、常用本地渲染器和 FFmpeg 可用不等于已经配置任何付费 TTS、图片生成账号、客户工作文件或发布权限；验收不触发这些外部服务。

## 放行门

云端可以验证真实 Skill 加载、预装复用、真实渲染器片段和测试矩阵，但不能代替实盘。先在无 Node、FFmpeg、专用浏览器的干净 Windows 用户下跑首次点击，再从正式素材做一次有声视频；有预装与无预装各测一次。
