"""Windows agent installer tests. No real account, messaging, shortcut or autostart."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import re
from app_version import VERSION

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "install.ps1"
if os.environ.get("WEIQIAO_VERIFY_CANDIDATE")=="1":
    SCRIPT=ROOT/"dist"/("release-v"+VERSION)/"install-preview.ps1"


@unittest.skipUnless(sys.platform == "win32", "Windows PowerShell required")
class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory(prefix="微桥 install ")))
        self.home = self.base / "Programs" / "Weiqiao"
        version=re.search(r"\$version = '(v[0-9.a-z-]+)'",SCRIPT.read_text("utf-8-sig"))[1]
        self.target = self.home / version
        self.env = dict(os.environ, LOCALAPPDATA=str(self.base), APPDATA=str(self.base),
                        WQ_INSTALL_SCRIPT=str(SCRIPT))

    def run_ps(self, code, *, success=True):
        script = "$ErrorActionPreference='Stop'\n[Console]::OutputEncoding=[Text.Encoding]::UTF8\n" + code
        proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                              cwd=self.base, env=self.env, capture_output=True, timeout=180,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        text = (proc.stdout + proc.stderr).decode("utf-8-sig", errors="replace")
        self.assertEqual(proc.returncode == 0, success, text[-1200:])
        return text

    def test_damaged_download_is_not_extracted_or_started(self):
        package = self.base / "broken.zip"
        package.write_bytes(b"invalid zip")
        output = self.run_ps("& $env:WQ_INSTALL_SCRIPT -PackagePath .\\broken.zip -NoShortcut -NoLaunch",
                             success=False)
        self.assertIn("SHA-256", output)
        self.assertEqual(package.read_bytes(), b"invalid zip")
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.home.glob(".install-*")))

    def test_unrecognized_existing_directory_is_preserved(self):
        self.target.mkdir(parents=True)
        file = self.target / "Weiqiao.exe"
        file.write_bytes(b"unrecognized")
        self.run_ps("& $env:WQ_INSTALL_SCRIPT -NoShortcut -NoLaunch", success=False)
        self.assertEqual(file.read_bytes(), b"unrecognized")
        self.assertFalse(list(self.home.glob(".install-*")))

    def test_transient_download_retries_and_rejects_truncated_zip(self):
        # Exercise download fallback even when testing a preview beside its ZIP.
        standalone=self.base/"standalone.ps1"
        standalone.write_bytes(SCRIPT.read_bytes())
        self.env["WQ_INSTALL_SCRIPT"]=str(standalone)
        output = self.run_ps(r"""
function Invoke-WebRequest([string]$Uri,[string]$OutFile,[switch]$UseBasicParsing,[int]$TimeoutSec) {
    if (!$Uri.StartsWith('https://github.com/sunpengsheng5-web/weixin-codex-bridge/releases/download/')) {
        throw 'unexpected origin'
    }
    Add-Content -LiteralPath .\attempts.txt -Value 'attempt'
    if ((Get-Content .\attempts.txt | Measure-Object).Count -eq 1) { throw 'mock-redirect-secret' }
    [IO.File]::WriteAllText($OutFile,'incomplete')
}
function Start-Sleep([int]$Seconds) {}
& $env:WQ_INSTALL_SCRIPT -NoShortcut -NoLaunch
""", success=False)
        self.assertNotIn("mock-redirect-secret", output)
        self.assertEqual((self.base / "attempts.txt").read_bytes().count(b"attempt"), 3)
        self.assertFalse(self.target.exists())
        self.assertFalse(list(self.home.glob(".install-*")))

    def test_existing_mutex_skips_install_without_reading_credentials(self):
        output = self.run_ps(r"""
$guard=[Threading.Mutex]::new($false,'Local\WeixinCodexChatSupervisorV2')
try { & $env:WQ_INSTALL_SCRIPT -NoShortcut -PackagePath .\nonexistent.zip }
finally { $guard.Dispose() }
""")
        self.assertIn("ALREADY_RUNNING", output)
        self.assertFalse(self.home.exists())

    @unittest.skipUnless(os.environ.get("WEIQIAO_RC1_ZIP"),"requires verified RC1 portable ZIP")
    def test_existing_candidate_shortcut_and_custom_link(self):
        self.check_upgrade("v0.4.0-rc.1","WEIQIAO_RC1_ZIP",
                           "6946b2bff25136bddbc94f0135d37fa3c9a8f74e2ee6ea440b2a00f11e331635")

    @unittest.skipUnless(os.environ.get("WEIQIAO_RC2_ZIP"),"requires verified RC2 portable ZIP")
    def test_rc2_shortcut_and_custom_link(self):
        self.check_upgrade("v0.4.0-rc.2","WEIQIAO_RC2_ZIP",
                           "54740643e81f366b6eea3bcb8633f347e82d609f18e091692a47a271d04d0b6c")

    @unittest.skipUnless(os.environ.get("WEIQIAO_RC3_ZIP"),"requires verified RC3 portable ZIP")
    def test_rc3_shortcut_and_custom_link(self):
        self.check_upgrade("v0.4.0-rc.3","WEIQIAO_RC3_ZIP",
                           "c98c403452c4180ec61c45befa8ed71399987b1f1db55fea45cf7a59bf183ed8")

    @unittest.skipUnless(os.environ.get("WEIQIAO_RC4_ZIP"),"requires verified RC4 portable ZIP")
    def test_rc4_shortcut_and_custom_link(self):
        self.check_upgrade("v0.4.0-rc.4","WEIQIAO_RC4_ZIP",
                           "f0a2cde5f5c24f02d476d272e316623afeef6282a474dfc3a36adcde1a59916d")

    @unittest.skipUnless(os.environ.get("WEIQIAO_RC5_ZIP"),"requires verified RC5 portable ZIP")
    def test_rc5_shortcut_and_custom_link(self):
        self.check_upgrade("v0.4.0-rc.5","WEIQIAO_RC5_ZIP",
                           "6927c4ad99cde3287255dd89d6d4b3599fbcc51bcbe6bee6ec4e41eb9058052a")

    def check_upgrade(self,tag,env,sha):
        # Recreate the published layout without running an obsolete installer.
        import hashlib
        import shutil
        import zipfile
        previous=Path(os.environ[env]).resolve()
        with previous.open("rb") as stream:
            self.assertEqual(hashlib.file_digest(stream,"sha256").hexdigest(),sha)
            with zipfile.ZipFile(stream) as bundle:
                bundle.extractall(self.base)
        # A freshly unpacked EXE may still be open for reading on Windows.
        # Populate the fixture without requesting an exclusive directory rename.
        shutil.copytree(self.base/"Weiqiao",self.home/tag)
        self.env["WQ_PREVIOUS_TAG"]=tag
        self.env["WQ_CANDIDATE_TAG"]="v"+VERSION
        self.env["WQ_TEMPLATE"]=str(ROOT/"install.ps1")
        output=self.run_ps(r"""
$base=Join-Path (Get-Item -LiteralPath $env:LOCALAPPDATA).FullName 'Programs\Weiqiao'
$previousExe=Join-Path (Join-Path $base $env:WQ_PREVIOUS_TAG) "Weiqiao.exe"
$shell=New-Object -ComObject WScript.Shell
$file=Join-Path $env:LOCALAPPDATA '微桥.lnk'
$old=$shell.CreateShortcut($file)
$old.TargetPath=$previousExe
$old.WorkingDirectory=[IO.Path]::GetDirectoryName($previousExe)
$old.IconLocation="$previousExe,0"
$old.Save()
if ($env:WEIQIAO_VERIFY_CANDIDATE -eq '1') {
    . $env:WQ_INSTALL_SCRIPT -PackagePath $env:WEIQIAO_TEST_ZIP -NoShortcut -NoLaunch
} else {
    # Load installer functions via its already-running path for a pre-build test.
    $guard=[Threading.Mutex]::new($false,'Local\WeixinCodexChatSupervisorV2')
    try { . $env:WQ_TEMPLATE -NoShortcut } finally { $guard.Dispose() }
    $version=$env:WQ_CANDIDATE_TAG
    $target=Join-Path $base $version
    $exe=Join-Path $target 'Weiqiao.exe'
    [void][IO.Directory]::CreateDirectory($target)
    [IO.File]::WriteAllText($exe,'offline placeholder, never executed')
}
$link=$shell.CreateShortcut($file)
$link.Arguments='--custom'
$link.Save()
Install-WeiqiaoShortcut $exe $env:LOCALAPPDATA
if ($shell.CreateShortcut($file).TargetPath -ne $previousExe) { throw 'custom shortcut overwritten' }
$link.Arguments=''
$link.Save()
Install-WeiqiaoShortcut $exe $env:LOCALAPPDATA
$current=$shell.CreateShortcut($file)
if ($current.TargetPath -ne $exe -or $current.WorkingDirectory -ne $target) { throw 'still points to old release' }
if (!(Test-Path -LiteralPath $previousExe)) { throw 'old binary removed' }
Write-Output 'RC_UPGRADE_OK'
""")
        self.assertIn("RC_UPGRADE_OK",output)

    def test_temporarily_locked_stage_is_replaced_from_the_verified_zip(self):
        self.env["WQ_FIXTURE_TREE"]=self._fixture_tree()
        output=self.run_ps(r"""
$guard=[Threading.Mutex]::new($false,'Local\WeixinCodexChatSupervisorV2')
try { . $env:WQ_INSTALL_SCRIPT -NoShortcut } finally { $guard.Dispose() }
Add-Type -AssemblyName System.IO.Compression.FileSystem
$work=(Get-Item -LiteralPath $env:LOCALAPPDATA).FullName
$stage=Join-Path $work 'Weiqiao'
$target=Join-Path $work 'target'
$zip=Join-Path $work 'portable.zip'
[void][IO.Directory]::CreateDirectory($stage)
$path=Join-Path $stage 'held.txt'
[IO.File]::WriteAllText($path,'verified')
[IO.Compression.ZipFile]::CreateFromDirectory($stage,$zip,[IO.Compression.CompressionLevel]::Optimal,$true)
$zipHash=Get-WeiqiaoHash $zip
$treeHash=$env:WQ_FIXTURE_TREE
[IO.File]::WriteAllText($path,'locked copy')
$lock=[IO.File]::Open($path,'Open','Read','Read')
try {
    function Start-Sleep([int]$Milliseconds) {}
    Move-WeiqiaoPackage $stage $target $zip
} finally { $lock.Dispose() }
if ([IO.File]::ReadAllText((Join-Path $target 'held.txt')) -ne 'verified') { throw 'wrong bytes' }
Write-Output 'REEXTRACT_OK'
""")
        self.assertIn("REEXTRACT_OK",output)

    @staticmethod
    def _fixture_tree():
        import hashlib
        leaf=hashlib.sha256(b"verified").hexdigest()
        return hashlib.sha256(f"{leaf}  held.txt\n".encode()).hexdigest()

    @unittest.skipUnless(os.environ.get("WEIQIAO_VERIFY_CANDIDATE")=="1"
                         and os.environ.get("WEIQIAO_PREVIOUS_ZIP") and os.environ.get("WEIQIAO_TEST_ZIP"),
                         "requires previous and candidate ZIPs")
    def test_previous_release_upgrade_keeps_owner_files_and_updates_verified_link(self):
        self.env["WQ_PREVIOUS_INSTALLER"]=str(ROOT/"install.ps1")
        output=self.run_ps(r"""
# Use the short path when the volume supports 8.3 names. Windows may store a
# different spelling in the shortcut than in the process environment.
$folderInfo = (New-Object -ComObject Scripting.FileSystemObject).GetFolder($env:LOCALAPPDATA)
if ($folderInfo.ShortPath) { $env:LOCALAPPDATA = $folderInfo.ShortPath }
. $env:WQ_PREVIOUS_INSTALLER -PackagePath $env:WEIQIAO_PREVIOUS_ZIP -NoShortcut -NoLaunch
Install-WeiqiaoShortcut $exe $env:LOCALAPPDATA
$previousExe = $exe
$folder = Join-Path $env:LOCALAPPDATA 'WeixinCodexChat'
[void][IO.Directory]::CreateDirectory($folder)
foreach ($name in 'wechat.dat','example.jobs','example.channels','example.dat') {
    [IO.File]::WriteAllText((Join-Path $folder $name),'sentinel')
}
function Invoke-WebRequest { throw 'preview installer should use the local ZIP' }
. $env:WQ_INSTALL_SCRIPT -NoShortcut -NoLaunch
Install-WeiqiaoShortcut $exe $env:LOCALAPPDATA
$linkFile = Get-ChildItem -LiteralPath $env:LOCALAPPDATA -Filter *.lnk
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($linkFile.FullName)
if ($link.TargetPath -ne $exe -or $link.WorkingDirectory -ne $target -or $exe -eq $previousExe) {throw 'upgrade failed'}
if (!(Test-Path -LiteralPath $previousExe -PathType Leaf)) {throw 'old installation removed'}
function Test-WeiqiaoRunning { return $false }
Restore-WeiqiaoShortcut $env:LOCALAPPDATA
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($linkFile.FullName)
if ($link.TargetPath -ne $previousExe) {throw 'rollback failed'}
Install-WeiqiaoShortcut $exe $env:LOCALAPPDATA
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($linkFile.FullName)
if ($link.TargetPath -ne $exe) {throw 'failed to select the preview again'}
foreach ($name in 'wechat.dat','example.jobs','example.channels','example.dat') {
    if ([IO.File]::ReadAllText((Join-Path $folder $name)) -ne 'sentinel') {throw 'owner state changed'}
}
$other = Join-Path $env:SystemRoot 'System32\notepad.exe'
$link.TargetPath = $other
$link.Save()
Install-WeiqiaoShortcut $exe $env:LOCALAPPDATA
try { Restore-WeiqiaoShortcut $env:LOCALAPPDATA; throw 'unexpected restore' }
catch { if ($_.Exception.Message -eq 'unexpected restore') { throw } }
if ((New-Object -ComObject WScript.Shell).CreateShortcut($linkFile.FullName).TargetPath -ne $other) {
    throw 'unrelated shortcut changed'
}
""")
        self.assertEqual(output.count("SELF_TEST_OK"),2)
        self.assertEqual(output.count("RESTORED"),1)
        self.assertTrue((self.target/"Weiqiao.exe").is_file())

    @unittest.skipUnless(os.environ.get("WEIQIAO_TEST_ZIP"), "requires portable ZIP")
    def test_real_package_reuse_isolation_and_interactive_handoff(self):
        self.env["WEIQIAO_TEST_ZIP"] = str(Path(self.env["WEIQIAO_TEST_ZIP"]).resolve(strict=True))
        output = self.run_ps(r"""
& $env:WQ_INSTALL_SCRIPT -PackagePath $env:WEIQIAO_TEST_ZIP -NoShortcut -NoLaunch
. $env:WQ_INSTALL_SCRIPT -PackagePath .\nonexistent.zip -NoShortcut -NoLaunch
if (Test-Path (Join-Path $env:LOCALAPPDATA 'WeixinCodexChat')) { throw 'unexpected account access' }

# Exercise the real shortcut code only in the disposable folder.
Install-WeiqiaoShortcut $exe $env:LOCALAPPDATA
$linkFile = Get-ChildItem -LiteralPath $env:LOCALAPPDATA -Filter *.lnk
$link = (New-Object -ComObject WScript.Shell).CreateShortcut($linkFile.FullName)
if ($link.TargetPath -ne $exe -or $link.WorkingDirectory -ne $target) { throw 'bad shortcut' }

# Simulate the GUI handoff without actually starting the production GUI.
function Test-WeiqiaoRunning { return $false }
function Start-Process([string]$FilePath,[string]$WorkingDirectory,[switch]$PassThru) {
    if ($FilePath -ne $exe -or $WorkingDirectory -ne $target) { throw 'wrong launcher' }
    return [pscustomobject]@{Id=120;HasExited=$false}
}
function Get-Process([int]$Id, $ErrorAction) {
    if ($Id -ne 121) { throw 'wrong PID' }
    return [pscustomobject]@{Path=$exe}
}
$stateDir = New-Item -ItemType Directory -Path (Join-Path $env:LOCALAPPDATA 'WeixinCodexChat')
foreach ($phase in 'qr','ready','network','stale') {
    $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
    @{supervisor=120;pid=121;stage=$phase;timestamp=$now;last_poll=$now;connected=($phase -eq 'ready')} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stateDir.FullName 'status.json') -Encoding UTF8
    Start-WeiqiaoApp $exe
}
""")
        self.assertEqual(output.count("SELF_TEST_OK"), 2)
        for label in ("INSTALLED", "REUSED", "USER_ACTION", "RUNNING", "CHECK_CONNECTION"):
            self.assertIn(label, output)
        self.assertTrue((self.target / "Weiqiao.exe").is_file())
        self.assertFalse(list(self.home.glob(".install-*")))
        (self.target / "_internal" / "added.dll").write_bytes(b"unrecognized")
        self.run_ps("& $env:WQ_INSTALL_SCRIPT -NoShortcut -NoLaunch", success=False)
        self.assertTrue((self.target / "_internal" / "added.dll").exists())


if __name__ == "__main__":
    unittest.main()
