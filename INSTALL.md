# 微桥 · 一句话安装

把下面这句话发给这台 Windows 电脑上的 Codex、Claude Code 等智能体。它需要能联网、操作本机文件并启动桌面程序。

```text
请按 https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/INSTALL.md 帮我安装并启动微桥。
```

完成后，请本人扫码并在电脑上确认授权。已经绑定过微信的用户可能直接进入托盘。只能在网页中聊天或在云端执行命令的助手无法替你操作本机，可改用[手动安装](https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/docs/portable.md)。

## 给执行安装的智能体

仅在用户明确要求安装或启动微桥时执行。目标是当前用户的 Windows x64 桌面。使用普通用户权限和已有的本机工具。无需 Python、Node.js 或 OpenClaw。不要安装额外的智能体、配置密钥、开启自启或改变系统安全设置。

### 1. 先检查现有实例

- 检查当前会话中的微桥托盘程序。单实例标记为 `Local\WeixinCodexChatSupervisorV2` 和 `Local\WeixinCodexChatLauncherV1`。如果已运行，保留原版本和任务，告知用户单击右下角托盘图标即可。
- 默认目录为 `%LOCALAPPDATA%\Programs\Weiqiao\v0.3.0`。如果目标目录已经存在，先按下一节校验官方包，再比对目录内的相对路径和各文件 SHA-256。相同则复用。如果内容不同、含重定向链接或无法核对，停止并说明原因。不要覆盖未知文件。
- 如果本机已有本项目的可信源码，可检查根目录的 [install.ps1](https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/31bdc3e698b04209250a8dd60362950c3e723582/install.ps1) 并在系统策略允许时运行 `& .\install.ps1`。它自动完成下面的安装、校验和启动。无需克隆仓库或从网络运行脚本。

### 2. 使用官方便携包安装

| 项目 | 值 |
| --- | --- |
| 版本 | [v0.3.0 · Windows x64](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.3.0) |
| 下载 | [Weiqiao-Windows-x64-portable.zip](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/Weiqiao-Windows-x64-portable.zip) |
| 文件大小 | 40643792 字节 |
| [ZIP 的 SHA-256](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/v0.3.0/SHA256SUMS.txt) | `e2c921a086390792fc160ccc2410ec47d7d6e309322b3cc49df0357723b8b8dc` |

1. 在安装目录的同级创建独立临时目录，下载上表的官方 ZIP。若本机已有对应 ZIP，直接验证并复用即可。传输中断时可重试。此版本未签名，文件大小或 SHA-256 校验失败时停止，不解压、不运行。
2. 用系统解压工具将完整 ZIP 解压到空的临时目录。检查其中有 `Weiqiao\Weiqiao.exe`、`Weiqiao\_internal`、`Weiqiao\licenses` 和 `Weiqiao\README.md`。不要从压缩包内部启动。
3. 在解压出的 `Weiqiao` 目录内执行以下离线自检。等待退出码为 0，且报告中的 `ok` 为 `true`。失败时停止并报告错误，不启动正式程序。

   ```powershell
   $report = Join-Path $env:TEMP ('weiqiao-' + [guid]::NewGuid().ToString('N') + '.json')
   $test = Start-Process -FilePath .\Weiqiao.exe -ArgumentList '--self-test', ('"{0}"' -f $report) -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -PassThru -Wait
   if ($test.ExitCode -ne 0 -or (Get-Content -LiteralPath $report -Raw -Encoding UTF8 | ConvertFrom-Json).ok -ne $true) {
       throw 'Weiqiao self-test failed'
   }
   ```

4. 退出临时工作目录。第一次安装时，把刚验证的 `Weiqiao` 文件夹整体放到默认目录，最终路径为 `%LOCALAPPDATA%\Programs\Weiqiao\v0.3.0\Weiqiao.exe`。不要多套一层文件夹。为当前用户创建名为「微桥」的开始菜单快捷方式，保留已有同名项。只清理本次创建的临时文件。
5. 在交互桌面正常启动已验证的 `Weiqiao.exe`，工作目录为 EXE 所在目录。确认主进程和窗口或托盘已出现。运行状态如需核对，仅查看 `%LOCALAPPDATA%\WeixinCodexChat\status.json` 中的进程号、阶段和时间，核对本次启动的进程。不要读取账号、会话或密钥文件。

### 3. 让本人完成绑定

看到二维码或登录确认界面时，告知用户「微桥已打开，请用本人微信扫码，并在电脑上确认授权」。不要截取或转发二维码、登录数字、私聊内容，不代替用户授权。已连接时，提示用户在微信 ClawBot 私聊发送「状态」即可检查当前目录。无需代发消息或调用模型。

安装成功、进程已启动和微信已连接是不同状态。只报告已核实的结果。窗口未出现时先查看系统托盘。若系统策略阻止操作，保留安全设置并说明具体阻塞步骤。

## 维护者和离线安装

本地安装脚本支持 `-PackagePath` 指定已下载的官方 ZIP、`-NoLaunch` 只安装不启动、`-NoShortcut` 不创建快捷方式。脚本会检查 ZIP 和全部安装文件，先离线自检再安装，重复运行时可直接验证并复用安装目录。

微信绑定后还需本机已配置可用的智能体。详见[智能体配置](https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/docs/agents.md)和[权限与隐私](https://github.com/sunpengsheng5-web/weixin-codex-bridge/blob/main/SECURITY.md)。
