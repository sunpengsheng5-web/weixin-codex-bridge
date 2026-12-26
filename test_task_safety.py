"""Task-level recovery, provider limits and receipts, with disposable owner data."""
from unittest import TestCase
from unittest.mock import patch, Mock
from pathlib import Path

import test_tasks as fixture
from codex_session import StartupInterrupted, TurnDisconnected
from other_agents import OtherAgent


class RelayCase(TestCase):
    def setUp(self):
        self.t = fixture.TaskRelayTests()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()

    @property
    def c(self):
        return self.t.tasks

    @property
    def last(self):
        return self.t.client.sent[-1][-1]


class InputsAndBudget(RelayCase):
    def test_capability_checked_before_download_or_budget(self):
        for provider in ('claude', 'deepseek'):
            self.c.desktop_agent(provider, 'mock' if provider == 'deepseek' else '')
            used = self.c.ledger.budget()['used']
            with patch.object(OtherAgent, '_turn', return_value='文字成功') as turn:
                self.t.receive("描述图片", items=[{"type": 2}])
                self.t.process_next()
                self.assertIn("图片", self.last)
                self.t.media.receive.assert_not_called()
                self.assertFalse(self.c.incoming)
                self.assertEqual(self.c.ledger.budget()['used'], used)
                self.t.command("纯文字")
                turn.assert_called_once_with("纯文字")
                self.assertIn("文字成功",self.last)

    def test_image_owned_by_the_failed_task(self):
        photo = self.t.base/'sample.png'
        photo.write_bytes(b'image')
        self.t.media.receive.return_value=photo
        self.t.command("切换 "+fixture.THREAD)
        self.t.receive(items=[{'type':2}])
        self.t.process_next()
        self.assertEqual(self.c.incoming,[photo])
        with patch.object(fixture.FakeAgent,'answer',side_effect=[
                TurnDisconnected(fixture.THREAD), '第二条']) as fn:
            self.t.command('处理图片')
            self.assertEqual(fn.call_args.kwargs['images'],[photo])
            self.assertFalse(self.c.incoming)
            self.t.command('明天星期几')
            self.assertIsNone(fn.call_args.kwargs['images'])
            self.assertNotIn(str(photo),fn.call_args.args[0])

    def test_pre_submit_failures_refund_exactly_one(self):
        self.c.desktop_preferences(1,True)
        with patch.object(fixture.FakeAgent,'answer',side_effect=StartupInterrupted()):
            self.t.command('未能启动')
            self.assertEqual(self.c.current.ask.call_count,2)
        self.assertEqual(self.c.ledger.budget()['used'],0)
        self.assertEqual(self.c.ledger.budget()['attempted'],1)
        self.t.restart()
        self.t.command('第二次')
        budget=self.c.ledger.budget()
        self.assertEqual(budget['used'],1)
        self.assertEqual(budget['submitted'],1)
        self.assertEqual(budget['attempted'],2)
        self.t.receive('用量')
        self.assertIn('已提交 1',self.last)

    def test_unknown_submission_is_not_refunded(self):
        self.c.desktop_preferences(1,True)
        with patch.object(fixture.FakeAgent,'answer',side_effect=TurnDisconnected(fixture.FRESH)):
            self.t.command('任务')
        self.assertTrue(self.c.ledger.budget()['exhausted'])
        self.assertEqual(self.c.ledger.budget()['unknown'],1)
        self.t.command('第二次')
        self.assertIn('上限',self.last)

    def test_no_exception_echo_and_provider_diagnostics(self):
        self.c.desktop_agent('deepseek','mock')
        with patch.object(OtherAgent,'_launch',side_effect=FileNotFoundError('not-public')):
            self.t.command('正常提问')
        self.assertIn('Claude Code',self.last)
        self.assertIn('未启动', self.last)
        self.assertNotIn('not-public',self.last)
        self.assertEqual(self.c.ledger.budget()['used'],0)


class PausedWork(RelayCase):
    def move(self):
        self.t.command("切换 "+fixture.THREAD)
        self.t.catalog.get.side_effect=lambda tid:dict(self.t.row,cwd=str(self.t.default))
        self.t.command("整理一份周报")
        self.t.agent.assert_not_called()
        self.assertIn('1',self.last)
        self.assertIn('2',self.last)
        self.assertEqual(self.c.desktop_snapshot()['held'],1)

    def test_idle_move_pause_then_follow(self):
        self.move()
        self.t.command("1")
        self.assertEqual((self.c.root,self.c.thread_id),(self.t.default,fixture.THREAD))
        self.c.current.ask.assert_called_once_with("整理一份周报",images=None)
        self.assertEqual(self.c.desktop_snapshot()['held'],0)

    def test_move_after_restart_keep_old_without_rewriting_original(self):
        self.move()
        self.t.restart()
        self.c.tick()
        self.t.command('2')
        self.assertEqual(self.c.root,self.t.project)
        self.assertNotEqual(self.c.thread_id,fixture.THREAD)
        self.assertIsNone(self.t.agent.call_args.kwargs['thread_id'])
        self.c.current.ask.assert_called_once_with("整理一份周报",images=None)

    def test_directory_changes_again_or_cancel(self):
        self.move()
        third=self.t.base/'更换后的目录'
        third.mkdir()
        self.t.catalog.get.side_effect=lambda tid:dict(self.t.row,cwd=str(third))
        self.t.receive("1")
        if not self.c.pending.empty():
            self.t.process_next()
        self.t.agent.assert_not_called()
        self.assertEqual(self.c.root,self.t.project)
        self.t.receive('取消')
        self.assertEqual(self.c.desktop_snapshot()["held"],0)

    def test_dependency_protection_does_not_require_history(self):
        self.c.desktop_preferences(0,False)
        self.t.receive("新建文档")
        self.t.receive("把上面的文档改成表格")
        with patch.object(fixture.FakeAgent,"answer",side_effect=SystemExit), self.assertRaises(SystemExit):
            self.t.process_next()
        self.t.restart()
        self.c.tick()
        self.assertTrue(self.c.pending.empty())
        self.assertEqual(self.c.desktop_snapshot()["held"],1)
        self.assertIn('继续',self.last)
        self.t.receive("继续")
        self.t.process_next()
        self.c.current.ask.assert_called_once_with("把上面的文档改成表格",images=None)

    def test_old_waiting_quarantined_fresh_work_allowed(self):
        self.t.receive("昨天的任务")
        self.c.journal.by_state("waiting")[0]['created']-=86400
        self.c.store()
        self.t.restart()
        self.c.tick()
        self.assertTrue(self.c.pending.empty())
        self.assertIn('取消',self.last)
        self.t.receive("取消")
        self.t.restart()
        self.assertEqual(self.c.desktop_snapshot()['held'],0)
        self.t.command('新任务')
        self.assertEqual(self.c.calls,1)


class DurableIntake(RelayCase):
    def test_new_binding_never_executes_an_older_message_even_inside_grace(self):
        paired=self.t.relay.since+29000
        self.t.state["paired_ms"]=paired
        self.t.receive("扫码前的消息",create_time_ms=paired-1)
        self.t.receive("扫码后的任务",create_time_ms=paired+1)
        self.assertEqual(self.c.pending.qsize(),1)
        self.t.process_next()
        self.c.current.ask.assert_called_once_with("扫码后的任务",images=None)

    def test_orphaned_stage_is_reconciled_without_a_restart(self):
        from test_shared_channels import Hub
        h=Hub()
        self.c.bind_channels(h)
        self.t.relay.poll()
        self.assertTrue(self.c.stage_channel('first','mid','处理表格'))
        next(iter(self.c.staged.values()))["created"]-=121
        self.c.tick()
        self.assertFalse(self.c.staged)
        self.assertIn("处理表格",h.sent[-1][1])
        self.assertFalse(self.c.channel_message('first','mid','处理表格'))
        self.c.channel_message('first','reply','继续')
        self.t.process_next()
        self.assertEqual(self.c.calls,1)

    def test_reconnect_old_messages_confirm_once(self):
        self.t.state["cursor"]="resume"
        self.t.receive("旧任务",create_time_ms=self.t.relay.since-1000)
        self.t.receive("旧任务",create_time_ms=self.t.relay.since-1000,message_id="1")
        self.assertTrue(self.c.pending.empty())
        self.assertEqual(self.c.desktop_snapshot()['held'],1)
        self.assertTrue(self.t.state["seen"])
        self.t.restart()
        self.c.tick()
        self.assertIn("旧任务",self.last)
        self.t.command("继续")
        self.assertEqual(self.c.calls,1)
        self.c.current.ask.assert_called_once_with("旧任务",images=None)
        self.assertFalse(self.c.journal.by_state("held"))

    def test_fresh_pairing_drops_old_messages_without_execution(self):
        self.t.receive("旧消息",create_time_ms=self.t.relay.since-1)
        self.t.receive("无时间戳",create_time_ms=0)
        self.assertFalse(self.c.journal.by_state('held'))
        self.assertTrue(self.c.pending.empty())

    def test_time_boundary_and_unconfirmed_timestamp(self):
        self.t.state["cursor"]="resume"
        self.t.receive("刚好三十秒",create_time_ms=self.t.relay.since)
        self.t.receive("无时间戳",create_time_ms=0)
        self.assertEqual(self.c.pending.qsize(),1)
        self.assertEqual(len(self.c.journal.by_state("held")),1)

    def test_full_queue_and_failed_rejection_have_a_receipt(self):
        for i in range(15):
            self.t.receive(f"任务 {i}")
        with patch.object(self.t.client,"send",side_effect=OSError):
            self.t.receive("不能排队")
        pending,=self.c.journal.by_state("outbox")
        self.assertIn("排队",pending["result"])
        self.assertIn("retry_at",pending)
        pending["retry_at"]=0
        self.c.tick()
        self.assertIn("排队",self.last)
        self.assertFalse(self.c.journal.by_state("outbox"))
        self.assertEqual(self.c.calls,0)
        self.assertEqual(self.c.pending.qsize(),15)

    def test_stage_before_platform_confirmation(self):
        from test_shared_channels import Hub
        h=Hub()
        self.c.bind_channels(h)
        self.assertTrue(self.c.stage_channel('first','abc','旧任务'))
        self.t.restart()
        self.c.bind_channels(h)
        self.assertEqual(self.c.desktop_snapshot()['held'],1)
        self.c.tick()
        self.assertIn('旧任务',h.sent[-1][1])
        self.assertFalse(self.c.channel_message('first','abc','旧任务'))
        self.assertTrue(self.c.pending.empty())
        self.c.channel_message('first','next','继续')
        self.t.process_next()
        self.assertEqual(self.c.calls,1)
        self.assertFalse(self.t.client.sent)

    def test_interrupted_work_does_not_block_unrelated_work_next_boot(self):
        with patch.object(fixture.FakeAgent,"answer",side_effect=SystemExit), self.assertRaises(SystemExit):
            self.t.command("意外中断")
        self.t.restart()
        self.t.receive("这是另一条任务")
        self.t.restart()
        self.t.process_next()
        self.assertEqual(self.c.calls,1)
        self.assertFalse(self.c.journal.by_state("held"))

    def test_unknown_parent_pauses_only_existing_followers(self):
        self.t.receive("整理数据")
        self.t.receive("把上述数据导出")
        with patch.object(fixture.FakeAgent,"answer",side_effect=TurnDisconnected(fixture.FRESH)):
            self.t.process_next()
        self.t.process_next()
        self.c.tick()
        self.assertIn("暂停",self.last)
        self.assertEqual(self.c.calls,1)
        self.t.receive("取消")
        self.t.command("今天的工作")
        self.assertEqual(self.c.calls,2)

    def test_time_policy_and_expired_controls(self):
        self.t.state['cursor']='returning'
        for age in (29,30,31,300):
            self.t.receive("测试",create_time_ms=self.t.relay.since+30000-age*1000)
        self.t.receive('清空队列',create_time_ms=0)
        self.c.tick()
        self.assertEqual(self.c.pending.qsize(),2)
        self.assertEqual(len(self.c.journal.by_state('held')),2)
        self.assertFalse(self.c.calls)
        self.assertFalse(any('清空队列' in r['text'] for r in self.c.journal.by_state('held')))

    def test_full_queue_failure_retry_and_duplicate_notices_bounded(self):
        for i in range(15):
            self.t.receive("先发")
        with patch.object(self.t.client,"send",side_effect=OSError):
            for i in range(10):
                self.t.receive("挤不进去")
        self.assertEqual(len(self.c.journal.by_state('outbox')),1)
        self.t.restart()
        self.c.tick()
        self.assertIn("排队",self.last)
        self.assertEqual(self.c.calls,0)

class ExportScope(RelayCase):
    def test_wrong_scope_or_unseen_prompt_does_not_authorize_a_file(self):
        target=self.t.default/"report.txt"
        target.write_text("example")
        with patch.object(self.t.client,"send",side_effect=OSError) as send:
            self.t.command("发文件 report.txt")
            for _ in range(10):
                self.c.holds.notify()
            self.assertEqual(send.call_count,1)
        self.t.receive("允许")
        self.t.receive("发送")
        self.t.receive("确认")
        self.t.media.send.assert_not_called()
        self.t.command("允许")
        self.t.media.send.assert_called_once()
        self.t.command("切换目录 "+str(self.t.project))
        self.t.command("发文件 "+str(target))
        self.t.receive("允许")
        self.assertEqual(self.t.media.send.call_count,1)
        self.t.command("发送")
        self.assertEqual(self.t.media.send.call_count,2)

    def test_file_confirmation_per_selected_project(self):
        target=self.t.default/'file.txt'
        target.write_text("example")
        self.t.command("发文件 file.txt")
        self.t.media.send.assert_not_called()
        self.assertIn("允许",self.last)
        self.t.command("允许")
        self.t.command("发文件 file.txt")
        self.assertEqual(self.t.media.send.call_count,2)
        self.t.command("切换目录 "+str(self.t.project))
        self.t.command("发文件 "+str(target))
        self.assertIn("以外",self.last)
        self.t.receive("取消")
        self.t.command("发文件 "+str(target))
        self.t.command("发送")
        self.assertEqual(self.t.media.send.call_count,3)
        self.t.command("发文件 "+str(target))
        self.assertIn("以外",self.last)
        target.write_text("changed")
        self.t.command("发送")
        self.assertIn("改变",self.last)
        self.assertEqual(self.t.media.send.call_count,3)
        self.t.agent.assert_not_called()

    def test_deliver_requires_consent_before_spending_and_does_not_leak(self):
        self.t.command('交付 演示任务')
        self.assertIn("允许",self.last)
        self.t.agent.assert_not_called()
        self.assertFalse((self.t.default/"微信交付").exists())
        self.t.restart()
        self.c.tick()
        self.t.receive("取消")
        self.assertFalse(self.c.journal.by_state("held"))
        self.assertEqual(self.c.ledger.budget()["used"],0)

class Schedules(RelayCase):
    def setUp(self):
        super().setUp()
        from datetime import datetime
        self.clock=self.enterContext(patch("schedule_jobs._now"))
        self.clock.return_value=datetime(2026,12,23,23,58)

    def test_short_owner_retry_single_use_across_restart_and_daily_plan(self):
        from datetime import timedelta
        self.t.command("定时 每天 23:59 检查构建")
        self.clock.return_value+=timedelta(minutes=17)
        self.c.tick()
        self.assertIn("补做 1",self.last)
        self.t.receive("定时记录")
        self.assertIn("已错过",self.last)
        self.t.restart()
        self.t.receive("补做1")
        self.assertIn("新任务 #2",self.last)
        self.t.receive("补做 1")
        self.assertIn("没有可补做",self.last)
        self.c.tick()
        self.assertEqual(self.c.pending.qsize(),1)
        self.t.process_next()
        self.assertEqual(self.c.calls,1)
        self.c.tick()
        self.assertTrue(self.c.pending.empty())
        plan,=self.c.jobs.list_desktop()
        self.assertTrue(plan["daily"])
        self.assertEqual(plan["id"],"1")
        self.t.receive("定时记录")
        self.assertIn("#2",self.last)
        self.assertIn("已完成",self.last)

    def test_missed_offer_expiry_project_cancel_and_no_history(self):
        from datetime import timedelta
        for task in ("检查","核对","取消"):
            self.t.command("定时 1分钟后 "+task)
        self.clock.return_value+=timedelta(minutes=17)
        self.c.tick()
        self.t.receive("补做")
        self.assertIn("编号",self.last)
        self.t.receive("取消定时 3")
        self.assertFalse(self.c.jobs.retryable("3"))
        self.assertIn("未补做",self.c.jobs.retry_once("2",self.t.project))
        self.clock.return_value+=timedelta(minutes=30)
        self.t.receive("补做 1")
        self.assertIn("没有可补做",self.last)
        self.c.tick()
        self.assertFalse(self.c.jobs._load().get("offers"))
        self.c.desktop_preferences(0,False)
        self.t.command("定时 1分钟后 关闭记录")
        self.clock.return_value+=timedelta(minutes=17)
        self.c.tick()
        self.assertFalse(self.c.jobs.retryable("4"))
        self.t.agent.assert_not_called()

    def test_missed_delivery_or_offline_choice_cannot_schedule_retry(self):
        from datetime import timedelta
        self.t.command("定时 1分钟后 交付 测试")
        self.t.command("允许")
        self.t.command("定时 2分钟后 检查")
        self.clock.return_value+=timedelta(minutes=18)
        self.c.tick()
        self.assertFalse(self.c.jobs.retryable("1"))
        self.assertTrue(self.c.jobs.retryable("2"))
        self.t.receive("补做 2",create_time_ms=0)
        self.c.tick()
        self.assertTrue(self.c.pending.empty())
        self.assertTrue(self.c.jobs.retryable("2"))
        self.c.desktop_clear_records()
        self.assertFalse(self.c.jobs.retryable("2"))

    def test_missed_during_sleep_and_queued_cancellation(self):
        from datetime import timedelta
        self.t.command("定时 1分钟后 原始任务")
        self.t.command("定时 每天 23:59 例行任务")
        self.clock.return_value+=timedelta(days=2,minutes=17)
        with patch.object(self.t.client,"send",side_effect=OSError):
            self.c.tick()
        self.assertEqual(len(self.c.journal.by_state("outbox")),2)
        self.assertEqual({event['count'] for event in self.c.jobs.events()},{1,3})
        self.assertFalse(self.c.jobs.missed())
        self.t.restart()
        self.c.tick()
        self.c.tick()
        sent=[s[-1] for s in self.t.client.sent if "错过" in s[-1]]
        self.assertEqual(len(sent),2)
        self.assertTrue(self.c.pending.empty())
        self.t.agent.assert_not_called()
        self.t.receive("取消定时 2")
        self.assertEqual(self.c.jobs.events()[0]["state"],"已取消")

    def test_grace_boundary_passes_and_completion_visible(self):
        from datetime import timedelta
        for mins in (1,2,3):
            self.t.command(f"定时 {mins}分钟后 任务")
        self.clock.return_value+=timedelta(minutes=17)
        self.c.tick()
        self.assertEqual(self.c.pending.qsize(),2)
        self.assertEqual(self.c.jobs.events()[0]["state"],"已错过")
        self.assertEqual({r["state"] for r in self.c.jobs.list_desktop()},{"排队中"})
        self.t.process_next()
        self.t.process_next()
        self.assertEqual(self.c.calls,2)
        self.assertEqual([r['state'] for r in self.c.jobs.events()],['已完成','已完成','已错过'])

    def test_crash_after_notice_before_schedule_ack_is_deduplicated(self):
        from datetime import timedelta
        self.t.command("定时 1分钟后 演示")
        self.clock.return_value+=timedelta(hours=1)
        with patch.object(self.c.jobs,'acknowledge',side_effect=SystemExit), self.assertRaises(SystemExit):
            self.c.tick()
        self.t.restart()
        self.c.tick()
        self.c.tick()
        self.assertFalse(self.c.jobs.missed())
        self.assertEqual(sum("错过" in r[-1] for r in self.t.client.sent),1)
        self.t.agent.assert_not_called()

class RecoveryBoundaries(RelayCase):
    def test_progress_status_retry_is_coalesced_and_refreshed(self):
        self.t.relay.poll()
        with patch.object(self.t.client,"send",side_effect=OSError):
            self.t.receive("状态")
            self.t.receive("上一条做完了吗")
        notice,=self.c.journal.by_state("outbox")
        self.assertTrue(notice["refresh_status"])
        self.t.command("任务")
        notice["retry_at"]=0
        self.c.tick()
        self.assertIn("#1 已完成",self.last)
        self.assertEqual(self.c.calls,1)
        self.assertFalse(self.c.journal.by_state("outbox"))

    def test_cancel_standalone_or_failed_attachment_never_consumes_plain_text(self):
        image=self.t.base/"demo.png"
        image.write_bytes(b"image")
        self.t.media.receive.return_value=image
        self.t.receive(items=[{"type":2}])
        self.t.process_next()
        self.t.receive("取消")
        self.assertFalse(self.c.incoming)
        self.t.media.receive.side_effect=OSError
        self.t.receive(items=[{"type":2}])
        self.t.process_next()
        self.t.command("明天开会吗")
        self.c.current.ask.assert_called_once_with("明天开会吗",images=None)

    def test_project_list_sent_after_move_takes_precedence(self):
        self.t.command("切换 "+fixture.THREAD)
        self.t.catalog.get.side_effect=lambda tid:dict(self.t.row,cwd=str(self.t.default))
        self.t.command("暂停的任务")
        self.t.catalog.projects.return_value=[(self.t.project,1)]
        self.t.command("项目")
        self.t.command("1")
        self.t.agent.assert_not_called()
        self.assertEqual(self.c.root,self.t.project)
        self.assertEqual(self.c.desktop_snapshot()["held"],1)

    def test_confirmed_parent_then_follower_uses_exact_new_binding(self):
        self.t.command("切换 "+fixture.THREAD)
        self.t.catalog.get.side_effect=lambda tid:dict(self.t.row,cwd=str(self.t.default))
        self.t.receive("第一项")
        self.t.receive("第二项")
        self.t.process_next()
        self.t.process_next()
        self.assertEqual(self.c.desktop_snapshot()["held"],2)
        self.t.command("1")
        self.c.tick()
        self.assertIn("第二项",self.last)
        self.t.command("继续")
        self.assertEqual(self.c.root,self.t.default)
        self.assertEqual(self.c.thread_id,fixture.THREAD)
        self.assertEqual([call.args[0] for call in self.c.current.ask.call_args_list],["第一项","第二项"])

    def test_public_status_does_not_leak_on_account_switch(self):
        from task_files import Notice
        with patch.object(self.t.client,"send",side_effect=OSError):
            self.t.command("需要交付")
        original=self.c.desktop_snapshot()["deliveries"]
        with patch.object(self.t.client,"send",side_effect=OSError):
            self.t.command("下一条")
        with self.assertRaises(Notice):
            self.c.discard_pending(original)
        self.assertEqual(self.c.desktop_snapshot()["outbox"],2)
        self.c.discard_pending(self.c.desktop_snapshot()["deliveries"])
        self.t.restart()
        self.c.tick()
        self.assertFalse(self.t.client.sent)
        self.t.receive("上次结果")
        self.assertNotIn("模拟结果",self.last)
        self.assertTrue(all(r["delivery"]=="仅本机" for r in self.c.desktop_records()))

    def test_undeliverable_output_backpressure_is_per_origin(self):
        with patch("task_delivery.MAX_RESULTS",2),patch.object(self.t.client,"send",side_effect=OSError):
            self.t.command("任务一")
            self.t.command("任务二")
            for i in range(5):
                self.t.receive(f"任务 {i}")
        self.assertTrue(self.c.pending.empty())
        self.assertEqual(self.c.calls,2)
        self.assertEqual(self.c.desktop_snapshot()["outbox"],3)
        self.t.receive("补发结果")
        self.c.tick()
        self.assertFalse(self.c.journal.by_state("outbox"))
