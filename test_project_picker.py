"""Offline owner-chat routing, with temporary local projects and a synthetic catalog."""
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from sessions import Catalog
import test_tasks as relay


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.chat = chat = relay.TaskRelayTests()
        self.addCleanup(chat.doCleanups)
        chat.setUp()
        self.tasks = chat.tasks
        self.paths = [chat.base / f"项目 {i}" for i in range(1, 13)]
        for path in self.paths:
            path.mkdir()
        self.rows = [(path, 1) for path in self.paths]
        chat.catalog.projects.return_value = self.rows

    def command(self, text):
        self.chat.command(text)
        return self.chat.client.sent[-1][2]

    def test_catalog(self):
        with closing(sqlite3.connect(self.chat.base / "state_5.sqlite")) as db:
            db.execute("CREATE TABLE threads(id TEXT,cwd TEXT,updated_at INTEGER,source TEXT)")
            for i, path in enumerate(["relative", r"\\host\share", r"\\?\D:\Old", r"D:\new",
                                      r"d:\OLD", r"D:\ignored"]):
                db.execute("INSERT INTO threads VALUES(?,?,?,?)",
                           (str(UUID(int=i)), path, i, "subagent" if i == 5 else "cli"))
            db.commit()
        rows = Catalog(self.chat.base).projects()
        self.assertEqual([(str(p), n) for p, n in rows], [(r"d:\OLD", 2), (r"D:\new", 1)])

    def test_latest_thread_is_exact_and_skips_archives_and_subagents(self):
        with closing(sqlite3.connect(self.chat.base / "state_5.sqlite")) as db:
            db.execute("CREATE TABLE threads(id TEXT,cwd TEXT,updated_at INTEGER,source TEXT,archived INTEGER)")
            for i, name in enumerate(("网站","网站","网站","网站","网站甲")):
                db.execute("INSERT INTO threads VALUES(?,?,?,?,?)",
                           (str(UUID(int=i)), str(self.chat.base/name), i,
                            "subagent" if i==3 else "desktop", i==2))
            db.commit()
        catalog = Catalog(self.chat.base)
        self.assertEqual(catalog.latest_for_project(self.chat.base/"网站")["id"],str(UUID(int=1)))
        self.assertIsNone(catalog.latest_for_project(self.chat.base/"网"))

    def test_explicit_resume_and_plain_switch(self):
        target=self.chat.base/"网站"
        target.mkdir()
        self.rows.append((target,2))
        self.chat.row.update(cwd=str(target))
        self.chat.catalog.latest_for_project.return_value=dict(self.chat.row,cwd=str(target))
        for message,task in (("回到网站项目，接着整理周报","接着整理周报"),
                             ("接着上次的网站会话，检查构建","检查构建")):
            self.command(message)
            self.chat.catalog.latest_for_project.assert_called_with(target)
            self.chat.agent.assert_called_with(target,self.tasks.update,thread_id=relay.THREAD)
            self.tasks.current.ask.assert_called_once_with(task,images=None)
        self.command("回到网站项目，检查构建")
        self.chat.agent.assert_called_with(target,self.tasks.update,thread_id=None)
        self.command("切到网站项目")
        self.assertIsNone(self.tasks.thread_id)

    def test_busy_missing_or_changed_target_never_falls_back(self):
        target=self.chat.base/"网站"
        target.mkdir()
        self.rows.append((target,2))
        meta=dict(self.chat.row,cwd=str(target))
        for row,busy,fragment in ((meta,True,"占用"),(None,False,"未归档"),
                                  (self.chat.row,False,"已改变")):
            self.chat.catalog.latest_for_project.return_value=row
            self.chat.catalog.is_busy.return_value=busy
            with patch("tasks.SESSION_WAIT",0):
                self.assertIn(fragment,self.command("接着上次的网站会话，检查构建"))
            self.command("继续检查")
        target.rmdir()
        self.assertIn("不存在",self.command("回到网站项目，接着整理周报"))
        self.assertEqual(self.tasks.root,self.chat.default)
        self.chat.agent.assert_not_called()

    def test_resume_ambiguity_and_private_number(self):
        from test_shared_channels import Hub
        self.tasks.bind_channels(Hub())
        targets=[self.chat.base/name/"网站" for name in ("甲","乙")]
        for target in targets:
            target.mkdir(parents=True)
            self.rows.append((target,2))
        self.chat.row.update(cwd=str(targets[1]))
        self.chat.catalog.latest_for_project.return_value=dict(self.chat.row,cwd=str(targets[1]))
        self.assertIn("多个匹配",self.command("接着上次的网站会话，检查构建"))
        self.tasks.channel_message("first","a","2")
        self.chat.process_next()
        self.chat.agent.assert_not_called()
        self.command("2")
        self.chat.agent.assert_called_once_with(targets[1],self.tasks.update,thread_id=relay.THREAD)
        self.tasks.current.ask.assert_called_once_with("检查构建",images=None)

    def test_expiry_and_restart_drop_pending_resume(self):
        for name in ("网站甲","网站乙"):
            target=self.chat.base/name
            target.mkdir()
            self.rows.append((target,1))
        self.command("回到网站项目，接着整理周报")
        with patch("project_picker.TTL",0):
            self.assertIn("失效",self.command("2"))
        self.command("回到网站项目，接着整理周报")
        self.chat.receive("2")
        self.tasks.close()
        self.chat.launch()
        self.chat.tasks.connection(True)
        self.chat.process_next()
        self.chat.catalog.latest_for_project.assert_not_called()
        self.chat.agent.assert_not_called()

    def test_session_menu_requires_delivery_and_expires(self):
        with patch.object(self.chat.client,"send",side_effect=OSError):
            self.chat.command("会话")
        self.assertIn("请先",self.command("切换 1"))
        self.chat.receive("会话")
        self.chat.receive("切换 1")
        self.chat.process_next()
        self.chat.process_next()
        self.assertIsNone(self.tasks.thread_id)
        self.command("会话")
        with patch("project_picker.TTL",0):
            self.assertIn("请先",self.command("切换 1"))
        self.assertIsNone(self.tasks.thread_id)
        self.chat.agent.assert_not_called()

    def test_normal_verbs_and_joined_project_task(self):
        for text in ("去掉标点","去检查文件","进入下一步","请帮我去检查文件，核对大小"):
            self.command(text)
            self.tasks.current.ask.assert_called_with(text,images=None)
        self.chat.catalog.projects.assert_not_called()
        target=self.chat.base/"钉钉项目管理"
        target.mkdir()
        self.rows.append((target,3))
        self.command("切到钉钉项目帮我整理周报")
        self.chat.agent.assert_called_with(target,self.tasks.update,thread_id=None)
        self.tasks.current.ask.assert_called_once_with("帮我整理周报",images=None)

    def test_tenth_uses_displayed_path_and_restarts_in_new_session(self):
        self.command("切换 " + relay.THREAD)
        old = self.tasks.current = Mock()
        self.tasks.incoming.append(self.chat.base / "old")
        text = self.command("列出所有项目")
        self.assertIn(str(self.chat.project), text)
        self.assertIn(str(self.paths[9]), text)
        self.assertNotIn(str(self.paths[10]), text)
        self.rows.reverse()
        self.chat.emit.reset_mock()
        self.command("10")
        old.close.assert_called_once()
        self.assertFalse(self.tasks.incoming)
        self.assertIsNone(self.tasks.current)
        self.chat.emit.assert_any_call("workspace")
        self.assertEqual(self.tasks.root, self.paths[9])
        self.command("项目列表")
        self.tasks.close()
        self.chat.launch()
        self.assertIn("项目列表", self.command("切换项目 1"))
        self.assertEqual((self.chat.tasks.root, self.chat.tasks.thread_id), (self.paths[9], None))
        self.chat.agent.assert_not_called()

    def test_pages_and_explicit_selection(self):
        self.command("项目列表")
        self.assertIn(str(self.paths[10]), self.command("下一页"))
        self.assertIn(str(self.paths[9]), self.command("上一页"))
        self.command("项目列表 2")
        self.assertIn("编号", self.command("1"))
        self.command("项目列表 2")
        self.command("切换项目 11")
        self.assertEqual(self.tasks.root, self.paths[10])
        self.chat.agent.assert_not_called()

    def test_failed_delivery_expiry_and_missing_path(self):
        with patch.object(self.chat.client, "send", side_effect=OSError):
            self.chat.command("项目列表")
        self.assertIn("项目列表", self.command("10"))
        self.command("项目列表")
        with patch("project_picker.TTL", 0):
            self.assertIn("项目列表", self.command("10"))
        self.command("项目列表")
        self.paths[9].rmdir()
        self.assertIn("不存在", self.command("10"))
        self.assertEqual(self.tasks.root, self.chat.default)
        self.chat.agent.assert_not_called()

    def test_queue_and_immediate_controls(self):
        self.chat.receive("项目列表")
        self.chat.receive("10")
        self.chat.process_next()
        self.chat.process_next()
        self.command("项目列表")
        self.chat.receive("状态")
        self.command("10")
        self.assertEqual(self.tasks.root, self.paths[9])
        self.chat.agent.assert_not_called()

    def test_no_menu_or_model_output_binding(self):
        self.command("项目列表")
        self.command("会话")
        self.command("切换项目 1")
        self.assertEqual(self.tasks.root, self.chat.default)
        self.command("切换 1")
        self.assertEqual(self.tasks.thread_id, relay.THREAD)
        self.chat.agent.assert_not_called()
        self.command("10")
        self.tasks.current.ask.return_value = "本机项目 · 10. " + str(self.paths[9])
        self.command("请帮我整理一下项目")
        self.command("10")
        self.tasks.current.ask.assert_called_with("10", images=None)
        self.assertEqual(self.tasks.root, self.chat.project)

    def test_failed_store_rolls_back(self):
        self.command("切换 " + relay.THREAD)
        self.command("项目列表")
        self.chat.emit.reset_mock()
        self.chat.receive("10")
        # Allow the durable queue claim to succeed, then fail the directory update.
        from tasks import atomic
        def store(path,data):
            if self.tasks.root==self.paths[9]:
                raise OSError("storage full")
            atomic(path,data)
        with patch("tasks.atomic",side_effect=store):
            with self.assertRaises(OSError):
                self.chat.process_next()
        self.assertTrue(self.tasks.blocked)
        self.assertTrue(self.tasks.storage_error)
        self.assertEqual((self.tasks.root, self.tasks.thread_id), (self.chat.project, relay.THREAD))
        self.assertFalse(any(args[0] == "workspace" for args, _ in self.chat.emit.call_args_list))
        self.chat.agent.assert_not_called()

    def test_conversational_switch_and_work_in_one_message(self):
        target=self.chat.base/"钉钉项目管理"
        target.mkdir()
        self.rows.append((target,3))
        for message in ("切到钉钉","进入钉钉项目","帮我进钉钉那个项目",
                        "请把工作目录换到钉钉项目管理","麻烦帮我切换到钉钉项目管理吧"):
            with self.subTest(message=message):
                self.assertIn(str(target),self.command(message))
        self.chat.receive("状态")
        self.assertIn(str(target),self.chat.client.sent[-1][2])
        self.chat.agent.assert_not_called()
        self.command("去钉钉项目，帮我整理周报")
        self.assertEqual(self.chat.agent.call_args.args[0],target)
        self.tasks.current.ask.assert_called_once_with("帮我整理周报",images=None)

    def test_ambiguous_keeps_request_until_selection(self):
        targets=[self.chat.base/name for name in ("网站甲","网站乙")]
        for path in targets:
            path.mkdir()
            self.rows.append((path,1))
        self.assertIn("多个匹配",self.command("切到网站，检查最近的修改"))
        self.chat.agent.assert_not_called()
        self.command("第二个")
        self.assertEqual(self.tasks.root,targets[1])
        self.tasks.current.ask.assert_called_once_with("检查最近的修改",images=None)

    def test_local_folder_choice_is_private_and_waits_for_empty_queue(self):
        from tasks import Notice
        self.command("项目")
        self.chat.receive("查看当前代码")
        with self.assertRaises(Notice):
            self.tasks.choose_directory(str(self.paths[0]))
        self.chat.receive("清空队列")
        self.chat.client.sent.clear()
        self.tasks.choose_directory(str(self.paths[0]))
        self.assertEqual(self.tasks.root,self.paths[0])
        self.assertIn(str(self.paths[0]),self.tasks.report())
        self.assertFalse(self.chat.client.sent)
        self.chat.agent.assert_not_called()

    def test_no_match_does_not_dispatch_following_work(self):
        self.assertIn("没找到",self.command("去一个不存在的项目，写周报"))
        self.command("继续")
        self.chat.agent.assert_not_called()
        self.command("项目")
        self.command("进入第10个项目")
        self.assertEqual(self.tasks.root,self.paths[9])
        self.command("看看钉钉项目里有什么")
        self.assertEqual(self.tasks.root,self.paths[9])
        self.tasks.current.ask.assert_called_once_with("看看钉钉项目里有什么",images=None)

    def test_queued_number_is_bound_to_target_and_cannot_replay_after_restart(self):
        self.command("项目")
        self.chat.receive("10")
        self.chat.receive("写报告")
        self.chat.process_next()
        self.chat.process_next()
        self.assertEqual(self.chat.agent.call_args.args[0],self.paths[9])
        self.command("项目")
        self.chat.receive("5")
        self.chat.receive("继续写")
        self.tasks.close()
        self.chat.launch()
        self.chat.tasks.connection(True)
        self.chat.process_next()
        self.chat.process_next()
        self.assertTrue(self.chat.tasks.blocked)
        self.assertEqual(self.chat.tasks.root,self.paths[9])
        self.chat.agent.assert_called_once()
