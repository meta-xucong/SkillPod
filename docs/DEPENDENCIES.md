# 视频集合：来源、整合和验收

Hub 的包格式不认识厂商、题材、工具或文件后缀。视频与办公都使用同一签名目录、通用文件映射和 MCP 读取方法。第三方技能内容不随公开仓库发布；发行端脚本按已核验提交获取内容。使用离线预取镜像时，脚本仍按提交对象读已跟踪文件，不使用可能被本地改动的工作区文件。此处的提交锁定校验源内容，不能替代维护者的许可证授权和供应链审查。

| 能力 | 来源 / 文件 | 用途与发行边界 |
|---|---|---|
| Video Workflow Kit | [97d2d4a](https://github.com/meta-xucong/video-workflow-kit/tree/97d2d4a910bdfae5f66857602ddfe1a50f3ebef1)，`skills/product-video-pipeline`，及相关 Python、文档和合成样例 | 内容创作、音画轴、锁定字幕、适合手机阅读的开头与重点提示、发布前本地复查。用已授权的发行端副本，不将真实 AGENT U 盘项目或客户素材打包。上游没有通用开源许可证文件，本仓库不再授权其源码。 |
| HyperFrames | [已发布版 v0.9.106](https://github.com/heygen-com/hyperframes/tree/v0.9.106/skills)；组织基础技能、CLI、组件参考和媒体使用参考 | HTML 剪辑、时间线预览和渲染。上游带 [Apache-2.0 LICENSE](https://github.com/heygen-com/hyperframes/blob/v0.9.106/LICENSE)，打包保留许可证和适用的 NOTICE。上游文档包含依赖账号、费用或可选云服务的功能；打包不会登录、生成或付款。 |
| Remotion Agent Skills | [a3f4098](https://github.com/remotion-dev/skills/tree/a3f4098a2afd0e13f6a6f8c8760e275f75457ea9/skills/remotion-best-practices)，路由器及正式嵌套参考，版本 4.0.547 | 动效、React 图形、字幕版式及 Remotion 渲染。可在符合自身权利的评估环境生成完整包；不随本仓库、客户发行盘默认再分发。锁定提交无 LICENSE，公开的[再分发权限问题](https://github.com/remotion-dev/skills/issues/28)未见维护者明确答复。Remotion 引擎另受[官方许可](https://www.remotion.dev/license)约束，不能以技能包加密替代许可。 |

> 本页原组包路径面向旧在线 MCP 版。新版独立商业包与可内置的 MIT Remotion 来源见 [视频完整版](VIDEO-FULL-RELEASE.md)。

## 发行端复现

在项目根执行，建议使用 `python -m examples.assemble_collections`，不需要改全局 Python 路径。输出是待加密的内部发包材料，放在私有目录；不在公开仓库或客户盘上生成。

```powershell
python -m examples.assemble_collections office --out office-source
python -m examples.assemble_collections video --out video-source
```

默认视频包含发行者自己的剪辑流程与 HyperFrames，不会误将 Remotion 素材授权视为已获得。确认本地评估或实际发行权限后，用新目录重新组装，包括完整 Remotion 入门技能及其嵌套参考：

```powershell
python -m examples.assemble_collections video --out video-authorized-source --locally-authorized-remotion
```

已预取的来源可改用 `--kit <工作区路径>`、`--hyperframes <工作区路径>`、`--remotion <工作区路径>`（Remotion 仍需上述标志）。组装完成用通用发行工具：

```powershell
python -m skillhub.issuer keygen --private issuer-private.key --public issuer-public.key
python -m skillhub.issuer pack --manifest video-source/manifest.json --source video-source/source --signing-key issuer-private.key --content-key video-content.key --out video.skillpack
```

发行私钥、每包内容密钥、评估包和待加密明文不得加入 Git。公钥应通过已可信的发行配置分发；收件人不要接受和不明来源包一起发来的公钥。把密文包与许可服务信息纳入客户发行；密钥留在授权服务端。

## 真实依赖与验收界线

公开示例不因导入就安装 Node、FFmpeg、浏览器或模型客户端，不会执行包里的 Python、Node 脚本或自动上传素材。使用视频生产时，MCP 可读受保护的流程、操作手册和按权限封装的资源。需要可执行渲染器时，预先配置经审核的运行副本并保留原客户端的审批和权限。顺序为：确认素材与配音授权 → Remotion（动效和标题等）或 HyperFrames（HTML 时间线和可编辑场景）按现有项目风格出素材 → Kit 做逐帧、字幕样式和画面节奏验收。引擎不是每个项目都必须同时运行；碰到不支持的插件或依赖必须显示未配置或该能力不可用。

```powershell
python -m examples.check_collections --video video-source --office office-source --render-fixture
```

`--render-fixture` 明确执行已锁定上游的合成测试，需要本机可信 Python、`ffmpeg` 和 `ffprobe`，无需联网生成媒体。它保证输出 240 帧可解码视频、原配字幕视觉层保留；五种坏输入被拒绝，上一份良好的导出未被覆盖。两种客户端画像的 MCP 测试验证真实包内资源完整往返与授权失效后拒读，不代表真实桌面客户端已打开或模型已完成视频。Windows 随盘桌面和物理拔盘是独立实测项。

### 云端双引擎样例

另行使用真实 Remotion 4.0.547 渲染片头、HyperFrames 0.9.106 渲染正文，生成相同参数的两个 72 帧片段。再由精确锁定的用户工作流合成、保留已渲染字幕层并执行节奏检查。结果为 192×320、24 fps、144 帧、6.000 秒，音视频完全解码，零黑场、零异常静帧。已抽检起始、正文前半和正文后半三张画面。见 [可复现样例](../examples/renderers/README.md)。云端 Chromium 路径为本地自备；Remotion 在此沙箱需要测试进程报告本地回环网卡元数据，生产配置不包含测试替身。此链路的录音是合成测试音，用来检查音轨而非配音效果。
