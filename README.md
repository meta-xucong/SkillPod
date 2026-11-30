# SkillPod · AGENT 技舱

把一套本事，装进 U 盘。SkillPod 是独立的随盘技能集合入口。首页像商城一样列出全部技能包，点击卡片看独立详情和应用案例，再选择在 Codex 或 Claude Code 的本次会话中使用。发行端可以加入自己的集合；视频剪辑是例子，不是系统内建的特殊格式。

**当前是 Windows x64 实测候选，尚未通过真盘验收。** 两种授权入口互相独立：
- **独立商业包**：按物理 U 盘、包和版本签发，可离线验证授权，使用 Codex CLI 原生加载。Codex 自身的模型服务仍按原方式联网。
- **旧在线包**：继续按旧授权服务和项目级 MCP 接入原客户端；不迁移、不混用。

普通 U 盘不是硬件加密锁，不能承诺阻止获准使用时提取内容。

![技能库界面](docs/ui/hub-desktop.png)

## 先看界面

```sh
python -m pip install .
python -m skillhub.entry ui --demo
```

演示模式不连接账号、不解锁、不开启实际客户端。选「视频编导与剪辑」或「办公整理」进入独立详情；双端按钮会明确提示这是界面预览。旧在线包上盘按 [部署手册](docs/DEPLOY.md) 配置。此版为预装目录，不提供从互联网下载技能包。

桌面客户端目前可通过独立项目目录接入候选配置，不会自动打开管理器或修改全局设置。见[桌面接入说明](docs/DESKTOP-HANDOFF.md)。

## 自研商业 Skill 本机保护

商业 Skill 单独购买、单独签发，随购买授权的 U 盘使用。独立签发工具不依赖 AGENT 注册机或账号，按包和版本签发；公开依赖和现有预装照旧。详见 [Windows 独立签发与验收](docs/LOCAL-COMMERCIAL.md) 和 [商业链路审计](docs/COMMERCIAL-AUDIT.md)。下面的公开 EXE 构建不含商业信任配置，不能用于真盘商业包验收；实测须按独立签发文档用测试密钥构建两套 EXE。

## 视频完整版

[视频完整版组包与 Windows 一键配置](docs/VIDEO-FULL-RELEASE.md)包含 22 个工作流及公开 Skills。首次配置本地运行时需要联网；只有真实试渲染通过后才启动。

## 全套资料

- [产品蓝图](docs/BLUEPRINT.md)
- [技术架构、数据流及边界](docs/ENGINEERING.md)
- [中文 UI 设计稿与操作规范](docs/UI.md)
- [集合格式与接口约定](docs/FORMAT.md)
- [部署、授权和签发手册](docs/DEPLOY.md)
- [视频工作流、Remotion、HyperFrames 的来源与组包](docs/DEPENDENCIES.md)
- [验收报告与剩余放行项](docs/ACCEPTANCE.md)

## 开发和测试

```sh
python -m unittest discover -s tests -v
python -m examples.assemble_collections office --out /private/office-source
```

Windows 构建命令与 GitHub Actions 一致：

```powershell
python -m pip install . pyinstaller==6.20.0
python -m PyInstaller --noconfirm --clean --onefile --name SkillPod --add-data "skillhub/web:skillhub/web" skillhub/entry.py
.\dist\SkillPod.exe ui --demo
```

仓库发布仅包含 SkillPod 源码、资料、示例脚本和合成测试，不包含发行私钥、激活凭据、生产密文或 AGENT U 盘商品素材。上游 Skill 和引擎的许可由各自权利方确定，公有可下载不等于可以二次分发。
