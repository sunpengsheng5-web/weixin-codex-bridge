#requires -Version 5.1
[CmdletBinding()]
param([switch] $NoLaunch)

$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$main = Join-Path $root 'weixin.py'
$requirements = Join-Path $root 'requirements.txt'
$venv = Join-Path $root '.venv'
$python = Join-Path $venv 'Scripts\python.exe'
$pythonw = Join-Path $venv 'Scripts\pythonw.exe'
$link = Join-Path $root '微信连接 Codex.lnk'
$launchArgs = '-B "' + $main + '"'

try {
    if (-not (Test-Path -LiteralPath $main -PathType Leaf) -or
        -not (Test-Path -LiteralPath $requirements -PathType Leaf)) {
        throw '安装包不完整，请将全部文件解压到同一目录。'
    }
    if (-not (Get-Command -Name 'py.exe' -CommandType Application -ErrorAction SilentlyContinue)) {
        throw '请先安装 Python 3.12 和 Python Launcher，并勾选 Tcl/Tk 组件。'
    }
    Write-Host '正在检查 Python 3.12 和图形界面组件…'
    & py.exe -3.12 -I -B -c 'import sys, tkinter, venv, ensurepip; sys.exit(sys.version_info[:2] != (3, 12))'
    if ($LASTEXITCODE -ne 0) {
        throw '未找到完整的 Python 3.12，请确认已安装 Tcl/Tk、pip 和 venv 组件。'
    }
    Write-Host '正在验证本机 Codex 的 Windows 发布者签名…'
    Push-Location -LiteralPath $root
    try {
        & py.exe -3.12 -B -c 'from codex_agent import _executable; _executable()'
        if ($LASTEXITCODE -ne 0) {
            throw '没有找到带有效 OpenAI 签名的 Codex。请安装或更新 Windows 版 Codex 并登录。'
        }
    } finally {
        Pop-Location
    }
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
        Write-Host '正在项目目录创建 .venv…'
        & py.exe -3.12 -I -B -m venv $venv
        if ($LASTEXITCODE -ne 0) { throw '创建 .venv 失败，请检查项目目录的写入权限。' }
    }
    & $python -I -B -c 'import sys; sys.exit(sys.prefix == sys.base_prefix or sys.version_info[:2] != (3, 12))'
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $pythonw -PathType Leaf)) {
        throw '当前 .venv 不是完整的 Python 3.12 虚拟环境，请在新目录解压安装包后重试。'
    }
    Write-Host '正在安装并检查项目依赖…'
    & $python -I -X utf8 -m pip --disable-pip-version-check install --only-binary=:all: --no-input -r $requirements
    if ($LASTEXITCODE -ne 0) { throw '依赖安装失败，请检查网络及上方 pip 提示。' }
    & $python -I -X utf8 -m pip --disable-pip-version-check check
    if ($LASTEXITCODE -ne 0) { throw '依赖版本不兼容。' }
    & $python -I -B -c 'import tkinter, requests, qrcode; from PIL import Image, ImageTk, ImageDraw; from Crypto.Cipher import AES; from Crypto.Util.Padding import pad, unpad'
    if ($LASTEXITCODE -ne 0) { throw '运行组件加载失败，请检查 Python 安装。' }

    $shell = New-Object -ComObject WScript.Shell
    $existing = Test-Path -LiteralPath $link
    $shortcut = $shell.CreateShortcut($link)
    if (-not $existing) {
        $shortcut.TargetPath = $pythonw
        $shortcut.Arguments = $launchArgs
        $shortcut.WorkingDirectory = $root
        $shortcut.Description = '微桥 · 本机智能体工作台'
        $shortcut.IconLocation = (Join-Path $root 'assets\weiqiao.ico') + ',0'
        $shortcut.Save()
    } elseif ($shortcut.TargetPath -ne $pythonw -or $shortcut.Arguments -ne $launchArgs) {
        throw '已保留同名的其他快捷方式。请先将其改名，或在新目录解压后重试。'
    }
    Write-Host '安装完成。下次双击项目目录里的“微信连接 Codex”即可运行。'
    if (-not $NoLaunch) {
        Start-Process -FilePath $pythonw -ArgumentList $launchArgs -WorkingDirectory $root -WindowStyle Hidden
    }
} catch {
    Write-Host ('安装未完成。' + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
