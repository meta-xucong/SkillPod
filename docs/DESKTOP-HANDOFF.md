# 桌面接入：独立项目交接（候选）

## 当前可用入口

1. 在 Windows 上插入已配置的测试盘，打开 SkillPod，选择已签发集合。
2. 展开「使用桌面版」，为 Codex 或 Claude 分别准备项目。SkillPod 校验集合版本和客户端适用范围，探测 USB 并完成授权检查，再创建一个新的本机项目目录。
3. 点击「复制」获取生成的项目路径。浏览器无法访问剪贴板时，会选中路径供手动复制。在当前 AGENT U 盘管理器中照常打开原桌面客户端。Codex Desktop 中打开生成的目录并自行选择是否信任，Claude Desktop 在**本地 Code**中打开目录并按客户端提示审核 MCP。不要替换已有项目配置、修改全局 MCP 或开启免审批。
4. 确认 `agent_skill_hub` 已出现，再调用 `list_skills` 和 `read_skill_resource`。项目已准备只说明写出了配置，不说明应用已打开、MCP 已连接或模型完成了任务。
5. 关闭关联会话后，可以删除这个交接项目。不要把生成的交接目录提交到仓库或同步给他人。

临时交接目录位于 `%LOCALAPPDATA%\SkillPodProjects`，与存放授权信息的目录分开。每次准备得到独立项目；其中仅写入项目级配置，不包含授权令牌、解密密钥、Skill 正文或原项目文件。桥接重新核对设备、包版本与服务端授权后才提供受保护资源。已有 CLI 路径继续可用，不作为桌面接入成功的替代证据。

- Codex 使用项目 `.codex/config.toml`；配置只在受信任项目启用。[官方配置说明](https://learn.chatgpt.com/docs/config-file/config-advanced)
- Claude 本地 Code 使用项目 `.mcp.json`，不要误用 Chat 页或远程会话。[官方桌面配置说明](https://code.claude.com/docs/en/desktop#shared-configuration)

## 真正一键启动的缺口

核对了 [32 GB 管理器版本 89bf1d4](https://github.com/meta-xucong/codex-claude-desktop-usb-installer/tree/89bf1d4405376ffebf7296bfb91d0b152b721cec)。现有 Codex 对接入口的受管请求只允许无启动参数或固定飞书操作；工作目录仅做格式检查，没有转发成原生项目选择。Claude 启动是管理器内的 Tauri 命令，未发现对应的外部项目启动合同。不能把任意桌面 EXE、CLI 或直接写配置当成管理器启动方式。

下一轮的受管接口需要单独实现并经真机验证：由管理器接收固定客户端枚举和本地生成的项目请求，拒绝调用方提供任意程序、命令、模型地址或额外启动参数；沿用其许可证校验、原客户端账号、用户上下文和守护进程。必须能回报实际项目被打开，SkillPod 才能把动作标为桌面已打开；MCP 连接和读取仍需单独确认。

## 本轮审计边界

云端自动测试覆盖配置格式、中文与空格路径、无令牌落盘、授权拒绝、拔盘拒绝、拒绝写入已有工作目录，以及 API 区分「已准备」和「已打开」。真实 Codex CLI 验证受信项目能看到桥接、无关及未信任项目看不到，旧 CLI 的实际工具发现也回归通过。不能据此推定 Codex Desktop 或 Claude Desktop 已完成实际接入。真实应用、实物 USB 和正式 HTTPS 凭据仍需联调。
