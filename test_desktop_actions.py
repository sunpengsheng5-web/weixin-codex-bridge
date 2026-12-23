"""Offline desktop controls over the same owner journal used by WeChat."""
import threading
import unittest
from unittest.mock import patch

from tasks import Notice
import test_tasks as relay


class DesktopActions(unittest.TestCase):
    def setUp(self):
        self.chat = chat = relay.TaskRelayTests()
        self.addCleanup(chat.doCleanups)
        chat.setUp()
        self.tasks = chat.tasks

    def test_running_snapshot_stop_and_clear(self):
        chat, service = self.chat, self.tasks
        chat.receive("检查\n文件")
        chat.receive("第二项")
        entered, resume = threading.Event(), threading.Event()

        def wait(agent, *args, **kwargs):
            service.update("正在运行本机命令")
            entered.set()
            resume.wait(5)
            return "模拟结果"

        with patch.object(relay.FakeAgent, "answer", wait):
            worker = threading.Thread(target=chat.process_next)
            worker.start()
            try:
                self.assertTrue(entered.wait(3))
                snapshot = service.desktop_snapshot()
                self.assertEqual(snapshot["calls"], 1)
                self.assertTrue(snapshot["active"])
                self.assertEqual(snapshot["progress"], "正在运行本机命令")
                self.assertIsInstance(snapshot["elapsed"], int)
                self.assertEqual(snapshot["queue"], [
                    ("运行中", chat.default.name, "检查 文件"),
                    ("排队中", chat.default.name, "第二项")])
                with self.assertRaises(Notice):
                    service.desktop_session()
                self.assertIn("1 个", service.desktop_clear())
                self.assertEqual(service.desktop_snapshot()["waiting"], 0)
                self.assertIn("请求停止", service.desktop_stop())
                service.active.cancel.assert_called_once()
                self.assertFalse(chat.client.sent)
            finally:
                resume.set()
                worker.join(5)
        self.assertFalse(worker.is_alive())
        self.assertIn("没有", service.desktop_stop())
        self.assertFalse(service.desktop_snapshot()["queue"])
        self.assertEqual(service.pending.unfinished_tasks, 0)

    def test_session_guards_and_persistence(self):
        chat, service = self.chat, self.tasks
        with self.assertRaises(Notice):
            service.desktop_session("invalid")
        chat.catalog.is_busy.return_value = True
        with self.assertRaises(Notice):
            service.desktop_session(relay.THREAD)
        chat.catalog.is_busy.return_value = False
        chat.receive("切换 " + relay.THREAD)
        with self.assertRaises(Notice):
            service.desktop_session()
        service.desktop_clear()
        self.assertTrue(service.desktop_snapshot()["blocked"])
        service.desktop_session(relay.THREAD)
        snap = service.desktop_snapshot()
        self.assertEqual((snap["root"], snap["thread"]), (str(chat.project), relay.THREAD))
        self.assertFalse(snap["blocked"])
        service.close()
        chat.launch()
        self.assertEqual(chat.tasks.thread_id, relay.THREAD)
        chat.tasks.desktop_session()
        self.assertEqual(chat.tasks.desktop_snapshot()["thread"], "")
        self.assertEqual(chat.tasks.root, chat.project)
        chat.project.rmdir()
        for thread in (None, relay.THREAD):
            with self.assertRaises(Notice):
                chat.tasks.desktop_session(thread)
        self.assertFalse(chat.client.sent)
        chat.agent.assert_not_called()

    def test_recovery_and_call_count(self):
        chat, service = self.chat, self.tasks
        chat.command("会话")
        self.assertEqual(service.desktop_snapshot()["calls"], 0)
        with patch.object(chat.client, "send", side_effect=OSError):
            chat.command("待回传内容")
        self.assertEqual(service.desktop_snapshot()["calls"], 1)
        chat.receive("中断内容")
        service.journal.by_state("waiting")[0]["state"] = "running"
        service.store()
        service.close()
        chat.launch()
        snap = chat.tasks.desktop_snapshot()
        self.assertEqual((snap["calls"], snap["outbox"], snap["interrupted"]), (0, 1, 1))
        self.assertEqual([row[0] for row in snap["queue"]], ["待回传", "已中断"])

    def test_activity_is_fixed_and_old_emit_still_works(self):
        chat, service = self.chat, self.tasks
        service.desktop_session(relay.THREAD)
        service.update("正在修改工作目录内的文件")
        service.update("不可记录 " + str(chat.project))
        chat.command("不可记录 api_key=secret123")
        events = [args[1] for args, _ in chat.emit.call_args_list if args[0] == "activity"]
        self.assertIn(("任务", "正在修改工作目录内的文件"), events)
        for value in ("不可记录", "secret123", str(chat.project), chat.project.name,
                      relay.THREAD, "模拟结果", "ctx-1"):
            self.assertNotIn(value, str(events))
        service.emit = [].append
        chat.command("下一项")
        self.assertEqual(service.desktop_snapshot()["calls"], 2)
