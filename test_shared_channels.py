"""No network, desktop account, model, or real catalog is used."""
import unittest
from unittest.mock import patch

import test_tasks as relay


class Hub:
    def __init__(self):
        self.routes = {"first", "second"}
        self.failed = set()
        self.sent = []

    def owns(self, route):
        return route in self.routes

    def send(self, route, text):
        if route not in self.routes or route in self.failed:
            raise RuntimeError("offline")
        self.sent.append((route, text))


class SharedChannels(unittest.TestCase):
    def setUp(self):
        self.chat = chat = relay.TaskRelayTests()
        self.addCleanup(chat.doCleanups)
        chat.setUp()
        self.hub = Hub()
        self.tasks = chat.tasks
        self.tasks.bind_channels(self.hub)
        chat.relay.poll()
        chat.catalog.get.side_effect = lambda key: dict(chat.row, id=key, cwd=str(self.tasks.root)) \
            if key in (relay.THREAD, relay.FRESH) else None

    def restart(self):
        self.tasks.close()
        self.chat.launch()
        self.tasks = self.chat.tasks
        self.tasks.bind_channels(self.hub)
        self.chat.relay.poll()

    def submit(self, route, mid, text):
        self.assertTrue(self.tasks.channel_message(route, mid, text))

    def command(self, route, mid, text):
        self.submit(route, mid, text)
        self.chat.process_next()

    def test_shared_fifo_and_dedup_across_restart(self):
        self.assertFalse(self.tasks.channel_message("other", "1", "unknown"))
        self.submit("first", "1", "/cd " + str(self.chat.project))
        self.chat.receive("微信任务")
        self.submit("second", "1", "接着执行")
        self.assertFalse(self.tasks.channel_message("second", "1", "重复"))
        self.assertEqual(self.tasks.pending.qsize(), 3)
        for _ in range(3):
            self.chat.process_next()
        self.assertEqual(self.tasks.root, self.chat.project)
        self.chat.agent.assert_called_once()
        self.assertEqual([c.args[0] for c in self.tasks.current.ask.call_args_list],
                         ["微信任务", "接着执行"])
        self.assertEqual([r for r, _ in self.hub.sent], ["first", "second"])
        self.assertEqual(len(self.chat.client.sent), 1)
        self.assertEqual(self.tasks.context, "ctx-1")
        self.submit("second", "2", "状态")
        self.assertFalse(self.tasks.channel_message("second", 2, "状态"))
        self.restart()
        self.assertFalse(self.tasks.channel_message("second", "1", "重复"))
        self.assertFalse(self.tasks.channel_message("second", "2", "状态"))
        self.assertEqual(self.tasks.thread_id, relay.FRESH)

    def test_scoped_outbox_and_previous_answer(self):
        self.hub.failed.update(self.hub.routes)
        with patch.object(relay.FakeAgent, "answer", lambda _, text, **kw: text + "结果"):
            self.chat.command("微信")
            self.command("first", "a", "甲")
            self.command("second", "a", "乙")
        self.assertEqual(self.tasks.desktop_snapshot()["outbox"], 2)
        self.hub.failed.clear()
        self.chat.receive("补发结果")
        self.tasks.tick()
        self.assertFalse(self.hub.sent)
        self.submit("second", "b", "补发结果")
        self.tasks.tick()
        self.assertEqual(self.hub.sent, [("second", "乙结果")])
        self.restart()
        self.tasks.tick()
        self.assertEqual(self.hub.sent[-1], ("first", "甲结果"))
        self.submit("first", "c", "上次结果")
        self.submit("second", "c", "上次结果")
        self.assertEqual(self.hub.sent[-2:], [("first", "甲结果"), ("second", "乙结果")])
        self.chat.receive("上次结果")
        self.assertEqual(self.chat.client.sent[-1][-1], "微信结果")
        self.assertFalse(any("甲" in msg or "乙" in msg for _, _, msg in self.chat.client.sent))

    def test_revoked_owner_cannot_execute_or_receive(self):
        self.hub.failed.add("first")
        self.command("first", "1", "首条")
        self.submit("first", "2", "排队")
        self.hub.routes.remove("first")
        self.hub.failed.clear()
        self.chat.process_next()
        self.tasks.flush_results()
        self.assertFalse(self.chat.client.sent or self.hub.sent)
        self.assertEqual(self.tasks.desktop_snapshot()["calls"], 1)
        self.assertEqual(self.tasks.desktop_snapshot()["outbox"], 0)
        self.assertEqual(self.tasks.desktop_records()[0]["delivery"],"仅本机")
        self.restart()
        self.assertEqual(self.tasks.desktop_snapshot()["outbox"], 0)
        self.assertFalse(self.hub.sent)
        self.assertFalse(self.tasks.channel_message("first", "3", "状态"))

    def test_attachments_and_schedules_stay_in_wechat(self):
        photo = self.chat.base / "sample.png"
        photo.write_bytes(b"fixture")
        self.chat.media.receive.return_value = photo
        self.chat.receive(items=[{"type": 2}])
        self.chat.process_next()
        self.command("first", "1", "普通文字")
        self.tasks.current.ask.assert_called_once_with("普通文字", images=None)
        self.assertEqual(self.tasks.incoming, [photo])
        self.chat.command("处理图片")
        self.assertEqual(self.tasks.current.ask.call_args.kwargs["images"], [photo])
        self.chat.emit.assert_any_call("activity", ("微信", "收到文字消息"))
        self.chat.emit.assert_any_call("activity", ("微信", "收到 1 个附件"))
        for i, text in enumerate(["发文件 sample.png", "交付 输出", "定时 10分钟后 任务",
                                  "取消定时 1", "定时列表", "/sendfile x", "/deliver x"], 2):
            self.submit("first", i, text)
            self.assertIn("请使用微信", self.hub.sent[-1][1])
        self.assertTrue(self.tasks.pending.empty())
        self.chat.media.send.assert_not_called()

    def test_menu_numbers_scoped_to_route(self):
        self.chat.catalog.projects.return_value = [(self.chat.project, 1)]
        self.command("first", "1", "项目列表")
        self.command("second", "1", "1")
        self.assertEqual(self.tasks.root, self.chat.default)
        self.command("first", "2", "1")
        self.assertEqual(self.tasks.root, self.chat.project)
        self.command("first", "3", "会话")
        self.command("second", "3", "历史 1")
        self.chat.catalog.history.assert_not_called()
        self.chat.command("历史 1")
        self.chat.catalog.history.assert_not_called()
        self.command("first", "4", "历史 1")
        self.chat.catalog.history.assert_called_once_with(relay.THREAD)

    def test_wechat_lifecycle_and_queued_restart(self):
        self.tasks.connection(False)
        self.submit("first", "a", "等待恢复")
        self.assertTrue(self.tasks.pending.empty())
        self.assertIn("主账号",self.hub.sent[-1][1])
        self.chat.agent.assert_not_called()
        self.restart()
        self.tasks.tick()
        self.assertIn("继续",self.hub.sent[-1][1])
        self.submit("first","b","继续")
        self.chat.process_next()
        self.assertEqual(self.hub.sent[-1], ("first", "模拟结果"))
        self.assertFalse(self.chat.client.sent)

    def test_status_only_cannot_view_history_or_control_other_work(self):
        self.hub.can_execute=lambda route:route=="first"
        self.chat.receive("排队保留")
        for n,cmd in enumerate(["状态","停止","清空队列","上次结果","发文件 xxx","1","切换目录 C:\\"]):
            self.submit("second",str(n),cmd)
            reply=self.hub.sent[-1][1]
            self.assertIn("仅查看状态",reply)
            self.assertNotIn(str(self.tasks.root),reply)
            self.assertNotIn("排队保留",reply)
        self.assertEqual(self.tasks.pending.qsize(),1)
        self.assertFalse(self.chat.agent.called)
        self.chat.process_next()
        self.assertEqual(self.tasks.calls,1)

    def test_archive_one_result_without_readdressing_or_resend(self):
        self.hub.failed.add("first")
        self.command("first","1","生成")
        self.command("first","2","生成")
        self.tasks.desktop_discard_delivery(2)
        self.assertEqual(self.tasks.desktop_snapshot()["outbox"],1)
        self.assertEqual(self.tasks.desktop_records()[0]["delivery"],"仅本机")
        self.hub.failed.clear()
        self.restart()
        self.tasks.tick()
        self.assertEqual(self.hub.sent,[("first","模拟结果")])
        self.submit("first","3","结果 2")
        self.assertNotIn("模拟结果",self.hub.sent[-1][1])
        self.assertEqual(self.chat.agent.call_count,1)
