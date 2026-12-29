# 微桥 Windows 构建与发布检查

稳定下载、候选包和主分支源码分别标注版本。仓库根目录的 `install.ps1` 固定安装当前稳定版。候选包使用本次构建的 `install-preview.ps1`。构建和持续集成不会发布软件。

## 在干净的源码提交上构建

使用带 Tcl/Tk 的 Windows x64 Python 3.12、Git 和 PowerShell。检出需要验证的提交，确认 `git status --porcelain` 没有输出，记录 `git rev-parse HEAD`。已解压的源码 ZIP 没有 Git 提交信息，正式构建需要完整的 Git 检出目录。

```powershell
& .\build-portable.ps1
if (!$?) { throw '构建失败' }
$dir = Resolve-Path .\dist\release-v0.4.0-rc.6
$meta = Get-Content (Join-Path $dir 'release.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($meta.commit -ne (git rev-parse HEAD)) { throw '提交不符' }
foreach ($line in Get-Content (Join-Path $dir 'SHA256SUMS.txt')) {
    $sha, $name = $line -split '  ', 2
    if ((Get-FileHash -LiteralPath (Join-Path $dir $name)).Hash -ne $sha) { throw $name }
}
```

构建脚本检查锁定依赖、第三方许可、便携包完整解压和自检。核对 `app_version.py`、Windows 程序属性、「帮助 → 关于」、`release.json`、`_internal/build-info.json` 和自检返回的版本与提交。便携版尚未签名。分发前从可信来源核对校验清单，核对源码包确实来自目标提交。发布仅选取以下五个文件。

- `Weiqiao-Windows-x64-portable.zip` 和 `weixin-codex-bridge-v0.4.0-rc.6.zip`
- `release.json`、`SHA256SUMS.txt` 和 `install-preview.ps1`

## 完整回归

[Windows 工作流](../.github/workflows/windows-tests.yml) 在推送与拉取请求上执行离线回归。交互式桌面、本机已签名的 Codex 客户端和压缩包测试由发布机单独执行。不要将微信授权、模型密钥、个人目录或聊天记录交给 CI。

先将[已发布的 v0.3.0 便携包](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.3.0)、[v0.4.0-rc.1 便携包](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.4.0-rc.1)、[v0.4.0-rc.2 便携包](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.4.0-rc.2) 和 [v0.4.0-rc.3 便携包](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.4.0-rc.3) 放入各自目录。退出正在运行的微桥，在本机交互式桌面打开新 PowerShell，进入仓库根目录。

```powershell
$env:WXCODEX_TRAY_INTEGRATION = '1'
$env:WEIQIAO_CODEX_INTEGRATION = '1'
$env:WEIQIAO_VERIFY_CANDIDATE = '1'
$env:WEIQIAO_PREVIOUS_ZIP = (Resolve-Path .\dist\release-v0.3.0\Weiqiao-Windows-x64-portable.zip).Path
$env:WEIQIAO_RC1_ZIP = (Resolve-Path .\dist\release-v0.4.0-rc.1\Weiqiao-Windows-x64-portable.zip).Path
$env:WEIQIAO_RC2_ZIP = (Resolve-Path .\dist\release-v0.4.0-rc.2\Weiqiao-Windows-x64-portable.zip).Path
$env:WEIQIAO_RC3_ZIP = (Resolve-Path .\dist\release-v0.4.0-rc.3\Weiqiao-Windows-x64-portable.zip).Path
$env:WEIQIAO_RC4_ZIP = (Resolve-Path .\dist\release-v0.4.0-rc.4\Weiqiao-Windows-x64-portable.zip).Path
$env:WEIQIAO_RC5_ZIP = (Resolve-Path .\dist\release-v0.4.0-rc.5\Weiqiao-Windows-x64-portable.zip).Path
$env:WEIQIAO_TEST_ZIP = (Resolve-Path .\dist\release-v0.4.0-rc.6\Weiqiao-Windows-x64-portable.zip).Path
if ((Get-FileHash $env:WEIQIAO_PREVIOUS_ZIP).Hash -ne 'e2c921a086390792fc160ccc2410ec47d7d6e309322b3cc49df0357723b8b8dc') { throw '旧包校验失败' }
& .\build\portable-env\Scripts\python.exe -B -m unittest discover -v
if ($LASTEXITCODE) { throw '回归失败' }
```

记录通过、跳过、失败数。确认本机测试没有被跳过。Codex 回环测试使用临时目录和本地模拟模型。安装测试只在临时目录中创建演示账号文件和快捷方式，覆盖全新安装、复用、损坏拒绝、稳定版和 RC1 至 RC5 快捷方式升级、目录占用、自定义参数保留、恢复旧版入口和再次升级。RC4、RC5 使用本机构建时保留的原始 ZIP，测试会核对各包的摘要。

| 评审范围 | 回归入口 |
| --- | --- |
| 微信附件选择、待回传状态、原项目隔离和重启恢复 | `test_delivery_experience.py`
| W01、W04、W05 会话、队列、中断恢复 | `test_codex_roundtrip.py`、`test_task_safety.py`、`test_tasks.py` |
| W02、W11 附件、错误分类 | `test_media.py`、`test_reply_attachments.py`、`test_other_agents.py`、`test_task_safety.py` |
| W03、W06、W08 收件、拒绝、回传与归档 | `test_bridge.py`、`test_shared_channels.py`、`test_task_safety.py` |
| W07、W13、W17 健康状态、身份与权限 | `test_health.py`、`test_channel_auth.py`、`test_channel_hub.py`、`test_resident.py` |
| W09、W10 定时任务和自然语言指令 | `test_schedule_jobs.py`、`test_task_safety.py`、`test_intents.py`、`test_project_picker.py`、`test_chat_shortcuts.py` |
| W12、W16 版本、安装与回归 | `test_portable.py`、`test_installer.py`、Windows 离线工作流 |
| W14、W15 用量和搜索 | `test_task_ledger.py`、`test_sessions.py`、`test_resident.py` |

## 真实环境验收

在本人已授权的微信私聊中检查长任务。确认先收到回执、排队转执行时可看到编号、运行约 30 秒有进度。发「怎么又不动了」后确认只查进度，避免新建任务。再测试快速指令直接回结果，无法执行时说明原因，停止和断线重连不补发已过时的提醒。

1. 在独立的 Windows 测试账号上走全新扫码与已有授权升级。检查托盘、系统深浅色、缩放、手动退出、按需登录启动、注销和重启。源码运行用 `python -B weixin.py --status`。便携版用 `Weiqiao.exe --status <新的 JSON 路径>`。分别核对进程、最近收件、最近微信回传和连接状态。
2. 本人微信选择无敏感信息的测试项目，试发「状态」「项目」和编号。用一条真实任务确认手机收到结果、电脑能打开相同会话。电脑移动目录，验证手机确认前无执行。断网再连，检查待确认、补发和定时记录。
3. 在本人控制的第二个私聊分别验证配对、共用会话、仅查看状态、切换与移除。确认原结果不会转给新账号。测试微信授权失效时其他渠道也停止执行。按平台分别记录结果。
4. 各智能体使用本人许可的测试额度，核对文字和附件能力、次数、实际返回的用量。单独验证文件授权、外部文件逐次确认和取消。禁止把二维码、令牌、聊天正文或个人路径附到公开问题。
5. 手机明确索取三张测试截图，逐张检查显示和顺序。单独说「只发第二张」，确认没有压缩包和其他图片，模型次数没有增加。区分接口确认、手机实收、超时暂停和停止发送。换项目后试「补发结果」，确认旧图没有重发。
6. 核对之前的截图。保留一批已同意发送但未确认的图片，执行下一条文字任务。确认「没收到」不会发出旧图。本人从原微信说「之前的截图只收到第一张」，核对只补其余图片。多批时按「待发」清单选同一批，确认跨批编号、失效清单及其他私聊不会触发发送。
7. 对最终分发的 ZIP 再做一次安装测试。真实收发、权限和回退验收完成后，再决定是否切换稳定入口。发布后回读标签、提交、下载文件大小和摘要。候选版不改变稳定版的默认下载。
