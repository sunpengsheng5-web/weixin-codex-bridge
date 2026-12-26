"""Standalone offline ledger regressions. Only synthetic owner and model fixtures."""
from datetime import timedelta
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import test_tasks as relay
from test_agent_switch import Other
from test_shared_channels import Hub
from task_ledger import HISTORY_SIZE, Ledger, usage_fields
from tasks import Notice


class TaskLedgerTests(unittest.TestCase):
    def setUp(self):
        self.chat = chat = relay.TaskRelayTests()
        self.addCleanup(chat.doCleanups)
        chat.setUp()
        chat.catalog.get.side_effect = lambda key: (
            dict(chat.row, id=key, cwd=str(chat.default)) if key == relay.FRESH else None)
        self.day = self.enterContext(patch("task_ledger.today", return_value="2026-12-23"))

    @property
    def tasks(self):
        return self.chat.tasks

    def budget(self):
        return self.tasks.desktop_snapshot()["budget"]

    def query(self, text):
        before = len(self.chat.client.sent)
        self.chat.receive(text)
        self.assertEqual(len(self.chat.client.sent), before + 1)
        self.assertTrue(self.tasks.pending.empty())
        return self.chat.client.sent[-1][2]

    def test_local_queries_never_start_or_charge_a_model(self):
        self.assertIn("0", self.query("今日用量"))
        self.assertIn("暂无", self.query("任务记录"))
        self.assertIn("没有", self.query("结果 1"))
        self.chat.agent.assert_not_called()
        self.chat.command("合成报告")
        self.assertIn("Codex 1", self.query("今日用量"))
        self.assertIn("合成报告", self.query("任务记录"))
        self.assertIn("模拟结果", self.query("结果 1"))
        self.assertEqual(self.budget()["used"], 1)
        self.tasks.current.ask.assert_called_once()
        self.assertNotIn("合成报告".encode(), self.tasks.file.read_bytes())

    def test_daily_cap_survives_restart_and_midnight_only_resets_counts(self):
        self.tasks.desktop_preferences(1, True)
        self.chat.command("首项")
        self.chat.restart()
        self.assertTrue(self.budget()["exhausted"])
        self.assertIn("1 / 1", self.query("今日用量"))
        self.chat.command("交付 超限任务")
        self.assertIn("上限", self.chat.client.sent[-1][2])
        self.assertFalse((self.chat.default / "微信交付").exists())
        self.assertEqual(self.tasks.desktop_snapshot()["calls"], 0)
        self.assertIn("模拟结果", self.query("结果 1"))
        self.day.return_value = "2026-12-24"
        self.assertEqual(self.budget()["used"], 0)
        self.assertEqual(self.budget()["limit"], 1)
        self.chat.command("次日任务")
        self.assertEqual(self.budget()["counts"], {"codex": 1})
        self.assertEqual([r["number"] for r in self.tasks.desktop_records()], [2, 1])
        self.assertEqual(self.chat.agent.call_count, 2)

    def test_failure_counts_once_without_recording_exception_detail(self):
        self.tasks.desktop_preferences(1, True)
        with patch.object(relay.FakeAgent, "answer", side_effect=RuntimeError("synthetic-secret")):
            self.chat.command("失败任务")
        self.chat.command("超限")
        self.tasks.current.ask.assert_called_once()
        self.assertTrue(self.budget()["exhausted"])
        record, = self.tasks.desktop_records()
        self.assertEqual(record["outcome"], "error")
        self.assertEqual(record["delivery"], "已回传")
        self.assertNotIn("synthetic-secret", str(record))
        self.assertNotIn("synthetic-secret", self.query("结果 #1"))

    def test_schedule_at_limit_consumes_claim_without_triggering_later(self):
        job = self.chat.claim()
        self.tasks.desktop_preferences(1, True)
        self.chat.command("用完额度")
        self.tasks.process(job["text"], "job-context", [], job)
        self.assertIn("上限", self.chat.client.sent[-1][2])
        self.assertFalse(self.tasks.jobs.claims())
        self.tasks.desktop_preferences(0, True)
        self.tasks.tick()
        self.assertTrue(self.tasks.pending.empty())
        self.chat.agent.assert_called_once()
        self.assertEqual(self.budget()["used"], 1)
        self.assertEqual(len(self.tasks.desktop_records()), 1)

    def test_selective_resend_and_restart_preserve_numbers_without_new_calls(self):
        with patch.object(self.chat.client, "send", side_effect=OSError):
            self.chat.command("第一项")
            self.chat.command("第二项")
        self.assertEqual([r["delivery"] for r in self.tasks.desktop_records()], ["待回传"] * 2)
        self.tasks.desktop_resend(1)
        self.tasks.tick()
        self.assertEqual([(r["number"], r["delivery"]) for r in self.tasks.desktop_records()],
                         [(2, "待回传"), (1, "已回传")])
        with self.assertRaises(Notice):
            self.tasks.desktop_resend(1)
        self.chat.restart()
        self.tasks.tick()
        self.tasks.tick()
        self.assertEqual([r["delivery"] for r in self.tasks.desktop_records()], ["已回传"] * 2)
        self.assertEqual(self.budget()["used"], 2)
        self.assertEqual(len(self.chat.client.sent), 2)
        self.chat.agent.assert_called_once()

    def test_remote_lookup_scoped_to_route_and_provider(self):
        hub = Hub()
        self.tasks.bind_channels(hub)
        with patch.object(relay.FakeAgent, "answer", lambda _, text, **kw: text + "回复"):
            self.chat.command("微信专属")
            for route in ("first", "second"):
                self.tasks.channel_message(route, 1, route)
                self.chat.process_next()
        for route, own, other in (("first", 2, 3), ("second", 3, 2)):
            for mid, text in enumerate(("任务记录", f"结果 {own}", f"结果 {other}", "结果 1"), 2):
                self.tasks.channel_message(route, mid, text)
            listing, result, denied, wechat = [s for _, s in hub.sent[-4:]]
            self.assertIn(f"#{own}", listing)
            self.assertNotIn(f"#{other}", listing)
            self.assertIn(route + "回复", result)
            self.assertIn("没有", denied)
            self.assertIn("没有", wechat)
        self.assertIn("没有", self.query("结果 2"))
        self.assertIn("微信专属回复", self.query("结果 1"))
        self.tasks.desktop_agent("claude")
        self.assertIn("没有", self.query("结果 1"))
        self.assertEqual(self.budget()["used"], 3)
        self.assertEqual(len(self.tasks.desktop_records()), 3)
        self.assertTrue(all("scope" not in row for row in self.tasks.desktop_records()))

    def test_cleanup_preview_has_no_content_and_checks_for_changes(self):
        self.chat.command("只在记录里出现的测试文本")
        preview=self.tasks.desktop_clear_preview()
        self.assertEqual(preview["completed"],1)
        self.assertNotIn("测试文本",str(preview))
        self.chat.command("新任务")
        with self.assertRaises(Notice):
            self.tasks.desktop_clear_records(preview)
        with self.assertRaises(Notice):
            self.tasks.desktop_preferences(88,False,preview)
        self.assertTrue(self.budget()["keep"])
        self.assertEqual(len(self.tasks.desktop_records()),2)
        self.tasks.desktop_clear_records(self.tasks.desktop_clear_preview())
        self.assertFalse(self.tasks.desktop_records())

    def test_retention_and_manual_clear_preserve_usage_and_active_delivery(self):
        self.chat.command("留存")
        self.tasks.desktop_preferences(10, False)
        self.assertFalse(self.tasks.desktop_records())
        self.chat.restart()
        self.assertFalse(self.budget()["keep"])
        self.chat.command("不留存")
        self.assertFalse(self.tasks.desktop_records())
        self.tasks.desktop_preferences(10, True)
        self.chat.command("恢复留存")
        with patch.object(self.chat.client, "send", side_effect=OSError):
            self.chat.command("待回传")
        self.tasks.desktop_clear_records()
        live, = self.tasks.desktop_records()
        self.assertEqual((live["number"], live["delivery"]), (4, "待回传"))
        self.chat.restart()
        self.tasks.tick()
        self.tasks.desktop_clear_records()
        self.chat.restart()
        self.assertFalse(self.tasks.desktop_records())
        self.assertEqual(self.budget()["used"], 4)

    def test_interrupted_call_keeps_reservation_and_no_automatic_replay(self):
        self.tasks.desktop_preferences(1, True)
        with patch.object(relay.FakeAgent, "answer", side_effect=SystemExit):
            with self.assertRaises(SystemExit):
                self.chat.command("中断任务")
        self.chat.restart()
        self.tasks.tick()
        self.assertTrue(self.tasks.pending.empty())
        record, = self.tasks.desktop_records()
        self.assertEqual((record["outcome"], record["delivery"]), ("interrupted", "未回传"))
        self.assertIn("已中断", self.query("任务记录"))
        self.assertTrue(self.budget()["exhausted"])
        self.chat.agent.assert_called_once()

    def test_clear_and_disable_erase_last_across_all_providers_and_routes(self):
        self.enterContext(patch.dict(sys.modules, other_agents=SimpleNamespace(OtherAgent=Other)))
        hub = Hub()
        self.tasks.bind_channels(hub)
        providers = ("codex", "claude", "deepseek")
        for policy in ("clear", "disable"):
            for provider in providers:
                self.tasks.desktop_agent(provider, "synthetic-key" if provider == "deepseek" else "")
                self.chat.command("合成微信任务")
                self.tasks.channel_message("first", policy + provider, "合成外部任务")
                self.chat.process_next()
                self.assertTrue(self.tasks.last_result)
                self.assertTrue(self.tasks.channel_results.get("first"))
            if policy == "clear":
                self.tasks.desktop_clear_records()
            else:
                self.tasks.desktop_preferences(0, False)
                self.chat.command("关闭后不再保留")
                self.tasks.channel_message("first", "disabled", "关闭后的外部任务")
                self.chat.process_next()
            before = self.budget()["used"]
            self.chat.restart()
            self.tasks.bind_channels(hub)
            for provider in providers:
                self.tasks.desktop_agent(provider)
                self.assertIn("没有", self.query("上次结果"))
                self.tasks.channel_message("first", "query" + policy + provider, "上次结果")
                self.assertIn("没有", hub.sent[-1][1])
            self.assertFalse(self.tasks.desktop_records())
            self.assertEqual(self.budget()["used"], before)

    def test_manual_clear_and_disable_purge_interrupted_rows_across_restart(self):
        for policy in ("clear", "disable"):
            with patch.object(relay.FakeAgent, "answer", side_effect=SystemExit):
                with self.assertRaises(SystemExit):
                    self.chat.command("中断的合成任务")
            self.chat.restart()
            self.assertEqual(self.tasks.desktop_snapshot()["interrupted"], 1)
            if policy == "clear":
                self.tasks.desktop_clear_records()
            else:
                self.tasks.desktop_preferences(0, False)
            self.chat.restart()
            self.assertFalse(self.tasks.desktop_records())
            self.assertFalse(self.tasks.journal.by_state("interrupted"))
            self.assertNotIn("中断的合成任务", str(self.tasks.journal.rows))
        self.assertEqual(self.budget()["used"], 2)

    def test_revocation_after_thinking_prevents_execution_and_charges(self):
        hub = Hub()
        self.tasks.bind_channels(hub)
        self.chat.relay.poll()
        self.tasks.channel_message("first", "race", "已解绑渠道的合成任务")
        self.chat.emit.side_effect = lambda event, *args: hub.routes.discard("first") if event == "thinking" else None
        self.chat.process_next()
        self.assertFalse(hub.owns("first"))
        self.chat.agent.assert_not_called()
        self.assertFalse(self.tasks.desktop_records())
        self.assertEqual(self.budget()["used"], 0)
        self.assertFalse(hub.sent or self.chat.client.sent)

    def test_expired_schedule_notifies_once_and_never_reserves_a_call(self):
        import schedule_jobs
        job = self.chat.claim()
        schedule_jobs._now.return_value += timedelta(minutes=16)
        self.chat.client.sent.clear()
        self.tasks.process(job["text"], "job-context", [], job)
        self.chat.restart()
        self.tasks.tick()
        self.assertEqual(len(self.chat.client.sent), 1)
        self.assertIn("已错过", self.chat.client.sent[0][-1])
        self.assertFalse(self.tasks.jobs.claims())
        self.assertEqual(self.budget()["used"], 0)
        self.chat.agent.assert_not_called()

    def test_resume_record_requires_original_thread_and_directory(self):
        self.chat.command("合成任务")
        self.tasks.choose_directory(str(self.chat.project))
        self.chat.client.sent.clear()
        original = dict(self.chat.row, id=relay.FRESH, cwd=str(self.chat.default))
        for meta in (None, self.chat.row, dict(original, cwd=str(self.chat.project))):
            self.chat.catalog.get.side_effect = None
            self.chat.catalog.get.return_value = meta
            with self.assertRaises(Notice):
                self.tasks.desktop_resume_record(1)
            self.assertEqual((self.tasks.root, self.tasks.thread_id), (self.chat.project, None))
        self.chat.catalog.get.return_value = original
        self.chat.catalog.is_busy.return_value = True
        with self.assertRaises(Notice):
            self.tasks.desktop_resume_record(1)
        self.chat.catalog.is_busy.return_value = False
        self.tasks.desktop_resume_record(1)
        self.assertEqual((self.tasks.root, self.tasks.thread_id), (self.chat.default, relay.FRESH))
        self.assertFalse(self.chat.client.sent)
        self.assertEqual(self.budget()["used"], 1)
        self.chat.agent.assert_called_once()

    def test_usage_whitelist_and_missing_statistics(self):
        self.assertEqual(usage_fields(None), {})
        self.chat.command("无统计")
        self.tasks.current.usage = dict(input_tokens=7, output_tokens=0, cached_input_tokens=3,
                                        cache_creation_input_tokens=-2, cache_read_input_tokens=True,
                                        internal="not-for-history")
        self.chat.command("含统计")
        self.chat.restart()
        latest, prior = self.tasks.desktop_records()
        self.assertEqual(latest["usage"], {"input_tokens": 7, "output_tokens": 0, "cached_input_tokens": 3})
        self.assertEqual(prior["usage"], {})
        self.assertGreaterEqual(latest["duration"], 0)
        self.assertEqual(latest["thread"], relay.FRESH)

    def test_retention_is_bounded_by_start_order_even_after_late_delivery(self):
        ledger = Ledger()
        rows = []
        for _ in range(HISTORY_SIZE + 1):
            row = {"root": str(self.chat.default)}
            ledger.begin(row, "codex", "微信", None, "模拟任务")
            row["attempt"]["outcome"] = "ok"
            rows.append(row)
        for row in reversed(rows):
            ledger.finish(row)
        self.assertEqual([r["number"] for r in ledger.completed], list(range(HISTORY_SIZE + 1, 1, -1)))
