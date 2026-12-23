# 微桥 v0.3.0 Windows x64 便携版

## 使用

1. 从 [GitHub 发布页](https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/tag/v0.3.0) 下载 `Weiqiao-Windows-x64-portable.zip`，将整个 ZIP 解压到可信的本地目录。请保留 `Weiqiao.exe` 与同级 `_internal` 子目录，不能只移动 EXE。运行微桥无需安装 Python。
2. 先准备所需模型。Codex 需要本机已登录的 Windows Codex，Claude 需要已登录的 Claude Code，DeepSeek 需要本机 Claude Code 和 DeepSeek API 密钥。模型客户端、账号、密钥均未打入包内。各平台服务可能收费。
3. 双击 Weiqiao.exe，按提示连接微信。其他渠道需在应用内单独配置。仅连接本人可控制的账号，并选择可信项目目录。关闭窗口后程序可留在托盘，完全退出请使用托盘菜单。
4. 如需更换目录或升级，先关闭登录时启动，再从托盘退出，解压到新目录后按需重新开启。请勿与源码版同时运行。已登记其他启动快捷方式时，程序不会覆盖该快捷方式。

便携版沿用原有单实例、保活与账号目录。账号和任务状态保存在当前 Windows 用户目录 %LOCALAPPDATA%\WeixinCodexChat，移动或删除程序目录不会移走或清理它们。请勿分享本地状态目录。

本包未经代码签名。请先核对发布来源和 ZIP 的 SHA-256，再决定是否运行。第三方组件和许可见 licenses 与 _internal/assets/channels 目录。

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
