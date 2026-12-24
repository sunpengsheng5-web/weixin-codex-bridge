# 微桥 · Weixin Codex Bridge

在手机上交办任务，在 Windows 上查看进度。先用微信 ClawBot 绑定本机，再按需接入其他私聊渠道。发「去网站项目，检查最近的修改」即可选项目并继续工作。

## 一句话安装

在 Windows x64 电脑上，把下面这句发给能执行本机命令的 Codex、Claude Code 等智能体。

```text
请按 https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/INSTALL.md 帮我安装并启动微桥。
```

智能体会[下载、校验、安装并启动微桥](INSTALL.md)。首次使用时，请本人用微信扫码、在电脑上确认授权。已有实例会继续运行。无需管理员权限、Python 或 OpenClaw。

**[手动下载 v0.3.0 · Windows x64 便携版](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/Weiqiao-Windows-x64-portable.zip)**　完整解压后运行 `Weiqiao.exe`。程序未签名，请核对 [SHA-256 校验值](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/SHA256SUMS.txt)。智能体客户端和账号需单独准备。

![微桥开发版工作台，使用演示数据](design/weiqiao/desktop.png)

开发版跟随 Windows 应用模式切换[浅色](design/weiqiao/desktop-light.png)和深色界面，增加了[钉钉与飞书扫码接入](docs/channels-cn.md)。公开下载的 v0.3.0 仍使用原界面和手动配置。

[发布说明](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/latest) · [任务记录](design/weiqiao/history.png) · [安全与隐私](SECURITY.md) · [报告问题](https://github.com/sunpengsheng5-web/weixin-codex-bridge/issues)

这是一个独立社区项目，与腾讯、微信、OpenAI 及 OpenClaw 均无官方隶属关系。它使用腾讯公开的 [iLink 协议说明](https://github.com/Tencent/openclaw-weixin/blob/main/docs/protocol.md) 和本机 [Codex CLI](https://developers.openai.com/codex/noninteractive/)。不需要 OpenClaw 网关、自建服务器或公网入站端口。

> [!WARNING]
> **扫码账号可以操作这台电脑。** 程序可以读取本机会话与文件，切换到其他工作目录，运行命令，发起网络请求，调用已配置的工具，并把结果发回微信。请使用本人独享的 Windows 账户和微信，先在无敏感数据的测试目录中试用。不要向他人展示二维码。详细边界见 [安全说明](SECURITY.md)。

## 手动安装与首次使用

**Windows x64 用户选便携版。** 无需安装 Python 或 OpenClaw。微桥负责收发任务，电脑上还需要一个可用的智能体。下面以 Codex 为例。

1. **准备 Codex。** 已在这台 Windows 电脑上登录并使用 Codex 的用户可跳到第 2 步。首次使用请打开 [Codex 官方安装说明](https://developers.openai.com/codex/cli/)，选择 Windows，安装后在 PowerShell 运行 `codex`，按提示登录。Claude Code 和 DeepSeek 用户请看[智能体配置](docs/agents.md)。
2. **下载并解压。** 点击 [Weiqiao-Windows-x64-portable.zip](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/Weiqiao-Windows-x64-portable.zip)，下载完成后右键选择「全部解压」。打开解压后的 `Weiqiao` 文件夹，双击 `Weiqiao.exe`。保留同级的 `_internal` 文件夹。下载到 `Source code` 或只有 `install.cmd` 时，请重新选择上面的便携包。
3. **绑定微信。** 用本人手机微信「扫一扫」扫描电脑上的二维码，在手机确认。若手机显示登录数字，只在微桥弹窗中输入。电脑还会询问是否允许此微信操作本机，确认是本人扫码后选「是」。如提示更换已有机器人，请先核对是否要更换。
4. **检查微信。** 等顶部微信显示「已接入」，打开手机微信里的 ClawBot 私聊，发送 `状态`。收到智能体、目录、会话和排队信息，就说明消息收发正常。这一步不调用模型。
5. **检查智能体。** 在电脑上点「文件 → 选择目录…」，选一个空的测试文件夹。再从同一私聊发送 `只回复“测试成功”，不要读写文件`。收到回复后，到「任务记录」确认该条显示「已完成」「已回传」。这一步会调用模型，可能消耗额度。

再次运行时如果看不到窗口，先在 Windows 任务栏右下角展开隐藏的图标，单击微桥。需要完全退出时，右击图标选「退出程序」。

[安装排错、升级与卸载](docs/portable.md) · [钉钉和飞书](docs/channels-cn.md) · [Telegram、Discord 和 Slack](docs/channels-intl.md)

<details>
<summary>开发者可选 · 从源码安装</summary>

1. 在 Windows 上安装并登录 Codex。源码安装脚本会检查 `codex.exe` 的 OpenAI 发布者签名。
2. 安装 [Python 3.12](https://www.python.org/downloads/windows/)，包含 Python Launcher、Tcl/Tk、pip 和 venv。在 PowerShell 运行 `py -3.12 --version`，确认输出为 `Python 3.12.x`。
3. 下载 [weixin-codex-bridge-v0.3.0.zip](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/weixin-codex-bridge-v0.3.0.zip)，完整解压到当前用户可写的文件夹，打开 `weixin-codex-bridge-v0.3.0`。
4. 双击 `install.cmd`，等待安装器创建 `.venv`、联网安装依赖并启动微桥。首次使用按上面的第 3 至 5 步绑定和验证，以后双击项目目录里的「微信连接 Codex」快捷方式即可。无需管理员权限。若组织策略阻止脚本运行，请联系管理员。

</details>

### 试用文件交付

确认任务能正常执行后，可在测试目录里试发以下任务。收到微信附件后打开核对内容。这会再调用一次模型。

```text
交付 生成一个清单.txt，列出三条出差前的检查事项，写完后读回核对。
```

## 在 Codex 里查看微信对话

源码版使用本机 [Codex App Server](https://developers.openai.com/codex/app-server/) 保存普通 Codex 对话。微信发出第一条模型任务后，微桥主界面的「在 Codex 中打开」可直达当前对话。新建对话的标题以「微桥 · 项目名」开头。旧版创建的会话可能仍被桌面端默认列表过滤，可在微桥「会话」中选中后点「打开」，再在 Codex 中固定。

电脑端还在占用会话时，直接在微信发下一条即可。源码版会按顺序保留消息，等会话空闲后在原项目继续，最长等待 30 分钟。等待时可以问「进度」或发「停止」。若电脑端一直占用，可以切到其他对话。微桥不会强制解锁，也不会另开会话执行。两端需要使用同一个本机 Codex 数据目录，已打开的页面可能需要重新打开才能看到更新。

「状态」「停止」等由微桥直接处理的指令不写入模型对话。定时任务仍独立运行。Claude Code 和 DeepSeek 继续使用各自的会话。

## 从手机继续一个项目

说「切到网站」或「进入网站项目」即可按本机 Codex 会话中的项目目录查找。唯一命中时直接切换，重名时回复编号，未找到时暂停依赖该项目的工作。发「状态」可核对实际工作目录。只有桥接程序刚发出的项目列表能用于编号切换。模型在回答里提到的目录不会自行改变工作目录。

| 发送给 ClawBot | 程序会做什么 |
| --- | --- |
| 菜单 | 查看常用指令 |
| 项目 | 显示最近项目，每页 10 个，发「下一页」翻页 |
| 10 | 项目列表送达后 5 分钟内紧接着回复本页编号，选择该项目并新建会话 |
| 去网站项目，整理周报 | 进入该目录，新开会话整理周报 |
| 继续上次的网站项目会话，整理周报 | 接续该目录下最近更新、未归档的 Codex 会话，再整理周报。重名时先回复菜单编号 |
| 会话 | 列出最近 8 个用户会话，含归档标记 |
| 会话 2 | 列出第二页 |
| 搜索 项目名 | 按会话标题或目录查找 |
| 历史 2 | 查看上次列表中第 2 项的最近几条可见文字 |
| 切换 2 | 选中该会话和原工作目录，下一条任务尝试原生续聊 |
| 新对话 | 在当前目录新开会话，保留原记录 |
| 目录 D:\Projects | 查看本机目录内容，最多显示前 45 项 |
| 切换目录 D:\Projects\demo | 切换工作目录并开始新会话 |
| 状态 | 查看当前工作目录、会话、进度和队列 |
| ？ / 做完了吗 / 还要多久 | 源码版可直接查进度，不排队、不调用模型。执行中显示已用时间，Codex 有工具动态时显示返回次数和更新时间。空闲时查看当前渠道、智能体和会话最近一次任务的状态 |
| 停止 | 中断当前 Codex 任务，已经发生的修改会保留 |
| 清空队列 | 清除等待中的任务 |
| 上次结果 | 重新获取最近一次保存的文字结果 |

也可以直接发送自然语言任务。程序按顺序执行，最多排队 15 条。单次 Codex 执行上限为 30 分钟。

源码版在提交任务之前遇到本机 Codex 启动断线或临时占用时，会自动重连一次。任务一旦提交，断线后只按原会话和本轮任务编号查找已完成的答复。无法确认时会明确提示，不会重跑命令。

### 任务记录与每日用量

点击桌面上的「今日任务」设置每日上限，默认 0 表示不限。按 Windows 本地日期统计，每天零点重置。每个微信主账号与机器人 ID 的组合单独计数，关联渠道和各智能体共用上限。普通任务、定时任务每启动一次模型任务记 1 次，失败、停止或中断也计入。查询菜单、排队和因达到上限而未启动的任务不计入。次数不能用来估算令牌用量或服务费用。

- 发「今日用量」查看次数和各智能体明细。发「任务记录」查看当前渠道和当前智能体的最近 5 条记录，再发「结果 12」查看编号 12 的回复。
- 在桌面[搜索任务记录](design/weiqiao/history.png)，双击查看[任务详情](design/weiqiao/detail.png)。可从记录接续原 Codex 会话，或将待回传的结果补发到原私聊。补发不会重新执行任务。
- 桌面「任务记录」可跨渠道查看，默认保留最近 30 条已回传的模型任务。清除记录或关闭历史保留，会同时清空该主账号与机器人下所有智能体、所有渠道的上次结果和中断记录。待回传结果、今日计数、智能体原生会话和附件仍会保留。

### 文件和图片

- 发送图片或普通文件，再发送要求，例如「检查刚才的表格，把异常行整理成清单」。也可在消息中一并发送说明。附件落在默认工作目录的「微信收件箱」中。
- 发送 `发文件 报表.xlsx`，回传当前目录中的文件。也支持本机绝对路径。部分常见凭据路径会被拒绝。
- 发送 `交付 任务内容`，Codex 会收到指定输出目录的要求。程序最多回传该目录下的三个普通文件。找不到产物时可先查看本机的「微信交付」目录。
- 单个附件上限 25 MB。每条消息最多接收 6 个附件，下一次任务最多使用最近 8 个。图片作为文件回传。语音、群聊和视频消息暂不处理。

### 定时任务

```text
定时 10分钟后 检查当前项目里是否有生成失败的日志，返回摘要
定时 每天 09:00 总结当前项目最近一天的提交记录
定时列表
取消定时 1
```

也可用 `定时 YYYY-MM-DD HH:MM 任务内容`。时间按 Windows 的本地时钟计算。定时任务使用创建时的目录，在独立会话中执行。电脑需要保持唤醒和联网。超过 15 分钟的过期任务会被跳过。微信可能拒绝过期的回复上下文，届时可发「上次结果」查询。定时结果不适合作为关键告警的唯一渠道。

### 后台运行和退出

关闭或最小化窗口后，程序留在系统托盘。左键点微桥图标可打开窗口，右键可设置「登录 Windows 时启动」或「退出程序」。默认不开启登录自启。网络中断后会重试。程序异常结束时，当前登录会话中的守护进程会限次重启它。主动退出不会触发重启。

### 共用会话与账号

点击顶部平台图标配置本人私聊账号，再次点击可更换账号。微信以外的五个渠道先验证新连接，成功后再保存并替换原账号。验证失败时保留原账号，可在本次运行中点「重试新账号」。微信主账号在线时，多个渠道使用同一智能体、工作目录、会话和串行队列。结果只回到发起请求的渠道。更换账号会使旧渠道的回复地址失效。仅将自己独享的账号绑定到同一工作台。

| 入口 | 配置与范围 |
| --- | --- |
| 微信 | 主账号扫码，支持文字、附件、定时任务和文件交付 |
| [钉钉与飞书](docs/channels-cn.md) | 开发版可扫码授权机器人，保留手动配置，支持文字私聊 |
| [Telegram、Discord 与 Slack](docs/channels-intl.md) | 机器人令牌和本人 ID，支持文字私聊 |
| [Claude Code 与 DeepSeek](docs/agents.md) | 从项目旁的智能体选择器启用。各智能体独立记录目录和会话，切换后可切回。仅 Codex 支持原生历史会话列表和定时任务 |

正在执行的任务可在桌面停止。清空队列只移除等待中的任务。重启时会恢复未开始的任务，执行中断的条目需要人工核对。源码版的微信文字结果发送失败后，会从未确认的分段开始自动补发，最多 3 次。仍未收到时，可在原渠道发送「补发结果」。若平台已收到消息或附件但未返回确认，恢复时可能重复回传。补发不会重新调用模型。

## 兼容性与已知限制

这是 Windows 试用版。新增的五个机器人渠道使用模拟消息做离线验证，尚未完成真实平台收发验收。「在线」表示已建立连接，仍需用本人账号私聊核实收发权限和送达。开发环境使用 Python 3.12 和 Codex CLI 0.177.3。已测试托盘、进程中断、合成文件任务、会话续接和图片输入。微信网络测试覆盖扫码登录与接收轮询。附件协议、定时调度和异常路径有模拟测试，实际送达仍受微信版本、账号权限和网络影响。

会话目录依赖 Codex 本机存储格式，升级后可能需要适配。搜索排除内部子代理、系统信息与工具记录。浏览器、技能及 MCP 能力取决于本机 CLI 的配置与权限，桌面独占功能可能不可用。程序提供独立的任务接口，不保证与 OpenClaw 的每项功能一致。

如果任务报告「拒绝访问」，请先发「状态」检查工作目录。在 Windows 上，部分应用创建的私有临时目录会拒绝 Codex 沙箱写入。开发测试中在此类目录写入失败，在默认工作区读写和续聊成功。请使用普通项目目录并核对实际产物，保留系统权限设置。

## 开发和测试

在项目根目录打开 PowerShell。以下安装命令不会启动微信登录。

```powershell
.\install.cmd -NoLaunch
.\.venv\Scripts\python.exe -B -m unittest discover -v
```

重建便携版需使用 Python 3.12 x64，在项目根目录运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build-portable.ps1`。构建脚本会解压并离线自检，详见[便携版使用与重建](docs/portable.md)。

在有交互桌面的 Windows 上，先运行 `$env:WXCODEX_TRAY_INTEGRATION='1'` 可额外测试托盘注册与恢复。测试使用模拟微信数据、独立临时文件和测试子进程，不会向联系人发消息。

安装本机 Codex 后，可设置 `$env:WEIQIAO_CODEX_INTEGRATION='1'`，再执行 `python -m unittest test_codex_roundtrip -v`。此测试使用临时 Codex 目录和本机模拟模型，验证启动断线、桌面端占用、附加工作目录以及结果找回。测试不调用付费模型，也不验证真实手机收发。

| 模块 | 职责 |
| --- | --- |
| `desktop.py`、`channel_hub.py` | 桌面工作台与各渠道账号绑定 |
| `channels_cn.py`、`channels_intl.py` | 第三方机器人私信收发 |
| `project_picker.py`、`task_store.py`、`other_agents.py` | 项目选择、任务记录和其他智能体 |
| `weixin.py`、`tray.py`、`resident.py` | 扫码、托盘、单实例和退出管理 |
| `ilink.py`、`media.py`、`bridge.py` | 微信协议、附件、消息来源检查和去重 |
| `tasks.py`、`schedule_jobs.py`、`task_ledger.py` | 命令分发、排队、定时、用量、历史与结果回传 |
| `sessions.py`、`codex_agent.py`、`codex_session.py` | 只读会话目录、Codex 进程、会话接续和结果找回 |

## 许可

项目代码采用 [MIT 许可证](LICENSE)。微信协议实现参考腾讯公开的 openclaw-weixin 项目，保留其 [许可声明](LICENSE-Tencent.txt)。Codex 可执行文件和微信客户端由用户自行安装。使用各服务时仍须遵守对应平台的条款。
