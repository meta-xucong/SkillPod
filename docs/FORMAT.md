# 集合与受管会话接口 v1

## 发行输入和边界

每份 `manifest.json` 描述一个集合，字段为 `id,title,summary,version,skills`，每项 Skill 为 `id,title,summary,clients`。客户端为 codex / claude。ID 为 1–64 位小写 ASCII 字母、数字、短横线，并以字母或数字开头。源目录里每项有 `source/<skill-id>/SKILL.md`，可带任意符合路径约定的嵌套资源。支持各种题材，不把二进制资源当启动项。先在可信目录将自己的原始集合转换为上述结构，审看授权和脚本，再组包。发行工具不展开压缩档案。

V1 拒绝链接、设备文件、路径穿越、大小写撞名和 Windows 保留设备名。单文件限 4 MiB，明文总量 24 MiB，最多 2,048 文件、128 项 Skill，单包外层限 48 MiB。运行端最多浏览 64 个包，密文总量限 256 MiB。每盘每集合限一个活动版本，会话固定起初核验的包。

## 密封结构

外层 UTF-8 JSON 字段为 `format,manifest,nonce,ciphertext,signature`。规范编码按键排序、不插空白、非 ASCII 原字、禁止重复键和非有限值。每包新建随机 32 字节密钥与 12 字节 nonce；AES-256-GCM 附加数据为域标识和规范化清单。Ed25519 签过格式、清单、nonce 和密文。内容为从 Skill ID 到相对路径再到 Base64 字节的映射。SHA-256 以真实包文件字节计算，不从标题或文件名推导。

## 会话接口

- 回环浏览： `GET /api/catalog` 返回公开元数据和每包 `revision`。 `POST /api/launch` 发送 `collection,revision,client,workspace`，验证本机 Host、Origin 和 CSRF。旧摘要拒绝启动；`process_started` 只代表 CLI 进程通过短暂退出检查，尚未确认桥接；`prepared` 只代表写出桌面项目。preview 不启动，blocked 表示操作未完成。单文件验证失败或单 ID 版本冲突时跳过该包，其他正常包可用；本机信任根不可用则整库停止。
- 在线授权：经可信 HTTPS 端点发送设备 ID、包摘要和随机挑战，签名响应绑定上述字段及时间窗，签给内存中的内容密钥。无自动重定向，租约上限 5 分钟，撤销阻断新租约和后续续租。
- 本地 MCP：stdio JSON-RPC，依序 initialize / initialized，再用 `list_skills`、`list_skill_resources`、`read_skill_resource`。按集合与客户端范围授权，资源字节分页；断盘或失权后拒读，不自行续用旧会话。不运行导入包脚本。

## 后续桌面适配约束

原安装器需供给可验证的客户端入口、登录和启动控制通道，只在受管实例注入短入口和普通 MCP，不重写个人配置。已就绪必须经过真实桌面同一会话的三步：能列出入盘技能、能读授权正文、能完成实际任务。遇到单实例复用错误窗口，不得降级写全局配置来冒充成功。高价值规则适合做只返回结果的服务，不以加密 prompt 冒充运行态隔离。

### 可选应用案例

公开清单可附 `cases` 数组，条目固定为 `{title,scenario,result}`，用于独立详情页。案例文本随清单一起签名，离线可见、没有自动执行能力。发行端勿在这里填私有素材、技能正文或客户数据。旧包没有该字段仍可浏览、解锁和启用，无需迁移。

## 独立商业包的公开依赖（格式 2）

未声明公开依赖的包保持原格式 1。商业包声明 `public_dependencies` 时使用格式 2，在包外层增添 `public` 字段，按技能 ID 和相对路径保存 Base64 文件内容；**这是编码，不是加密**。整份外层继续按原 Ed25519 签名规则签名。专有文件仍只在 AES-GCM 密文中；公开依赖不得与专有 ID 重名，且只能来自独立发行目录。清单与授权规则见 [独立随盘签发](LOCAL-COMMERCIAL.md)。
