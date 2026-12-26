"""Non-interactive Claude Code runners for Anthropic and DeepSeek on Windows."""
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess
import threading
import uuid

from codex_agent import Agent, _SYSTEM_ENV, _TIMEOUT, _Tree
from codex_session import NotStarted, ProviderFailure


@lru_cache(maxsize=8)
def _signed(path, identity):
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    env = {k: v for k, v in os.environ.items() if k.upper() in _SYSTEM_ENV}
    env.update(PSMODULEPATH=str(shell.parent / "Modules"), PATH=str(shell.parents[2]),
               VERIFY_CLAUDE_PATH=str(path))
    script = (
        "$ErrorActionPreference='Stop';"
        r"$s=Microsoft.PowerShell.Security\Get-AuthenticodeSignature -LiteralPath $env:VERIFY_CLAUDE_PATH;"
        "if($s.Status -ne 'Valid' -or $s.SignerCertificate.GetNameInfo('SimpleName',$false)"
        " -ne 'Anthropic, PBC'){exit 1};exit 0"
    )
    return subprocess.run([str(shell), "-NoProfile", "-NonInteractive", "-Command", script],
                          env=env, cwd=shell.parent, timeout=25, creationflags=subprocess.CREATE_NO_WINDOW,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


def _executable():
    package = "node_modules/@anthropic-ai/claude-code/bin/claude.exe"
    for candidate in (Path.home() / ".local/bin/claude.exe",
                      Path(os.environ["APPDATA"]) / "npm" / package,
                      Path(os.environ["ProgramFiles"]) / "nodejs" / package):
        if not candidate.is_file():
            continue
        path = candidate.resolve(strict=True)
        if path.drive.startswith("\\\\"):
            continue
        stat = path.stat()
        if _signed(path, (stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_size)):
            return path
    raise FileNotFoundError("未找到带有效 Anthropic 签名的 Claude Code。")


class OtherAgent(Agent):
    def __init__(self, root, progress=None, thread_id=None, *, provider, api_key=""):
        if provider not in ("claude", "deepseek"):
            raise ValueError("未知模型服务。")
        if provider == "deepseek" and not api_key.strip():
            raise RuntimeError("请先在本机配置 DeepSeek API 密钥。")
        super().__init__(root, progress, thread_id)
        self.provider = provider
        self._starting = False
        self._key = api_key.strip() if provider == "deepseek" else ""

    def cancel(self):
        with self._lock:
            if self._starting:
                self._stopped = "已停止本次任务。"
                return True
            return super().cancel()

    def _launch(self):
        env = {k: v for k, v in os.environ.items() if k.upper() in _SYSTEM_ENV}
        settings = {"disableAllHooks": True, "permissions": {"deny": [
            "Read(~/.claude/**)", "Read(~/.claude.json)", "Read(**/.env)", "Read(**/.env.*)"
        ]}}
        command = [str(_executable()), "-p", "--input-format", "text", "--output-format", "json",
                   "--permission-mode", "acceptEdits", "--tools", "Read,Glob,Grep,Edit,Write",
                   "--setting-sources", "", "--settings", json.dumps(settings),
                   "--strict-mcp-config", "--disable-slash-commands", "--no-chrome"]
        env.update(DISABLE_AUTOUPDATER="1", CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1")
        if self.provider == "deepseek":
            config = Path(env["LOCALAPPDATA"]) / "WeixinCodexBridge" / "deepseek-cli"
            config.mkdir(parents=True, exist_ok=True)
            # --bare accepts ANTHROPIC_API_KEY and skips OAuth and keychain reads.
            env.update(CLAUDE_CONFIG_DIR=str(config), ANTHROPIC_API_KEY=self._key,
                       ANTHROPIC_BASE_URL="https://api.deepseek.com/anthropic",
                       ANTHROPIC_MODEL="deepseek-flash",
                       ANTHROPIC_DEFAULT_OPUS_MODEL="deepseek-flash",
                       ANTHROPIC_DEFAULT_SONNET_MODEL="deepseek-flash",
                       ANTHROPIC_DEFAULT_HAIKU_MODEL="deepseek-flash")
            command.extend(["--bare", "--model", "deepseek-flash"])
        if self.thread_id:
            command.extend(["--resume", self.thread_id])
        return command, env

    def ask(self, text, images=None):
        self.usage=None
        if images:
            raise RuntimeError("Claude 和 DeepSeek 入口仅支持文字任务，暂不接收图片。")
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError("请输入任务内容。")
        with self._serial:
            with self._lock:
                if self._closed:
                    raise RuntimeError("会话已关闭。")
                self._stopped = None
                self._starting = True
            try:
                return self._turn(text)
            except (NotStarted,ProviderFailure):
                raise
            except Exception:
                hint = ("DeepSeek 密钥、余额及 Claude Code 安装" if self._key
                        else "Claude Code 安装和本机登录")
                raise ProviderFailure(self._stopped or f"未收到有效结果，任务可能已执行。请先在电脑端核对 {hint}。") from None

            finally:
                with self._lock:
                    self._starting = False

    def _turn(self, text):
        try:
            command, env = self._launch()
        except FileNotFoundError:
            raise NotStarted("任务未启动。请在电脑端安装带有效签名的 Claude Code。") from None
        except OSError:
            raise NotStarted("任务未启动。无法准备 Claude Code 本机配置，请检查运行权限。") from None
        with self._lock:
            self._starting = False
            if self._closed or self._stopped:
                raise RuntimeError
            try:
                proc = subprocess.Popen(command, shell=False, cwd=self.root, env=env,
                                        creationflags=subprocess.CREATE_NO_WINDOW,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL)
            except OSError:
                raise NotStarted("任务未启动。Windows 无法启动 Claude Code，请检查本机安装。") from None
            try:
                tree = self._tree = _Tree(proc)
            except Exception:
                proc.kill()
                proc.wait()
                proc.stdin.close()
                proc.stdout.close()
                raise NotStarted("Windows 无法管理 Claude Code 进程，任务未启动。") from None
        timer = threading.Timer(_TIMEOUT, self._expire, (tree,))
        timer.daemon = True
        try:
            timer.start()
            if self.progress:
                try:
                    self.progress("DeepSeek 执行中" if self._key else "Claude 执行中")
                except Exception:
                    pass
            output, _ = proc.communicate(text.encode("utf-8"))
            result = json.loads(output)
            if result.get("is_error") or proc.returncode:
                code=result.get("error")
                if isinstance(code,dict):
                    code=code.get("type") or code.get("code")
                name="DeepSeek" if self._key else "Claude Code"
                if code in ("authentication_failed","authentication_error","unauthorized","invalid_api_key"):
                    action="检查 API 密钥" if self._key else "重新登录"
                    raise ProviderFailure(f"{name} 验证失败，请在电脑上{action}。")
                if code in ("rate_limit","rate_limit_error","overloaded_error"):
                    raise ProviderFailure(f"{name} 请求受限，请稍后再试。")
                if code in ("billing_error","insufficient_balance","quota_exceeded"):
                    raise ProviderFailure(f"{name} 可用额度不足，请核对余额或限额。")
                if code in ("connection_error","network_error","timeout"):
                    raise ProviderFailure(f"{name} 网络中断，任务可能已执行。请先核对本机记录。")
            if (proc.returncode or result.get("type") != "result" or result.get("is_error")
                    or result.get("subtype") != "success" or not isinstance(result.get("result"), str)
                    or not result["result"].strip()):
                raise RuntimeError
            current = str(uuid.UUID(result["session_id"]))
            self.usage=result.get("usage")
            with self._lock:
                if self._stopped or (self.thread_id and current != self.thread_id):
                    raise RuntimeError
                self.thread_id = current
            return result["result"].strip()
        finally:
            timer.cancel()
            with self._lock:
                self._tree = None
                tree.close()
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdin.close()
            proc.stdout.close()
