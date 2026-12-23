"""Exercise the real relay and task router without any network or real Codex data."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from bridge import Relay
from tasks import Tasks


OWNER = "synthetic-owner"
THREAD = str(UUID(int=21))
FRESH = str(UUID(int=22))


class FakeClient:
    def __init__(self):
        self.batch = []
        self.sent = []

    def connect(self, account):
        self.owner = account["owner"]

    def updates(self, cursor, stop):
        batch, self.batch = self.batch, []
        return "next", batch

    def send(self, peer, context, text):
        if peer != self.owner or not context:
            raise AssertionError("reply outside the synthetic owner's chat")
        self.sent.append((peer, context, text))


class FakeAgent:
    def __init__(self, root, progress, thread_id=None):
        self.root, self.thread_id = root, thread_id
        self.close, self.cancel = Mock(), Mock()
        self.ask = Mock(side_effect=self.answer)

    def answer(self, text, images=None):
        self.thread_id = self.thread_id or FRESH
        return "模拟结果"


class TaskRelayTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base / "测试 项目"
        self.project.mkdir()
        self.default = self.base / "workspace"
        self.state = dict(account=dict(owner=OWNER, bot_id="mock-bot", token="mock-token",
                                     base_url="https://example.invalid"))
        self.client, self.stop, self.emit = FakeClient(), threading.Event(), Mock()
        self.persist = Mock()
        self.catalog = self.enterContext(patch("tasks.Catalog")).return_value
        self.catalog.is_busy.return_value = False
        self.row = dict(id=THREAD, title="合成会话", cwd=str(self.project),
                        updated="2020-01-01 09:00", archived=False)
        self.catalog.list.return_value = [self.row]
        self.catalog.get.side_effect = lambda key: self.row if key == THREAD else None
        self.catalog.history.return_value = "模拟历史"
        self.agent = self.enterContext(patch("tasks.Agent", side_effect=FakeAgent))
        self.media = self.enterContext(patch("tasks.Media")).return_value
        self.enterContext(patch("tasks.ILink", side_effect=AssertionError("no real client")))
        self.sequence = 0
        self.launch()

    def launch(self):
        self.tasks = Tasks(self.state["account"].copy(), self.stop, self.emit,
                           client=self.client, base=self.base, default=self.default, spawn=False)
        self.addCleanup(self.tasks.close)
        self.relay = Relay(self.client, None, self.state, self.stop, self.emit,
                           persist=self.persist, dispatch=self.tasks.dispatch)

    def receive(self, text="", items=(), **overrides):
        self.sequence += 1
        payload = list(items)
        if text:
            payload.append({"type": 1, "text_item": {"text": text}})
        message = dict(message_type=1, message_id=str(self.sequence), from_user_id=OWNER,
                       to_user_id="mock-bot", create_time_ms=int(time.time()*1000),
                       context_token="ctx-" + str(self.sequence), item_list=payload)
        message.update(overrides)
        self.client.batch = [message]
        self.relay.poll()
        return message

    def process_next(self):
        request = self.tasks.pending.get_nowait()
        try:
            self.tasks.process(*request)
        finally:
            self.tasks.pending.task_done()

    def command(self, text):
        self.receive(text)
        self.process_next()

    def test_owner_context_and_deduplication(self):
        for fields in ({"from_user_id":"other"}, {"group_id":"room"}, {"message_type":2},
                       {"context_token":""}, {"create_time_ms":1}):
            self.receive("交付 示例", items=[{"type":4}], **fields)
        self.assertFalse(self.client.sent)
        self.assertTrue(self.tasks.pending.empty())
        self.media.receive.assert_not_called()
        first = self.receive("生成文本")
        self.client.batch = [first, first]
        self.relay.poll()
        self.assertEqual(self.tasks.pending.qsize(), 1)
        self.process_next()
        self.agent.assert_called_once()
        self.assertEqual(self.client.sent, [(OWNER, first["context_token"], "模拟结果")])
        self.assertEqual(self.state["cursor"], "next")
        self.assertEqual(len(self.state["seen"]), 1)
        self.assertNotIn("生成文本", json.dumps(self.state, ensure_ascii=False))

    def test_commands_and_interrupts_during_an_active_task(self):
        self.receive("帮助")
        self.assertIn("会话", self.client.sent[-1][2])
        active = self.tasks.active = Mock()
        self.tasks.started = time.monotonic()
        self.tasks.update("模拟进行中")
        self.receive("排队任务")
        self.receive("状态")
        self.assertIn("模拟进行中", self.client.sent[-1][2])
        self.assertIn("排队  1", self.client.sent[-1][2])
        self.receive("清空队列")
        self.assertTrue(self.tasks.pending.empty())
        self.assertEqual(self.tasks.pending.unfinished_tasks, 0)
        active.cancel.assert_not_called()
        self.receive("/stop")
        active.cancel.assert_called_once()
        self.assertTrue(self.tasks.cancelled)
        self.agent.assert_not_called()

    def test_select_preview_busy_and_resume(self):
        self.command("会话 2")
        self.catalog.list.assert_called_with(query="", page=2)
        self.command("搜索 合成")
        self.catalog.list.assert_called_with(query="合成", page=1)
        self.command("历史 1")
        self.catalog.history.assert_called_once_with(THREAD)
        self.assertEqual(self.client.sent[-1][2], "模拟历史")
        self.assertIsNone(self.tasks.thread_id)
        self.command("切换 1")
        self.assertEqual((self.tasks.root, self.tasks.thread_id), (self.project, THREAD))
        self.catalog.is_busy.return_value = True
        self.command("接上次继续")
        self.agent.assert_not_called()
        self.catalog.is_busy.return_value = False
        self.command("继续")
        self.agent.assert_called_once_with(self.project, self.tasks.update, thread_id=THREAD)
        self.tasks.current.ask.assert_called_once_with("继续", images=None)
        self.receive("上次结果")
        self.assertEqual(self.client.sent[-1][2], "模拟结果")

    def test_resume_after_restart_and_switch_project(self):
        self.command("/resume " + THREAD)
        self.command("任务一")
        self.assertNotIn(THREAD.encode(), self.tasks.file.read_bytes())
        self.tasks.close()
        self.launch()
        self.assertEqual((self.tasks.root, self.tasks.thread_id), (self.project, THREAD))
        self.command("任务二")
        self.assertEqual(self.tasks.current.thread_id, THREAD)
        previous = self.tasks.current
        self.command("切换目录 " + str(self.default))
        previous.close.assert_called_once()
        self.assertEqual(self.tasks.root, self.default)
        self.assertIsNone(self.tasks.thread_id)
        self.command("新项目任务")
        self.agent.assert_called_with(self.default, self.tasks.update, thread_id=None)
        self.assertEqual(self.tasks.thread_id, FRESH)
        self.command("新对话")
        self.assertIsNone(self.tasks.thread_id)
        self.assertIsNone(self.tasks.current)

    def test_incoming_attachments_are_queued_once(self):
        image, file = self.base/"示例.png", self.base/"文档.txt"
        image.write_bytes(b"synthetic image")
        file.write_text("synthetic text", encoding="utf-8")
        self.media.receive.side_effect = [image, file]
        self.receive(items=[{"type":2}, {"type":4}])
        self.receive("比较两个附件")
        self.assertEqual(self.tasks.pending.qsize(), 2)
        self.process_next()
        self.assertEqual(self.tasks.incoming, [image,file])
        self.agent.assert_not_called()
        self.process_next()
        args, kwargs = self.tasks.current.ask.call_args
        self.assertIn("比较两个附件", args[0])
        self.assertIn("文档.txt", args[0])
        self.assertEqual(kwargs["images"], [image])
        self.assertFalse(self.tasks.incoming)
        self.command("后续消息")
        self.tasks.current.ask.assert_called_with("后续消息", images=None)

    def test_attachment_reset_and_sensitive_file_denial(self):
        self.media.receive.return_value = self.base / "mock.png"
        self.receive(items=[{"type":2}])
        self.process_next()
        self.command("切换目录 " + str(self.project))
        self.assertFalse(self.tasks.incoming)
        (self.project / ".env").write_text("test", encoding="utf-8")
        self.command("发文件 .env")
        self.media.send.assert_not_called()
        target = self.project / "mock.txt"
        target.write_text("test", encoding="utf-8")
        message = self.receive("发文件 mock.txt")
        self.process_next()
        self.media.send.assert_called_once_with(OWNER, message["context_token"], target)
        self.agent.assert_not_called()

    def test_schedule_is_independent_of_interactive_thread(self):
        self.command("切换 " + THREAD)
        self.command("定时 10分钟后 执行测试")
        self.command("定时列表")
        self.assertIn("执行测试", self.client.sent[-1][2])
        self.command("取消定时 1")
        self.assertIn("已取消", self.client.sent[-1][2])
        self.tasks.process("模拟例行任务", "job-context", [],
                           {"root":str(self.default), "id":"2"})
        self.agent.assert_called_once_with(self.default, self.tasks.update)
        self.assertEqual(self.tasks.thread_id, THREAD)
        self.assertEqual(self.tasks.root, self.project)
        self.assertIn("模拟结果", self.client.sent[-1][2])

    def test_closed_worker_does_not_execute_or_send(self):
        self.receive("等待处理")
        self.tasks.close()
        self.process_next()
        self.receive("状态")
        self.assertFalse(self.client.sent)
        self.agent.assert_not_called()


if __name__ == "__main__":
    unittest.main()
