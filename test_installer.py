"""Windows agent installer tests. No real account, messaging, shortcut or autostart."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parent
SCRIPT = ROOT / "install.ps1"


@unittest.skipUnless(sys.platform == "win32", "Windows PowerShell required")
class InstallerTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(TemporaryDirectory(prefix="微桥 install ")))
        self.home = self.base / "Programs" / "Weiqiao"
        self.target = self.home / "v0.3.0"
        self.env = dict(os.environ, LOCALAPPDATA=str(self.base), APPDATA=str(self.base),
                        WQ_INSTALL_SCRIPT=str(SCRIPT))

    def run_ps(self, code, *, success=True):
        script = "$ErrorActionPreference='Stop'\n[Console]::OutputEncoding=[Text.Encoding]::UTF8\n" + code
        proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                              cwd=self.base, env=self.env, capture_output=True, timeout=180,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        text = (proc.stdout + proc.stderr).decode("utf-8-sig", errors="replace")
        self.assertEqual(proc.returncode == 0, success, text[:600])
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

    @unittest.skipUnless(os.environ.get("WEIQIAO_TEST_ZIP"), "requires published portable ZIP")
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
foreach ($phase in 'qr','ready','network') {
    @{supervisor=120;pid=121;stage=$phase} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $stateDir.FullName 'status.json') -Encoding UTF8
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
