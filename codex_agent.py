"""Windows Codex worker for a single authorized Weixin conversation."""

import ctypes
from ctypes import wintypes
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess
import threading
import time
import tomllib
from typing import NamedTuple
import uuid

from codex_session import (NotStarted, SessionBusy, StartupInterrupted, TurnDisconnected, TurnFailed,
                           WorkspaceMismatch, turn_events)


_TIMEOUT = 1800
_SYSTEM_ENV = frozenset((
    "SYSTEMROOT WINDIR SYSTEMDRIVE COMSPEC OS ALLUSERSPROFILE PROGRAMDATA "
    "PROCESSOR_ARCHITECTURE PROCESSOR_ARCHITEW6432 NUMBER_OF_PROCESSORS "
    "PROGRAMFILES PROGRAMFILES(X86) PROGRAMW6432 COMMONPROGRAMFILES COMMONPROGRAMFILES(X86) "
    "USERNAME USERDOMAIN USERPROFILE HOMEDRIVE HOMEPATH APPDATA LOCALAPPDATA TEMP TMP "
    "PATH PATHEXT PSMODULEPATH COMPUTERNAME LANG LC_ALL TZ"
).split())
_CODEX_ENV = frozenset((
    "CODEX_HOME HOME XDG_CONFIG_HOME HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY "
    "SSL_CERT_FILE SSL_CERT_DIR NODE_EXTRA_CA_CERTS"
).split())
_CONFIG = (
    'approval_policy="never"',
    'sandbox_mode="workspace-write"',
    'sandbox_workspace_write.writable_roots=[]',
    'sandbox_workspace_write.exclude_tmpdir_env_var=true',
    'sandbox_workspace_write.exclude_slash_tmp=true',
    'sandbox_workspace_write.network_access=true',
    'windows.sandbox="unelevated"',
)
_PROGRESS = {
    "command_execution": "正在运行本机命令",
    "file_change": "正在修改工作目录内的文件",
    "mcp_tool_call": "正在调用已连接的工具",
    "custom_tool_call": "正在调用工具",
    "dynamic_tool_call": "正在调用工具",
    "web_search": "正在查询网络资料",
    "collab_tool_call": "正在协调子任务",
}


class ToolActivity(NamedTuple):
    """One immutable snapshot for the tray and chat, without tool arguments or output."""
    completed: int
    label: str
    updated: float


def _thread(value):
    if value is None:
        return None
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        raise RuntimeError("Codex 会话编号无效。") from None


def _installations():
    """Known desktop and native npm paths. Never search the message's directory."""
    base = Path(os.environ["LOCALAPPDATA"]) / "OpenAI" / "Codex" / "bin"
    yield from sorted(base.glob("*/codex.exe"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    yield base / "codex.exe"
    yield Path.home() / ".local" / "bin" / "codex.exe"
    prefixes = [Path(os.environ["APPDATA"]) / "npm", Path(os.environ["ProgramFiles"]) / "nodejs"]
    if os.environ.get("NPM_CONFIG_PREFIX"):
        prefixes.append(Path(os.environ["NPM_CONFIG_PREFIX"]))
    for prefix in prefixes:
        if not prefix.is_absolute():
            continue
        scope = prefix / "node_modules" / "@openai"
        for arch, triple in (("x64", "x86_64"), ("arm64", "aarch64")):
            package = "codex-win32-" + arch
            for path in (scope / "codex" / "node_modules" / "@openai" / package,
                         scope / package, scope / "codex"):
                yield path / "vendor" / (triple + "-pc-windows-msvc") / "codex" / "codex.exe"


@lru_cache(maxsize=8)
def _signed_codex(path, identity):
    # The cache key includes the file identity for in-place desktop updates.
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    env = {k.upper(): v for k, v in os.environ.items() if k.upper() in _SYSTEM_ENV}
    env["PSMODULEPATH"] = str(shell.parent / "Modules")
    env["PATH"] = str(shell.parents[2])
    env["VERIFY_CODEX_PATH"] = str(path)
    script = (
        "$ErrorActionPreference='Stop';"
        "$s=Microsoft.PowerShell.Security\\Get-AuthenticodeSignature -LiteralPath $env:VERIFY_CODEX_PATH;"
        "if($s.Status -ne 'Valid'){exit 1};"
        "$name=$s.SignerCertificate.GetNameInfo('SimpleName',$false);"
        "if($name -notin @('OpenAI OpCo, LLC','OpenAI, LLC','OpenAI, Inc.')){exit 1};exit 0"
    )
    check = subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
                           env=env, cwd=shell.parent, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return check.returncode == 0


def _executable():
    for candidate in _installations():
        if not candidate.is_absolute() or candidate.drive.startswith("\\\\") or not candidate.is_file():
            continue
        path = candidate.resolve(strict=True)
        if path.name.lower() != "codex.exe" or path.drive.startswith("\\\\"):
            continue
        stat = path.stat()
        if _signed_codex(path, (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size)):
            return path
    raise FileNotFoundError("未找到带有效 OpenAI 签名的本机 Codex。")


def _server_command():
    args = [str(_executable()), "app-server", "--stdio"]
    for value in _CONFIG:
        args.extend(("-c", value))
    return args


def _command(root, thread_id, images):
    # --no-daemon is for interactive clients. Keep sandbox and cwd before
    # 'resume' so an older thread's permissions do not become the defaults.
    args = [str(_executable()), "exec", "--sandbox", "workspace-write", "--cd", str(root)]
    for value in _CONFIG:
        args.extend(("-c", value))
    if thread_id:
        args.append("resume")
    args.extend(("--json", "--skip-git-repo-check"))
    if isinstance(images, (str, os.PathLike)):
        images = [images]
    for image in images or ():
        path = Path(image).resolve(strict=True)
        if not path.is_file():
            raise ValueError
        args.extend(("--image", str(path)))
    if thread_id:
        args.append(_thread(thread_id))
    return args + ["-"]


def _configured_env():
    # Only the user's own config can opt an enabled MCP or model provider
    # into receiving additional variables. Ignore project-level .codex files.
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if not home.is_absolute():
        return
    try:
        config = tomllib.loads((home / "config.toml").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return
    for server in config.get("mcp_servers", {}).values():
        if not server.get("enabled", True):
            continue
        yield server.get("bearer_token_env_var")
        yield from server.get("env_vars", [])
        yield from server.get("env_http_headers", {}).values()
    provider = config.get("model_providers", {}).get(config.get("model_provider", "openai"), {})
    yield provider.get("env_key")
    yield from provider.get("env_http_headers", {}).values()


def _environment():
    allowed = _SYSTEM_ENV | _CODEX_ENV | {k.upper() for k in _configured_env() if isinstance(k, str)}
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


class _BasicLimits(ctypes.Structure):
    _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                ("flags", wintypes.DWORD), ("min_ws", ctypes.c_size_t),
                ("max_ws", ctypes.c_size_t), ("process_limit", wintypes.DWORD),
                ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                ("scheduling", wintypes.DWORD)]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [("basic", _BasicLimits), ("io_counters", ctypes.c_uint64 * 6),
                ("memory_limits_and_peaks", ctypes.c_size_t * 4)]


class _Tree:
    """Put Codex in an unnamed job before supplying the prompt via stdin."""

    def __init__(self, proc):
        k = self.api = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        k.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int,
                                               ctypes.POINTER(_ExtendedLimits), wintypes.DWORD)
        k.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.handle = k.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = _ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        configured = k.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        if not configured or not k.AssignProcessToJobObject(self.handle, int(proc._handle)):
            error = ctypes.get_last_error()
            k.CloseHandle(self.handle)
            raise ctypes.WinError(error)

    def stop(self):
        self.api.TerminateJobObject(self.handle, 1)

    def close(self):
        self.stop()
        self.api.CloseHandle(self.handle)


class Agent:
    """One native Codex thread. Restart each turn using its exact session UUID."""

    def __init__(self, root: Path, progress=None, thread_id=None, *, background=False):
        self.root = Path(root).resolve(strict=True)
        if not self.root.is_dir():
            raise ValueError("请选择有效的工作目录。")
        self.thread_id = _thread(thread_id)
        self._background = background
        self.progress = progress
        self.on_binding = None
        self.before_resume = None
        self.tool_activity = None
        self._lock = threading.RLock()
        self._serial = threading.Lock()
        self._tree = None
        self._closed = False
        self._stopped = None

    def _stop(self, reason):
        if self._tree is None:
            return False
        self._stopped = reason
        self._tree.stop()
        return True

    def cancel(self):
        with self._lock:
            return self._stop("已停止本次任务。")

    def clear(self):
        with self._lock:
            self.cancel()
            self.thread_id = None

    def close(self):
        with self._lock:
            self._closed = True
            self.cancel()

    def _expire(self, job):
        with self._lock:
            if self._tree is job:
                self._stop("任务超过 30 分钟，已停止。")

    def _read(self, stream, requested):
        return self._consume((json.loads(line) for line in stream), requested)

    def _consume(self, events, requested):
        ready, done, reply = False, False, ""
        announced = set()
        pending = {}
        completed = 0
        for event in events:
            kind = event.get("type")
            item = event.get("item") or {}
            tool = item.get("type")
            if kind in ("thread.prepared", "thread.started"):
                current = _thread(event.get("thread_id"))
                if not current or (requested and current != requested):
                    raise ValueError
                with self._lock:
                    if self._stopped:
                        break
                    self.thread_id = current
                    ready = kind == "thread.started"
                # Never hold the agent lock while calling back into Tasks.
                if self.on_binding:
                    self.on_binding(current, event.get("turn_id"))
            elif kind in ("item.started", "item.completed") and tool in _PROGRESS:
                key = item.get("id") or tool
                if kind == "item.started":
                    pending[key] = _PROGRESS[tool]
                else:
                    pending.pop(key, None)
                    completed += 1
                label = next(reversed(pending.values()), "")
                self.tool_activity = ToolActivity(completed, label, time.monotonic())
                # Only the log is throttled. Every event updates live progress.
                if kind == "item.started" and tool not in announced and self.progress:
                    announced.add(tool)
                    try:
                        self.progress(_PROGRESS[tool])
                    except Exception:
                        pass  # A delivery/UI error should not restart a command.
            elif (kind == "item.completed" and tool == "agent_message"
                  and item.get("phase") in (None, "final_answer")):
                reply = item["text"].strip()
            elif kind == "turn.completed":
                self.usage=event.get("usage")
                done = True
            elif kind == "turn.failed":
                raise ValueError
        if not ready or not done or not reply:
            raise ValueError
        return reply

    def ask(self, text: str, images=None) -> str:
        self.usage=None
        if not isinstance(text, str) or (not text.strip() and not images):
            raise RuntimeError("请输入任务内容或发送图片。")
        with self._serial:
            with self._lock:
                if self._closed:
                    raise RuntimeError("Codex 已停止。")
                self._stopped = None
                self.tool_activity = None
            try:
                return self._run(text.strip() or "请分析这张图片。", images)
            except (SessionBusy, StartupInterrupted, TurnDisconnected, TurnFailed, WorkspaceMismatch, NotStarted):
                if self._stopped:
                    raise RuntimeError(self._stopped) from None
                raise
            except Exception:
                with self._lock:
                    problem = self._stopped
                raise RuntimeError(problem or "本机 Codex 任务未完成，请检查登录、会话和目录权限。") from None

    def _run(self, text, images):
        with self._lock:
            if self._closed:
                raise ValueError
            requested = self.thread_id
            try:
                command = _command(self.root, requested, images) if self._background else _server_command()
                proc = subprocess.Popen(
                    command, cwd=Path(command[0]).parent, shell=False,
                    creationflags=subprocess.CREATE_NO_WINDOW, env=_environment(),
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
            except FileNotFoundError:
                raise NotStarted("任务未启动。请在电脑端安装或更新带有效签名的 Codex。") from None
            except OSError:
                raise NotStarted("任务未启动。Windows 无法启动 Codex，请检查本机运行权限。") from None
            try:
                tree = self._tree = _Tree(proc)
            except Exception:
                proc.kill()
                proc.wait()
                proc.stdin.close()
                proc.stdout.close()
                raise NotStarted("Windows 无法管理 Codex 进程，任务未启动。") from None
        timer = threading.Timer(_TIMEOUT, self._expire, (tree,))
        timer.daemon = True
        try:
            timer.start()
            if self._background:
                proc.stdin.write(text.encode("utf-8"))
                proc.stdin.close()
                reply = self._read(proc.stdout, requested)
                if proc.wait() != 0:
                    raise ValueError
            else:
                if requested and self.before_resume:
                    self.before_resume()
                events = turn_events(proc, self.root, requested, text, images)
                reply = self._consume(events, requested)
                proc.stdin.close()
                try:
                    proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    pass  # The completed turn is durable. The job is closed below.
        finally:
            timer.cancel()
            with self._lock:
                self._tree = None
                tree.close()
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdout.close()
            proc.stdin.close()
        if self._stopped:
            raise ValueError
        return reply
