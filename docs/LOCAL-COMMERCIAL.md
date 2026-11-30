# SkillPod 独立随盘签发

**SkillPod 与 AGENT U 盘是两套产品授权。** AGENT 可不装 SkillPod；普通 USB 也可单独交付 SkillPod。原 AGENT 注册机、许可证、账号、密钥和启动器都不参与，互相不会激活或更新。SkillPod 授权认物理盘，不认 Windows 用户，不需要客户在新电脑上登记或重新激活；电脑仍需有可运行的 Codex CLI。当前实现是独立离线随盘许可，不包含 online 商城、账号系统或自动同步订单。

## 发放什么由购买清单决定

- 一个 Skill 包可有多个不可变版本。签发端只签明确选中的购买包和版本，单次最多 32 个。一个订单可批量选中多个包/版本，也可给同一只盘分次签发，其他版本不会自动解锁。不同包可以独立发售，AGENT 装了不代表购买 SkillPod。
- 新自研 Skill 由发行方逐包、逐项、逐文件列白名单。公开 Skill、已经公开的 Video Workflow Kit 源码、现有 U 盘预装（包括已有自研预装）都不扫描、不迁移、不纳入商业密文。单独批准可重新分发的公开依赖，可作为只验签、不加密的备用副本放进新版格式。
- 发布构建分别产生客户版 `SkillPod.exe` 和独立发行端工具 `SkillPodSigner.exe`。后者是命令行签发工具，不是 AGENT 注册机插件，也不分发给客户。只用 SkillPod 自己的 Ed25519 签名密钥和包装密钥；发行私钥不进任何 EXE 或 U 盘。

## 发版一次，按盘签发

[合成样例与白名单](../examples/local-commercial)仅供验收。发行方在私有目录保存密钥，先建一套 **新的 SkillPod** 密钥，不能使用 AGENT 注册机密钥。

```powershell
python -m skillhub.issuer keygen --private skillpod-issuer.key --public skillpod-issuer.pub
python -m skillhub.issuer keygen-wrap --out skillpod-release-wrap.key
python -m pip install . pyinstaller==6.20.0
python -m tools.build_commercial --public-key skillpod-issuer.pub --wrap-key skillpod-release-wrap.key --dist dist-commercial
```

在 Windows 上构建，产物分别位于 `dist-commercial/runtime/SkillPod.exe`、`dist-commercial/operator/SkillPodSigner.exe`。不带正式发行配置的公开构建拒绝打开商业包。客户版内置发行公钥和软件包装密钥；不信任 U 盘旁置公钥，也不使用运行时环境变量提供密钥。不要把软件包装密钥当作不可导出的硬件密钥。

先一次性发布某个包版本，再针对每只盘签发实际买的版本。以下示例命令均在**发行端**执行：

```powershell
.\dist-commercial\operator\SkillPodSigner.exe pack-commercial --manifest examples/local-commercial/manifest.json --allowlist examples/local-commercial/owned-files.json --source examples/local-commercial/owned --signing-key skillpod-issuer.key --content-key video-content.key --out video-demo.skillpack
.\dist-commercial\operator\SkillPodSigner.exe sign-usb --root E:\ --pack video-demo.skillpack --content-key video-content.key --signing-key skillpod-issuer.key --wrap-key skillpod-release-wrap.key
```

`sign-usb` 读取目标 USB 自有指纹，检查发布包和内容密钥，只写 `E:\skillpod\packs\<id>\<version>.skillpack` 与 `E:\skillpod\licenses\<id>\<version>.grant`。发布包验签通过才签发。授权最后写入，复制中断不应留下可用授权；重复签同一份可复验，不覆盖冲突的同号版本。保留独立订单记录，许可证不写真实姓名、购买账号或支付资料。换到新盘要按订单重新签发；离线授权不自动作废旧盘，不声称有远程吊销。

## 先拷贝，再运行 SkillPod 注册机

把订单对应的 `.skillpack` 文件提前复制到 `E:\skillpod\incoming\`，再在**发行端电脑**运行：

```powershell
.\dist-commercial\operator\SkillPodSigner.exe sign-staged --root E:\ --signing-key C:\SkillPod-keys\issuer.key --wrap-key C:\SkillPod-keys\wrap.key --select video-demo.skillpack C:\SkillPod-keys\video-content.key --select office-demo.skillpack C:\SkillPod-keys\office-content.key
```

每组 `--select` 选一个文件名和它在发行电脑上的内容密钥。注册机不签同目录未选择的包，先检查所选包的签名、版本及配对密钥，再逐包写入。正式文件通过同目录临时文件提交，避免磁盘写入中断时留下半截正式包或授权。不是跨多个包的事务：如果中途拔盘或磁盘写入出错，已经完成的授权保留；重新连接同一盘后可重跑。输入区文件会保留，确认完成后可手动清理输入区的副本，不影响已签包。注册机、签名私钥、包装密钥和每包内容密钥不得交给客户；客户盘只需要客户版、正式包和该盘的授权。

## 与 AGENT U 盘预装技能共用

使用有权分发的依赖目录副本，不能把用户 U 盘当作发行源。在商业包清单中用官方 Skill 名声明依赖，`requires` 写工作流实际需要的相对文件，不把公开依赖混入自研白名单。例如下面的路径只是验收示例，正式包应按发布的 HyperFrames 目录填写：

```json
"public_dependencies": [
  {"id": "hyperframes", "requires": ["references/render.md"]}
]
```

运行 `pack-commercial` 时加 `--public-source <公开依赖源目录>`。可用 `examples/local-commercial/manifest-with-dependency.json` 与 `examples/local-commercial/public-test-fixtures` 做模拟演练。这里的 HyperFrames 是同名合成验收件，不是可出片的实际依赖。目录布局为 `<公开依赖源目录>/hyperframes/SKILL.md`，随附实际需要的引用文件、适用许可证及 NOTICE。公开备用内容与自研密文共用发行签名，但不加密；不改变原公开 Skill 的许可。只要公开 Skill 作为预装项已被**将要运行的 Codex 实例**识别、启用，且符合声明的文件需求，SkillPod 就直接复用其原路径，不会安装第二份。查不到该技能，才把随包备用版本放入当前临时会话，退出后移除；出现禁用、重名或缺少声明文件时停止并提示，不覆盖旧件，也不静默切成备用。Codex 实际发现的路径会复检。该机制检查技能入口及引用文件，不替代 HyperFrames/Remotion CLI、Node、浏览器、素材及最终成片的端到端验证。

用 AGENT 的预装技能时，CLI 启动必须使用 AGENT 原来的 Codex 配置，而不是另一个本机默认配置。可将实际使用的原生 `codex.exe` 与实际 `CODEX_HOME` 传给 SkillPod：

```powershell
.\SkillPod.exe commercial run --collection video-demo --version 1.0.0 --codex "<AGENT 实际使用的 codex.exe>" --codex-home "<AGENT 实际使用的 CODEX_HOME>"
```

两者由对应 AGENT U 盘版本决定，不能把示例占位符当成固定路径；若从已经设置相同 `CODEX_HOME` 的环境启动，可继承其设置。SkillPod 不读取或共用 AGENT 的签名或许可证，也不会猜测哪个配置属于 AGENT。旧包无依赖声明，继续按旧方式启动。

## 客户启动

把**客户版**放到 `E:\skillpod\SkillPod.exe`。直接打开显示当前盘确实有授权的商业包，详情页可选择已购版本并启动 Codex CLI；不会列出仅复制但未签发的包。若要用 AGENT 原有 Codex 环境，从发行时提供的快捷方式或批处理用以下方式打开界面：

```powershell
.\SkillPod.exe ui --codex "<AGENT 的 codex.exe>" --codex-home "<AGENT 的 CODEX_HOME>"
```

也可以不打开目录，直接通过同目录的 SKU 定制命令启动：

```bat
@echo off
"%~dp0SkillPod.exe" commercial run --collection video-demo --version 1.0.0
if errorlevel 1 pause
```

默认在 PATH 找 Codex CLI；也可用 `--codex "C:\path\codex.exe"` 显式指定。默认从自身盘符找授权；从电脑安装目录启动可用 `--root E:\` 指定。SkillPod 不改变 AGENT 的程序、账号或开发环境。默认给会话提供用户目录下的 `SkillPod-Output`，也可在详情页指定已存在的目录，或用 `--workspace` 指定。专用会话目录正常退出即删除，成片和项目输出放在外部工作目录，不放在临时会话根目录。授权通过后仅向本次独立会话写入解密文件。正常退出清理，异常后可用 `commercial cleanup` 只清理临时文件。拔盘或更换介质触发检查和退出。

## 对客户授权的约束

签名授权绑定 SkillPod 自己现场观察到的物理 USB 序列与卷序列派生的指纹，并绑定包名、版本、包摘要。盘符和 Windows 用户不参与。解包还要通过发布包自己的签名。原 AGENT 已签盘不是 SkillPod 许可。普通复制到不同盘、复制其他或更新版本，都不应解锁。普通 U 盘不是硬件加密锁，不承诺防设备身份造假、逆向密钥或获准使用期间提取明文。

## 发行验收

云端验证两套模拟盘、普通无 AGENT 结构盘签发、版本隔离、跨盘复制拒绝、旧文件不变、发行端密钥分离、会话退出和真实 Codex CLI 的作用域。生产放行前还须在 Windows 用实际 USB 做同盘换电脑、换盘符、第二只实盘复制拒绝、拔盘关闭和标准用户读取设备信息，后者不能由 mock 替代。仓库里的 Windows EXE 基础测试只验证没发行配置不解锁和遗留清理，不冒充真盘测试。
