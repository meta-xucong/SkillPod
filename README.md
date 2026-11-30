# SkillPod · AGENT 技舱

把一套本事，装进 U 盘。SkillPod 是独立的随盘技能集合入口。首页像商城一样列出全部技能包，点击卡片看独立详情和应用案例，再选择安装到 Codex 或 Claude Code 的本次会话。发行端可以加入自己的集合；视频剪辑是例子，不是系统内建的特殊格式。

**当前是可测试的首版候选（Windows x64 CLI 接入），不是已量产的桌面版。** 界面可离线浏览签名菜单，使用时连接发行方授权服务。内容加密保存在盘里，使用时通过受管 MCP 按需读取。普通 U 盘没有不可导出的硬件密钥，不能承诺防有意整盘克隆；客户端和模型已收到的内容也无法撤回。

![技能库界面](docs/ui/hub-desktop.png)

## 先看界面

```sh
python -m pip install .
python -m skillhub.entry ui --demo
```

演示模式不连接账号、不解锁、不开启实际客户端。选「视频编导与剪辑」或「办公整理」进入独立详情；双端按钮会明确提示这是界面预览。真正上盘按 [部署手册](docs/DEPLOY.md) 配置。

桌面客户端目前可通过独立项目目录接入候选配置，不会自动打开管理器或修改全局设置。见[桌面接入说明](docs/DESKTOP-HANDOFF.md)。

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
