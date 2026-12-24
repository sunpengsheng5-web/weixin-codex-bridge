"""Isolated provider profiles with synthetic adapters and owner snapshots."""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tasks import Notice
import test_tasks as relay
from test_shared_channels import Hub


SECRET = "private-synthetic-key"


class Other:
    def __init__(self, root, progress=None, thread_id=None, *, provider, api_key=""):
        self.root, self.progress, self.thread_id = root, progress, thread_id
        self.provider = provider
        self.ask = Mock(side_effect=self.answer)
        self.cancel, self.close = Mock(), Mock()

    def answer(self, text, images=None):
        self.thread_id = self.thread_id or self.provider + "-thread"
        return self.provider + "-answer"


class AgentSwitch(unittest.TestCase):
    def setUp(self):
        self.chat = chat = relay.TaskRelayTests()
        self.addCleanup(chat.doCleanups)
        chat.setUp()
        self.service = chat.tasks
        self.other = Mock(side_effect=Other)
        self.enterContext(patch.dict(sys.modules, other_agents=SimpleNamespace(OtherAgent=self.other)))

    def restart(self):
        self.service.close()
        self.chat.launch()
        self.service = self.chat.tasks

    def test_profiles_resume_with_isolated_attachments_menus_and_answers(self):
        chat, service = self.chat, self.service
        self.assertEqual(service.desktop_snapshot()["provider"], "codex")
        chat.command("切换 " + relay.THREAD)
        chat.command("原任务")
        previous = service.current
        photo = chat.base / "private.png"
        photo.write_bytes(b"demo")
        chat.media.receive.return_value = photo
        chat.receive(items=[{"type": 2}])
        chat.process_next()
        chat.catalog.projects.return_value = [(chat.project, 1)]
        chat.command("项目列表")
        codex_menu = service.projects.menu
        service.desktop_agent("claude")
        previous.close.assert_called_once()
        self.assertEqual(service.root, chat.default)
        self.assertFalse(service.incoming or service.thread_id or service.projects.menu or service.last_result)
        chat.command("新任务")
        service.current.ask.assert_called_once_with("新任务", images=None)
        self.other.assert_called_once_with(chat.default, service.update, thread_id=None,
                                           provider="claude", api_key="")
        service.desktop_agent("codex")
        self.assertIs(service.projects.menu, codex_menu)
        self.assertEqual((service.thread_id, service.root), (relay.THREAD, chat.project))
        self.assertEqual(service.last_result, "模拟结果")
        chat.command("接着做")
        chat.agent.assert_called_with(chat.project, service.update, thread_id=relay.THREAD)
        self.assertEqual(service.current.ask.call_args.kwargs["images"], [photo])
        service.desktop_agent("claude")
        self.assertEqual(service.last_result, "claude-answer")
        chat.command("继续")
        self.assertEqual(self.other.call_args.kwargs["thread_id"], "claude-thread")

    def test_deepseek_key_and_recovery(self):
        service = self.service
        for provider in ("unknown", "deepseek"):
            with self.assertRaises(Notice):
                service.desktop_agent(provider)
        self.assertFalse(service.desktop_snapshot()["deepseek_key_set"])
        service.desktop_agent("deepseek", SECRET)
        self.chat.command("合成任务")
        self.assertEqual(self.other.call_args.kwargs["api_key"], SECRET)
        service.current.ask.assert_called_once_with("合成任务", images=None)
        self.assertNotIn(SECRET.encode(), service.file.read_bytes())
        self.restart()
        service = self.service
        self.assertEqual(service.desktop_snapshot()["provider"], "deepseek")
        self.assertTrue(service.desktop_snapshot()["deepseek_key_set"])
        self.chat.command("重启后继续")
        self.assertEqual(self.other.call_args.kwargs["thread_id"], "deepseek-thread")
        self.chat.catalog.get.assert_not_called()
        self.chat.catalog.is_busy.assert_not_called()
        service.current.ask.side_effect = lambda *a, **k: SECRET
        self.chat.command("合成回复")
        service.desktop_agent("claude")
        self.chat.command("普通任务")
        self.assertFalse(self.other.call_args.kwargs["api_key"])
        service.desktop_agent("deepseek", "")
        self.chat.command("继续")
        self.assertEqual(self.other.call_args.kwargs["api_key"], SECRET)
        for record in (service.desktop_snapshot(), self.chat.emit.call_args_list, self.chat.client.sent):
            self.assertNotIn(SECRET, str(record))

    def test_busy_guards_and_codex_only_session_commands(self):
        service = self.service
        self.chat.receive("合成任务")
        with self.assertRaises(Notice):
            service.desktop_agent("claude")
        service.desktop_clear()
        service.desktop_agent("claude")
        with self.assertRaises(Notice):
            service.desktop_session(relay.THREAD)
        for cmd in ("会话", "切换 1", "历史 1", "定时 10分钟后 任务"):
            self.chat.command(cmd)
            self.assertIn("Codex", self.chat.client.sent[-1][2])
        self.chat.catalog.get.assert_not_called()
        self.chat.catalog.list.assert_not_called()
        self.other.assert_not_called()
        self.chat.command("普通任务")
        self.other.assert_called_once()
        service.desktop_session()
        self.assertIsNone(service.thread_id)

    def test_scheduled_codex_does_not_replace_shared_channel_agent(self):
        job = self.chat.claim()
        service = self.service
        service.desktop_agent("claude")
        hub = Hub()
        service.bind_channels(hub)
        service.channel_message("first", "1", "外部任务")
        self.chat.process_next()
        active = service.current
        self.chat.command("微信任务")
        service.process(job["text"], "job-context", [], job)
        self.chat.agent.assert_called_once_with(self.chat.default, service.update, background=True)
        self.assertIs(service.current, active)
        self.assertEqual(service.thread_id, "claude-thread")
        self.assertEqual(service.last_result, "claude-answer")
        self.assertEqual(active.ask.call_count, 2)
        service.desktop_agent("codex")
        self.assertEqual(service.last_result, "定时任务 1\n模拟结果")
        service.channel_message("first", "2", "上次结果")
        self.assertNotIn("claude-answer", hub.sent[-1][1])
        service.desktop_agent("claude")
        service.channel_message("first", "3", "上次结果")
        self.assertEqual(hub.sent[-1], ("first", "claude-answer"))
