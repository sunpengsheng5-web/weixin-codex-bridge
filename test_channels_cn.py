"""Offline tests. No account, API or live websocket is used."""
from importlib.util import find_spec
import json
import threading
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from channels_cn import DingTalk, Feishu

CFG = dict(app_id="app", app_secret="secret", owner_id="owner")
DT = dict(conversationType="1", msgtype="text", senderStaffId="owner", msgId="id",
          text={"content": " hello "}, senderId="person", chatbotUserId="bot")
FS = dict(sender={"sender_id": {"open_id": "owner"}, "sender_type": "user"},
          message=dict(message_id="id", message_type="text", chat_type="p2p",
                       content='{"text":"hello"}'))


class ChannelTests(unittest.TestCase):
    def test_inbound(self):
        for kind in (DingTalk, Feishu):
            bot = kind(CFG)
            recv = Mock()
            now = bot._since
            if kind == DingTalk:
                events = [dict(DT, createAt=now) | change for change in (
                    {"conversationType": "2"}, {"msgtype": "file"}, {"senderId": "bot"},
                    {"senderStaffId": "someone"}, {"robotCode": "wrong"}, {"text": {}},
                    {"createAt": now - 1}, {"createAt": now + 90000}, {}, {})]
            else:
                events = []
                for change in ({"chat_type": "group"}, {"message_type": "file"},
                               {"content": "bad"}, {"create_time": now - 1},
                               {"sender_type": "app"}, {"sender_id": {"open_id": "other"}}, {}, {}):
                    event = dict(sender=FS["sender"] | change,
                                 message=dict(FS["message"], create_time=str(now)) | change)
                    events.append(json.loads(json.dumps(event),
                                             object_hook=lambda o: SimpleNamespace(**o)))
            for event in events[:-2]:
                bot._accept(event, recv)
            recv.assert_not_called()
            for event in events[-2:]:
                bot._accept(event, recv)
            recv.assert_called_once_with("owner", "id", "hello")

    @patch("channels_cn.requests.post")
    def test_send(self, post):
        for kind, ok, fail in (
            (DingTalk, {"processQueryKey": "q"}, {"processQueryKey": "q",
                                                  "invalidStaffIdList": ["owner"]}),
            (Feishu, {"code": 0, "data": {"message_id": "id"}}, {"code": 123}),
        ):
            bot = kind(CFG)
            post.return_value.status_code = 200
            token = {"accessToken": "token", "tenant_access_token": "token"}
            post.return_value.json.side_effect = [token, ok, token, fail, ValueError("secret")]
            bot.send("中文")
            body = post.call_args.kwargs["json"]
            if kind == DingTalk:
                self.assertEqual(body["userIds"], ["owner"])
                self.assertEqual(json.loads(body["msgParam"]), {"content": "中文"})
            else:
                self.assertEqual(body["receive_id"], "owner")
                self.assertEqual(json.loads(body["content"]), {"text": "中文"})
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, "^send_failed$"):
                    bot.send("text")

    def test_error_and_stop(self):
        stop, states = threading.Event(), []
        def status(state):
            states.append(state)
            if state == "error":
                stop.set()
        bot = DingTalk(CFG)
        with patch.object(bot, "_listen", AsyncMock(side_effect=ValueError("secret"))):
            bot.run(stop, Mock(), status)
        self.assertEqual(states, ["connecting", "error", "offline"])

    @unittest.skipUnless(find_spec("dingtalk_stream") and find_spec("lark_oapi"), "optional SDKs")
    def test_wire_protocols(self):
        from lark_oapi.ws.client import Frame, FrameType

        for kind in (DingTalk, Feishu):
            bot = kind(CFG)
            stop, states, recv = threading.Event(), [], Mock()
            ws = AsyncMock()
            async def read():
                if ws.recv.await_count > 1:
                    raise AssertionError('missing ACK')
                if kind == DingTalk:
                    return json.dumps(dict(type="CALLBACK",
                        headers=dict(messageId="req", topic="/v1.0/im/bot/messages/get"),
                        data=json.dumps(dict(DT, createAt=bot._since))))
                event = dict(FS, message=dict(FS["message"], create_time=str(bot._since)))
                payload = dict(schema="2.0", header=dict(
                    app_id="app", event_type="im.message.receive_v1", event_id="e"), event=event)
                frame = Frame(SeqID=1, LogID=2, service=3, method=FrameType.DATA.value,
                              payload=json.dumps(payload).encode())
                for key, value in dict(type="event", message_id="req", sum="1", seq="0",
                                       trace_id="trace").items():
                    h = frame.headers.add()
                    h.key, h.value = key, value
                return frame.SerializeToString()
            ws.recv.side_effect = read
            acks = []
            async def write(raw):
                if kind == DingTalk:
                    ack = json.loads(raw)
                else:
                    frame = Frame()
                    frame.ParseFromString(raw)
                    if frame.method != FrameType.DATA.value:
                        return
                    ack = json.loads(frame.payload)
                acks.append(ack["code"])
                stop.set()
            ws.send.side_effect = write
            endpoint = dict(endpoint="wss://example.invalid", ticket="test", code=0,
                            data={"URL": "wss://example.invalid/?service_id=3&device_id=4"})
            def status(state):
                states.append(state)
                if state == "error":
                    stop.set()
            with patch("channels_cn._post", return_value=endpoint), patch("websockets.connect") as connect:
                connect.return_value.__aenter__.return_value = ws
                bot.run(stop, recv, status)
            self.assertEqual(states, ["connecting", "online", "offline"])
            self.assertEqual(acks, [200])
            recv.assert_called_once_with("owner", "id", "hello")
