"""Connection, process freshness and authorization are independent."""
import os
import json
import time
from unittest.mock import patch

from test_task_safety import RelayCase
from health import current_status
from ilink import Expired


class Readiness(RelayCase):
    def test_timeouts_are_not_an_authorization_failure(self):
        self.t.relay.poll()
        self.t.client.poll_valid=False
        for _ in range(2):
            self.t.relay.poll()
        self.assertTrue(self.c.online.is_set())
        for _ in range(4):
            self.t.relay.poll()
        self.assertFalse(self.c.online.is_set())
        self.assertFalse(self.c.expired)
        self.t.emit.assert_called_once_with("stale")
        self.t.client.poll_valid=True
        self.t.relay.poll()
        self.assertTrue(self.c.online.is_set())

    def test_distinguish_connection_failure_and_revocation(self):
        self.t.relay.poll()
        with patch.object(self.t.client,'updates',side_effect=OSError), self.assertRaises(OSError):
            self.t.relay.poll()
        self.assertFalse(self.c.online.is_set())
        self.assertFalse(self.c.expired)
        self.t.receive("连接中断时的任务",create_time_ms=int(time.time()*1000)-60000)
        self.assertEqual(self.c.desktop_snapshot()["held"],1)
        with patch.object(self.t.client,'updates',side_effect=Expired), self.assertRaises(Expired):
            self.t.relay.poll()
        self.assertTrue(self.c.expired)
        self.c.connection(True)
        self.assertFalse(self.c.online.is_set())
        self.assertTrue(self.c.stopped())
        self.t.agent.assert_not_called()

    def test_process_snapshot_requires_current_pid_heartbeat_and_poll(self):
        p=self.t.base/"status.json"
        now=int(time.time())
        def check(**fields):
            data=dict(timestamp=now,pid=os.getpid(),stage="ready",last_poll=now,connected=True)
            data.update(fields)
            p.write_text(json.dumps(data))
            return current_status(p,now=now)
        self.assertFalse(current_status(p)["running"])
        self.assertTrue(check()["connected"])
        self.assertFalse(check(timestamp=now-86400)["running"])
        self.assertFalse(check(pid=0)["running"])
        self.assertFalse(check(last_poll=now-150)["connected"])
        self.assertFalse(check(stage="expired")["connected"])
        self.assertFalse(check(stage="stopped")["running"])
        self.assertFalse(check(connected=False)["connected"])
        self.assertFalse(check(last_poll=now+86400)["connected"])
        self.assertEqual(check(last_delivery=now-3)["last_delivery"],now-3)
        unexpected=check(stage="private",version="private",commit="private",last_delivery="private",
                         tray="private",autostart={"private":True},path="private")
        self.assertFalse(unexpected["connected"])
        self.assertNotIn("private",json.dumps(unexpected))

    def test_heartbeat_exposes_only_task_counts_without_rendering_text(self):
        self.t.receive("synthetic confidential task")
        with patch.object(self.c,"_safe_text",side_effect=AssertionError("rendered task")):
            counts=self.c.task_counts()
        self.assertEqual(counts,dict(waiting=1,running=0,held=0,outbox=0))
        now=int(time.time())
        p=self.t.base/"task-status.json"
        data={"timestamp":now,"stage":"ready","pid":os.getpid(),"connected":True,"last_poll":now}
        for raw,want in ((dict(counts,text="private"),counts),(dict(counts,waiting=False),None),
                         (dict(counts,held="private"),None),({"running":0},None)):
            p.write_text(json.dumps(dict(data,tasks=raw)))
            self.assertEqual(current_status(p,now=now).get("tasks"),want)

    def test_latest_weixin_reply_clock_only_updates_on_success(self):
        self.assertEqual(self.c.last_delivery,0)
        with patch.object(self.t.client,"send",side_effect=OSError):
            self.assertFalse(self.c.reply("mock","test"))
        self.assertEqual(self.c.last_delivery,0)
        self.assertTrue(self.c.reply("mock","test"))
        self.assertGreater(self.c.last_delivery,0)

    def test_poll_inbound_and_outbound_are_distinct(self):
        self.t.relay.poll()
        self.assertFalse(self.c.last_message)
        self.t.receive("忽略",from_user_id="other")
        self.assertFalse(self.c.last_message)
        self.t.receive("检查文件")
        self.assertGreater(self.c.last_message,0)
        self.assertFalse(self.c.last_delivery)
        self.t.process_next()
        self.assertGreaterEqual(self.c.last_delivery,self.c.last_message)

    def test_diagnostic_output_only_contains_fixed_fields(self):
        from health import diagnostics
        now=int(time.time())
        data=dict(last_poll=now,last_message=now-1,last_delivery=now-3,connected=True,
                  stage="private",thread="private",root="private",token="private",
                  pending="private",provider="private",queue=["private"],held=1,outbox=2)
        result="\n".join(label+value for label,value in diagnostics(data))
        self.assertNotIn("private",result)
        self.assertIn("微信在线",result)
        self.assertIn("待确认 1",result)
        self.assertIn("待回传 2",result)
        self.assertNotIn("微信在线",str(diagnostics(dict(data,last_poll=now-180))))
        self.assertNotIn("微信在线",str(diagnostics(dict(data,connected=False))))
        empty=str(diagnostics({}))
        self.assertIn("暂无",empty)

    def test_status_exposes_only_a_valid_inbound_time(self):
        p=self.t.base/"status.json"
        now=int(time.time())
        data={"timestamp":now,"stage":"ready","pid":os.getpid(),"connected":True,"last_poll":now}
        for stamp,expected in ((now-2,now-2),("private",0),(True,0),(now+500,0)):
            p.write_text(json.dumps(dict(data,last_message=stamp)))
            self.assertEqual(current_status(p,now=now)["last_message"],expected)
