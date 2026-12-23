"""Offline tests. Only synthetic encrypted data under temporary folders."""
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from schedule_jobs import Jobs


class TestJobs(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "合成项目"
        self.file = self.root.parent / "synthetic.dat"
        self.jobs = Jobs(self.file)
        clock = patch("schedule_jobs._now")
        self.now = clock.start()
        self.addCleanup(clock.stop)
        self.start = datetime(2026, 12, 29, 8, 50, 30)
        self.now.return_value = self.start

    def command(self, text):
        return self.jobs.command(text, self.root)

    def test_persistence_at_most_once_and_encryption(self):
        self.assertIn("#1", self.command("定时 10分钟后 合成测试-JOB-SAMPLE"))
        self.assertNotIn(b"JOB-SAMPLE", self.file.read_bytes())
        self.assertIn("合成测试", self.command("定时列表"))
        self.assertEqual(self.jobs.due(), [])
        self.now.return_value = self.start + timedelta(minutes=10)
        expected = [dict(id="1", root=str(self.root), text="合成测试-JOB-SAMPLE")]
        claimed = Jobs(self.file).due()
        self.assertEqual([{k:j[k] for k in expected[0]} for j in claimed], expected)
        self.assertTrue(self.jobs.start(claimed[0]))
        self.assertEqual(self.jobs.due(), [])
        self.assertIn("暂无", self.command("定时列表"))

    def test_calendar_and_cancellation(self):
        self.command("定时 2026-12-30 14:00 任务A")
        self.command("定时 2026-12-30 14:00 任务B")
        self.assertIn("已取消", self.command("取消定时 1"))
        self.assertIn("找不到", self.command("取消定时 #1"))
        self.assertIn("#3", self.command("定时 2026-12-30 14:00 任务C"))
        self.now.return_value = datetime(2026, 12, 30, 14)
        self.assertEqual([job["text"] for job in self.jobs.due()], ["任务B", "任务C"])

    def test_daily_skip_old_occurrences_and_recover_short_downtime(self):
        self.command("定时 每天 09:00 例行检查")
        self.command("定时 5分钟后 已过期")
        self.now.return_value = datetime(2027, 1, 3, 9, 16)
        self.assertEqual(self.jobs.due(), [])
        self.assertNotIn("已过期", self.command("定时列表"))
        self.assertIn("每天 09:00", self.command("定时列表"))
        self.now.return_value = datetime(2027, 1, 8, 9, 3)
        self.assertEqual(len(self.jobs.due()), 1)
        self.assertEqual(self.jobs.due(), [])
        self.now.return_value += timedelta(days=1)
        self.assertEqual(len(self.jobs.due()), 1)
        self.assertIn("已取消", self.command("取消定时 #1"))

    def test_daily_next_day_and_midnight(self):
        self.command("定时 每天 08:49 早")
        self.command("定时 每天 23:58 晚")
        self.assertEqual(self.jobs.due(), [])
        self.now.return_value = datetime(2026, 12, 30, 0, 5)
        self.assertEqual([job["text"] for job in self.jobs.due()], ["晚"])
        self.now.return_value = datetime(2026, 12, 30, 8, 49)
        self.assertEqual([job["text"] for job in self.jobs.due()], ["早"])

    def test_invalid_does_not_write(self):
        self.assertIsNone(self.command("解释定时器"))
        self.assertIsNone(self.command("定时器怎么用"))
        for text in ("定时 每天 24:01 任务", "定时 2025-02-29 08:30 任务", "定时 0分钟后 任务",
                     "定时 2025-02-22 08:30 任务", "定时", "定时 5分钟后", "取消定时 ???"):
            self.assertIsNotNone(self.command(text))
            self.assertFalse(self.file.exists())

    def test_thread_safe_across_instances(self):
        def add(index):
            return Jobs(self.file).command(f"定时 1分钟后 任务{index}", self.root)

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(add, range(8)))
            self.now.return_value = self.start + timedelta(minutes=2)
            batches = list(pool.map(lambda _: Jobs(self.file).due(), range(8)))
        ids = [item["id"] for batch in batches for item in batch]
        self.assertEqual(sorted(ids), list("12345678"))

    def test_never_run_before_successful_save(self):
        self.command("定时 1分钟后 任务")
        self.now.return_value = self.start + timedelta(minutes=1)
        with patch("bridge.atomic", side_effect=PermissionError()):
            with self.assertRaises(RuntimeError):
                self.jobs.due()
        self.assertEqual(len(self.jobs.due()), 1)
        self.file.write_bytes(b"not-a-state")
        with self.assertRaises(RuntimeError):
            self.command("定时 1分钟后 任务")
        self.assertEqual(self.file.read_bytes(), b"not-a-state")


    def test_cancel_claims_and_future_occurrences(self):
        self.command("定时 每天 09:00 A")
        self.command("定时 1分钟后 B")
        self.now.return_value = self.start + timedelta(minutes=10)
        self.assertFalse(self.jobs.due(capacity=0))
        once, daily = self.jobs.due()
        self.assertIn("已取消", self.command("取消定时 2"))
        self.assertIn("已取消", self.command("取消定时 1"))
        self.assertFalse(self.jobs.start(once))
        self.assertFalse(self.jobs.start(daily))
        self.now.return_value += timedelta(days=1)
        self.assertFalse(self.jobs.due())

    def test_claim_start_once_and_grace(self):
        self.command("定时 1分钟后 A")
        self.command("定时 1分钟后 B")
        self.now.return_value += timedelta(minutes=1)
        a,b = self.jobs.due()
        self.now.return_value += timedelta(minutes=15)
        self.assertTrue(self.jobs.start(a))
        self.assertFalse(self.jobs.start(a))
        self.now.return_value += timedelta(seconds=1)
        self.assertFalse(self.jobs.start(b))

if __name__ == "__main__":
    unittest.main()
