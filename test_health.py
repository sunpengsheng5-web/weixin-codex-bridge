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

    def test_latest_weixin_reply_clock_only_updates_on_success(self):
        self.assertEqual(self.c.last_delivery,0)
        with patch.object(self.t.client,"send",side_effect=OSError):
            self.assertFalse(self.c.reply("mock","test"))
        self.assertEqual(self.c.last_delivery,0)
        self.assertTrue(self.c.reply("mock","test"))
        self.assertGreater(self.c.last_delivery,0)
