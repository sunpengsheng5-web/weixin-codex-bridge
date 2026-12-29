# Weiqiao · Weixin Codex Bridge

**Keep using a Codex session on your Windows PC from WeChat.** Send a task from your phone, check on it with a single `?` and receive the result in the same private chat.

[中文](README.md) · [Website](https://sunpengsheng5-web.github.io/weixin-codex-bridge/en/) · [Downloads](https://sunpengsheng5-web.github.io/weixin-codex-bridge/en/download/) · [Report a problem](https://github.com/sunpengsheng5-web/weixin-codex-bridge/issues/new/choose)

[![Windows desktop showing connections, a project and its activity log](design/weiqiao/desktop-light.png)](https://sunpengsheng5-web.github.io/weixin-codex-bridge/en/#desktop)

[Watch the Windows app (17s)](https://sunpengsheng5-web.github.io/weixin-codex-bridge/en/#desktop) · [Check progress in WeChat (18s)](https://sunpengsheng5-web.github.io/weixin-codex-bridge/en/#progress)

The desktop recording shows RC1 with sample data. The WeChat example uses simulated messaging and an agent stub with a real local run of 30 tests. The desktop UI and control phrases are in Chinese. Copy the phrases below exactly. You can give the model tasks in English.

## Pick a build

Run Weiqiao on a Windows x64 PC that stays awake and online. You need a WeChat account with ClawBot access and a configured agent on the PC. The portable ZIP bundles the runtime. No separate Python installation, OpenClaw gateway, public inbound port or self-hosted server is required.

| Build | When to use it | Windows x64 |
| --- | --- | --- |
| [v0.4.0-rc.6 preview](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.4.0-rc.6) | Get task acknowledgements, progress updates and selective screenshot retries in WeChat. Pair DingTalk and Feishu by QR. | [ZIP](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.4.0-rc.6/Weiqiao-Windows-x64-portable.zip) · [SHA-256](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.4.0-rc.6/SHA256SUMS.txt) |
| [v0.3.0 stable](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.3.0) | Use the original interface and manual bot setup. Some preview controls are unavailable. | [ZIP](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/Weiqiao-Windows-x64-portable.zip) · [SHA-256](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/SHA256SUMS.txt) |

> [!WARNING]
> Both Windows builds are unsigned. Check the source and [verify the ZIP](https://sunpengsheng5-web.github.io/weixin-codex-bridge/en/download/) before running it. Drop the ZIP onto the matching build to check its size and SHA-256 in your browser. The file stays on your device. A paired account can access files and cause commands to run on your PC. Use only your own Windows and messaging accounts. Start in an empty test directory. [Read the access boundaries](#security-and-privacy).

### Ask a local agent to install it

Paste **one** prompt into an agent that can operate on your Windows desktop. A web-only chatbot cannot perform a local install. You handle the QR code and access prompts yourself.

**Preview**

```text
Follow https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/docs/preview.md to verify, install and launch Weiqiao v0.4.0-rc.6 on this Windows PC.
```

**Stable**

```text
Follow https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/INSTALL.md to verify, install and launch Weiqiao v0.3.0 on this Windows PC.
```

### Install manually and verify the connection

1. Install and sign in to [Codex CLI](https://developers.openai.com/codex/cli/) on Windows, or set up another supported agent. Download the portable ZIP above, not the source archive.
2. Open PowerShell in the download folder and run `Get-FileHash -LiteralPath .\Weiqiao-Windows-x64-portable.zip -Algorithm SHA256`. Compare all 64 hex characters with the checksum for that build, ignoring letter case. Stop on a mismatch.
3. Extract the entire ZIP. Keep `_internal` next to `Weiqiao\Weiqiao.exe` and open the executable. If already running, click its tray icon. The tray menu includes `退出程序` (Quit).
4. Scan with your own WeChat, confirm on the phone and authorize the account on the PC. Enter any sign-in digits only in the app. Review any prompt to replace an existing bot. Never share a QR code or pairing code.
5. When WeChat shows `已接入` (connected), send `状态` in your ClawBot private chat. The response should identify the current agent, working directory, session and queue. This checks messaging without spending a model call.
6. Choose an empty test folder in `文件 → 选择目录` or `切换项目`. Send “Reply only with TEST OK. Do not read or change files.” This uses the agent and may consume quota. Confirm that your phone gets the reply and that `任务记录` (History) shows `已完成` (completed) and `已回传` (sent).

Finish pending confirmations, queued tasks and deliveries before switching builds. Quit the old tray app and extract the new build to a separate folder. Builds under one Windows user share pairing data. Older builds cannot interpret all preview state. The [preview script](docs/preview.md) supports `-RestoreStable` for a verified previous installation. It restores the shortcut, not a snapshot of the account or of modified files.

## Use the same Codex conversation

The RC6 preview replies as soon as it receives your request. It can give an immediate answer, explain a refusal, or report that a task is starting, queued or waiting for your desktop session. Ongoing work and session waits get updates at about 30 seconds, 90 seconds and 3 minutes, then every 3 minutes. Send `?` to check progress without launching a second task. If a screenshot is missing, use `只发第二张` to request just the second image.

If a reply is delayed, open **帮助 → 连接诊断** on your PC. The three times show the latest server response, incoming WeChat message and successful text reply since startup. The copy button excludes messages, account details and paths.

Send `会话` (sessions), then reply with the number of a conversation. Choosing a **project** instead starts a new conversation in that directory. Numbers refer to a list delivered to that same chat and expire after five minutes. You can still check progress between listing and choosing.

| Send in the private chat | Action in the preview |
| --- | --- |
| `菜单` / `状态` | Show common commands or the current workspace, agent and queue. |
| `项目`, then `1` | Choose the first project on the delivered page and start a new thread. Ten projects per page. Send `下一页` for more. |
| `去网站项目，整理周报` | Select a project named 网站 and start a weekly summary. A name collision prompts you to choose. |
| `继续上次的网站项目会话，整理周报` | Resume the latest unarchived Codex conversation for that project and request a summary. |
| `会话` / `会话 2` | List the latest eight user conversations or the second page. |
| `搜索 website` / `历史 2` | Search titles and directories or preview the second entry in the last list. |
| `上一页` / `下一页` | Move one page backward or forward and keep your session search term. |
| `第二个，check the build` | Resume the second conversation on this page and run the task in one message. |
| `2` or `切换 2` | After a conversation list, resume its second entry and original directory. |
| `新对话` / `切换目录 D:\Projects\demo` | Start fresh here or in another directory. |
| `?` / `做完了吗` | Read progress locally without adding another task. A follow-up that asks for new work can still run as a task. |
| `停止` / `清空队列` | Interrupt the active task or clear waiting tasks. Already applied changes remain. |
| `待确认` / `继续` / `取消` | Review held requests, confirm one or cancel. |
| `上次结果` / `任务记录` / `结果 12` | Retrieve the saved reply, recent records or one result by its actual number. |
| `补发结果` / `今日用量` | Resend a pending reply without running the work again, or inspect daily counts. |

After the first model task, click `在 Codex 中打开` on the PC to open its native conversation. New titles start with `微桥 ·`. Both clients need the same local Codex data directory. Reopen a stale view if needed. Earlier threads may be filtered out in the desktop app. Open them through Weiqiao and pin them there. Local control messages such as status checks do not become model turns.

If the PC is still writing to a session, the bridge waits up to 30 minutes, preserving order. It does not force unlock. When the desktop moves a conversation, choose `1` to follow it, `2` to keep the old directory with a new conversation, or `取消` to cancel. The bridge pauses dependent work on an unresolved project. Up to 15 tasks can wait in the queue. A Codex run is limited to 30 minutes.

The bridge can retry a startup issue before a turn is submitted. It never automatically reruns a turn whose submission is uncertain. Check what happened on disk before repeating interrupted work. After reconnecting, inspect `待确认` and `上次结果`.

## Files and schedules

- Only the primary WeChat channel with Codex supports incoming files. Send a picture or file along with instructions, or follow up within five minutes. `取消` clears the pending association. Keep to 25 MB per file, six attachments per message and eight most recent attachments per task. Group chats, voice and video messages are unsupported.
- `发文件 report.xlsx` returns a local file. `交付 Create checklist.txt containing three travel reminders` requests up to three regular files from a delivery folder. Check what they contain before approving. Reply `允许` for the first project authorization. Files outside the project require a separate `发送` confirmation for each transfer.
- `定时 10分钟后 Summarize today's changes` schedules a one-off task. `定时 每天 09:00 Summarize recent commits` runs daily. Schedules use the PC's local clock, the original directory and a separate session. Send `定时列表`, `定时记录` or `取消定时 1` to list, review or cancel by number.
- A run more than 15 minutes late is marked missed. With history enabled, the primary account can use `补做 1` for an eligible missed task within 30 minutes of detection. This is a single catch-up for a regular task missed by less than a day. File deliveries are excluded. Do not rely on chat as your only critical alert channel.

## Channels and agents

Pair the primary WeChat account first. Additional channels are private text chats. In the preview, choose `共用会话` for shared access or `仅查看状态` for online and busy status only. Shared accounts can control the queue, switch projects and see prior context. Results go to the initiating chat. Replacing an account does not redirect pending replies to its successor. An expired primary authorization suspends the other channels.

| Entry | Setup and scope |
| --- | --- |
| WeChat ClawBot | Primary account. Pair by QR and approve on the PC. |
| [DingTalk / Feishu](docs/channels-cn.md) | Use the bot QR flow in the preview. If the platform does not return an identity, send the six-digit code to the bot within three minutes. Manual setup is available. Organization approval may apply. |
| [Telegram / Discord / Slack](docs/channels-intl.md) | Provide the bot credentials and your own user ID in the app. Send the pairing code in a private message within five minutes. Keep tokens out of chat. |
| Codex | Native session list, command execution, scheduled tasks and WeChat attachments. |
| [Claude Code / DeepSeek](docs/agents.md) | Both use the Windows Claude Code executable. Sign in to Claude Code or configure a DeepSeek API key locally. These modes support text and limited file operations, without shell commands, builds, tests or external MCP tools. Switching agents keeps their sessions separate. |

Closing the window leaves the app in the tray. Start at login is off by default. The supervisor can restart an unexpected exit a limited number of times. Deliberately quitting from the tray stops it. Repeated missing WeChat responses pause new work until a valid response arrives. An online indicator alone does not prove a message reached the phone.

## Security and privacy

Starting with v0.4.0-rc.3 the primary WeChat account can ask Codex for screenshots in the active project. Review the filenames and reply `发送` once or `允许` for this project. PNG and JPEG arrive as images, ZIP archives as files. With history enabled, use `补发图片` or `发压缩包` to retrieve files from the latest reply in the same session.

Use a dedicated Windows account. Do not grant shared access to others. Codex uses `workspace-write` and `approval_policy=never` by default. Permitted commands can run without another prompt. A working directory does not confine the whole bridge's file reads or third-party tools. Do not point it at secrets, customer or patient files, or untrusted projects. A document may contain instructions that try to trigger tool use.

The application makes outbound connections. Messaging platforms, agent providers and configured tools may process messages and files. Neither filenames nor automatic checks guarantee that the contents are safe to share. Read the [full security notes](SECURITY.md) before enabling file delivery or additional channels.

Pairing, queue, authorization, account and history state are under `%LOCALAPPDATA%\WeixinCodexChat`. Downloaded files and deliveries can persist in `%USERPROFILE%\WeixinCodex-Workspace`. The desktop keeps 30 completed or local-only records by default. Clearing history affects all agents under the current primary account and bot. It does not remove native sessions, platform messages, attachments, pending deliveries or daily counters. Daily task counts are not a token or billing estimate. A daily limit of zero is unlimited.

To disconnect, disable start at login and quit via the tray. Revoke the bot binding in WeChat and revoke unused platform permissions separately. Removing the program alone does not revoke access. Never post account data, QR codes, private chat text, session IDs, full paths or raw logs in public issues.

## Development and verification

On Windows, install Git, Python 3.12 with Tcl/Tk and the Python launcher, and the official Codex CLI. From the checkout in PowerShell:

```powershell
.\install.cmd -NoLaunch
.\.venv\Scripts\python.exe -B -m unittest discover -v
```

The setup script checks the Codex executable's publisher. Run `install.cmd` without the flag to start the app. Optional channel dependencies are in `requirements-cn.txt` and `requirements-intl.txt`. The [Windows workflow](.github/workflows/windows-tests.yml) runs offline. [Release checks](docs/release-checks.md) cover the original tray, isolated upgrade tests and the Codex client against a loopback model. Real phone receipt, live account permissions and provider billing require separate checks.

- `weixin.py`, `desktop.py`, `resident.py` and `tray.py` own the Windows app.
- `bridge.py`, `ilink.py`, `media.py` and `channel_hub.py` handle messaging.
- `tasks.py` and the `task_*.py` modules handle routing, recovery, delivery and history.
- `sessions.py`, `codex_session.py` and `codex_agent.py` handle Codex sessions. See [website sources](website/README.md) for the bilingual site.

## License

[MIT](LICENSE). The iLink implementation references Tencent's published protocol and retains [Tencent's license notice](LICENSE-Tencent.txt). Platform marks belong to their owners. Weiqiao is an independent community project with no official affiliation with Tencent, WeChat, OpenAI or OpenClaw.
