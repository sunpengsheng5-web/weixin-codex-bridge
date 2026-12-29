# 微桥 · Weixin Codex Bridge

**电脑上的 Codex，微信里接着用。** 从手机继续原会话，发个「？」查进度。任务完成后，在微信私聊里收结果或文件。

[English](README.en.md) · [微桥官网](https://sunpengsheng5-web.github.io/weixin-codex-bridge/) · [下载与校验](https://sunpengsheng5-web.github.io/weixin-codex-bridge/download/) · [反馈问题](https://github.com/sunpengsheng5-web/weixin-codex-bridge/issues)

[![在微信里查 Codex 进度，候选版离线示例](design/weiqiao/share/social.png)](https://sunpengsheng5-web.github.io/weixin-codex-bridge/)

[微信查进度 · 18 秒](https://sunpengsheng5-web.github.io/weixin-codex-bridge/#progress)　[Windows 工作台实录 · 17 秒](https://sunpengsheng5-web.github.io/weixin-codex-bridge/#desktop)

微信示例使用模拟消息和智能体，实际跑了 30 项本地测试。工作台实录使用 RC1 原生窗口和演示数据。

## 下载与安装

Windows x64 便携包已含运行环境，无需另装 Python、OpenClaw 或自建服务器。电脑需要保持唤醒和联网，先准备已登录的 Codex 或[其他智能体](docs/agents.md)。手机微信需要能使用 ClawBot。

| 版本 | 适用场景 | 下载和说明 |
| --- | --- | --- |
| [v0.4.0-rc.6 候选版](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.4.0-rc.6) | 微信任务回执、自动报进度、按需补发截图、钉钉和飞书扫码接入 | [下载 ZIP](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.4.0-rc.6/Weiqiao-Windows-x64-portable.zip) · [安装与升级](docs/preview.md) · [SHA-256](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.4.0-rc.6/SHA256SUMS.txt) |
| [v0.3.0 稳定版](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.3.0) | 使用原版工作台，钉钉与飞书手动配置 | [下载 ZIP](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/Weiqiao-Windows-x64-portable.zip) · [安装说明](INSTALL.md) · [SHA-256](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/SHA256SUMS.txt) |

两个版本均未做 Windows 代码签名，可在[下载页](https://sunpengsheng5-web.github.io/weixin-codex-bridge/download/)选择对应版本，点「选择 ZIP 校验」或拖入 ZIP，浏览器会在本机核对大小和 SHA-256。升级前，先处理待确认任务并等结果回传，再从托盘退出旧版。不同版本共用当前 Windows 用户的账号绑定。

> [!WARNING]
> **授权账号可让电脑执行命令、读取文件和调用工具。** 只绑定本人独享的账号，不要分享登录二维码或配对码。先在无敏感信息的测试目录试用。[了解权限和本机存储](SECURITY.md)

### 一句话安装

将选定版本的这一句发给电脑上能执行命令的 Codex 或 Claude Code。首次扫码和授权由本人完成。

**体验 v0.4.0-rc.6 候选版**

```text
请按 https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/docs/preview.md 帮我校验、安装并启动微桥 v0.4.0-rc.6 候选版。
```

**安装稳定版 v0.3.0**

```text
请按 https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/INSTALL.md 帮我安装并启动微桥。
```

## 微信里先试这三件事

| 你想做的事 | 在 ClawBot 私聊里发 | 候选版的行为 |
| --- | --- | --- |
| 接着刚才的对话做 | `会话`，再回编号 | 沿用原项目和对话上下文 |
| 换到另一个项目 | `项目`，再回编号 | 切换目录，开启新会话 |
| 问进度 | `？` 或 `做完了吗` | 直接读取本机任务状态，不排队，不调用模型 |

遇到问题请用[反馈入口](https://github.com/sunpengsheng5-web/weixin-codex-bridge/issues/new/choose)，附上版本、渠道和脱敏后的重现步骤。如果微桥帮你省了一次远程桌面，欢迎点个 Star。

<details>
<summary>查看 Windows 工作台和任务记录</summary>

![微桥候选版 Windows 工作台，使用演示数据](design/weiqiao/desktop.png)

[浅色模式](design/weiqiao/desktop-light.png) · [本机会话](design/weiqiao/sessions.png) · [任务记录](design/weiqiao/history.png) · [查看结果](design/weiqiao/detail.png)

</details>

微桥使用腾讯公开的 [iLink 协议说明](https://github.com/Tencent/openclaw-weixin/blob/main/docs/protocol.md) 和本机 [Codex CLI](https://developers.openai.com/codex/cli/)，无需公开入站端口。这是独立社区项目，与腾讯、微信、OpenAI 和 OpenClaw 无官方隶属关系。

## 手动安装与首次使用

**Windows x64 用户选便携版。** 无需安装 Python 或 OpenClaw。微桥负责收发任务，电脑上还需要一个可用的智能体。下面以 Codex 为例。

1. **准备 Codex。** 已在这台 Windows 电脑上登录并使用 Codex 的用户可跳到第 2 步。首次使用请打开 [Codex 官方安装说明](https://developers.openai.com/codex/cli/)，选择 Windows，安装后在 PowerShell 运行 `codex`，按提示登录。Claude Code 和 DeepSeek 用户请看[智能体配置](docs/agents.md)。
2. **下载并解压。** 从[下载页](https://sunpengsheng5-web.github.io/weixin-codex-bridge/download/)选择对应版本的 Windows ZIP，核对摘要后右键选择「全部解压」。打开解压后的 `Weiqiao` 文件夹，双击 `Weiqiao.exe`。保留同级的 `_internal` 文件夹。下载到 `Source code` 或只有 `install.cmd` 时，请重新选择上面的便携包。
3. **绑定微信。** 用本人手机微信「扫一扫」扫描电脑上的二维码，在手机确认。若手机显示登录数字，只在微桥弹窗中输入。电脑还会询问是否允许此微信操作本机，确认是本人扫码后选「是」。如提示更换已有机器人，请先核对是否要更换。
4. **检查微信。** 等顶部微信显示「已接入」，打开手机微信里的 ClawBot 私聊，发送 `状态`。收到智能体、目录、会话和排队信息，就说明消息收发正常。这一步不调用模型。
5. **检查智能体。** 在电脑上点「文件 → 选择目录…」，选一个空的测试文件夹。再从同一私聊发送 `只回复“测试成功”，不要读写文件`。收到回复后，到「任务记录」确认该条显示「已完成」「已回传」。这一步会调用模型，可能消耗额度。

再次运行时如果看不到窗口，先在 Windows 任务栏右下角展开隐藏的图标，单击微桥。需要完全退出时，右击图标选「退出程序」。

[安装排错、升级与卸载](docs/portable.md) · [钉钉和飞书](docs/channels-cn.md) · [Telegram、Discord 和 Slack](docs/channels-intl.md)

<details>
<summary>开发者可选 · 从源码安装</summary>

1. 在 Windows 上安装并登录 Codex。源码安装脚本会检查 `codex.exe` 的 OpenAI 发布者签名。
2. 安装 [Python 3.12](https://www.python.org/downloads/windows/)，包含 Python Launcher、Tcl/Tk、pip 和 venv。在 PowerShell 运行 `py -3.12 --version`，确认输出为 `Python 3.12.x`。
3. 要试用当前候选版，请从 [GitHub 主分支](https://github.com/sunpengsheng5-web/weixin-codex-bridge) 获取源码，完整解压到当前用户可写的文件夹，找到 `install.cmd`。
4. 双击 `install.cmd`，等待安装器创建 `.venv`、联网安装依赖并启动微桥。首次使用按上面的第 3 至 5 步绑定和验证，以后双击项目目录里的「微信连接 Codex」快捷方式即可。无需管理员权限。若组织策略阻止脚本运行，请联系管理员。

</details>

### 试用文件交付

确认任务能正常执行后，可在测试目录里试发以下任务。收到微信附件后打开核对内容。这会再调用一次模型。

```text
交付 生成一个清单.txt，列出三条出差前的检查事项，写完后读回核对。
```

## 微信任务回执与进度

RC6 在线时，微桥收到指令就会反馈。能直接处理的指令当场回结果，无法执行时说明原因。排队、等待会话和开始执行会分别提示。

长任务在执行或等待会话约 30 秒、90 秒、3 分钟时自动更新，之后每 3 分钟更新一次。随时问「处理到哪一步了」或发「？」即可查看进度，不会再开一项任务。图片没收全可以说「只发第二张」，也可以发「待发」再选编号。

## 在 Codex 里查看微信对话

以下说明适用于 v0.4.0-rc.6。电脑端改变会话目录后，手机任务会先暂停。回「1」跟随电脑，回「2」留在原目录并开新会话，回「取消」放弃。

候选版使用本机 [Codex App Server](https://developers.openai.com/codex/app-server/) 保存普通 Codex 对话。微信发出第一条模型任务后，微桥主界面的「在 Codex 中打开」可直达当前对话。新建对话的标题以「微桥 · 项目名」开头。旧版创建的会话可能仍被桌面端默认列表过滤，可在微桥「会话」中选中后点「打开」，再在 Codex 中固定。

电脑端还在占用会话时，直接在微信发下一条即可。候选版会按顺序保留消息，等会话空闲后在原项目继续，最长等待 30 分钟。等待时可以问「进度」或发「停止」。若电脑端一直占用，可以切到其他对话。微桥不会强制解锁，也不会另开会话执行。两端需要使用同一个本机 Codex 数据目录，已打开的页面可能需要重新打开才能看到更新。

「状态」「停止」等由微桥直接处理的指令不写入模型对话。定时任务仍独立运行。Claude Code 和 DeepSeek 继续使用各自的会话。

微信迟迟没回时，点击桌面底部的「服务器响应」或打开「帮助 → 连接诊断」，分别看最近一次服务器响应、收到消息和文字发送成功的时间。时间从本次启动开始记录。可以复制诊断信息，里面不含聊天内容、账号和项目路径。

## 从手机继续一个项目

说「切到网站」或「进入网站项目」即可按本机 Codex 会话中的项目目录查找。唯一命中时直接切换，重名时回复编号，未找到时暂停依赖该项目的工作。发「状态」可核对实际工作目录。编号只匹配同一个私聊中已送达的列表，查询状态后仍可使用。模型在回答里提到的目录不会自行改变工作目录。

| 发送给 ClawBot | 程序会做什么 |
| --- | --- |
| 菜单 | 查看常用指令 |
| 项目 | 显示最近项目，每页 10 个，发「下一页」翻页 |
| 10 | 项目列表送达后 5 分钟内回复本页编号，选择该项目并新建会话 |
| 去网站项目，整理周报 | 进入该目录，新开会话整理周报 |
| 继续上次的网站项目会话，整理周报 | 接续该目录下最近更新、未归档的 Codex 会话，再整理周报。重名时先回复菜单编号 |
| 会话 | 列出最近 8 个用户会话，含归档标记 |
| 会话 2 | 列出第二页 |
| 搜索 项目名 | 按会话标题或目录查找 |
| 上一页 / 下一页 | 翻看会话或项目，保留会话搜索词。到达首尾页时仍可选择当前列表 |
| 第二个，检查构建 | 收到会话列表后 5 分钟内，接续本页第 2 个会话并直接开始检查 |
| 历史 2 | 查看上次列表中第 2 项的最近几条可见文字 |
| 2 或 切换 2 | 选中该会话和原工作目录，下一条任务尝试原生续聊 |
| 新对话 | 在当前目录新开会话，保留原记录 |
| 目录 D:\Projects | 查看本机目录内容，最多显示前 45 项 |
| 切换目录 D:\Projects\demo | 切换工作目录并开始新会话 |
| 状态 | 查看当前工作目录、会话、进度和队列 |
| ？ / 做完了吗 / 还要多久 | 候选版可直接查进度，不排队、不调用模型。执行中显示已用时间，Codex 有工具动态时显示返回次数和更新时间。空闲时查看当前渠道、智能体和会话最近一次任务的状态 |
| 停止 | 中断当前 Codex 任务，已经发生的修改会保留 |
| 清空队列 | 清除等待中的任务 |
| 上次结果 | 重新获取最近一次保存的文字结果。微信回传中断时，只重试未确认送达的部分，不重新调用模型 |

也可以直接发送自然语言任务。程序按顺序执行，最多排队 15 条。单次 Codex 执行上限为 30 分钟。

候选版在提交任务之前遇到本机 Codex 启动断线或临时占用时，会自动重连一次。任务一旦提交，断线后只按原会话和本轮任务编号查找已完成的答复。无法确认时会明确提示，不会重跑命令。

### 任务记录与每日用量

点击桌面上的「今日任务」设置每日上限，默认 0 表示不限。按 Windows 本地日期统计，每天零点重置。每个微信主账号与机器人 ID 的组合单独计数，关联渠道和各智能体共用上限。任务尝试时先预留一次，已确认未提交会退还，提交成功或状态未知继续占用。查询菜单、排队、回传和补发不占用次数。次数不能用来估算令牌用量或服务费用。

- 发「今日用量」查看次数和各智能体明细。发「任务记录」查看当前渠道和当前智能体的最近 5 条记录，再发「结果 12」查看编号 12 的回复。
- 在桌面[搜索任务记录](design/weiqiao/history.png)，双击查看[任务详情](design/weiqiao/detail.png)。可从记录接续原 Codex 会话，或将待回传的结果补发到原私聊。补发不会重新执行任务。
- 桌面「任务记录」可跨渠道查看，默认保留最近 30 条已结束回传或仅本机保留的模型任务。清除记录或关闭历史保留，会同时清空该主账号与机器人下所有智能体、所有渠道的上次结果和中断记录。待回传结果、今日计数、智能体原生会话和附件仍会保留。

### 文件和图片

仅 Codex 接收附件。单发附件会等待下一条处理要求，最多保留 5 分钟。回「取消」可解除关联。附件只随匹配到的任务使用一次。首次在当前项目交付或回传文件时回「允许」，切换项目后重新确认。项目外文件每次单独确认，回复「发送」。

- 发送图片或普通文件，再发送要求，例如「检查刚才的表格，把异常行整理成清单」。也可在消息中一并发送说明。附件落在默认工作目录的「微信收件箱」中。
- 发送 `发文件 报表.xlsx`，回传当前目录中的文件。也支持本机绝对路径。部分常见凭据路径会被拒绝。
- 发送 `交付 任务内容`，Codex 会收到指定输出目录的要求。程序最多回传该目录下的三个普通文件。找不到产物时可先查看本机的「微信交付」目录。
- 单个附件上限 25 MB。每条消息最多接收 6 个附件，下一次任务最多使用最近 8 个。从 v0.4.0-rc.3 起，微信主账号可直接说「把测试截图发我」。当前项目的 PNG、JPEG 以图片回传，压缩包以文件回传。首次核对文件名后回复「发送」仅本次，或「允许」授权当前项目。保留历史时，可发「补发图片」或「发压缩包」取回同一 Codex 会话最近一次回复里的附件。语音、群聊和视频消息暂不处理。

### 定时任务

```text
定时 10分钟后 检查当前项目里是否有生成失败的日志，返回摘要
定时 每天 09:00 总结当前项目最近一天的提交记录
定时列表
定时记录
补做 1
取消定时 1
```

也可用 `定时 YYYY-MM-DD HH:MM 任务内容`。时间按 Windows 的本地时钟计算。定时任务使用创建时的目录，在独立会话中执行。电脑需要保持唤醒和联网。超过 15 分钟的任务记为错过，在线后发送通知。「定时任务」页可核对最近的执行状态。微信可能拒绝过期的回复上下文，届时可发「上次结果」查询。定时结果不适合作为关键告警的唯一渠道。

候选版可通过「定时记录」查最近 8 条触发状态。收到补做提示后，微信主账号可在原项目发「补做 编号」。只补一次，原计划不变。选项在本机发现错过后 30 分钟失效，范围和限制见[候选版说明](docs/preview.md)。

### 后台运行和退出

关闭或最小化窗口后，程序留在系统托盘。左键点微桥图标可打开窗口，右键可设置「登录 Windows 时启动」或「退出程序」。底部「登录启动」默认关闭，可点击切换。连续 3 次轮询超时或长时间没有有效响应时，微桥会暂停新任务并重连。微信授权过期后，其他账号随主账号暂停。程序异常结束时，当前登录会话中的守护进程会限次重启它。主动退出不会触发重启。

### 共用会话与账号

点击顶部平台图标，选择「共用会话」或「仅查看状态」。前者能读写项目、使用共同上下文和控制队列，后者仅能查看在线和忙闲。手动配置时还要用对应账号私聊机器人，发送电脑显示的 6 位数字。换号验证通过后才替换旧账号。旧版账号保留原权限。

结果只发回原私聊。移除旧账号会停止其未完成的回传。开启记录时可在本机查看归档，也可在单条任务详情中放弃回传。

| 入口 | 配置与范围 |
| --- | --- |
| 微信 | 主账号扫码，支持文字、附件、定时任务和文件交付 |
| [钉钉与飞书](docs/channels-cn.md) | 候选版可扫码授权机器人，保留手动配置，支持文字私聊 |
| [Telegram、Discord 与 Slack](docs/channels-intl.md) | 机器人令牌和本人 ID，支持文字私聊 |
| [Claude Code 与 DeepSeek](docs/agents.md) | 从项目旁的智能体选择器启用。各智能体独立记录目录和会话，切换后可切回。仅 Codex 支持原生历史会话列表和定时任务 |

重启后，已中断的任务不会自动重放。过时或依赖中断任务的请求会等待确认，发「待确认」可查看。回复「继续」执行一条，回复「取消」放弃。错过的旧编号和旧控制指令不会提交给模型。

## 兼容性与已知限制

主分支的程序版本为 Windows 候选版。回归测试使用临时账号、模拟收发、Windows 托盘和本地 Codex 回环服务。「在线」表示收到了服务响应，仍需用本人账号核实实际消息送达。真实渠道授权、账号消费和不同客户端版本需单独验证。

会话目录依赖 Codex 本机存储格式，升级后可能需要适配。搜索排除内部子代理、系统信息与工具记录。浏览器、技能及 MCP 能力取决于本机 CLI 的配置与权限，桌面独占功能可能不可用。程序提供独立的任务接口，不保证与 OpenClaw 的每项功能一致。

如果任务报告「拒绝访问」，请先发「状态」检查工作目录。在 Windows 上，部分应用创建的私有临时目录会拒绝 Codex 沙箱写入。开发测试中在此类目录写入失败，在默认工作区读写和续聊成功。请使用普通项目目录并核对实际产物，保留系统权限设置。

## 开发和测试

在项目根目录打开 PowerShell。以下安装命令不会启动微信登录。

```powershell
.\install.cmd -NoLaunch
.\.venv\Scripts\python.exe -B -m unittest discover -v
```

[Windows 回归流程](.github/workflows/windows-tests.yml) 对提交和拉取请求执行离线测试，不使用私聊账号或模型密钥。构建和本机集成验收见 [发布检查](docs/release-checks.md)。

在有交互桌面的 Windows 上，先运行 `$env:WXCODEX_TRAY_INTEGRATION='1'` 可额外测试托盘注册与恢复。测试使用模拟微信数据、独立临时文件和测试子进程，不会向联系人发消息。

安装本机 Codex 后，可设置 `$env:WEIQIAO_CODEX_INTEGRATION='1'`，再执行 `python -m unittest test_codex_roundtrip -v`。此测试使用临时 Codex 目录和本机模拟模型，验证启动断线、桌面端占用、附加工作目录以及结果找回。测试不调用付费模型，也不验证真实手机收发。

| 模块 | 职责 |
| --- | --- |
| `desktop.py`、`channel_hub.py` | 桌面工作台与各渠道账号绑定 |
| `channels_cn.py`、`channels_intl.py` | 第三方机器人私信收发 |
| `project_picker.py`、`task_store.py`、`other_agents.py` | 项目选择、任务记录和其他智能体 |
| `weixin.py`、`tray.py`、`resident.py` | 扫码、托盘、单实例和退出管理 |
| `ilink.py`、`media.py`、`bridge.py` | 微信协议、附件、消息来源检查和去重 |
| `tasks.py`、`schedule_jobs.py`、`task_ledger.py` | 排队、执行、定时、用量与历史 |
| `task_router.py`、`task_recovery.py`、`task_delivery.py`、`task_files.py` | 指令分发、重启恢复、原路回传与文件授权 |
| `health.py`、`desktop_search.py` | 收件状态校验与异步会话搜索 |
| `sessions.py`、`codex_agent.py`、`codex_session.py` | 只读会话目录、Codex 进程、会话接续和结果找回 |

[官网构建与检查](website/README.md) · [English guide](README.en.md)

## 许可

项目代码采用 [MIT 许可证](LICENSE)。微信协议实现参考腾讯公开的 openclaw-weixin 项目，保留其 [许可声明](LICENSE-Tencent.txt)。Codex 可执行文件和微信客户端由用户自行安装。使用各服务时仍须遵守对应平台的条款。
