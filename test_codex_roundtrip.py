"""Optional Windows test with a signed Codex executable and a loopback model."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from codex_agent import Agent, _server_command, _SYSTEM_ENV
from codex_session import _Client, _workspace
from sessions import Catalog
import test_tasks as relay


class LocalResponses(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_error(404)

    def do_POST(self):
        if self.path != "/v1/responses":
            self.send_error(404)
            return
        self.server.requests.append(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()

        def event(kind, **fields):
            data = json.dumps(dict(type=kind, **fields))
            self.wfile.write(f"event: {kind}\ndata: {data}\n\n".encode())

        text = f"test-reply-{len(self.server.requests)}"
        item = dict(type="message", id="msg_1", role="assistant", phase="final_answer",
                    content=[dict(type="output_text", text=text)])
        event("response.created", response=dict(id="test_1"))
        event("response.output_item.added", item=dict(item, content=[]), output_index=0)
        event("response.output_text.delta", item_id="msg_1", output_index=0, content_index=0, delta=text)
        event("response.output_item.done", item=item, output_index=0)
        event("response.completed", response=dict(id="test_1", status="completed", output=[item],
              usage=dict(input_tokens=5, output_tokens=10, total_tokens=15)))


@contextmanager
def desktop_peer(env):
    cmd = _server_command()
    proc = subprocess.Popen(cmd, cwd=Path(cmd[0]).parent, creationflags=subprocess.CREATE_NO_WINDOW,
                            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    timer = threading.Timer(45, proc.kill)
    timer.start()
    try:
        client = _Client(proc)
        client.request("initialize", clientInfo={"name": "test", "version": "1"},
                       capabilities={"experimentalApi": True})
        client.send({"method": "initialized"})
        yield client
    finally:
        timer.cancel()
        proc.stdin.close()
        try:
            proc.wait(timeout=4)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        proc.stdout.close()


@unittest.skipUnless(os.environ.get("WEIQIAO_CODEX_INTEGRATION") == "1", "requires local Codex")
class RoundTripTest(unittest.TestCase):
    def setUp(self):
        self.chat = relay.TaskRelayTests()
        self.addCleanup(self.chat.doCleanups)
        self.chat.setUp()
        server = ThreadingHTTPServer(("127.0.0.1", 0), LocalResponses)
        self.requests = server.requests = []
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        home = self.chat.base / "home"
        home.mkdir()
        (home / "config.toml").write_text(
            'model = "test"\nmodel_provider = "local_test"\n[model_providers.local_test]\n'
            f'name = "Test"\nbase_url = "http://127.0.0.1:{server.server_port}/v1"\n'
            'wire_api = "responses"\nsupports_websockets = false\nrequest_max_retries = 0\n'
            'stream_max_retries = 0\n', encoding="utf-8")
        self.env = {k:v for k,v in os.environ.items() if k.upper() in _SYSTEM_ENV}
        self.env.update(CODEX_HOME=str(home), HOME=str(self.chat.base), NO_PROXY="127.0.0.1,localhost")
        self.chat.tasks.catalog = Catalog(home)
        self.enterContext(patch("codex_agent._environment", return_value=self.env))
        self.enterContext(patch("tasks.Agent", Agent))
        self.enterContext(patch("tasks.SESSION_WAIT", 10))
        self.enterContext(patch("tasks.SESSION_POLL", .1))
        self.enterContext(patch("codex_agent._TIMEOUT", 45))

    def test_reconnect_desktop_lock_and_lost_terminal_event(self):
        chat = self.chat
        # Start with a child that exits before initialization, then the real app-server.
        with patch("codex_agent._server_command",
                   side_effect=[[sys.executable, "-I", "-c", "pass"], _server_command()]):
            chat.command("initial")
        self.assertEqual(chat.client.sent[-1][2], "test-reply-1")
        tid = chat.tasks.thread_id
        root = chat.default
        viz = chat.tasks.catalog.home / "visualizations" / "2026" / "01" / "01" / tid
        viz.mkdir(parents=True)
        base = dict(cwd=str(root), sandbox="workspace-write", approvalPolicy="never",
                    threadId=tid, excludeTurns=True)
        with desktop_peer(self.env) as peer:
            self.assertIn(tid, [r["id"] for r in peer.request("thread/list")["data"]])
            roots = [str(root), str(viz)]
            peer.request("thread/resume", **base, runtimeWorkspaceRoots=roots)
            peer.request("turn/start", threadId=tid, input=[dict(type="text", text="desktop")],
                         runtimeWorkspaceRoots=roots)
            finished = next(m for m in peer.events() if m.get("method") == "turn/completed")
            self.assertEqual(finished["params"]["turn"]["status"], "completed")
            worker = threading.Thread(target=chat.command, args=("follow-up",))
            worker.start()
            self.addCleanup(worker.join, 15)
            for _ in range(100):
                if chat.tasks.session_wait:
                    break
                time.sleep(.05)
            self.assertIsNotNone(chat.tasks.session_wait)
            self.assertEqual(len(self.requests), 2)
        worker.join(20)
        self.assertFalse(worker.is_alive())
        self.assertEqual(chat.client.sent[-1][2], "test-reply-3")
        self.assertIn(b"test-reply-2", self.requests[-1])
        original = _Client.receive

        def drop_completion(client):
            msg = original(client)
            if msg.get("method") == "turn/completed":
                raise EOFError
            return msg

        with patch.object(_Client, "receive", drop_completion):
            chat.command("lost-end")
        self.assertEqual(chat.client.sent[-1][2], "test-reply-4")
        self.assertEqual(chat.tasks.thread_id, tid)
        self.assertEqual(len(self.requests), 4)
        self.assertEqual(chat.tasks.ledger.budget()["used"], 3)
        with desktop_peer(self.env) as peer:
            turns = peer.request("thread/read", threadId=tid, includeTurns=True)["thread"]["turns"]
            self.assertEqual([turn["status"] for turn in turns], ["completed"] * 4)
            _workspace(peer.request("thread/resume", **base), root)


    def test_new_thread_survives_missing_start_confirmation(self):
        chat=self.chat
        original=_Client.request
        accepted=[]

        def drop_ack(client, method, **params):
            response=original(client,method,**params)
            if method=="turn/start":
                tid=params["threadId"]
                accepted.append(tid)
                self.assertEqual(chat.tasks.thread_id,tid)
                end=next(m for m in client.events() if m.get("method")=="turn/completed")
                self.assertEqual(end["params"]["turn"]["status"],"completed")
                raise EOFError
            return response

        with patch.object(_Client,"request",drop_ack):
            chat.command("first response")
        self.assertEqual(len(self.requests),1)
        self.assertEqual(accepted,[chat.tasks.thread_id])
        self.assertIn("未重复提交",chat.client.sent[-1][2])
        chat.command("manual follow up")
        self.assertEqual(len(self.requests),2)
        self.assertEqual(chat.tasks.thread_id,accepted[0])
        self.assertIn(b'test-reply-1',self.requests[-1])

    def test_changed_project_requires_one_origin_choice(self):
        chat=self.chat
        chat.command("in A")
        tid=chat.tasks.thread_id
        with desktop_peer(self.env) as peer:
            options=dict(threadId=tid,cwd=str(chat.project),runtimeWorkspaceRoots=[str(chat.project)])
            peer.request("thread/resume",**options,sandbox="workspace-write",approvalPolicy="never",excludeTurns=True)
            peer.request("turn/start",**options,input=[dict(type="text",text="moved to B")])
            end=next(m for m in peer.events() if m.get("method")=="turn/completed")
            self.assertEqual(end["params"]["turn"]["status"],"completed")
        chat.command("follow-up")
        self.assertEqual(len(self.requests),2)
        self.assertEqual(Path(chat.tasks.catalog.get(tid)["cwd"]),chat.project)
        self.assertEqual(chat.tasks.desktop_snapshot()["held"],1)
        chat.command("1")
        self.assertEqual(len(self.requests),3)
        self.assertEqual(chat.tasks.thread_id,tid)
        self.assertEqual(chat.tasks.root,chat.project)
        self.assertIn(b"test-reply-2",self.requests[-1])
        self.assertIn(b"follow-up",self.requests[-1])
        self.assertEqual(Path(chat.tasks.catalog.get(tid)["cwd"]),chat.project)
