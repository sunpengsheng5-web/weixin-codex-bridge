#requires -Version 5.1
# Current-user Windows installer for the verified portable release.
[CmdletBinding()]
param(
    [string]$PackagePath,
    [switch]$NoLaunch,
    [switch]$RestoreStable,
    [switch]$NoShortcut
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$version = 'v0.3.0'
$revision = '8bc0fe2a60a2e6777998ca1e84ae50657a5d3dfd'
$zipLength = 40643792
$assetName = 'Weiqiao-Windows-x64-portable.zip'
$assetUrl = "https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/$version/$assetName"
$zipHash = 'e2c921a086390792fc160ccc2410ec47d7d6e309322b3cc49df0357723b8b8dc'
$treeHash = '720ede78c5ab038dd3124eb5bb4f38604ff99db3d8d78adb6f41ad1115a1e196'

function Test-WeiqiaoRunning {
    foreach ($name in 'Local\WeixinCodexChatSupervisorV2', 'Local\WeixinCodexChatLauncherV1') {
        $handle = $null
        if ([Threading.Mutex]::TryOpenExisting($name, [ref]$handle)) {
            $handle.Dispose()
            return $true
        }
    }
    return $false
}

function Assert-WeiqiaoFolder([string]$Path) {
    $info = Get-Item -LiteralPath $Path -Force
    if (!$info.PSIsContainer -or ($info.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "目录类型不符合要求，未覆盖任何文件。请检查 $Path"
    }
}

function Get-WeiqiaoHash([string]$Path) {
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $stream = [IO.File]::OpenRead($Path)
        try { return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','') }
        finally { $stream.Dispose() }
    } finally { $sha.Dispose() }
}

function Save-WeiqiaoPackage([string]$Destination) {
    for ($tryNumber = 1; $tryNumber -le 3; $tryNumber++) {
        try {
            Write-Output "正在从 GitHub 下载微桥 $version …"
            Invoke-WebRequest -UseBasicParsing -Uri $assetUrl -OutFile $Destination -TimeoutSec 600
            if ((Get-Item -LiteralPath $Destination).Length -eq $zipLength) { return }
        } catch {
            # Signed redirect URLs are temporary. Never copy them into diagnostics.
        }
        if ($tryNumber -lt 3) {
            Write-Output '下载中断或文件不完整，正在重试。'
            Start-Sleep -Seconds (2 * $tryNumber)
        }
    }
    throw "未能下载完整的便携包。可从发布页下载 $assetName 后，使用 -PackagePath 指定本地 ZIP。"
}

function Assert-WeiqiaoFiles([string]$Path, [string]$ExpectedTree = $treeHash) {
    # Hash the ordered list of file hashes and relative paths. The expected
    # value lives here, outside the installed tree, including on repeat runs.
    $paths = [Collections.Generic.List[string]]::new()
    $dirs = [Collections.Generic.Stack[string]]::new()
    $dirs.Push($Path)
    while ($dirs.Count) {
        $dir = $dirs.Pop()
        Assert-WeiqiaoFolder $dir
        foreach ($entry in [IO.Directory]::EnumerateFileSystemEntries($dir)) {
            $attr = [IO.File]::GetAttributes($entry)
            if ($attr -band [IO.FileAttributes]::ReparsePoint) { throw '程序目录含重定向链接，已停止。' }
            if ($attr -band [IO.FileAttributes]::Directory) {
                $dirs.Push($entry)
            } else {
                $paths.Add($entry.Substring($Path.Length+1).Replace('\','/'))
            }
        }
    }
    $paths.Sort([StringComparer]::Ordinal)
    $manifest = [Text.StringBuilder]::new()
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        foreach ($relative in $paths) {
            $stream = [IO.File]::OpenRead([IO.Path]::Combine($Path,$relative))
            try { $bytes = $sha.ComputeHash($stream) } finally { $stream.Dispose() }
            $digest = [BitConverter]::ToString($bytes).Replace('-','').ToLowerInvariant()
            [void]$manifest.Append($digest).Append('  ').Append($relative).Append([char]10)
        }
        $bytes = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($manifest.ToString()))
        if ([BitConverter]::ToString($bytes).Replace('-','') -ne $ExpectedTree) {
            throw '程序文件有缺失或改动，未覆盖或启动。请检查安装目录，或完整解压官方便携包到新目录。'
        }
    } finally { $sha.Dispose() }
}

function Test-WeiqiaoPackage([string]$Folder, [string]$Report) {
    $exe = Join-Path $Folder 'Weiqiao.exe'
    $test = Start-Process -FilePath $exe -ArgumentList '--self-test',('"{0}"' -f $Report) -WorkingDirectory $Folder -WindowStyle Hidden -PassThru
    try {
        if (!$test.WaitForExit(120000)) {
            $test.Kill()
            [void]$test.WaitForExit(5000)
            throw '微桥离线自检超时。'
        }
        if ($test.ExitCode -ne 0 -or !(Test-Path -LiteralPath $Report -PathType Leaf)) { throw '微桥离线自检失败。' }
    } finally { $test.Dispose() }
    $result = Get-Content -LiteralPath $Report -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($result.ok -ne $true -or $result.channels -notcontains 'weixin') { throw '微桥自检报告异常。' }
    if ($version -ne 'v0.3.0' -and ("v$($result.version)" -ne $version -or $result.commit -ne $revision)) {
        throw '自检版本或构建提交与安装清单不一致。'
    }
    Write-Output 'SELF_TEST_OK 微桥离线自检通过。'
}

function Move-WeiqiaoPackage([string]$Stage, [string]$Destination, [string]$Archive) {
    # A scanner may still have a handle to the just-tested executable.
    # Only a verified identical tree may take its place. Never merge into an existing install.
    for ($attempt = 0; ; $attempt++) {
        try {
            [IO.Directory]::Move($Stage,$Destination)
            return
        } catch {
            $reason = $_.Exception.GetBaseException()
            if (($reason.HResult -band 0xffff) -notin 5,32 -or
                (Test-Path -LiteralPath $Destination)) { throw }
            if ($attempt -ge 3) { break }
            Start-Sleep -Milliseconds (100 -shl $attempt)
            Assert-WeiqiaoFolder $Stage
        }
    }
    if ((Get-WeiqiaoHash $Archive) -ne $zipHash) { throw '安装包 SHA-256 已改变，安装已停止。' }
    $retry = Join-Path ([IO.Path]::GetDirectoryName($Archive)) ('retry-' + [guid]::NewGuid().ToString('N'))
    [IO.Compression.ZipFile]::ExtractToDirectory($Archive,$retry)
    $clean = Join-Path $retry 'Weiqiao'
    Assert-WeiqiaoFiles $clean
    [IO.Directory]::Move($clean,$Destination)
}

function Install-WeiqiaoShortcut([string]$Exe, [string]$Programs) {
    if (!$Programs) { throw '找不到当前用户的开始菜单目录。' }
    $path = Join-Path $Programs '微桥.lnk'
    $shell = New-Object -ComObject WScript.Shell
    if (Test-Path -LiteralPath $path) {
        # WScript.Shell expands 8.3 names in TargetPath. Normalize the expected
        # local path too, without resolving any unrelated shortcut destination.
        $existing = Get-Item -LiteralPath $path -Force
        if ($existing.PSIsContainer -or ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            Write-Output '开始菜单的同名项目已保留。'
            return
        }
        $previous = $shell.CreateShortcut($path)
        $legacy = $previous.TargetPath
        if ($legacy -eq $Exe) { return }
        # Accept only known releases in our own version directories and preserve custom shortcuts.
        $known = @{}
        if ($version -ne 'v0.3.0') {
            $known[(Join-Path $base 'v0.3.0\Weiqiao.exe')] = '9989c12fa739878d6859454856d9caf8fd53be1ff0a174673d3234fc47e939e2'
            $known[(Join-Path $base 'v0.4.0-rc.1\Weiqiao.exe')] = '254d91a7142eae26398974e6de5e0fb6c197e4b89b3377ffe284957d0e28c326'
            $known[(Join-Path $base 'v0.4.0-rc.2\Weiqiao.exe')] = 'f0f742ebd2bfb2529a94bdf68decbeea6376500a95a9623b4dc348d8a73bc275'
            $known[(Join-Path $base 'v0.4.0-rc.3\Weiqiao.exe')] = '83159e550d6cc8838135ed6ad5d12ade53bd75424526ccdb15e72c3b112ae1f1'
            $known[(Join-Path $base 'v0.4.0-rc.4\Weiqiao.exe')] = '62f2b715021446adef6ee0a53e01a4a71201bd92aab5bbf50b80385c3d3da85b'
            $known[(Join-Path $base 'v0.4.0-rc.5\Weiqiao.exe')] = '7c7bec8bc9eb161b73c813befe46de0e55611ba79da4bf57fac8886a61f90d8f'
        }
        if (!$legacy -or !$known.ContainsKey($legacy) -or $previous.Arguments -or
            $previous.WorkingDirectory -ne [IO.Path]::GetDirectoryName($legacy) -or
            !(Test-Path -LiteralPath $legacy -PathType Leaf) -or
            ((Get-Item -LiteralPath $legacy -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            (Get-WeiqiaoHash $legacy) -ne $known[$legacy]) {
            Write-Output '开始菜单已有同名快捷方式，已保留。'
            return
        }
    }
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $Exe
    $link.WorkingDirectory = [IO.Path]::GetDirectoryName($Exe)
    $link.IconLocation = "$Exe,0"
    $link.Save()
    Write-Output '已添加开始菜单快捷方式「微桥」。'
}

function Restore-WeiqiaoShortcut([string]$Programs) {
    # Restore only an installer-created preview link. Leave binaries and account data intact.
    if ($version -notmatch '-rc\.\d+$' -or !$Programs) { throw '请使用候选版安装脚本。' }
    if (Test-WeiqiaoRunning) { throw '请先从托盘退出微桥。' }
    $previous = Join-Path $base 'v0.3.0'
    Assert-WeiqiaoFiles $previous '720ede78c5ab038dd3124eb5bb4f38604ff99db3d8d78adb6f41ad1115a1e196'
    $path = Join-Path $Programs '微桥.lnk'
    $existing = Get-Item -LiteralPath $path -Force -ErrorAction Stop
    if ($existing.PSIsContainer -or ($existing.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw '此快捷方式不属于候选版，已保留。'
    }
    $link = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
    if ($link.TargetPath -ne $exe -or $link.Arguments -or $link.WorkingDirectory -ne $target) {
        throw '此快捷方式不属于候选版，已保留。'
    }
    $link.TargetPath = Join-Path $previous 'Weiqiao.exe'
    $link.WorkingDirectory = $previous
    $link.IconLocation = "$($link.TargetPath),0"
    $link.Save()
    Write-Output 'RESTORED 已将开始菜单恢复至 v0.3.0。未启动程序或更改账号数据。'
}

function Start-WeiqiaoApp([string]$Exe) {
    if (Test-WeiqiaoRunning) {
        Write-Output 'ALREADY_RUNNING 微桥已在运行，请从任务栏右下角的托盘图标打开。'
        return
    }
    $file = Join-Path $env:LOCALAPPDATA 'WeixinCodexChat\status.json'
    # The main window must be available for the user to scan and authorize.
    $proc = Start-Process -FilePath $Exe -WorkingDirectory ([IO.Path]::GetDirectoryName($Exe)) -PassThru
    for ($i = 0; $i -lt 90; $i++) {
        Start-Sleep -Milliseconds 500
        if ($proc.HasExited) {
            if (Test-WeiqiaoRunning) { Write-Output 'ALREADY_RUNNING 请从托盘打开微桥。'; return }
            throw '微桥启动后已退出，请检查 Windows 提示。'
        }
        try {
            $state = Get-Content -LiteralPath $file -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($state.supervisor -ne $proc.Id) { continue }
            $age = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [long]$state.timestamp
            if ($age -lt -2 -or $age -ge 60) { continue }
            $worker = Get-Process -Id ([int]$state.pid) -ErrorAction Stop
            if ($worker.Path -ne $Exe) { continue }
        } catch { continue }
        switch ($state.stage) {
            { $_ -in 'qr','scanned','pin','authorize' } {
                Write-Output 'USER_ACTION 微桥已启动。请本人在电脑和微信上完成扫码与授权。'
                return
            }
            { $_ -in 'ready','waiting','thinking','replied','receiving' } {
                if ($state.PSObject.Properties['connected'] -and !$state.connected) { continue }
                $lag = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() - [long]$state.last_poll
                if ($lag -lt -2 -or $lag -ge 150) { continue }
                Write-Output 'RUNNING 微桥已启动，微信已连接。'
                return
            }
            { $_ -in 'error','expired','storage','network','stale' } {
                Write-Output 'CHECK_CONNECTION 微桥已启动。请在窗口中检查微信授权和网络。'
                return
            }
        }
    }
    Write-Output 'START_UNCONFIRMED 已发起启动，尚未确认就绪。请检查微桥窗口或托盘。'
}

if ($env:OS -ne 'Windows_NT' -or ![Environment]::Is64BitOperatingSystem -or
    ($env:PROCESSOR_ARCHITECTURE -ne 'AMD64' -and $env:PROCESSOR_ARCHITEW6432 -ne 'AMD64')) {
    throw '此安装程序仅适用于 Windows x64。'
}
if (!$RestoreStable -and !$NoLaunch -and (Test-WeiqiaoRunning)) {
    Write-Output 'ALREADY_RUNNING 微桥已在运行，保留当前版本和任务。请单击托盘图标打开。'
    return
}
if (!$env:LOCALAPPDATA -or $env:LOCALAPPDATA -notmatch '^[A-Za-z]:\\') {
    throw '找不到当前 Windows 用户的本地应用目录。'
}
# Expand the existing parent first. GetFullPath may leave short components
# unresolved if called with several children that do not exist yet.
$localRoot = (Get-Item -LiteralPath $env:LOCALAPPDATA -Force -ErrorAction Stop).FullName
$base = Join-Path $localRoot 'Programs\Weiqiao'
$target = Join-Path $base $version
$exe = Join-Path $target 'Weiqiao.exe'
if ($RestoreStable) {
    if ($PackagePath -or $NoShortcut) { throw '还原快捷方式时无需指定安装包或禁用快捷方式。' }
    Assert-WeiqiaoFolder $base
    Restore-WeiqiaoShortcut ([Environment]::GetFolderPath('Programs'))
    return
}
[void][IO.Directory]::CreateDirectory($base)
Assert-WeiqiaoFolder $base
$work = Join-Path $base ('.install-' + [guid]::NewGuid().ToString('N'))
[void][IO.Directory]::CreateDirectory($work)
try {
    $report = Join-Path $work 'self-test.json'
    if (Test-Path -LiteralPath $target) {
        Assert-WeiqiaoFiles $target
        Test-WeiqiaoPackage $target $report
        Write-Output "REUSED 已验证并复用 $exe"
    } else {
        $zip = Join-Path $work $assetName
        # The preview script travels with a pinned ZIP and also works offline.
        if (!$PackagePath -and $version -match '-rc\.\d+$' -and $PSScriptRoot) {
            $sibling = Join-Path $PSScriptRoot $assetName
            if (Test-Path -LiteralPath $sibling -PathType Leaf) { $PackagePath = $sibling }
        }
        if ($PackagePath) {
            Copy-Item -LiteralPath $PackagePath -Destination $zip -ErrorAction Stop
        } else {
            Save-WeiqiaoPackage $zip
        }
        if ((Get-WeiqiaoHash $zip) -ne $zipHash) {
            throw '安装包 SHA-256 不匹配，未解压或运行。请从项目发布页重新下载。'
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        [IO.Compression.ZipFile]::ExtractToDirectory($zip,$work)
        $staged = Join-Path $work 'Weiqiao'
        Assert-WeiqiaoFiles $staged
        Test-WeiqiaoPackage $staged $report
        Move-WeiqiaoPackage $staged $target $zip
        Write-Output "INSTALLED 已安装 $exe"
    }
} finally {
    # Only the unique temporary folder created by this invocation is disposable.
    $resolved = [IO.Path]::GetFullPath($work)
    if ([IO.Path]::GetDirectoryName($resolved) -eq $base -and
        [IO.Path]::GetFileName($resolved) -match '^\.install-[0-9a-f]{32}$' -and
        (Test-Path -LiteralPath $resolved -PathType Container)) {
        Assert-WeiqiaoFolder $resolved
        Remove-Item -LiteralPath $resolved -Recurse -Force -ErrorAction Continue
    }
}
if (!$NoShortcut) {
    try { Install-WeiqiaoShortcut $exe ([Environment]::GetFolderPath('Programs')) }
    catch { Write-Warning "未能创建快捷方式。可直接打开 $exe" }
}
if (!$NoLaunch) { Start-WeiqiaoApp $exe }
