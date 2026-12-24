"""Unattended tests for the Windows worker. No model or Weixin requests."""

import ctypes
from ctypes import wintypes
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
import uuid

from codex_agent import Agent, _command, _environment, _executable, _installations


def transcript(thread_id, finish=True):
    rows = [
        {"type": "thread.started", "thread_id": thread_id},
        {"type": "item.completed", "item": {"type": "error", "message": "private warning"}},
        {"type": "turn.started"},
        {"type": "item.started", "item": {"type": "command_execution", "command": "private"}},
        {"type": "item.completed", "item": {"type": "command_execution", "exit_code": 0,
                                             "aggregated_output": "private"}},
        {"type": "item.completed", "item": {"type": "agent_message", "phase": "commentary",
                                             "text": "private progress"}},
        {"type": "item.completed", "item": {"type": "agent_message", "phase": "final_answer",
                                             "text": "完成"}},
    ]
    rows.append({"type": "turn.completed" if finish else "turn.failed"})
    return io.BytesIO(b"\n".join(json.dumps(row).encode() for row in rows))


class AgentTest(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.ident = str(uuid.uuid4())
        self.worker = Agent(Path.cwd(), self.events.append, background=True)
        self.addCleanup(self.worker.close)

    def test_json_and_progress(self):
        self.assertEqual(self.worker._read(transcript(self.ident), None), "完成")
        self.assertEqual(self.worker.thread_id, self.ident)
        self.assertEqual(self.events, ["正在运行本机命令"])
        self.worker.clear()
        self.assertIsNone(self.worker.thread_id)

    def test_refuse_unexpected_thread_or_failure(self):
        with self.assertRaises(ValueError):
            self.worker._read(transcript(self.ident), str(uuid.uuid4()))
        with self.assertRaises(ValueError):
            self.worker._read(transcript(self.ident, False), self.ident)
        with self.assertRaises(RuntimeError):
            Agent(Path.cwd(), thread_id="--last")

    @patch("codex_agent._executable", return_value=Path(sys.executable))
    def test_args_and_attachment(self, _mock_executable):
        for session in (None, self.ident):
            args = _command(Path.cwd(), session, [__file__])
            self.assertEqual(args[-1], "-")
            self.assertNotIn("--no-daemon", args)
            self.assertEqual(args[args.index("--sandbox") + 1], "workspace-write")
            self.assertIn('approval_policy="never"', args)
            self.assertIn("sandbox_workspace_write.network_access=true", args)
            self.assertNotIn("--ignore-user-config", args)
            self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", args)
            self.assertEqual(args[args.index("--image") + 1], str(Path(__file__).resolve()))
            if session:
                self.assertIn("resume", args)
                self.assertLess(args.index("--sandbox"), args.index("resume"))
                self.assertLess(args.index("--cd"), args.index("resume"))
                self.assertEqual(args[-2], session)

    def test_credential_allowlist(self):
        config = """
            [mcp_servers.enabled_service]
            bearer_token_env_var = "EXPLICIT_BEARER"
            env_vars = ["EXPLICIT_STDIO"]
            env_http_headers = {X-Test = "EXPLICIT_HEADER"}
            [mcp_servers.disabled_service]
            enabled = false
            env_vars = ["DISABLED_CREDENTIAL"]
        """
        inherited = {
            "CODEX_HOME": str(Path.cwd()), "GITHUB_TOKEN": "demo", "GH_TOKEN": "demo",
            "CODEX_THREAD_ID": "other", "DISABLED_CREDENTIAL": "unused",
            "EXPLICIT_BEARER": "stub", "EXPLICIT_STDIO": "stub", "EXPLICIT_HEADER": "stub",
        }
        with patch.dict(os.environ, inherited, clear=True), patch.object(Path, "read_text", return_value=config):
            self.assertEqual(set(_environment()),
                             {"EXPLICIT_BEARER", "EXPLICIT_STDIO", "EXPLICIT_HEADER", "CODEX_HOME"})

    def test_trusted_locations_without_cwd_or_path_fallback(self):
        with patch.dict(os.environ, {"PATH": str(Path.cwd())}):
            self.assertNotIn(Path.cwd() / "codex.exe", list(_installations()))
            self.assertTrue(any("codex-win32-x64" in p.parts for p in _installations()))
            self.assertTrue(any("codex-win32-arm64" in p.parts for p in _installations()))
            with patch("codex_agent._installations", return_value=[]):
                with self.assertRaises(FileNotFoundError):
                    _executable()
            path = Path.cwd() / "codex.exe"
            with patch("codex_agent._installations", return_value=[path]), \
                    patch.object(Path, "is_file", return_value=True), \
                    patch.object(Path, "resolve", return_value=path), \
                    patch.object(Path, "stat", return_value=Path(sys.executable).stat()), \
                    patch("codex_agent._signed_codex", return_value=False):
                with self.assertRaises(FileNotFoundError):
                    _executable()

    def test_abrupt_owner_exit_stops_child(self):
        # Kill only the parent test interpreter, without running its cleanup code.
        script = (
            'import subprocess,sys,time; from codex_agent import _Tree; '
            'proc=subprocess.Popen([sys.executable,"-I","-c","import time;time.sleep(40)"]); '
            'job=_Tree(proc); print(proc.pid,flush=True); time.sleep(40)'
        )
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.restype = wintypes.HANDLE
        k.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        with subprocess.Popen([sys.executable, "-B", "-c", script], stdout=subprocess.PIPE,
                              cwd=Path(__file__).parent, creationflags=subprocess.CREATE_NO_WINDOW) as parent:
            try:
                child = k.OpenProcess(0x00100000, False, int(parent.stdout.readline()))
                self.assertTrue(child)
            finally:
                parent.kill()
                parent.wait(6)
            try:
                self.assertEqual(k.WaitForSingleObject(child, 4000), 0)
            finally:
                k.CloseHandle(child)

    def test_real_process_tree_cancellation_and_reuse(self):
        # The synthetic process creates a grandchild sleeping in memory.
        # Both must be stopped, without a taskkill wildcard or live account.
        code = (
            'import sys,subprocess,json,time; sys.stdin.read(); '
            'p=subprocess.Popen([sys.executable,"-I","-c","import time; time.sleep(45)"]); '
            'print(json.dumps({"type":"item.started","item":{"type":"command_execution"},'
            '"child":p.pid}),flush=True); time.sleep(45)'
        )
        started = threading.Event()
        child = []
        original = self.worker._read

        def monitor(stream, requested):
            child.append(json.loads(stream.readline())["child"])
            started.set()
            return original(stream, requested)

        errors = []
        def ask():
            try:
                self.worker.ask("中文")
            except RuntimeError as exc:
                errors.append(str(exc))

        with patch("codex_agent._command", return_value=[sys.executable, "-I", "-c", code]), \
                patch.object(self.worker, "_read", monitor):
            caller = threading.Thread(target=ask)
            caller.start()
            self.assertTrue(started.wait(10))
            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.OpenProcess.restype = wintypes.HANDLE
            k.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
            k.CloseHandle.argtypes = (wintypes.HANDLE,)
            process = k.OpenProcess(0x00100000, False, child[0])  # SYNCHRONIZE
            self.assertTrue(process)
            try:
                self.assertTrue(self.worker.cancel())
                caller.join(6)
                self.assertFalse(caller.is_alive())
                self.assertEqual(k.WaitForSingleObject(process, 3000), 0)
                self.assertEqual(errors, ["已停止本次任务。"])
            finally:
                k.CloseHandle(process)
        code = "import sys; sys.stdin.read(); sys.stdout.buffer.write(%r)" % transcript(self.ident).read()
        with patch("codex_agent._command", return_value=[sys.executable, "-I", "-c", code]):
            self.assertEqual(self.worker.ask("one more"), "完成")
        self.worker.close()
        with self.assertRaises(RuntimeError):
            self.worker.ask("closed")


if __name__ == "__main__":
    unittest.main()
