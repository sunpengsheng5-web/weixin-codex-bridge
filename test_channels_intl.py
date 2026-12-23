import json
import threading
import unittest
from unittest.mock import Mock, patch

import channels_intl as c


class Transports(unittest.TestCase):
    def setUp(self):
        self.stop = threading.Event()
        self.status = []
        self.events = []
        self.cfg = dict(owner_id="42", token="private")
        self.api = self.enterContext(patch.object(c, "_api"))
        self.socket = self.enterContext(patch.object(c, "_socket"))
        self.enterContext(patch.object(c.time, "time", return_value=100))
        self.enterContext(patch.object(c.time, "sleep"))

    def listen(self, adapter, frames):
        def incoming(ws, stop):
            yield from frames
            stop.set()
        with patch.object(c, "_frames", incoming):
            adapter.run(self.stop, self.got, self.state)
        self.assertEqual(self.status, ["connecting", "online", "offline"])
        self.assertEqual(self.events, [(adapter.owner, "101", "你好")])

        with self.assertRaises(RuntimeError):
            adapter.send("stale")
        self.stop.clear()

    def got(self, *args):
        self.events.append(args)

    def state(self, s):
        self.status.append(s)
        if s == "error":
            self.stop.set()

    def test_telegram(self):
        adapter = c.Telegram(self.cfg)
        msg = {"from": {"id": 42}, "chat": {"type": "private", "id": 42},
               "message_id": 101, "date": 101, "text": "你好"}
        def poll(method, **kwargs):
            if method == "getWebhookInfo":
                return {}
            if method == "getChat":
                return dict(id=42, type="private")
            if kwargs["offset"]:
                self.stop.set()
                return []
            edits = [{"chat": {"type": "group", "id": 42}}, {"date": 0},
                     {"from": {"id": 7}}, {"from": {"id": 42, "is_bot": True}},
                     {"document": {"id": 42}}, {}, {}]
            return [dict(update_id=i, message=msg | e) for i, e in enumerate(edits)]
        with patch.object(adapter, "_call", side_effect=poll):
            self.listen(adapter, [])
        self.assertEqual(adapter.offset, 7)
        self.api.return_value = dict(ok=True, result={})
        adapter.send("你好")
        self.assertEqual(self.api.call_args.args[1]["chat_id"], 42)

    def test_discord(self):
        adapter = c.Discord(self.cfg)
        self.api.return_value = dict(id="123", type=1, recipients=[dict(id="42")])
        msg = dict(id="101", author={"id": "42"}, type=0, timestamp="1970-01-01T00:01:41Z",
                   channel_id="123", content="你好")
        edits = [dict(channel_id="456"), dict(guild_id="456"), dict(author={"id": "7"}),
                 dict(timestamp="1970-01-01T00:00:01Z"), dict(attachments=[{}]),
                 dict(author={"id": "42", "bot": True}), {}, {}]
        self.listen(adapter, [dict(op=10, d={"heartbeat_interval": 45000}),
                              dict(op=0, t="READY", s=1), dict(op=1), dict(op=11)] +
                    [dict(op=0, t="MESSAGE_CREATE", s=i+2, d=msg | e)
                     for i, e in enumerate(edits)])
        self.assertEqual(json.loads(self.socket.return_value.send.call_args.args[0])["op"], 1)
        adapter.send("😀"*1001)
        self.assertEqual(self.api.call_count, 3)
        self.assertTrue(self.api.call_args.args[0].endswith("channels/123/messages"))

    def test_slack(self):
        adapter = c.Slack(dict(owner_id="U42", token="xoxb-a", app_token="xapp-b"))
        self.api.side_effect = [dict(ok=True, channel=dict(id="D42")),
                                dict(ok=True, url="wss://example.org"), dict(ok=True)]
        msg = dict(type="message", user="U42", channel_type="im", channel="D42",
                   ts="101", text="你好")
        edits = [dict(channel_type="mpim"), dict(user="U7"), dict(ts="99"), dict(files=[{}]),
                 dict(bot_id="B"), dict(channel="D7"), dict(subtype="message_changed"), {}, {}]
        self.listen(adapter, [dict(type="hello")] +
                    [dict(type="events_api", envelope_id=str(i), payload=dict(event=msg | e))
                     for i, e in enumerate(edits)])
        self.assertEqual(self.socket.return_value.send.call_count, len(edits))
        adapter.send("你好")
        self.assertEqual(self.api.call_args.args[1]["channel"], "D42")
        self.assertEqual(self.api.call_args.args[2], "Bearer xoxb-a")

    def test_retry_and_errors(self):
        self.api.side_effect = [ValueError("private"), dict(ok=True, result={"url":"webhook"})]
        stop = Mock()
        stop.is_set.return_value = False
        stop.wait.side_effect = [None, None]
        def status(s):
            self.status.append(s)
            if self.status.count("error") == 2:
                stop.is_set.return_value = True
        adapter = c.Telegram(self.cfg)
        adapter.run(stop, self.got, status)
        self.assertEqual(self.status, ["connecting", "error"] * 2 + ["offline"])
        self.api.side_effect = ValueError("private")
        with self.assertRaisesRegex(RuntimeError, "^Private message failed$"):
            adapter.send("text")
        with self.assertRaises(ValueError):
            c.Slack(dict(owner_id="U42,U7", token="xoxb-a", app_token="xapp-b"))
        with self.assertRaises(ValueError):
            c.Telegram(dict(owner_id="-42", token="a"))

    def test_backpressure_does_not_advance_telegram_cursor_or_deduplicate(self):
        bot=c.Telegram(self.cfg)
        bot.since=100
        message={"from":{"id":42},"chat":{"type":"private","id":42},
                 "message_id":101,"date":101,"text":"hello"}
        updates=[dict(update_id=55,message=message)]
        with patch.object(bot,"_call",side_effect=[{},message["chat"],updates]):
            with self.assertRaises(RuntimeError):
                bot._listen(self.stop,Mock(side_effect=RuntimeError),Mock())
        self.assertEqual(bot.offset,0)
        self.assertFalse(bot.seen)
        bot._deliver(self.got,42,101,"hello",101)
        self.assertEqual(self.events,[("42","101","hello")])

    def test_telegram_validation_needs_private_owner_and_successful_poll(self):
        for responses in ([{},dict(type="private",id=23)],
                          [{},dict(type="private",id=42),RuntimeError()]):
            bot=c.Telegram(self.cfg)
            online=Mock()
            with patch.object(bot,"_call",side_effect=responses):
                with self.assertRaises(RuntimeError):
                    bot._listen(self.stop,self.got,online)
            online.assert_not_called()
