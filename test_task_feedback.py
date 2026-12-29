"""Weixin-only task receipts using a disposable owner, mock time and no network."""
import threading
import time
from unittest.mock import patch

from codex_agent import ToolActivity
from task_router import progress_query
from test_shared_channels import Hub
from test_task_safety import RelayCase
import test_tasks as fixture


class TaskFeedbackTests(RelayCase):
    def setUp(self):
        super().setUp()
        self.now=time.monotonic()
        self.enterContext(patch("time.monotonic",side_effect=lambda:self.now))

    def advance(self,seconds):
        self.now+=seconds
        self.c.feedback.pump()

    @property
    def texts(self):
        return [m[2] for m in self.t.client.sent]

    def run_task(self,body):
        def respond(agent,cmd,images=None):
            agent.thread_id=fixture.FRESH
            body(agent)
            return "任务结果"
        with patch.object(fixture.FakeAgent,"answer",respond):
            self.t.command("含私密内容的任务")

    def test_typical_three_minutes_reports_acceptance_progress_and_one_result(self):
        def work(agent):
            self.advance(0)
            self.assertIn("已收到",self.last)
            self.assertIn("#1",self.last)
            self.assertNotIn("已提交",self.last)
            agent.on_binding(fixture.FRESH,"turn-1")
            agent.tool_activity=ToolActivity(4,"正在运行本机命令",self.now)
            self.advance(30)
            self.assertIn("正在运行本机命令",self.last)
            self.assertIn("30 秒",self.last)
            self.assertIn("4 次",self.last)
            self.advance(50)
            self.assertEqual(len(self.texts),2)
            agent.tool_activity=ToolActivity(9,"",self.now)
            self.advance(10)
            self.assertIn("1 分 30 秒",self.last)
            self.advance(90)
            self.assertIn("3 分钟",self.last)
            self.assertIn("9 次",self.last)
            self.advance(13)
        self.run_task(work)
        self.advance(3600)
        self.assertEqual(len(self.texts),5)
        self.assertEqual(self.last,"任务结果")
        self.assertEqual(self.c.calls,1)
        self.assertEqual(self.c.ledger.budget()["used"],1)
        self.assertEqual(self.c.last_result,self.last)
        self.assertEqual(len(self.c.ledger.completed),1)
        self.assertEqual(self.c.ledger.completed[0]["result"],self.last)
        for text in self.texts:
            self.assertNotIn("私密",text)
            self.assertNotIn(str(self.t.default),text)

    def test_short_commands_and_fast_results_only_reply_once(self):
        self.t.receive("帮助")
        self.t.receive("状态")
        self.t.command("目录")
        self.t.command("快速任务")
        self.advance(120)
        self.assertEqual(len(self.texts),4)
        self.assertEqual(self.c.calls,1)

    def test_rejected_instruction_gets_the_reason_without_claiming_execution(self):
        self.c.desktop_preferences(1,True)
        self.t.command("普通任务")
        self.t.command("第二项")
        self.assertIn("上限",self.last)
        self.assertIn("未执行",self.last)
        self.advance(300)
        self.assertEqual(len(self.texts),2)
        self.assertEqual(self.c.calls,1)

    def test_idle_long_run_reports_even_after_eighteen_minutes(self):
        def work(agent):
            self.advance(0)
            self.advance(18*60)
            self.assertIn("18 分钟",self.last)
            self.advance(179)
            self.assertEqual(len(self.texts),2)
            self.advance(1)
            self.assertIn("21 分钟",self.last)
            self.assertIn("暂未收到工具进展",self.last)
        self.run_task(work)
        self.assertEqual(len(self.texts),4)
        self.assertEqual(self.c.calls,1)

    def test_queue_notified_once_before_start_on_original_context(self):
        def work(agent):
            self.advance(1.2)
            self.t.receive("新任务")
            self.advance(0)
            self.assertEqual(len(self.texts),2)
            self.assertIn("排队",self.last)
            self.assertEqual(self.t.client.sent[-1][1],"ctx-2")
            self.advance(62)
            self.assertEqual(len(self.texts),3)
            self.assertEqual(self.t.client.sent[-1][1],"ctx-1")
        self.run_task(work)
        def next_task(agent,cmd,images=None):
            self.advance(2)
            self.assertIn("#2",self.last)
            self.assertNotIn("排队",self.last)
            return "第二个结果"
        with patch.object(fixture.FakeAgent,"answer",next_task):
            self.t.process_next()
        self.assertEqual(self.last,"第二个结果")
        self.assertEqual(self.c.calls,2)
        self.assertEqual(len(self.texts),6)

    def test_human_questions_do_not_create_more_tasks(self):
        def work(agent):
            for text in ("怎么又不动了","我发的指令有没有成功？","收到指令了吗","刚才的任务收到没",
                         "汇报一下进度","告诉我当前任务处理情况","现在处理进度怎么样了",
                         "怎么没动静啊","卡住了？","我发了个任务怎么没动静","还在处理吗",
                         "我发的任务成功了吗","有没有收到我的指令","执行成功了吗","收到没？","收到了吗",
                         "怎么又不动了，我发了指令有没有成功至少给我个反馈吧"):
                self.t.receive(text)
                self.assertIn("#1",self.last,text)
                self.assertTrue(self.c.pending.empty(),text)
        self.run_task(work)
        self.t.receive("刚才的指令执行成功了吗")
        self.assertIn("#1",self.last)
        self.assertIn("已完成",self.last)
        self.assertEqual(self.c.calls,1)
        for text in ("检查服务器怎么没动静","看一下订单有没有成功","任务执行成功了吗，重启服务",
                     "看下部署成功了吗","把刚才的指令再做一遍","如果执行成功了就发我"):
            self.assertFalse(progress_query(text),text)

    def test_duplicate_inbound_delivery_and_reconnect_do_not_duplicate_receipts(self):
        message=self.t.receive("任务")
        self.t.client.batch=[message,message]
        self.t.relay.poll()
        self.advance(1.2)
        self.assertIn("已收到",self.last)
        self.c.connection(False)
        self.advance(220)
        self.c.connection(True)
        self.advance(1)
        self.advance(1)
        self.assertEqual(len(self.texts),1)
        self.t.process_next()
        self.assertEqual(self.c.calls,1)
        self.assertEqual(len(self.texts),2)

    def test_no_burst_after_suspend_no_feedback_after_stop(self):
        def work(agent):
            agent.on_binding(fixture.FRESH,"turn-1")
            self.advance(1.2)
            self.c.connection(False)
            self.advance(650)
            self.assertEqual(len(self.texts),1)
            self.c.connection(True)
            self.advance(1)
            for _ in range(5):
                self.advance(1)
            self.assertEqual(len(self.texts),2)
            self.assertIn("10 分",self.last)
            self.t.receive("停止")
            self.advance(1200)
            self.assertEqual(len(self.texts),3)
        self.run_task(work)
        self.assertIn("停止",self.last)

    def test_no_progress_after_cancelled_queue_or_interrupted_restart(self):
        self.t.receive("第一条")
        self.t.receive("第二条")
        self.t.receive("清空队列")
        self.advance(120)
        self.assertEqual(len(self.texts),1)
        self.t.receive("将中断")
        row=self.c.journal.by_state("waiting")[0]
        row["state"]="running"
        self.c.store()
        self.t.restart()
        self.c.connection(True)
        self.advance(120)
        self.assertEqual(len(self.texts),1)
        self.assertEqual(len(self.c.journal.by_state("interrupted")),1)

    def test_progress_is_never_stored_as_a_final_reply_or_replayed_when_late(self):
        def work(agent):
            with patch.object(self.t.client,"send",side_effect=OSError):
                self.advance(1.2)
                self.assertFalse(self.c.journal.by_state("outbox"))
        self.run_task(work)
        self.advance(100)
        self.t.restart()
        self.c.connection(True)
        self.c.tick()
        self.advance(90)
        self.assertEqual(self.texts,["任务结果"])
        self.assertEqual(self.t.agent.call_count,1)

    def test_same_receipt_id_on_bounded_retry_is_separate_from_final(self):
        ids=[]
        original=self.t.client.send
        def send(*a,**kw):
            ids.append(kw.get("client_id"))
            if len(ids)==1:
                raise OSError
            original(*a,**kw)
        def work(agent):
            self.advance(1.2)
            self.advance(1)
            self.assertEqual(len(ids),1)
            self.advance(6)
            self.assertIn("已收到",self.last)
        with patch.object(self.t.client,"send",side_effect=send):
            self.run_task(work)
        self.assertEqual(len(ids),3)
        self.assertTrue(ids[0])
        self.assertEqual(ids[0],ids[1])
        self.assertNotEqual(ids[1],ids[2])

    def test_busy_sender_cannot_emit_an_old_notice_after_the_result(self):
        def work(agent):
            with self.c.outgoing:
                self.advance(2)
                self.assertEqual(self.texts,[])
        self.run_task(work)
        self.advance(2)
        self.assertEqual(self.texts,["任务结果"])

    def test_prompt_for_approval_is_not_an_acceptance(self):
        self.t.state["cursor"]="previous"
        self.t.receive("测试任务",create_time_ms=int((time.time()-120)*1000))
        self.assertEqual(len(self.c.journal.by_state("held")),1)
        self.advance(2)
        self.assertFalse(self.texts)
        self.c.tick()
        self.assertIn("回复「继续」",self.last)
        self.assertEqual(self.c.calls,0)
        self.t.receive("继续")
        with patch.object(fixture.FakeAgent,"answer",lambda *a,**kw:self.advance(2) or "继续成功"):
            self.t.process_next()
        self.assertIn("已收到",self.texts[1])
        self.assertEqual(self.last,"继续成功")
        self.assertEqual(self.c.calls,1)

    def test_durability_precedes_feedback_and_a_failed_write_cannot_claim_receipt(self):
        with patch("tasks.atomic",side_effect=OSError):
            with self.assertRaises(OSError):
                self.t.receive("不能落盘的消息")
        self.advance(2)
        self.assertFalse(self.texts)
        self.assertFalse(self.c.feedback.watches)
        self.assertEqual(self.c.calls,0)

    def test_user_check_in_suppresses_a_redundant_automatic_progress_message(self):
        def work(agent):
            self.advance(1.2)
            self.advance(25)
            self.t.receive("怎么没动静")
            self.advance(4)
            self.assertEqual(len(self.texts),2)
            self.advance(30)
            self.assertEqual(len(self.texts),2)
            self.advance(30)
            self.assertIn("1 分 30 秒",self.last)
            self.advance(90)
            self.assertIn("3 分",self.last)
        self.run_task(work)
        self.assertEqual(len(self.texts),5)

    def test_checking_while_downloading_never_reports_previous_task_as_current(self):
        self.t.command("第一项")
        def receive(item,folder):
            self.t.receive("我发的指令有没有成功")
            self.assertIn("接收附件",self.last)
            self.assertNotIn("已完成",self.last)
            self.advance(2)
            output=self.t.default/"owner.png"
            output.write_bytes(b"example")
            return output
        self.t.media.receive.side_effect=receive
        self.t.receive("描述图片",items=[{"type":2}])
        self.t.process_next()
        self.assertEqual(self.c.calls,2)
        self.assertEqual(self.last,"模拟结果")

    def test_waiting_for_the_desktop_is_distinct_from_running_a_task(self):
        self.t.command("切换 "+fixture.THREAD)
        def busy(tid):
            if self.c.session_wait:
                self.advance(0)
                self.assertIn("空闲后自动继续",self.last)
                self.advance(30)
                self.assertIn("等待电脑端",self.last)
                self.assertIn("30 秒",self.last)
                self.assertEqual(self.c.calls,0)
                return False
            return True
        self.t.catalog.is_busy.side_effect=busy
        with patch("tasks.SESSION_POLL",0):
            self.t.command("分析表格")
        self.assertEqual(len(self.texts),4)
        self.assertEqual(self.c.calls,1)

    def test_failed_feedback_is_bounded_and_cannot_repeat_the_model_call(self):
        def work(agent):
            with patch.object(self.t.client,"send",side_effect=RuntimeError) as send:
                for n in (1.1,7,8,12):
                    self.advance(n)
                self.assertEqual(send.call_count,2)
        self.run_task(work)
        self.assertEqual(self.c.calls,1)
        self.assertEqual(self.texts,["任务结果"])

    def test_weixin_feedback_has_no_side_effect_on_an_existing_job(self):
        self.t.relay.poll()
        job=self.t.claim()
        self.t.client.sent.clear()
        with patch.object(fixture.FakeAgent,"answer",lambda *a,**kw:self.advance(90) or "定时结果"):
            self.c.process(job["text"],"scheduled",[],job)
        self.assertEqual(len(self.texts),1)
        self.assertIn("定时结果",self.last)

    def test_other_channels_and_schedules_never_leak_to_weixin(self):
        self.t.relay.poll()
        hub=Hub()
        self.c.bind_channels(hub)
        self.c.channel_message("first","1","private task")
        self.advance(1.2)
        with patch.object(fixture.FakeAgent,"answer",lambda *a,**kw:self.advance(90) or "other result"):
            self.t.process_next()
        self.assertFalse(self.texts)
        self.assertEqual(hub.sent,[("first","other result")])
        self.t.command("定时 10分钟后 生成报表")
        self.advance(5)
        self.assertEqual(len(self.texts),1)

    def test_progress_notices_never_copy_raw_activity_or_untrusted_output(self):
        def work(agent):
            self.advance(1.2)
            self.c.update("command --password SECRET")
            agent.tool_activity=ToolActivity(2,"SECRET",self.now)
            self.advance(60)
            self.assertNotIn("SECRET",self.last)
            self.assertIn("#1",self.last)
        self.run_task(work)


class LiveFeedbackTests(RelayCase):
    def test_real_worker_ack_before_a_slow_result_does_not_queue_an_extra_task(self):
        self.t.tasks.close()
        started=threading.Event()
        accepted=threading.Event()
        finished=threading.Event()
        release=threading.Event()
        def respond(agent,cmd,images=None):
            agent.thread_id=fixture.FRESH
            agent.on_binding(fixture.FRESH,"mock-turn")
            started.set()
            if not release.wait(6):
                raise RuntimeError("mock timeout")
            return "模拟的最终结果"
        original=self.t.client.send
        def relay(*a,**kw):
            original(*a,**kw)
            if "已收到" in a[2]:
                accepted.set()
            if "模拟的最终结果"==a[2]:
                finished.set()
        tasks=fixture.Tasks
        def threaded(*a,**kw):
            kw["spawn"]=True
            return tasks(*a,**kw)
        with (patch.object(fixture.FakeAgent,"answer",respond),
              patch.object(self.t.client,"send",side_effect=relay),
              patch.object(fixture,"Tasks",side_effect=threaded)):
            self.t.launch()
            try:
                before=time.monotonic()
                message=self.t.receive("长时间处理")
                self.assertTrue(started.wait(2))
                self.assertTrue(accepted.wait(3))
                self.assertLess(time.monotonic()-before,1.0)
                self.assertIn("#1",self.last)
                self.assertIn("Codex",self.last)
                self.assertEqual(self.t.client.sent[0][1],message["context_token"])
                self.t.receive("怎么又不动了")
                self.assertIn("#1",self.last)
                self.assertTrue(self.c.pending.empty())
                release.set()
                self.assertTrue(finished.wait(3))
                self.c.pending.join()
                self.assertEqual(self.last,"模拟的最终结果")
                self.assertEqual(self.c.calls,1)
                self.assertEqual(len(self.t.client.sent),3)
            finally:
                release.set()
                self.c.close()
