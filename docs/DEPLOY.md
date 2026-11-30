# 随盘部署与发行

## 目录

```text
USB:\
  SkillPod.exe
  skill-hub\
    packs\
      video.skillpack
      office.skillpack

%LOCALAPPDATA%\AgentSkillHub\      # 信任配置由可信安装器／管理员分发，不能来自待验证的盘
  trust.json
  issuer.pub                      # 包签名 Ed25519 公钥，Base64
  lease.pub                       # 独立授权签名 Ed25519 公钥，Base64
  activation.token                # 私密，每客户／设备签发，Base64 32 字节
```

SkillPod 启动后在系统默认浏览器打开回环页面，不开放局域网端口。安装器只做信任配置，无需把 Skill 明文复制到主机。当前需在每台新电脑上配置可信启动信息及激活；还未接原安装器自动绑定。第一次打开时，若提示「此电脑尚未设置 SkillPod」，先由发行方或受信安装器配置公钥与授权文件，不使用陌生包附带的公钥。若已能浏览但提示未激活，请使用发行方发给本机的凭据；能预览不代表已激活。开启 CLI 仍使用原客户端的登录、审批、会话权限和工作区设置。盘上相对路径和绝对路径均可由可信配置指定，启动前校验完整 EXE 的 SHA-256；更新客户端后要一起更新摘要。

```json
{
  "lease_url": "https://issuer.example/v1/unlock",
  "clients": {
    "codex": {"path": "runtime/codex.exe", "sha256": "<64 位小写 SHA-256>"},
    "claude": {"path": "runtime/claude.exe", "sha256": "<64 位小写 SHA-256>"}
  }
}
```

技术标识沿用首版：目录 `skill-hub`、主机信任目录 `AgentSkillHub`、MCP 名称 `agent_skill_hub` 和签名格式不受更名影响，已有预览配置及已签发集合无需迁移。

## 签发操作

1. 在私有目录分别生成包和租约签名密钥（`python -m skillhub.issuer keygen --private ... --public ...`）。私钥分别保管。运行 `SkillPod.exe fingerprint U:\` 取得当前盘标识。只存在卷序列号但无法读取 USB 硬件序列号时会拒绝签发。
2. 使用任意主题的 Skill 文件夹。清单为 `{id,title,summary,version,skills:[{id,title,summary,clients}]}`，每个 `source/<skill-id>/SKILL.md` 必须存在；可带嵌套文件。ID 是小写 ASCII 名；版本使用三个数字分段。当前协议每个盘内集合一个活动版本；不同集合可以独立签发。
3. 运行 `python -m skillhub.issuer pack --manifest manifest.json --source source --signing-key issuer-private.key --content-key private/video-content.key --out video.skillpack`。验证发行指纹使用 `python -m skillhub.issuer inspect --pack video.skillpack --public-key issuer.pub`。不要把产物迁移与全局 Skills 同步混用。
4. 在受信任服务器创建 `authority.json`。申请授权时仅提供设备 ID、包摘要和挑战值。终端用户的激活凭据发给本人并按用户权限存放，不在命令行或 USB 里保存。激活凭据可用下面一行在离线管理环境生成，输出只进入私有文件，不贴聊天或 issue。
5. 在 HTTPS 反向代理后运行 `python -m skillhub.lease --config /secure/authority.json`。起始配置见下方。使用最小权限服务账户、反代超时、请求大小限制和按源限频。禁用 Authorization 头和响应体日志。支持原子替换配置做撤销；不得发布真实配置。
6. 点击启动后，在客户端确认 `agent_skill_hub` 已连接，然后问「请用 agent_skill_hub 列出这次可用的技能并读取对应的说明」。打开窗口不自动向模型发送请求。不改客户端全局配置。拔盘后桥接拒绝新读取；授权到期时按需重新验证，撤销最迟在已发租约到期后生效（5 分钟上限）。
7. 发新版时先将密文校验后作为新文件发布，再原子替换同名包；不要在未关闭的会话中切换设备。Hub 以点击前收到的包摘要固定会话。补发新盘时签发新的设备授权并撤销旧项。禁止加入发行私钥到安装包或用相同私钥签两个域。出现版本冲突时由发行方恢复唯一有效版本；其他正常包仍可用。更新后，如旧桌面项目提示包已更新或移除，刷新详情并重新准备项目；盘符改变时从原盘重新打开 SkillPod。

```sh
python -c 'import base64,secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())' > /secure/activation.token
```

`token_sha256` 用去掉换行的 Base64 文本计算，不是原始 32 字节摘要。`packs` 的键以发行工具输出的包摘要为准。

```json
{"signing_key":"<租约私钥 Base64>",
 "packs":{"<包摘要>":"<包内容密钥 Base64>"},
 "grants":[{"token_sha256":"<凭据的 SHA-256>","device_id":"<Hub 指纹>","packs":["<包摘要>"],"enabled":true}]}
```

### 兼容与故障

- 真实启动面向 Windows，CLI 参数如同 `codex -c …` 及 `claude --mcp-config …`；没有声称已经验证 Windows 桌面内的 Skill 原生发现。先验证信用配置、客户端可执行文件及现有登录，再处理模型或渲染依赖。
- 导入任意符合协议的集合并不等于执行任意包脚本。对第三方程序使用可信安装副本，按用户权限执行；不得通过本地桥直接运行不受信任的包脚本。获取完整规则或资源前，要知道模型与网关可能留存它。
- 普通 U 盘只能提高普通复制门槛。需要对抗仿冒序列号或主动提取时，使用硬件鉴权与服务端封装高价值逻辑。持盘运行时，管理员、任意同用户程序与可调用模型并不是安全隔离边界。
