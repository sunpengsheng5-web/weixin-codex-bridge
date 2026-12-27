# 微桥 v0.4.0-rc.1 · Windows x64 候选版

**[下载 Windows 便携包](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.4.0-rc.1/Weiqiao-Windows-x64-portable.zip)**　[安装脚本](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.4.0-rc.1/install-preview.ps1) · [校验清单](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.4.0-rc.1/SHA256SUMS.txt) · [构建信息](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.4.0-rc.1/release.json) · [全部附件](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.4.0-rc.1)

[中英文下载页](https://sunpengsheng5-web.github.io/weixin-codex-bridge/download/#preview) · [English guide](../README.en.md)

Windows x64 ZIP 共 40,779,689 字节。SHA-256 为 `6946b2bff25136bddbc94f0135d37fa3c9a8f74e2ee6ea440b2a00f11e331635`。只接受 v0.4.0-rc.1 对应的安装脚本和压缩包。

从 v0.3.0 升级前，等当前任务结束并从托盘退出旧版。两版共用当前 Windows 用户的微信绑定。升级后新增的待确认任务、只读权限和文件授权需要新版识别，避免交替使用旧版。已有登录启动指向旧程序时，请先从旧版关闭登录启动，再从新版按需打开。

## 安装与检查

可以将下面这句话发给能在本机执行操作的智能体。手动安装请从第 1 步开始。

```text
请按 https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/docs/preview.md 帮我校验、安装并启动微桥 v0.4.0-rc.1 候选版。
```

智能体安装时，请从本页链接下载同一候选版的 ZIP、脚本和校验清单。核对两份文件的 SHA-256 并检查脚本后再运行。已有实例时保留当前任务，提醒用户从托盘退出旧版。保持系统安全设置和登录自启不变，扫码及授权由本人完成。

1. 核对可信分发渠道提供的 `SHA256SUMS.txt` 和 `release.json`。程序尚未做 Windows 发布者签名。用 PowerShell 执行 `Get-FileHash -LiteralPath .\Weiqiao-Windows-x64-portable.zip -Algorithm SHA256`。摘要不同请停止。
2. 完整解压 ZIP，双击 `Weiqiao\Weiqiao.exe`。也可在确认来源并检查脚本后，将 `install-preview.ps1` 和 ZIP 放在同一目录，执行 `& .\install-preview.ps1`。安装器优先读取同目录的 ZIP，只接受构建时固定的包和文件清单。可加 `-NoLaunch -NoShortcut` 仅安装和自检。
3. 在「帮助 → 关于」核对版本和提交前 12 位。完整提交、包大小、源代码与文件树摘要见 `release.json`。程序内部保留 `_internal/build-info.json`。签名、安装包摘要和微信授权是独立检查。
4. 首次使用由本人扫码和确认权限。已绑定时先找右下角的微桥托盘图标。用本人微信私聊发「状态」，核对项目。这个操作不调用模型。使用智能体需自行安装并登录对应客户端。

如需恢复原来安装的稳定版，请先在候选版处理完待确认、排队和回传，核对渠道权限并关闭登录启动，然后从托盘退出。使用安装脚本升级且保留 v0.3.0 原安装目录时，可执行 `& .\install-preview.ps1 -RestoreStable`。此操作会核对原稳定版文件，只把候选版的开始菜单快捷方式指回旧版。账号数据和程序目录均保留，程序不会自动启动。手动解压的用户可直接选择原程序。旧版无法识别候选版的新任务状态，切勿在有待处理任务时降级。

## 手机操作

| 需要做什么 | 在私聊中发送 |
| --- | --- |
| 选项目或原会话 | 发「项目」或「会话」后回数字。查一次「状态」不影响选择 |
| 翻页和交办任务 | 从 v0.4.0-rc.2 起，发送「搜索 网站」后可回「下一页」「上一页」。5 分钟内可回「第一个，检查构建」，接续这一页显示的会话 |
| 追问 | 直接发下一句。「好了吗」「上一条做完了吗」「？」只查进度 |
| 电脑已移动会话 | 收到目录选择后回「1」跟随电脑，回「2」在原目录新开会话，或回「取消」 |
| 断线恢复 | 发「待确认」查看。回「继续」仅执行这条待确认任务。「取消」放弃 |
| 取回结果 | 「上次结果」「任务记录」「结果 3」或「补发结果」。补发不再调用模型 |
| 发送文件 | 首次从当前项目回传时回「允许」。项目外的文件每次单独确认，回「发送」 |
| 限制用量 | 「今日用量」分别列出尝试、提交、预留与未知。电脑端可设每日上限 |
| 检查定时任务 | 「定时列表」查计划，「定时记录」查最近 8 条执行记录。收到补做提示后回「补做 3」只执行一次 |

- 电脑端可从「帮助 → 连接诊断」查看服务器响应、收到微信消息、文字发送成功的时间。复制只包含固定的状态字段。公开反馈前请检查并按需隐去时间。
- 微信是主账号。钉钉、飞书、Telegram、Discord 和 Slack 可选择共用会话或仅查看忙闲。手动配置时，用本人私聊向机器人发送电脑显示的 6 位数字。换号或移除账号后，待发内容不转给新账号。
- 只绑定本人控制的私聊。共用会话可读写本机项目、查看会话并操作队列，其他渠道能在同一会话使用前文。仅状态模式不会显示路径、任务内容或结果。旧版已保存的个人账号保留原权限，可从对应图标改成仅查看状态。
- 普通 Codex 任务接续本机原生会话。可点「在 Codex 中打开」。工具返回、状态和编号等控制消息不写入模型对话。Claude Code 与 DeepSeek 入口只接收文字。
- 关闭窗口后留在托盘。主账号暂时收不到有效响应时，新任务会暂停。微信授权过期时需要本人重新扫码。定时任务超过 15 分钟会记为错过，在恢复后通知。
- 保留历史时，错过不足一天的普通定时任务可在本机发现后 30 分钟内由微信主账号在原项目补做一次。多日错过只补最近一次，日程不变。文件交付不提供补做。清理历史也会移除补做选项，保留原生会话、已保存的文件、待确认和待回传的任务。

## 验收范围

离线测试覆盖临时账号、模拟消息、Windows 界面和本地回环模型。真实平台的网络、授权、手机收发和实际模型用量需在本人环境单独验证。项目源码与许可见 [GitHub 仓库](https://github.com/sunpengsheng5-web/weixin-codex-bridge)。
