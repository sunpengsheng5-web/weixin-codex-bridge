import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import bridge

ACCOUNT = {"owner": "test-owner", "bot_id": "test-bot", "base_url": "mock", "token": "private-test-key"}


def message(msgid, text="测试消息", **override):
    return dict({"message_type": 1, "message_id": msgid, "from_user_id": ACCOUNT["owner"],
                 "to_user_id": "test-bot", "create_time_ms": int(time.time()*1000),
                 "item_list": [{"type": 1, "text_item": {"text": text}}],
                 "context_token": "only-this-context"}, **override)


class RelayTests(unittest.TestCase):
    def setUp(self):
        self.client, self.chat, self.persist = Mock(), Mock(), Mock()
        self.state = {"account": ACCOUNT.copy()}
        self.stop = threading.Event()
        self.relay = bridge.Relay(self.client,self.chat,self.state,self.stop,Mock(),self.persist)
        self.chat.ask.return_value = "文字回复"

    def run_batch(self, *rows):
        self.client.updates.return_value = ("next-page", list(rows))
        self.relay.poll()

    def test_unauthorized_and_nontext_not_processed(self):
        self.run_batch(message(1,from_user_id="someone"), message(2,group_id="room"),
            message(3,message_type=2),message(4,context_token=""),
            message(5,item_list=[{"type":2,"image_item":{"url":"ignored"}}]),
            message(6,create_time_ms=1), message(7,delete_time_ms=10),
            message(8,message_state=1), message(9,item_list=[None]),message(10,text="    "))
        self.chat.ask.assert_not_called()
        self.client.send.assert_not_called()
        self.assertEqual(self.state["cursor"],"next-page")

    def test_only_one_reply_even_if_replayed(self):
        self.run_batch(message(1234),message(1234))
        self.run_batch(message("1234"))
        self.chat.ask.assert_called_once_with("测试消息")
        self.client.send.assert_called_once_with(ACCOUNT["owner"],"only-this-context","文字回复")
        self.assertEqual(self.relay.count,1)
        serialized = json.dumps(self.state,ensure_ascii=False)
        self.assertNotIn("测试消息",serialized)
        self.assertNotIn("only-this-context",serialized)

    def test_no_retry_after_send_error(self):
        self.client.send.side_effect = RuntimeError("offline")
        with self.assertRaises(RuntimeError):
            self.run_batch(message(3))
        self.run_batch(message(3))
        self.assertEqual(self.client.send.call_count,1)
        self.assertEqual(self.relay.count,0)

    def test_stop_cancels_reply(self):
        def stop_now(_):
            self.stop.set()
            return "reply"
        self.chat.ask.side_effect=stop_now
        self.run_batch(message(1))
        self.client.send.assert_not_called()

    def test_reset_and_long_message_handled_locally(self):
        self.run_batch(message(1,"新对话"),message(2,"界"*8200))
        self.chat.clear.assert_called_once()
        self.chat.ask.assert_not_called()
        self.assertEqual(self.client.send.call_count,2)

    def test_message_chunks(self):
        sample = "⭐🙂你好"*1900
        parts = list(bridge.chunks(sample))
        self.assertEqual("".join(parts),sample)
        self.assertTrue(all(len(part.encode("utf-16-le"))<=3700 for part in parts))

    def test_sealed_state(self):
        with tempfile.TemporaryDirectory() as folder:
            statepath = Path(folder)/"account.dat"
            with patch.object(bridge,"ACCOUNT",statepath):
                bridge.save(self.state)
                self.assertNotIn(ACCOUNT["token"].encode(),statepath.read_bytes())
                self.assertEqual(bridge.load(),self.state)
                statepath.write_bytes(b"invalid")
                with self.assertRaises(RuntimeError):
                    bridge.load()


    def test_dispatch_failure_preserves_cursor_and_seen(self):
        self.relay.dispatch = Mock(side_effect=OSError())
        with self.assertRaises(OSError):
            self.run_batch(message(5))
        self.assertFalse(self.state.get("seen"))
        self.assertNotIn("cursor", self.state)

    def test_cursor_write_failure_not_committed_in_memory(self):
        self.persist.side_effect = OSError()
        with self.assertRaises(OSError):
            self.run_batch()
        self.assertNotIn("cursor", self.state)

if __name__ == "__main__":
    unittest.main()
