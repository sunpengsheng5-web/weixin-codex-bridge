"""WeChat phrases reproduced via real local routing and synthetic providers."""
from unittest import TestCase
from unittest.mock import patch

import test_tasks as fixture
from test_task_safety import RelayCase

CASES = [
      ("切到网站项目","switch"),("切到网站项目，整理周报","switch-run"),("回到网站项目，接着检查进度","resume-run"),
      ("切换目录 网站","switch"),("切换项目 网站","switch"),("请帮我打开网站项目","switch"),("帮我切到网站项目吧","switch"),
      ("去网站项目，检查构建","switch-run"),("切到网站，列出有哪些文件","switch-run"),
      ("进入网站项目看看","switch"),("继续上次的网站项目会话，检查构建","resume-run"),("切到网站项目然后整理周报","switch-run"),
      ("进度怎么样","status"),("去查一下中央服务器运行状态","task"),("进入下一阶段，整理周报","task"),
      ("进入测试阶段，检查构建","task"),("切换到深色模式","task"),("去掉重复记录","task"),
      ("上一条做完了吗","status"),("好了吗","status"),("钉钉授权做什么","task"),("帮我看看上次的任务结果","result"),
      ("请继续刚才的任务","task"),("去下载上一个文件","task"),("？","status"),("停止","stop"),
      ("切到不存在的项目，整理周报","missing")]


class LocalPhrases(TestCase):
    def test_review_examples(self):
        self.assertEqual(len(CASES),27)
        for text,expected in CASES:
            with self.subTest(text=text):
                chat=fixture.TaskRelayTests()
                chat.setUp()
                try:
                    target=chat.base/"网站"
                    target.mkdir()
                    chat.row.update(cwd=str(target))
                    chat.catalog.projects.return_value=[(target,2)]
                    chat.catalog.latest_for_project.return_value=chat.row
                    chat.receive(text)
                    if not chat.tasks.pending.empty():
                        chat.process_next()
                    reply=chat.client.sent[-1][-1]
                    c=chat.tasks
                    self.assertEqual(c.calls,int(expected in ("switch-run","resume-run","task")))
                    self.assertEqual(c.root,target if expected in ("switch","switch-run","resume-run")
                                     else chat.default)
                    self.assertEqual(bool(c.blocked),expected=="missing")
                    if expected=="resume-run":
                        self.assertEqual(c.thread_id,fixture.THREAD)
                    if expected=="task":
                        c.current.ask.assert_called_once_with(text,images=None)
                    if expected in ("status","stop","result"):
                        self.assertIn("结果" if expected=="result" else "没有正在执行",reply)
                    if "然后" in text:
                        c.current.ask.assert_called_once_with("整理周报",images=None)
                finally:
                    chat.doCleanups()


class NumberMenus(RelayCase):
    def test_intermediate_status_and_plain_session_selection(self):
        self.t.command("会话")
        self.t.receive("进度怎么样")
        self.t.receive("状态")
        self.t.command("1")
        self.assertEqual((self.c.thread_id,self.c.root),(fixture.THREAD,self.t.project))
        self.t.agent.assert_not_called()
        self.t.command("1")
        self.c.current.ask.assert_called_once_with("1",images=None)

    def test_pre_delivery_and_expired_choices_do_not_select_or_run(self):
        self.t.receive("会话")
        self.t.receive("1")
        self.t.process_next()
        self.t.process_next()
        self.assertIsNone(self.c.thread_id)
        self.t.command("会话")
        with patch("project_picker.time.monotonic",return_value=10**12):
            self.t.command("1")
        self.assertIsNone(self.c.thread_id)
        self.t.agent.assert_not_called()

    def test_existing_relative_path_wins_over_named_project(self):
        child=self.t.default/"网站"
        child.mkdir()
        self.t.catalog.projects.return_value=[(self.t.project,1)]
        self.t.command("切换目录 网站")
        self.assertEqual(self.c.root,child)
        self.t.agent.assert_not_called()
