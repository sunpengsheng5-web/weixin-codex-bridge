"""Progress checks exercise the real chat router without a network or model."""
import json
from pathlib import Path
import time
import unittest
from unittest.mock import patch

from codex_agent import Agent, ToolActivity
import test_tasks as relay
from test_shared_channels import Hub


class ProgressTests(unittest.TestCase):
    def setUp(self):
        self.chat=relay.TaskRelayTests()
        self.addCleanup(self.chat.doCleanups)
        self.chat.setUp()
        self.tasks=self.chat.tasks
        self.chat.relay.poll()

    def check_in(self,text):
        before=len(self.chat.client.sent)
        msg=self.chat.receive(text)
        self.assertEqual(len(self.chat.client.sent),before+1,text)
        _,ctx,reply=self.chat.client.sent[-1]
        self.assertEqual(ctx,msg["context_token"])
        return reply

    def test_check_ins_during_and_after_a_long_running_task(self):
        def work(agent,text,images=None):
            now=time.monotonic()
            self.tasks.started=now-485
            agent.tool_activity=ToolActivity(32,"正在调用已连接的工具",now-7)
            with patch("tasks.time.monotonic",return_value=now):
                short=self.check_in("？")
                self.assertIn("任务 #1",short)
                self.assertIn("已用 8 分 5 秒",short)
                self.assertIn("工具已返回 32 次",short)
                self.assertIn("7 秒前",short)
                self.assertNotIn(str(self.tasks.root),short)
                self.assertNotIn(text,short)
                status=self.check_in("状态")
                self.assertIn("排队  0",status)
                self.assertIn(str(self.tasks.root),status)
                agent.tool_activity=ToolActivity(33,"",now)
                self.assertNotIn("调用",self.check_in("做完了吗"))
                self.assertEqual(self.tasks.desktop_snapshot()["progress"],"处理中")
            self.assertTrue(self.tasks.pending.empty())
            self.assertEqual(len(self.tasks.journal.rows),1)
            agent.thread_id=relay.FRESH
            return "模拟结果"

        with patch.object(relay.FakeAgent,"answer",work):
            self.chat.command("查一下演示服务运行状态")
        self.assertEqual(self.tasks.calls,1)
        self.assertEqual(self.tasks.ledger.budget()["used"],1)
        self.assertEqual(self.tasks.last_result,"模拟结果")
        done=self.check_in("做完了吗？")
        self.assertIn("#1 已完成",done)
        self.assertIn("已回传",done)
        self.assertNotIn("模拟结果",done)
        self.assertTrue(self.tasks.pending.empty())

    def test_only_whole_check_ins_are_local(self):
        for text in ("?", "？ ？？", "做完了没", "好了吗？", "弄好了吗", "完成了吗",
                     "结果出来了吗", "有结果了吗", "还要多久", "还在跑吗", "到哪一步了",
                     "进度", "进度怎么样", "怎么样了", "进展如何", "卡住了吗", "进度呢",
                     "请问，现在做完了吗？", "查到了吗", "有没有结果", "还没好吗", "状态？"):
            self.assertIn("没有正在执行",self.check_in(text))
        self.assertEqual(self.tasks.calls,0)
        self.assertTrue(self.tasks.pending.empty())
        tasks=("查一下演示服务运行状态","检查接口好了吗","生成进度表","做完了吗？顺便发我报表",
               "？请继续","查一下项目进度表","进度 50%","帮我看看这个问题")
        for text in tasks:
            self.chat.receive(text)
        self.chat.receive("？",items=[{"type":4}])
        self.assertEqual(self.tasks.pending.qsize(),len(tasks)+1)
        self.assertEqual([r["text"] for r in self.tasks.journal.by_state("waiting")],
                         [*tasks,"？"])

    def test_queue_at_capacity_still_handles_check_ins_and_stop(self):
        self.tasks.active=relay.FakeAgent(self.tasks.root,None)
        self.tasks.started=time.monotonic()-120
        for n in range(15):
            self.chat.receive(f"工作 {n}")
        self.assertIn("另有 15",self.check_in("进度"))
        self.check_in("停止")
        self.assertIn("正在停止",self.check_in("？"))
        self.assertTrue(self.tasks.pending.full())
        self.tasks.active.cancel.assert_called_once()
        self.tasks.active=None
        self.assertIn("15 项排队",self.check_in("？"))

    def test_delivery_scope_and_history(self):
        hub=Hub()
        self.tasks.bind_channels(hub)
        with patch.object(self.chat.client,"send",side_effect=OSError()):
            self.chat.command("写一份汇总")
        self.assertIn("结果待回传",self.check_in("做好了吗"))
        self.assertTrue(self.tasks.channel_message("first","1","做完了吗"))
        self.assertNotIn("#1",hub.sent[-1][1])
        self.assertTrue(self.tasks.pending.empty())
        self.tasks.flush_results()
        self.assertIn("已回传",self.check_in("？"))
        self.tasks.thread_id=relay.THREAD
        self.assertNotIn("#1",self.check_in("怎么样了"))
        self.tasks.thread_id=relay.FRESH
        self.tasks.desktop_clear_records()
        self.assertNotIn("#1",self.check_in("做完了吗"))

    def test_old_queued_and_completed_check_ins_do_not_replace_last_work(self):
        self.chat.command("写演示报告")
        with patch("tasks.progress_query",return_value=False), patch("task_router.progress_query",return_value=False):
            self.chat.command("？")
            self.chat.receive("做完了吗")
        self.chat.process_next()
        self.assertEqual(self.tasks.calls,2)
        self.assertIn("#1 已完成",self.chat.client.sent[-1][2])
        self.assertIn("#1 已完成",self.check_in("？"))
        self.assertEqual(len(self.tasks.ledger.completed),2)

    def test_failed_work_is_not_a_success_and_history_survives_restart(self):
        with patch.object(relay.FakeAgent,"answer",side_effect=RuntimeError("private")):
            self.chat.command("检查示例项目")
        self.tasks.close()
        self.chat.launch()
        self.tasks=self.chat.tasks
        reply=self.check_in("查到了吗")
        self.assertIn("#1 失败",reply)
        self.assertNotIn("private",reply)
        self.assertEqual(self.tasks.calls,0)
        self.assertTrue(self.tasks.pending.empty())

    def test_tool_lifecycle_interleaved_and_reused_agent(self):
        log=[]
        agent=Agent(Path.cwd(),log.append)
        self.addCleanup(agent.close)
        snapshots=[]

        def events():
            yield json.dumps({"type":"thread.started","thread_id":relay.FRESH})
            for kind,key,tool in (("started","a","mcp_tool_call"),
                                  ("started","b","command_execution"),
                                  ("completed","b","command_execution"),
                                  ("completed","a","mcp_tool_call"),
                                  ("started","c","mcp_tool_call"),
                                  ("completed","c","mcp_tool_call")):
                yield json.dumps({"type":"item."+kind,"item":{"id":key,"type":tool,"text":"private"}})
                snapshots.append(agent.tool_activity)
            yield json.dumps({"type":"item.completed","item":{"type":"agent_message","text":"ok"}})
            yield json.dumps({"type":"turn.completed"})

        self.assertEqual(agent._read(events(),None),"ok")
        self.assertEqual([s.completed for s in snapshots],[0,0,1,2,2,3])
        self.assertEqual(snapshots[2].label,snapshots[0].label)
        self.assertEqual(snapshots[3].label,"")
        self.assertEqual(snapshots[-1].label,"")
        self.assertNotIn("private",str((log,snapshots)))
        self.assertEqual(len(log),2)
        with patch.object(agent,"_run",return_value="ok"):
            agent.ask("下一项任务")
            self.assertIsNone(agent.tool_activity)
