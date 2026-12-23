# 微桥 v0.3.0 Windows x64 便携版

已在本机使用 Codex 或 Claude Code 的用户，可以直接[复制一句安装指令](https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/INSTALL.md)，自动下载、校验、安装并启动微桥。只需本人完成微信绑定和授权。下文也提供手动安装方法。

## 下载与启动

请在联网的 Windows x64 电脑上操作，手机微信需要能使用 ClawBot。便携版已带 Python 运行环境，无需安装 OpenClaw。微桥本身未签名，只从[项目发布页](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.3.0)下载。

| 发布页里的文件 | 用途 |
| --- | --- |
| [Weiqiao-Windows-x64-portable.zip](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/Weiqiao-Windows-x64-portable.zip) | **普通用户下载这个**，解压后直接运行 |
| [SHA256SUMS.txt](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/SHA256SUMS.txt) | 核对两个 ZIP 的 SHA-256 值 |
| `weixin-codex-bridge-v0.3.0.zip`、`Source code` | 开发者使用的源码，不含 `Weiqiao.exe` |

1. **准备一个智能体。** 已在 Windows 上使用 Codex 的用户可直接继续。首次使用请按 [Codex 官方说明](https://developers.openai.com/codex/cli/)选择 Windows 安装方式，打开 PowerShell 运行 `codex`，按提示登录。使用 Claude Code 或 DeepSeek 请看[其他智能体配置](https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/docs/agents.md)。便携包不包含智能体客户端、账号或额度。
2. **检查下载。** 在保存 ZIP 的文件夹中打开 PowerShell，运行下方命令。将输出的 `Hash` 和校验文件中便携包文件名对应的那行逐位比较，大小写不限。若不一致，停止运行并从发布页重新下载。

   ```powershell
   Get-FileHash -LiteralPath .\Weiqiao-Windows-x64-portable.zip -Algorithm SHA256
   ```

3. **完整解压。** 在资源管理器右键 ZIP，选择「全部解压」，把整包解压到准备长期使用的本地目录。不要在压缩包内直接运行，也不要单独拷出 EXE。
4. **启动微桥。** 打开解压后的 `Weiqiao` 文件夹，双击 `Weiqiao.exe`。如需在桌面启动，可以为它创建快捷方式。

```text
Weiqiao
├─ Weiqiao.exe       双击此文件
├─ _internal         运行所需文件，保留在原位
├─ licenses          第三方许可
└─ README.md         使用说明
```

## 首次绑定微信

1. 打开本人手机微信的「扫一扫」，扫描微桥窗口里的二维码。手机上确认登录。如提示更换已有机器人，请先核对是否需要更换。
2. 若手机显示登录数字，将它输入电脑上的微桥弹窗。不要把登录数字、二维码或密钥发到聊天里。
3. 电脑还会询问是否允许此微信账号操作本机。**只有确认刚才由本人扫码，且愿意授予本机操作权限时才选「是」。** 这个账号可以查看会话和文件、切换目录、运行命令并取回结果。请先阅读[权限与隐私](https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/SECURITY.md)。
4. 顶部微信显示「已接入」后，在手机上打开微信 ClawBot 私聊。其他通讯平台可稍后从窗口顶部单独接入。

## 怎么确认可以使用

| 检查 | 在微信 ClawBot 私聊发送 | 预期结果 |
| --- | --- | --- |
| 消息收发 | `状态` | 返回当前智能体、工作目录、会话和排队信息。此步骤不调用模型 |
| 任务执行 | `只回复“测试成功”，不要读写文件` | 收到回复，电脑「任务记录」显示「已完成」「已回传」。这一步会使用模型额度 |

执行第二步前，可在电脑上点「文件 → 选择目录…」，选择一个空的测试文件夹。再次发 `状态` 核对目录。默认目录为 `%USERPROFILE%\WeixinCodex-Workspace`。如果关闭了历史保留，任务回传后不会出现在记录列表中。

## 常见问题

| 现象 | 处理方法 |
| --- | --- |
| 找不到 EXE，或提示缺少 DLL | 确认下载的是便携包，重新完整解压，检查 `Weiqiao.exe` 旁边是否有 `_internal` |
| Windows 提示发布者未知 | 此版未签名。核对下载来源和校验值。若无法确认来源或组织策略阻止运行，请停止并联系管理员 |
| 双击后没有窗口，或没有再次显示二维码 | 已绑定时可能直接在托盘启动。展开任务栏右下角的隐藏图标，单击微桥。需要换号时点顶部微信图标，选「切换微信账号…」 |
| 二维码失效，或第一次没有授权 | 点击「重新连接」，按窗口提示重新扫码并确认电脑端授权 |
| 发 `状态` 没有回复 | 确认电脑已唤醒、微桥仍在运行、微信显示已接入，且使用的是扫码账号的 ClawBot 私聊。检查「运行日志」中的连接状态 |
| 能查状态，但智能体任务失败 | 检查项目行选中的智能体、登录、账户额度和「今日任务」上限。使用 Codex 时还需检查下方的 Windows 安装位置 |

**Codex 识别范围。** 微桥需要带有效 OpenAI 发布者签名的 Windows `codex.exe`。它检查 `%LOCALAPPDATA%\OpenAI\Codex\bin` 及其一级子目录、`%USERPROFILE%\.local\bin` 和受支持的 npm 安装目录。只在 WSL 内安装或把任意位置的可执行文件加入 PATH，仍可能无法识别。如果 PowerShell 能运行 `codex`，可用 `codex login status` 检查登录。登录状态和微桥能否找到客户端需要分别确认。

## 后台运行、升级与卸载

- 托盘正常时，关闭或最小化窗口会继续在后台运行。单击托盘图标恢复窗口，右击可选择「登录 Windows 时启动」或「退出程序」。若托盘不可用，关闭窗口会退出。睡眠、关机或断网时无法正常接收新任务。
- **升级或移动目录**时，先等待任务和回传完成。若开启了登录自启，先取消，再从托盘退出旧版。将新版完整解压到新目录后启动，确认 `状态` 能正常回复，再按需开启自启。源码版和便携版共用账号数据，请勿同时启动。
- **卸载**时先关闭自启、退出程序，在微信上断开不再使用的机器人，再移除程序文件夹。账号和任务状态另存于 `%LOCALAPPDATA%\WeixinCodexChat`。移除程序目录不会清除这些数据、微信收件箱或项目文件。请勿分享状态目录。

## 离线自检

在 EXE 所在目录用 PowerShell 运行以下命令。报告路径应为尚不存在的文件。

```powershell
$report = Join-Path $env:TEMP ("weiqiao-" + [guid]::NewGuid() + ".json")
$proc = Start-Process -FilePath .\Weiqiao.exe -ArgumentList '--self-test', ('"' + $report + '"') -WindowStyle Hidden -PassThru -Wait
Get-Content -LiteralPath $report -Encoding utf8
$proc.ExitCode
```

返回值 0 且报告中 ok 为 true 表示自检通过。程序使用临时账号目录，模拟托盘和启动入口，在隐藏窗口中验证界面、图标、二维码、加密库、网络证书路径与六个渠道的模块加载。不读取已有账号，不发起外部连接，不调用模型。自检不覆盖真实扫码、消息收发和任务执行。

## 从源码重建

仅构建机器需要 Python 3.12 x64、Tcl/Tk 和 py.exe。进入源码根目录运行 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\build-portable.ps1`。依赖固定在 requirements-portable.txt，安装到 build/portable-env。构建脚本仅使用 build 下的独立环境和输出目录，应用新建的压缩包经中文带空格路径解压并通过离线自检后才替换 dist/Weiqiao-Windows-x64-portable.zip，旁边另有 .sha256 校验文件。重建的 ZIP 时间戳和签名摘要可能变化。
