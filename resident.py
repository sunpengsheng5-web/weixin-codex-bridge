"""Lifetime of a user-launched tray session. Never start a system service."""
import ctypes as ct
import hashlib
import os
from ctypes import wintypes as wt
from pathlib import Path
import subprocess
import sys
import time

FROZEN = getattr(sys, "frozen", False)
APP = Path(sys.executable if FROZEN else __file__).resolve().parent
LINK = APP / "微信连接 Codex.lnk"
if FROZEN:
    fingerprint = hashlib.sha256(os.fsencode(sys.executable.lower())).hexdigest()[:24]
    LINK = Path(os.environ["LOCALAPPDATA"]) / "WeixinCodexChat" / f"portable-{fingerprint}.lnk"
MUTEX_NAME = "Local\\WeixinCodexChatSupervisorV2"
DELAYS = (2, 5, 10, 20)


def startup_link():
    """Use the current user's actual Startup directory, including redirected folders."""
    folder = ct.create_unicode_buffer(260)
    if ct.windll.shell32.SHGetFolderPathW(None, 7, None, 0, folder) or not folder.value:
        raise OSError("Windows Startup folder is unavailable")
    return Path(folder.value) / "WeixinCodexChat.lnk"


def autostart_enabled():
    try:
        link = startup_link()
        return link.is_file() and link.read_bytes() == LINK.read_bytes()
    except OSError:
        return False


def _make_shortcut():
    """Generate the reference shortcut only when the user opts into login startup."""
    LINK.parent.mkdir(parents=True, exist_ok=True)
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    script = (
        "$ErrorActionPreference='Stop';"
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:WQ_LINK);"
        "$s.TargetPath=$env:WQ_APP;$s.WorkingDirectory=$env:WQ_DIR;$s.Save()"
    )
    try:
        subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
                       cwd=shell.parent, env=dict(os.environ, WQ_LINK=str(LINK),
                                                  WQ_APP=sys.executable, WQ_DIR=str(APP)),
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=15, check=True, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.SubprocessError:
        raise OSError("Could not create shortcut") from None


def toggle_autostart():
    # Only create on an explicit menu action. Never replace a different user shortcut.
    link = startup_link()
    if autostart_enabled():
        link.unlink()
    else:
        if FROZEN:
            _make_shortcut()
        source = LINK.read_bytes()
        with link.open("xb") as target:
            target.write(source)
    return autostart_enabled()


def activate():
    from tray import CLASS_NAME, SHOW_MESSAGE
    user = ct.windll.user32
    user.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
    user.FindWindowW.restype = wt.HWND
    hwnd = user.FindWindowW(CLASS_NAME, None)
    if not hwnd:
        return False
    pid = wt.DWORD()
    user.GetWindowThreadProcessId(wt.HWND(hwnd), ct.byref(pid))
    user.AllowSetForegroundWindow(pid)
    return bool(user.PostMessageW(wt.HWND(hwnd), SHOW_MESSAGE, 0, 0))


def supervise(run, wait=time.sleep, clock=time.monotonic):
    failures = 0
    while True:
        started = clock()
        try:
            result = run()
        except OSError:
            result = 1
        if result == 0:
            return True
        if clock() - started >= 90:
            failures = 0
        if failures == len(DELAYS):
            return False
        wait(DELAYS[failures])
        failures += 1


def worker_command():
    if FROZEN:
        return [sys.executable, "--worker"]
    return [sys.executable, "-B", str(APP / "weixin.py"), "--worker"]


def launch():
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ct.c_void_p, wt.BOOL, wt.LPCWSTR]
    kernel.CreateMutexW.restype = wt.HANDLE
    handle = kernel.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        raise ct.WinError(ct.get_last_error())
    try:
        if ct.get_last_error() == 183:
            # A double click during startup must not create a second poller.
            for _ in range(40):
                if activate():
                    break
                time.sleep(.1)
            return
        if activate():
            return
        def run():
            command = worker_command()
            return subprocess.run(command, cwd=APP, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=subprocess.CREATE_NO_WINDOW).returncode
        if not supervise(run):
            ct.windll.user32.MessageBoxW(None, "程序多次启动失败，已停止自动重试。请检查本机运行环境。",
                                         "微信 · Codex 私聊", 0x10)
    finally:
        kernel.CloseHandle(wt.HANDLE(handle))
