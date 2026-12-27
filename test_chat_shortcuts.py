"""Real command dispatch with disposable projects and no network or live model."""
from unittest.mock import patch

from test_task_safety import RelayCase
import test_tasks as fixture
from test_shared_channels import Hub


class SessionNavigation(RelayCase):
    def test_search_paging_stays_filtered_and_actions_use_shown_id(self):
        self.t.command("搜索 合成")
        self.t.command("下一页")
        self.t.catalog.list.assert_called_with(query="合成",page=2)
        self.assertIn("第 2 页",self.last)
        self.t.command("上一页")
        self.t.catalog.list.assert_called_with(query="合成",page=1)
        self.t.command("历史 1")
        self.t.command("第一个")
        self.assertEqual((self.c.thread_id,self.c.root),(fixture.THREAD,self.t.project))
        self.t.agent.assert_not_called()

    def test_search_digits_and_oversized_page_are_local(self):
        self.t.command("搜索 2026")
        self.t.catalog.list.assert_called_with(query="2026",page=1)
        self.t.command("会话 "+"8"*5000)
        self.assertIn("页码",self.last)
        self.t.agent.assert_not_called()

    def test_page_boundaries_keep_valid_selection(self):
        self.t.command("会话")
        self.t.command("上一页")
        self.assertIn("第一页",self.last)
        self.t.catalog.list.return_value=[]
        self.t.command("下一页")
        self.assertIn("最后一页",self.last)
        self.t.command("1")
        self.assertEqual(self.c.thread_id,fixture.THREAD)
        self.t.agent.assert_not_called()

    def test_session_reply_and_work_in_one_message(self):
        self.t.command("会话")
        self.t.command("选第一个，检查构建")
        self.assertEqual(self.c.thread_id,fixture.THREAD)
        self.t.agent.assert_called_once_with(self.t.project,self.c.update,thread_id=fixture.THREAD)
        self.c.current.ask.assert_called_once_with("检查构建",images=None)
        self.assertEqual(self.c.calls,1)

    def test_follow_up_never_uses_a_relocated_menu_target(self):
        self.t.command("会话")
        self.t.row.update(cwd=str(self.t.default))
        self.t.command("1，检查构建")
        self.assertIn("目录已改变",self.last)
        self.assertIsNone(self.c.thread_id)
        self.t.command("继续检查")
        self.t.agent.assert_not_called()

    def test_desktop_switch_removes_both_menus_without_rebinding_late_choice(self):
        self.t.command("会话")
        self.c.choose_directory(str(self.t.default))
        self.t.command("切换 1")
        self.assertIsNone(self.c.thread_id)
        self.t.agent.assert_not_called()

    def test_channel_and_expiry_guard_next_page(self):
        self.c.bind_channels(Hub())
        self.t.command("搜索 合成")
        self.c.channel_message("first","p1","下一页")
        self.t.process_next()
        self.assertIn("会话",self.c.hub.sent[-1][1])
        with patch("project_picker.TTL",0):
            self.t.command("下一页")
        self.assertIn("失效",self.last)
        self.t.catalog.list.assert_called_once()
        self.t.agent.assert_not_called()

    def test_reply_before_menu_delivery_and_after_expiry_cannot_run_follow_up(self):
        self.t.receive("会话")
        self.t.receive("第一个，检查构建")
        self.t.process_next()
        self.t.process_next()
        self.t.command("会话")
        with patch("project_picker.TTL",0):
            self.t.command("1，检查构建")
        self.t.agent.assert_not_called()
        self.assertIsNone(self.c.thread_id)

    def test_progress_and_info_do_not_spend_project_choice(self):
        self.t.catalog.projects.return_value=[(self.t.project,3)]
        self.t.command("项目")
        for message in ("状态","用量","任务记录","帮助","上次结果"):
            self.t.receive(message)
        self.t.command("1")
        self.assertEqual(self.c.root,self.t.project)
        self.t.agent.assert_not_called()

    def test_project_ordinal_with_task_and_no_implicit_menu_for_general_text(self):
        goals=[]
        for i in range(12):
            child=self.t.base/f"web{i}"
            child.mkdir()
            goals.append((child,1))
        self.t.catalog.projects.return_value=goals
        self.t.command("项目")
        self.t.command("下一页")
        self.t.command("选第十二个，整理报告")
        self.assertEqual(self.c.root,goals[11][0])
        self.c.current.ask.assert_called_once_with("整理报告",images=None)
        self.t.command("第一个，重新检查一下")
        self.c.current.ask.assert_called_with("第一个，重新检查一下",images=None)

    def test_model_options_do_not_reuse_an_unrelated_session_menu(self):
        self.t.command("会话")
        self.t.command("给两种实现方案")
        self.t.command("1")
        self.assertEqual(self.c.thread_id,fixture.FRESH)
        self.c.current.ask.assert_called_with("1",images=None)

    def test_actual_tasks_after_menu_remain_intact(self):
        for phrase in ("1. 先做单元测试","第二个方案更好","1+1等于几","选第二种方案","下一页的文字帮我翻译"):
            self.t.command("会话")
            self.t.command(phrase)
            self.c.current.ask.assert_called_with(phrase,images=None)

    def test_project_page_edges_keep_menu_and_ambiguous_task(self):
        targets=[self.t.base/name for name in ("测试甲","测试乙")]
        for target in targets:
            target.mkdir()
        self.t.catalog.projects.return_value=[(path,1) for path in targets]
        self.t.command("切到测试项目，检查构建")
        self.t.command("下一页")
        self.assertIn("最后一页",self.last)
        self.t.command("第二个")
        self.assertEqual(self.c.root,targets[1])
        self.c.current.ask.assert_called_once_with("检查构建",images=None)

    def test_standalone_page_hint_cannot_trigger_a_write_after_a_restart(self):
        self.t.command("会话")
        self.t.receive("1，检查构建")
        self.t.restart()
        self.t.process_next()
        self.assertTrue(self.c.blocked)
        self.t.agent.assert_not_called()

    def test_combined_choice_obeys_attachments_and_channel_restrictions(self):
        self.t.relay.poll()
        self.c.bind_channels(Hub())
        self.c.channel_message("first","1","会话")
        self.t.process_next()
        self.c.channel_message("first","2","1，交付 写个文档")
        self.t.process_next()
        self.assertIn("仅支持文字",self.c.hub.sent[-1][1])
        self.assertIsNone(self.c.thread_id)
        self.assertEqual(self.c.root,self.t.default)
        self.t.agent.assert_not_called()

    def test_last_session_menu_cannot_cross_an_agent_roundtrip(self):
        self.t.command("会话")
        self.c.desktop_agent("claude")
        self.c.desktop_agent("codex")
        self.t.command("切换 1")
        self.assertIsNone(self.c.thread_id)
        self.t.agent.assert_not_called()


class LocalControls(RelayCase):
    def test_clear_check_ins_cost_nothing(self):
        self.t.relay.poll()
        for text in ("现在怎么样了？","做得怎么样了","做的怎么样了？","任务还在进行吗","进度如何了",
                     "搞得怎么样了","帮我看看进度","有进展了吗","还要等多久","任务结束了没",
                     "还有多久能好","完成了嘛","做完了没有啊","现在到哪了？","在跑吗","待确认"):
            with self.subTest(text=text):
                before=len(self.t.client.sent)
                self.t.receive(text)
                self.assertEqual(len(self.t.client.sent),before+1)
        self.assertTrue(self.c.pending.empty())
        self.t.agent.assert_not_called()

    def test_inquiry_with_a_subject_or_action_is_still_a_task(self):
        for text in ("帮我看看进度表","看看项目做得怎么样了","服务器在跑吗",
                     "做完了没有啊？再发我一份","查一下任务状态并写进文档","有进展了吗，帮我问一下同事"):
            self.t.command(text)
            self.c.current.ask.assert_called_with(text,images=None)

    def test_weak_network_detailed_status_retains_detail(self):
        self.t.relay.poll()
        with patch.object(self.t.client,'send',side_effect=OSError):
            self.t.receive("？")
            self.t.receive("状态")
        notice,=self.c.journal.by_state("outbox")
        notice["retry_at"]=0
        self.c.tick()
        self.assertIn(str(self.c.root),self.last)
        self.t.agent.assert_not_called()

    def test_usage_and_help_retry_after_network_outage(self):
        self.t.relay.poll()
        with patch.object(self.t.client,'send',side_effect=OSError):
            self.t.receive("今日用量")
            self.t.receive("帮助")
        self.assertEqual(len(self.c.journal.by_state("outbox")),2)
        self.c.flush_results()
        self.assertIn("模型任务",self.t.client.sent[-2][-1])
        self.assertIn("会话",self.last)
        self.assertFalse(self.c.journal.by_state("outbox"))
        self.t.agent.assert_not_called()

    def test_recall_after_partial_failure_resumes_without_repeating_first_chunk(self):
        self.t.relay.poll()
        self.c.last_result="A"*1850+"第二段"
        send=self.t.client.send
        def fail(peer,ctx,text,**kwargs):
            if text=="第二段":
                raise OSError()
            send(peer,ctx,text,**kwargs)
        with patch.object(self.t.client,"send",side_effect=fail):
            self.t.receive("上次结果")
        self.c.flush_results()
        self.assertEqual([s[-1] for s in self.t.client.sent],["A"*1850,"第二段"])
        self.assertFalse(self.c.journal.by_state("outbox"))
        self.t.agent.assert_not_called()

    def test_clear_history_cancels_stale_lookups_but_keeps_the_original_job(self):
        with patch.object(self.t.client,"send",side_effect=OSError):
            self.t.command("检查构建")
            self.t.receive("上次结果")
        self.assertEqual(len(self.c.journal.by_state("outbox")),2)
        self.c.desktop_clear_records()
        original,=self.c.journal.by_state("outbox")
        self.assertIn("attempt",original)
        self.c.flush_results()
        self.assertEqual([s[-1] for s in self.t.client.sent],["模拟结果"])

    def test_pending_confirmation_is_visible_in_brief_progress(self):
        self.t.relay.poll()
        self.c.defer_message("offline","处理任务","ctx",[])
        self.t.receive("？")
        self.assertIn("待确认",self.last)
        self.t.agent.assert_not_called()
