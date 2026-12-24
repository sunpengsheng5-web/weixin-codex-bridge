"""Single-owner Chinese enterprise chat adapters. SDKs are optional at import time."""
import asyncio
import json
import logging
import threading
import time
from urllib.parse import parse_qs, quote_plus, urlsplit

import requests


def _post(url, body, headers=None):
    response = requests.post(url, json=body, headers=headers, timeout=(5, 10),
                             allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("http_error")
    return response.json()


class _Bot:
    def __init__(self, config):
        self._app, self._secret, self._owner = (
            config.get(k, "").strip() for k in ("app_id", "app_secret", "owner_id"))
        if not all((self._app, self._secret, self._owner)):
            raise ValueError("invalid_config")
        self._lock = threading.Lock()
        self._seen = {}
        self._stop = threading.Event()
        self._since = int(time.time() * 1000)

    def _private_text(self, event):
        try:
            sender, mid, stamp, text = self._parse(event)
            stamp = int(stamp)
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            return
        now = int(time.time() * 1000)
        if (not isinstance(sender, str) or not sender.strip() or not isinstance(mid, str) or not mid.strip()
                or not isinstance(text, str) or not text.strip()
                or not max(self._since, now - 120_000) <= stamp <= now + 30_000):
            return
        return sender, mid, stamp, text.strip()

    def _accept(self, event, receive):
        message = self._private_text(event)
        if not message or message[0] != self._owner:
            return
        sender, mid, stamp, text = message
        now = int(time.time() * 1000)
        self._seen = {k: v for k, v in self._seen.items() if v >= now - 120_000}
        if mid not in self._seen and receive(sender, mid, text) is not False:
            self._seen[mid] = stamp

    def send(self, text):
        with self._lock:
            try:
                if not self._stop.is_set() and isinstance(text, str) and text.strip() and self._send(text):
                    return
            except Exception:
                pass
            raise RuntimeError("send_failed")

    def run(self, stop, receive, status):
        self._stop = stop
        self._since = int(time.time() * 1000)
        try:
            while not stop.is_set():
                status("connecting")
                try:
                    asyncio.run(self._listen(stop, receive, status))
                except Exception:
                    if not stop.is_set():
                        status("error")
                        stop.wait(10)
        finally:
            status("offline")

    async def _listen(self, stop, receive, status):
        def deliver(event):
            if not stop.is_set():
                self._accept(event, receive)
        await self._events(stop, deliver, status)

    async def _events(self, stop, deliver, status):
        import websockets

        # Both SDKs' default entry points run forever. Own this thread's loop,
        # use bounded HTTP requests and delegate framing/ACKs to the pinned SDKs.
        url, bind = self._connection(deliver)
        if stop.is_set():
            return
        if urlsplit(url).scheme != "wss":
            raise RuntimeError("invalid_endpoint")
        async with websockets.connect(url, open_timeout=8, close_timeout=2,
                                      proxy=None, logger=logging.Logger("bridge.ws", 60)) as ws:
            handle = bind(ws)
            status("online")
            while not stop.is_set():
                try:
                    frame = await asyncio.wait_for(ws.recv(), timeout=0.5)
                except TimeoutError:
                    continue
                await handle(frame)


class DingTalk(_Bot):
    _base = "https://api.dingtalk.com/v1.0"

    def _parse(self, e):
        if (e["conversationType"] != "1" or e["msgtype"] != "text"
                or e.get("robotCode", self._app) != self._app
                or (e.get("senderId") and e["senderId"] == e.get("chatbotUserId"))):
            return None
        return e["senderStaffId"], e["msgId"], e["createAt"], e["text"]["content"]

    def _connection(self, deliver):
        import dingtalk_stream as sdk

        class Handler(sdk.CallbackHandler):
            async def process(self, message):
                try:
                    deliver(message.data)
                except Exception:
                    return 500, "retry"
                return sdk.AckMessage.STATUS_OK, "OK"

        client = sdk.DingTalkStreamClient(sdk.Credential(self._app, self._secret),
                                          logger=logging.Logger("bridge.dt", 60))
        topic = sdk.ChatbotMessage.TOPIC
        client.register_callback_handler(topic, Handler())
        client.pre_start()
        data = _post(self._base + "/gateway/connections/open", {
            "clientId": self._app, "clientSecret": self._secret,
            "subscriptions": [{"type": "CALLBACK", "topic": topic}],
            "ua": "weixin-codex-bridge/1.0",
        })

        def bind(ws):
            client.websocket = ws

            async def handle(raw):
                if await client.route_message(json.loads(raw)) == client.TAG_DISCONNECT:
                    await ws.close()
            return handle

        return data["endpoint"] + "?ticket=" + quote_plus(data["ticket"]), bind

    def _send(self, text):
        token = _post(self._base + "/oauth2/accessToken", {
            "appKey": self._app, "appSecret": self._secret})["accessToken"]
        if self._stop.is_set():
            return False
        result = _post(self._base + "/robot/oToMessages/batchSend", {
            "robotCode": self._app, "userIds": [self._owner], "msgKey": "sampleText",
            "msgParam": json.dumps({"content": text}, ensure_ascii=False),
        }, {"x-acs-dingtalk-access-token": token})
        return (result.get("processQueryKey") and not result.get("invalidStaffIdList")
                and not result.get("flowControlledStaffIdList"))


class Feishu(_Bot):
    _base = "https://open.feishu.cn"

    def _parse(self, e):
        sender, msg = e.sender, e.message
        if sender.sender_type != "user" or msg.chat_type != "p2p" or msg.message_type != "text":
            return None
        return (sender.sender_id.open_id, msg.message_id, msg.create_time,
                json.loads(msg.content)["text"])

    def _connection(self, deliver):
        import lark_oapi as sdk

        def handler(data):
            if data.header.app_id == self._app:
                deliver(data.event)

        events = (sdk.EventDispatcherHandler.builder("", "", sdk.LogLevel.CRITICAL)
                  .register_p2_im_message_receive_v1(handler).build())
        client = sdk.ws.Client(self._app, self._secret, event_handler=events,
                               log_level=sdk.LogLevel.CRITICAL, auto_reconnect=False)
        response = _post(self._base + "/callback/ws/endpoint", {
            "AppID": self._app, "AppSecret": self._secret}, {"locale": "zh"})
        if response.get("code") != 0:
            raise RuntimeError("endpoint_error")
        data = response["data"]
        query = parse_qs(urlsplit(data["URL"]).query)

        def bind(ws):
            client._conn = ws
            client._service_id = query["service_id"][0]
            client._conn_id = query["device_id"][0]
            client._ping_interval = (data.get("ClientConfig") or {}).get("PingInterval") or 120
            asyncio.create_task(client._ping_loop())
            return client._handle_message

        return data["URL"], bind

    def _send(self, text):
        token = _post(self._base + "/open-apis/auth/v3/tenant_access_token/internal", {
            "app_id": self._app, "app_secret": self._secret})["tenant_access_token"]
        if self._stop.is_set():
            return False
        result = _post(self._base + "/open-apis/im/v1/messages?receive_id_type=open_id", {
            "receive_id": self._owner, "msg_type": "text",
            "content": json.dumps({"text": text}, ensure_ascii=False),
        }, {"Authorization": "Bearer " + token})
        return result.get("code") == 0 and result["data"]["message_id"]


PROVIDERS = {"dingtalk": DingTalk, "feishu": Feishu}
