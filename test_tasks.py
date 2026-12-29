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
from codex_session import SessionBusy, StartupInterrupted, TurnDisconnected, WorkspaceMismatch
from tasks import Tasks


OWNER = "synthetic-owner"
THREAD = str(UUID(int=21))
FRESH = str(UUID(int=22))


class FakeClient:
    def __init__(self):
        self.poll_valid = True
        self.batch = []
        self.sent = []

    def connect(self, account):
        self.owner = account["owner"]

    def updates(self, cursor, stop):
        batch, self.batch = self.batch, []
        return "next", batch

    def send(self, peer, context, text, *, client_id=None, timeout=15):
        if peer != self.owner or not context:
            raise AssertionError("reply outside the synthetic owner's chat")
        self.sent.append((peer, context, text))


class FakeAgent:
    def __init__(self, root, progress, thread_id=None, *, background=False):
        self.root, self.thread_id = root, thread_id
        self.close, self.cancel = Mock(), Mock()
        self.ask = Mock(side_effect=lambda *a,**kw:self.answer(*a,**kw))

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
        # Mirror a newly created app-server thread in the simulated catalog.
        self.catalog.get.side_effect = lambda key: self.row if key == THREAD else (
            dict(self.row,id=FRESH,cwd=str(self.tasks.root)) if key==FRESH else None)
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
        self.relay = Relay(self.client, self.tasks, self.state, self.stop, self.emit,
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

    def test_workspace_error_explains_task_did_not_start(self):
        with patch.object(FakeAgent, "answer", side_effect=WorkspaceMismatch("private details")):
            self.command("继续上一项任务")
        self.assertEqual(len(self.client.sent), 1)
        self.assertIn("任务未启动", self.client.sent[0][2])
        self.assertNotIn("private details", self.client.sent[0][2])

    @patch("tasks.SESSION_POLL", 0)
    def test_released_writer_keeps_fifo_thread_and_one_reservation(self):
        self.command("切换 "+THREAD)
        self.receive("第一条")
        self.receive("第二条")
        self.catalog.is_busy.side_effect=[True,True,False,False]
        self.process_next()
        self.assertEqual(self.tasks.thread_id,THREAD)
        self.assertEqual(self.tasks.ledger.budget()["used"],1)
        self.process_next()
        self.assertEqual([c.args[0] for c in self.tasks.current.ask.call_args_list],["第一条","第二条"])
        self.assertEqual(self.tasks.thread_id,THREAD)

    @patch("tasks.SESSION_POLL", 0)
    def test_busy_wait_reports_status_can_stop_and_does_not_spend_budget(self):
        self.command("切换 "+THREAD)
        def busy(thread_id):
            self.assertEqual(thread_id,THREAD)
            if self.tasks.session_wait:
                self.assertTrue(self.tasks.desktop_snapshot()["active"])
                self.receive("进度")
                self.assertIn("空闲后自动继续",self.client.sent[-1][2])
                self.receive("停止")
            return True
        self.catalog.is_busy.side_effect=busy
        self.command("先检查日报")
        self.assertIn("取消等待",self.client.sent[-1][2])
        self.assertEqual(sum("取消等待" in text for _,_,text in self.client.sent),1)
        self.assertFalse(self.tasks.desktop_snapshot()["active"])
        self.assertEqual(self.tasks.ledger.budget()["used"],0)
        self.agent.assert_not_called()

    @patch("tasks.SESSION_POLL", 0)
    def test_moved_project_during_wait_blocks_execution(self):
        self.command("切换 "+THREAD)
        self.catalog.is_busy.side_effect=[True,False]
        self.catalog.get.side_effect=lambda tid: dict(self.row,cwd=str(self.default))
        self.command("检查当前项目")
        self.assertIn("改变",self.client.sent[-1][2])
        self.agent.assert_not_called()

    @patch("tasks.SESSION_POLL", 0)
    def test_writer_race_and_startup_retry_count_one_task_each(self):
        self.command("切换 "+THREAD)
        with patch.object(FakeAgent,"answer",side_effect=[
                SessionBusy(), "一", StartupInterrupted(), "二",
                StartupInterrupted(), StartupInterrupted()]):
            self.command("一号任务")
            self.command("二号任务")
            self.command("三号任务")
        self.assertEqual([r[2] for r in self.client.sent[-3:-1]],["一","二"])
        self.assertIn("未启动",self.client.sent[-1][2])
        self.assertEqual(self.tasks.current.ask.call_count,6)
        # The third call failed before turn/start, so release exactly one hold.
        self.assertEqual(self.tasks.ledger.budget()["used"],2)
        self.assertEqual(self.tasks.ledger.budget()["attempted"],3)
        self.assertEqual(self.tasks.thread_id,THREAD)

    def test_disconnect_recovers_only_confirmed_result_without_replay(self):
        self.command("切换 "+THREAD)
        self.catalog.completed_reply.side_effect=["找回的结果",None]
        with patch.object(FakeAgent,"answer",side_effect=[
                TurnDisconnected(THREAD,FRESH), TurnDisconnected(THREAD,FRESH),
                TurnDisconnected(THREAD),TurnDisconnected(FRESH,THREAD)]):
            self.command("第一条")
            self.assertEqual(self.client.sent[-1][2],"找回的结果")
            self.catalog.completed_reply.assert_called_once_with(THREAD,FRESH,self.project)
            for text in ("第二条","第三条","第四条"):
                self.command(text)
                self.assertIn("未重复提交",self.client.sent[-1][2])
        self.assertEqual(self.tasks.current.ask.call_count,4)
        self.assertEqual(self.catalog.completed_reply.call_count,2)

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
        with patch("tasks.SESSION_WAIT",0):
            self.command("接上次继续")
        self.assertIn("等待超时", self.client.sent[-1][2])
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
        self.command("发文件 mock.txt")
        self.media.send.assert_not_called()
        message = self.receive("允许")
        self.process_next()
        self.media.send.assert_called_once_with(OWNER, message["context_token"], target)
        self.agent.assert_not_called()

    def test_schedule_is_independent_of_interactive_thread(self):
        self.command("切换 " + THREAD)
        self.command("定时 10分钟后 执行测试")
        self.command("定时列表")
        self.assertIn("执行测试", self.client.sent[-1][2])
        self.receive("取消定时 1")
        self.assertIn("已取消", self.client.sent[-1][2])
        job = self.claim()
        self.tasks.process(job["text"], "job-context", [], job)
        self.agent.assert_called_once_with(self.project, self.tasks.update, background=True)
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


    def test_failed_switch_blocks_queued_write(self):
        self.receive("切换目录 " + str(self.base / "missing"))
        self.receive("生成报告")
        self.process_next()
        self.process_next()
        self.agent.assert_not_called()
        self.command("切换目录 " + str(self.project))
        self.command("继续生成报告")
        self.assertEqual(self.agent.call_args.args[0], self.project)

    def test_invalid_session_stays_blocked_after_restart(self):
        self.command("切换 8")
        self.tasks.close()
        self.launch()
        self.command("新对话")
        self.command("生成报告")
        self.agent.assert_not_called()
        self.command("切换 " + THREAD)
        self.command("继续")
        self.agent.assert_called_once()

    def test_lost_project_blocks_default(self):
        self.command("/cd " + str(self.project))
        self.tasks.close()
        self.project.rmdir()
        self.launch()
        self.command("生成报告")
        self.agent.assert_not_called()

    def claim(self):
        from datetime import datetime, timedelta
        now = self.enterContext(patch("schedule_jobs._now"))
        now.return_value = datetime(2026,12,23,9)
        self.command("定时 1分钟后 合成")
        now.return_value += timedelta(minutes=1)
        return self.tasks.jobs.due()[0]

    def test_cancel_claimed_when_full(self):
        job = self.claim()
        for i in range(15):
            self.receive(str(i))
        self.receive("取消定时 1")
        self.tasks.process(job["text"],"ctx",[],job)
        self.agent.assert_not_called()
        self.assertIn("已取消", self.client.sent[-1][2])

    def test_cancel_running(self):
        job = self.claim()
        def during(*args, **kwargs):
            self.receive("取消定时 1")
            self.assertIn("本次仍在运行", self.client.sent[-1][2])
            return "完成"
        with patch.object(FakeAgent,"answer",during):
            self.tasks.process(job["text"],"ctx",[],job)
        self.agent.assert_called_once()

    def test_connection_gate_and_rebinding(self):
        from ilink import Expired
        job = self.claim()
        self.tasks.close()
        self.launch()
        with patch.object(self.client,"updates",side_effect=OSError()):
            with self.assertRaises(OSError):
                self.relay.poll()
        self.client.poll_valid = False
        self.relay.poll()
        self.tasks.process(job["text"],"ctx",[],job)
        self.agent.assert_not_called()
        self.client.poll_valid = True
        self.relay.poll()
        self.tasks.process(job["text"],"ctx",[],job)
        self.tasks.process(job["text"],"ctx",[],job)
        self.agent.assert_called_once()
        self.receive("等待")
        with patch.object(self.client,"updates",side_effect=Expired()):
            with self.assertRaises(Expired):
                self.relay.poll()
        self.process_next()
        self.assertIsNone(self.tasks.current)
        self.state["account"]["owner"] = "other"
        self.launch()
        self.assertFalse(self.tasks.context)
        self.assertFalse(self.tasks.online.is_set())
        self.assertTrue(self.tasks.pending.empty())

    def restart(self):
        self.tasks.close()
        self.launch()
        self.relay.poll()

    def test_replay_after_cursor_failure_and_dequeue(self):
        self.persist.side_effect = OSError()
        with self.assertRaises(OSError):
            self.receive("private-payload")
        self.persist.side_effect = None
        self.state.pop("seen",None)
        self.restart()
        self.receive("private-payload",message_id="1")
        self.assertEqual(self.tasks.pending.qsize(),1)
        self.tasks.pending.get_nowait()
        self.restart()
        self.process_next()
        self.agent.assert_called_once()
        self.assertNotIn(b"private-payload",self.tasks.file.read_bytes())
        self.assertNotIn(b"ctx-",self.tasks.file.read_bytes())
        self.restart()
        self.assertTrue(self.tasks.pending.empty())

    def test_failed_write_no_ack(self):
        self.tasks.active = Mock()
        with patch("tasks.atomic",side_effect=OSError()):
            with self.assertRaises(OSError):
                self.receive("合成任务")
        self.assertFalse(self.state.get("seen"))
        self.assertTrue(self.tasks.pending.empty())
        self.assertFalse(self.client.sent)

    def test_interrupted_never_auto_runs(self):
        with patch.object(FakeAgent,"answer",side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.command("修改文件")
        self.restart()
        self.assertTrue(self.tasks.pending.empty())
        self.receive("状态")
        self.assertIn("中断",self.client.sent[-1][2])
        self.agent.assert_called_once()

    def test_result_outbox_only(self):
        with patch.object(self.client,"send",side_effect=OSError()):
            self.command("生成")
        self.restart()
        self.tasks.flush_results()
        self.assertEqual(self.client.sent[-1][2],"模拟结果")
        self.restart()
        self.tasks.flush_results()
        self.assertEqual(len(self.client.sent),1)
        self.agent.assert_called_once()

    def test_auto_delivery_reuses_only_failed_part_with_fresh_context(self):
        calls=[]
        def send(peer,ctx,text,*,client_id=None):
            calls.append((ctx,text,client_id))
            if len(calls)==2:
                raise OSError()
        with patch.object(self.client,"send",side_effect=send), patch.object(
                FakeAgent,"answer",return_value="前"*1850+"尾"):
            self.command("长任务")
            self.tasks.tick()
            self.assertEqual(len(calls),2)
            self.tasks.context="fresh-context"
            self.tasks.journal.by_state("outbox")[0]["retry_at"]=0
            self.tasks.tick()
            self.tasks.tick()
        self.assertEqual([c[1] for c in calls],["前"*1850,"尾","尾"])
        self.assertEqual(calls[-1][0],"fresh-context")
        self.assertNotEqual(calls[0][2],calls[1][2])
        self.assertEqual(calls[1][2],calls[2][2])
        self.assertFalse(self.tasks.journal.by_state("outbox"))
        self.assertEqual(self.tasks.current.ask.call_count,1)

    @patch("task_delivery.TEXT_RETRY",(0,0,0))
    def test_auto_retry_limit_keeps_manual_recovery(self):
        with patch.object(self.client,"send",side_effect=OSError()) as failed:
            self.command("报告")
            for _ in range(8):
                self.tasks.tick()
            self.assertEqual(failed.call_count,4)
        self.receive("补发结果")
        self.tasks.tick()
        self.assertEqual(self.client.sent[-1][2],"模拟结果")
        self.assertEqual(self.tasks.current.ask.call_count,1)

    def test_recover_queued_switch_and_expired_attachment(self):
        self.receive("切换目录 "+str(self.project))
        self.receive("生成")
        self.restart()
        self.process_next()
        self.process_next()
        self.assertEqual(self.agent.call_args.args[0],self.project)
        self.catalog.get.side_effect = lambda key: dict(self.row,id=key)
        self.media.receive.return_value = self.base/"gone.png"
        self.receive(items=[{"type":2}])
        self.process_next()
        self.receive("处理图片")
        self.restart()
        self.process_next()
        self.assertIn("附件",self.client.sent[-1][2])
        self.assertIsNone(self.tasks.current)

    def test_recover_schedule_claim_before_enqueue_and_during_prepare(self):
        self.claim()
        self.tasks.close()
        self.launch()
        self.tasks.tick()
        self.assertTrue(self.tasks.pending.empty())
        self.relay.poll()
        self.tasks.tick()
        self.tasks.tick()
        self.assertEqual(self.tasks.pending.qsize(),1)
        self.emit.side_effect=lambda event: self.tasks.tick() if event=="thinking" else None
        self.process_next()
        self.restart()
        self.tasks.tick()
        self.assertTrue(self.tasks.pending.empty())
        self.agent.assert_called_once()

    def test_cancel_at_start_boundary(self):
        self.claim()
        self.tasks.tick()
        self.emit.side_effect=lambda event: self.receive("取消定时 1") if event=="thinking" else None
        self.process_next()
        self.agent.assert_not_called()
        self.assertFalse(self.tasks.jobs.claims())

    def test_legacy_snapshot_and_missing_thread(self):
        from bridge import dpapi
        old=dict(root=str(self.project),thread=THREAD,context="old",last="旧结果")
        self.tasks.file.write_bytes(dpapi(json.dumps(old).encode()))
        self.restart()
        self.assertEqual(self.tasks.last_result,"旧结果")
        self.receive("等待")
        self.catalog.get.side_effect=lambda key: None
        self.restart()
        self.process_next()
        self.agent.assert_not_called()
        self.assertIn("未切换",self.client.sent[-1][2])

    def test_file_delivery_retry_verifies_original(self):
        def generate(agent,text,images=None):
            folder=Path(text.split("：")[-1])
            (folder/"sample.txt").write_bytes(b"demo")
            return "文件已生成"
        self.media.send.side_effect=OSError()
        with patch.object(FakeAgent,"answer",generate):
            self.command("交付 文件")
            self.command("允许")
        path=self.media.send.call_args.args[-1]
        path.write_bytes(b"changed")
        self.restart()
        self.tasks.tick()
        self.media.send.assert_called_once()
        self.assertIn("已失效",self.client.sent[-1][2])
        self.agent.assert_called_once()

    def test_partial_delivery_only_retries_remaining_text(self):
        original=self.client.send
        def send(peer,ctx,text,*,client_id=None):
            if text=="尾":
                raise OSError()
            original(peer,ctx,text)
        with patch.object(self.client,"send",side_effect=send), patch.object(
                FakeAgent,"answer",return_value="头"*1850+"尾"):
            self.command("长回复")
        self.restart()
        self.receive("补发结果")
        self.tasks.tick()
        self.assertEqual([m[2] for m in self.client.sent],["头"*1850,"尾"])
        self.agent.assert_called_once()

    def test_full_queue_switch_rejection_needs_new_target(self):
        for i in range(15):
            self.receive(str(i))
        self.receive("/cd "+str(self.project))
        self.receive("清空队列")
        self.restart()
        self.command("写报告")
        self.agent.assert_not_called()
        self.command("/cd "+str(self.project))
        self.command("写报告")
        self.agent.assert_called_once()

    def test_claim_outside_grace_after_restart(self):
        from datetime import timedelta
        self.claim()
        import schedule_jobs
        schedule_jobs._now.return_value += timedelta(minutes=16)
        self.restart()
        self.tasks.tick()
        self.process_next()
        self.agent.assert_not_called()
        self.assertFalse(self.tasks.jobs.claims())

    def test_expired_during_preparation_recovers_unstarted_work(self):
        self.emit.side_effect=lambda event: self.tasks.connection(False,expired=True) if event=="thinking" else None
        self.command("合成")
        self.agent.assert_not_called()
        self.emit.side_effect=None
        self.restart()
        self.process_next()
        self.agent.assert_called_once()

    def test_failed_attachment_blocks_followup_across_restart(self):
        self.media.receive.side_effect=RuntimeError()
        self.receive(items=[{"type":4}])
        self.receive("分析刚才的附件")
        self.process_next()
        self.restart()
        self.process_next()
        self.agent.assert_not_called()
        self.assertIn("附件",self.client.sent[-1][2])

    def test_queued_target_then_failure_does_not_migrate(self):
        self.receive("切换目录 "+str(self.project))
        self.receive("成功任务")
        self.receive("切换 99")
        self.receive("不应执行")
        self.restart()
        for _ in range(4):
            self.process_next()
        self.tasks.current.ask.assert_called_once_with("成功任务",images=None)
        self.assertEqual(self.tasks.current.root,self.project)
        self.assertIn("未切换",self.client.sent[-1][2])

if __name__ == "__main__":
    unittest.main()
