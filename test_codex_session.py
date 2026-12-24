"""Synthetic native desktop conversations. No credentials or external messages."""
import io
import json
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from codex_agent import Agent, _CONFIG, _server_command
from codex_session import (SessionBusy, StartupInterrupted, TurnDisconnected, TurnFailed,
                           WorkspaceMismatch, turn_events)
from desktop import Workbench


def response(key, result):
    return dict(id=key, result=result)


class SessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.thread = str(uuid4())
        self.info = dict(thread=dict(id=self.thread), cwd=str(self.root), approvalPolicy="never",
                         sandbox=dict(type="workspaceWrite", writableRoots=[], networkAccess=True,
                                      excludeSlashTmp=True, excludeTmpdirEnvVar=True))
        self.agent = Agent(self.root)
        self.addCleanup(self.agent.close)
        self.proc = Mock(stdin=io.BytesIO())

    def read(self, *messages, resume=False, images=None):
        self.proc.stdout = io.BytesIO(b"".join(json.dumps(m).encode() + b"\n" for m in messages))
        requested = self.thread if resume else None
        events = turn_events(self.proc, self.root, requested, "任务\n下一行", images)
        return self.agent._consume(events, requested)

    def requests(self):
        return [json.loads(line) for line in self.proc.stdin.getvalue().splitlines()]

    def event(self, method, **params):
        return dict(method=method, params=dict({"threadId": self.thread, "turnId": "t"}, **params))

    def reply(self, text, phase="final_answer", **params):
        return self.event("item/completed", item=dict(type="agentMessage", text=text, phase=phase), **params)

    def complete(self, status="completed", turn="t"):
        return self.event("turn/completed", turn=dict(id=turn, status=status))

    @patch("codex_agent._executable", return_value=Path(sys.executable))
    def test_interactive_private_transport(self, _):
        args = _server_command()
        self.assertEqual(args[:3], [sys.executable, "app-server", "--stdio"])
        self.assertEqual(args[3:], [arg for value in _CONFIG for arg in ("-c", value)])

    def test_new_visible_thread_images_events_and_title(self):
        image = self.root / "测试.png"
        image.touch()
        tool = dict(type="mcpToolCall", id="call", arguments="private")
        result = self.read(
            response(1, {}), response(2, self.info),
            self.event("item/started", item=tool), response(3, dict(turn=dict(id="t"))),
            self.event("item/completed", item=tool), self.reply("完成"),
            self.reply("进度", phase="commentary"), self.reply("别的会话", threadId=str(uuid4())),
            self.reply("别的任务", turnId="other"), self.complete("failed", "other"),
            self.event("thread/tokenUsage/updated", tokenUsage=dict(last=dict(
                inputTokens=13, cachedInputTokens=7, outputTokens=5))),
            self.complete(), response(4, {}), images=image)
        self.assertEqual(result, "完成")
        self.assertEqual(self.agent.thread_id, self.thread)
        self.assertEqual(self.agent.usage, dict(input_tokens=13, cached_input_tokens=7, output_tokens=5))
        self.assertEqual(self.agent.tool_activity.completed, 1)
        req = self.requests()
        self.assertEqual([m["method"] for m in req],
                         ["initialize", "initialized", "thread/start", "turn/start", "thread/name/set"])
        self.assertEqual(req[2]["params"]["sandbox"], "workspace-write")
        self.assertEqual(req[2]["params"]["runtimeWorkspaceRoots"], [str(self.root)])
        self.assertEqual(req[3]["params"]["input"], [
            {"type": "localImage", "path": str(image)}, {"type": "text", "text": "任务\n下一行"}])
        self.assertEqual(req[3]["params"]["threadId"], self.thread)
        self.assertTrue(req[4]["params"]["name"].startswith("微桥 · "))

    def test_resume_preserves_title_and_rejects_server_approval(self):
        result = self.read(response(1, {}), response(2, self.info), response(3, dict(turn=dict(id="t"))),
                           dict(id=9, method="item/commandExecution/requestApproval"),
                           self.reply("回复"), self.complete(), resume=True)
        self.assertEqual(result, "回复")
        req = self.requests()
        self.assertEqual([m.get("method") for m in req],
                         ["initialize", "initialized", "thread/resume", "turn/start", None])
        self.assertEqual(req[2]["params"]["threadId"], self.thread)
        self.assertEqual(req[3]["params"]["sandboxPolicy"], self.info["sandbox"])
        self.assertEqual(req[-1]["error"]["code"], -32601)

    def test_busy_never_forks_or_replays(self):
        with self.assertRaises(SessionBusy):
            self.read(response(1, {}), dict(id=2, error={"message": "already has an active writer"}), resume=True)
        self.assertEqual([m["method"] for m in self.requests()], ["initialize", "initialized", "thread/resume"])

    def test_desktop_resume_replaces_inherited_visualization_root(self):
        # The desktop persists visualization roots across client restarts.
        roots = [str(self.root)]
        info = dict(self.info, runtimeWorkspaceRoots=roots)
        self.read(response(1, {}), response(2, info), response(3, dict(turn=dict(id="t"))),
                  self.reply("完成"), self.complete(), resume=True)
        init, _, resume, turn = self.requests()
        self.assertIs(init["params"]["capabilities"]["experimentalApi"], True)
        for request in (resume, turn):
            self.assertEqual(request["params"]["runtimeWorkspaceRoots"], roots)
            self.assertEqual(request["params"]["threadId"], self.thread)
        self.assertEqual(turn["params"]["sandboxPolicy"]["writableRoots"], [])

    def test_unexpected_runtime_root_still_blocks_the_task(self):
        viz = str(self.root.parent / "visualizations" / self.thread)
        for info in (dict(self.info, runtimeWorkspaceRoots=[str(self.root), viz]),
                     dict(self.info, sandbox=dict(self.info["sandbox"], writableRoots=[viz]))):
            with self.assertRaises(WorkspaceMismatch):
                self.read(response(1, {}), response(2, info), resume=True)
        self.assertNotIn("turn/start", [m["method"] for m in self.requests()])

    def test_reject_changed_id_directory_or_permissions_before_sending(self):
        for change in (dict(thread=dict(id=str(uuid4()))), dict(cwd=str(self.root.parent)),
                       dict(sandbox=dict(type="dangerFullAccess")),
                       dict(sandbox=dict(self.info["sandbox"], writableRoots=[str(self.root.parent)]))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.read(response(1, {}), response(2, dict(self.info, **change)), resume=True)
        self.assertNotIn("turn/start", [m["method"] for m in self.requests()])

    def test_retry_boundary_is_before_the_first_turn_start_write(self):
        for msg in ([], [response(1,{})], [response(1,{}),dict(id=2,error={"message":"database is locked"})]):
            with self.assertRaises(StartupInterrupted):
                self.read(*msg, resume=True)
        self.assertNotIn("turn/start",[m["method"] for m in self.requests()])
        for ack,expected in (([],None),([response(3,dict(turn=dict(id="t")))],"t")):
            with self.assertRaises(TurnDisconnected) as exc:
                self.read(response(1,{}),response(2,self.info),*ack,resume=True)
            self.assertEqual(exc.exception.turn_id,expected)
            self.assertEqual(exc.exception.thread_id,self.thread)

    def test_final_failure_uses_allowlisted_reason_not_model_message(self):
        for code,expected in (("unauthorized","登录"), ("usageLimitExceeded","用量"),
                              ({"httpConnectionFailed":{"message":"private"}},"连接"),
                              ("unknown-private","未完成")):
            event = self.complete("failed")
            event["params"]["turn"]["error"] = {"codexErrorInfo":code,"message":"private"}
            with self.assertRaises(TurnFailed) as failed:
                self.read(response(1,{}),response(2,self.info),response(3,dict(turn=dict(id="t"))),event)
            self.assertIn(expected,str(failed.exception))
            self.assertNotIn("private",str(failed.exception))

    def test_incomplete_and_failed_turns_do_not_deliver_partial_text(self):
        for end in ([], [self.complete("failed")], [self.complete("interrupted")]):
            with self.assertRaises(ValueError):
                self.read(response(1, {}), response(2, self.info), response(3, dict(turn=dict(id="t"))),
                          self.reply("partial"), *end)

    def test_naming_failure_keeps_completed_reply(self):
        self.assertEqual(self.read(response(1, {}), response(2, self.info), response(3, dict(turn=dict(id="t"))),
                                    self.reply("完成"), self.complete(), dict(id=4, error={})), "完成")

    def test_cancel_waiting_for_server(self):
        ready, errors = threading.Event(), []
        def wait():
            try:
                self.agent.ask("取消测试")
            except RuntimeError as exc:
                errors.append(str(exc))
        def block(proc, *_):
            ready.set()
            proc.stdout.read()
            return iter(())
        with patch("codex_agent._server_command", return_value=[
                sys.executable, "-I", "-c", "import time; time.sleep(45)"]), \
                patch("codex_agent.turn_events", side_effect=block):
            worker = threading.Thread(target=wait)
            worker.start()
            self.assertTrue(ready.wait(8))
            self.assertTrue(self.agent.cancel())
            worker.join(6)
            self.assertFalse(worker.is_alive())
            self.assertEqual(errors, ["已停止本次任务。"])

    @patch("desktop.os.startfile")
    def test_open_current_and_selected_only_by_codex_uuid(self, start):
        view = Workbench.__new__(Workbench)
        view.snapshot = {"provider": "codex", "thread": self.thread}
        view.notice = Mock()
        view.open_codex()
        start.assert_called_once_with("codex://threads/" + self.thread)
        view.tab, view.table = 2, Mock()
        other = str(uuid4())
        view.table.selection.return_value = (other,)
        view.open_selected()
        start.assert_called_with("codex://threads/" + other)
        self.assertEqual(view.snapshot["thread"], self.thread)
        view.open_codex(self.thread + "?unsafe")
        view.snapshot["provider"] = "claude"
        view.open_codex()
        self.assertEqual(start.call_count, 2)
