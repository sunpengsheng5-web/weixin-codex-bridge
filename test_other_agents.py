import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import Mock, patch

from other_agents import OtherAgent


class OtherAgents(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.root),
                                     ANTHROPIC_AUTH_TOKEN="secret-oauth", CLAUDE_CODE_OAUTH_TOKEN="secret",
                                     ANTHROPIC_API_KEY="secret", ANTHROPIC_BASE_URL="https://example.invalid"))
        self.enterContext(patch("other_agents._executable", return_value="claude.exe"))
        self.tree = self.enterContext(patch("other_agents._Tree")).return_value
        self.spawn = self.enterContext(patch("other_agents.subprocess.Popen"))
        self.proc = self.spawn.return_value
        self.proc.returncode = 0
        self.proc.poll.return_value = 0
        self.sid = str(uuid.uuid4())
        self.answer(self.sid)

    def answer(self, sid):
        data = dict(type="result", subtype="success", result="已完成", session_id=sid, is_error=False)
        self.proc.communicate.return_value = (json.dumps(data).encode(), None)

    def test_deepseek(self):
        progress = Mock()
        agent = OtherAgent(self.root, progress, provider="deepseek", api_key="deepseek-key")
        self.assertEqual(agent.ask("你好 & whoami"), "已完成")
        self.proc.communicate.assert_called_once_with("你好 & whoami".encode())
        cmd = self.spawn.call_args.args[0]
        options = self.spawn.call_args.kwargs
        self.assertFalse(options["shell"])
        self.assertEqual(options["cwd"], self.root)
        self.assertIn("--bare", cmd)
        self.assertIn("acceptEdits", cmd)
        self.assertNotIn("Bash", cmd[cmd.index("--tools") + 1])
        self.assertNotIn("deepseek-key", str(cmd))
        self.assertNotIn("whoami", str(cmd))
        env = options["env"]
        self.assertEqual(env["ANTHROPIC_API_KEY"], "deepseek-key")
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://api.deepseek.com/anthropic")
        self.assertNotIn("ANTHROPIC_AUTH_TOKEN", env)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)
        self.assertTrue(Path(env["CLAUDE_CONFIG_DIR"]).is_dir())
        self.assertEqual(os.environ["ANTHROPIC_API_KEY"], "secret")
        self.tree.close.assert_called_once()
        progress.assert_called_once()
        self.assertEqual(agent.thread_id, self.sid)
        self.assertEqual(agent.ask("继续"), "已完成")
        self.assertEqual(self.spawn.call_args.args[0][-2:], ["--resume", self.sid])

    def test_claude(self):
        agent = OtherAgent(self.root, provider="claude")
        agent.ask("你好")
        self.assertNotIn("--bare", self.spawn.call_args.args[0])
        self.assertNotIn("ANTHROPIC_BASE_URL", self.spawn.call_args.kwargs["env"])
        self.assertNotIn("ANTHROPIC_API_KEY", self.spawn.call_args.kwargs["env"])
        self.answer(str(uuid.uuid4()))
        with self.assertRaises(RuntimeError):
            agent.ask("继续")
        self.assertEqual(agent.thread_id, self.sid)
        agent.close()
        with self.assertRaises(RuntimeError):
            agent.ask("已关闭")

    def test_cancel(self):
        agent = OtherAgent(self.root, provider="claude")
        def cancel(text):
            self.assertTrue(agent.cancel())
            return self.proc.communicate.return_value
        self.proc.communicate.side_effect = cancel
        with self.assertRaisesRegex(RuntimeError, "已停止"):
            agent.ask("任务")
        self.tree.stop.assert_called_once()
        self.assertIsNone(agent.thread_id)

    def test_provider_errors_are_categorized_without_echoing_messages(self):
        agent=OtherAgent(self.root,provider="deepseek",api_key="private-demo")
        for code,label in [("authentication_failed","密钥"),("rate_limit_error","请求受限"),
                           ("billing_error","额度"),("network_error","网络")]:
            with self.subTest(code=code):
                data=dict(type="result",is_error=True,error=dict(type=code,message="private-demo"))
                self.proc.communicate.return_value=(json.dumps(data).encode(),None)
                with self.assertRaisesRegex(RuntimeError,label) as exc:
                    agent.ask("demo")
                self.assertNotIn("private-demo",str(exc.exception))

    def test_reject(self):
        with self.assertRaises(RuntimeError):
            OtherAgent(self.root, provider="deepseek")
        agent = OtherAgent(self.root, provider="claude")
        with self.assertRaisesRegex(RuntimeError, "图片"):
            agent.ask("任务", images=["test.png"])
        self.spawn.assert_not_called()
        self.proc.communicate.return_value = (b"secret-oauth", None)
        with self.assertRaises(RuntimeError) as err:
            agent.ask("任务")
        self.assertNotIn("secret", str(err.exception))
