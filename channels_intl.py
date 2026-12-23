"""Owner-only private text transports. No persistence or logging of tokens."""
from collections import deque
from contextlib import closing
from datetime import datetime
import json
import logging
import random
import re
import threading
import time

import requests


class _HideBotURL(logging.Filter):
    def filter(self, record):
        # Telegram credentials are embedded in the HTTP path, including on errors.
        return "api.telegram.org" not in record.getMessage() and "/bot" not in record.getMessage()


logging.getLogger("urllib3.connectionpool").addFilter(_HideBotURL())


def _api(url, data, auth=None, timeout=15):
    headers = {"Authorization": auth} if auth else {}
    response = requests.post(url, json=data, headers=headers, timeout=(8, timeout),
                             allow_redirects=False)
    if response.status_code != 200:
        raise RuntimeError("API request failed")
    return response.json()


def _socket(url):
    import websocket
    if websocket.isEnabledForTrace():
        raise RuntimeError('Unsafe socket logging')
    ws = websocket.create_connection(url, timeout=10, redirect_limit=0)
    if ws.getstatus() != 101:
        ws.close()
        raise ConnectionError
    ws.settimeout(1)
    return ws


def _frames(ws, stop):
    import websocket
    while not stop.is_set():
        try:
            op, data = ws.recv_data(control_frame=True)
        except websocket.WebSocketTimeoutException:
            yield None
            continue
        if op == websocket.ABNF.OPCODE_CLOSE:
            raise ConnectionError
        yield json.loads(data) if op == websocket.ABNF.OPCODE_TEXT else {}


def _chunks(text, limit):
    # Count UTF-16 units conservatively and never split an emoji surrogate pair.
    begin = units = 0
    for i, char in enumerate(text):
        size = 2 if ord(char) > 65535 else 1
        if units + size > limit:
            yield text[begin:i]
            begin, units = i, 0
        units += size
    yield text[begin:]


class _Channel:
    owner_pattern = r"[1-9][0-9]{0,19}"
    limit = 4000

    def __init__(self, config):
        self.owner = config.get("owner_id", "").strip()
        self.token = config.get("token", "").strip()
        if not self.token or not re.fullmatch(self.owner_pattern, self.owner):
            raise ValueError("Invalid channel configuration")
        self.lock = threading.Lock()
        self.seen = deque(maxlen=2048)
        self.dm = None
        self.stop = threading.Event()

    def run(self, stop, receive, status):
        self.stop = stop
        self.since = time.time()
        delay = 2

        def online():
            nonlocal delay
            delay = 2
            status("online")

        try:
            while not stop.is_set():
                status("connecting")
                try:
                    self._listen(stop, receive, online)
                except Exception:
                    if not stop.is_set():
                        status("error")
                        stop.wait(delay)
                        delay = min(delay * 2, 60)
        finally:
            status("offline")

    def _deliver(self, receive, sender, mid, text, timestamp):
        if (str(sender) != self.owner or not mid or not isinstance(text, str)
                or not text.strip() or not max(int(self.since), time.time() - 120) <= timestamp <= time.time() + 30
                or str(mid) in self.seen):
            return
        if receive(self.owner, str(mid), text) is not False:
            self.seen.append(str(mid))

    def _check_active(self):
        if self.stop.is_set():
            raise RuntimeError

    def send(self, text):
        try:
            with self.lock:
                if not text.strip():
                    raise ValueError
                for index, part in enumerate(_chunks(text, self.limit)):
                    if index:
                        time.sleep(1.1)
                    self._check_active()
                    if part.strip():
                        self._send(part)
        except Exception:
            raise RuntimeError("Private message failed") from None


class Telegram(_Channel):
    offset = 0

    def _call(self, method, **data):
        result = _api(f"https://api.telegram.org/bot{self.token}/{method}", data,
                      timeout=30)
        if not result.get("ok"):
            raise RuntimeError
        return result["result"]

    def _listen(self, stop, receive, online):
        if self._call("getWebhookInfo").get("url"):
            raise RuntimeError
        owner = self._call("getChat", chat_id=int(self.owner))
        if owner.get("type") != "private" or str(owner.get("id")) != self.owner:
            raise RuntimeError
        ready = False
        while not stop.is_set():
            updates = self._call("getUpdates", offset=self.offset, timeout=20 if ready else 0,
                                 allowed_updates=["message"])
            if not ready:
                ready = True
                online()
            for update in updates:
                if stop.is_set():
                    return
                msg = update.get("message", {})
                chat, user = msg.get("chat", {}), msg.get("from", {})
                if (chat.get("type") == "private" and str(chat.get("id")) == self.owner
                        and not user.get("is_bot") and not msg.get("via_bot")
                        and not msg.get("forward_origin") and not msg.get("business_connection_id")
                        and not any(msg.get(k) for k in ("photo", "video", "audio", "document",
                                                        "animation", "voice", "sticker", "video_note"))):
                    self._deliver(receive, user.get("id"), msg.get("message_id"),
                                  msg.get("text"), msg.get("date", 0))
                self.offset = update["update_id"] + 1

    def _send(self, text):
        self._call("sendMessage", chat_id=int(self.owner), text=text,
                   link_preview_options={"is_disabled": True})


class Discord(_Channel):
    limit = 2000

    def _call(self, path, **data):
        return _api("https://discord.com/api/v10/" + path, data, "Bot " + self.token)

    def _channel(self):
        if not self.dm:
            channel = self._call("users/@me/channels", recipient_id=self.owner)
            if (channel["type"] != 1 or [u["id"] for u in channel["recipients"]] != [self.owner]
                    or not re.fullmatch(self.owner_pattern, channel["id"])):
                raise RuntimeError
            self.dm = channel["id"]
        return self.dm

    def _send(self, text):
        self._call(f"channels/{self._channel()}/messages", content=text,
                   allowed_mentions={"parse": []}, flags=4)

    def _listen(self, stop, receive, online):
        with self.lock:
            self._channel()
        with closing(_socket("wss://gateway.discord.gg/?v=10&encoding=json")) as ws:
            seq = interval = None
            ready_by = due = time.monotonic() + 15
            waiting = ready = False
            for frame in _frames(ws, stop):
                now = time.monotonic()
                if not ready and now > ready_by:
                    raise ConnectionError
                op = (frame or {}).get("op")
                data = (frame or {}).get("d")
                if op == 10:
                    interval = data["heartbeat_interval"] / 1000
                    due = now + random.random() * interval
                    ws.send(json.dumps({"op": 2, "d": {
                        "token": self.token, "intents": 1 << 12,
                        "properties": {"os": "windows", "browser": "codex", "device": "codex"}
                    }}))
                elif op == 11:
                    waiting = False
                elif op in (7, 9):
                    raise ConnectionError
                elif op == 0:
                    seq = frame["s"]
                    if frame["t"] == "READY":
                        ready = True
                        online()
                    elif ready and frame["t"] == "MESSAGE_CREATE":
                        self._message(data, receive)
                if op == 1 or now >= due:
                    if not interval or (waiting and now >= due):
                        raise ConnectionError
                    ws.send(json.dumps({"op": 1, "d": seq}))
                    waiting, due = True, now + interval

    def _message(self, msg, receive):
        user = msg.get("author", {})
        if (msg.get("guild_id") or msg.get("channel_id") != self.dm or user.get("bot")
                or msg.get("type") not in (0, 19) or msg.get("webhook_id")
                or msg.get("attachments") or msg.get("sticker_items") or msg.get("poll")
                or msg.get("message_snapshots")):
            return
        self._deliver(receive, user.get("id"), msg.get("id"), msg.get("content"),
                      datetime.fromisoformat(msg["timestamp"]).timestamp())


class Slack(_Channel):
    owner_pattern = r"[UW][A-Z0-9]+"

    def __init__(self, config):
        super().__init__(config)
        self.app_token = config.get("app_token", "").strip()
        if not self.app_token.startswith("xapp-") or not self.token.startswith("xoxb-"):
            raise ValueError("Invalid Slack credentials")

    def _call(self, method, **data):
        token = self.app_token if method == "apps.connections.open" else self.token
        result = _api("https://slack.com/api/" + method, data, "Bearer " + token)
        if not result.get("ok"):
            raise RuntimeError
        return result

    def _channel(self):
        if not self.dm:
            dm = self._call("conversations.open", users=self.owner)["channel"]["id"]
            if not re.fullmatch(r"D[A-Z0-9]+", dm):
                raise RuntimeError
            self.dm = dm
        return self.dm

    def _send(self, text):
        self._call("chat.postMessage", channel=self._channel(), text=text,
                   mrkdwn=False, unfurl_links=False, unfurl_media=False)

    def _listen(self, stop, receive, online):
        with self.lock:
            self._channel()
        url = self._call("apps.connections.open")["url"]
        if not url.startswith("wss://"):
            raise RuntimeError
        with closing(_socket(url)) as ws:
            ready = False
            started = last = ping = time.monotonic()
            for frame in _frames(ws, stop):
                now = time.monotonic()
                if now - last > 60 or (not ready and now - started > 15):
                    raise ConnectionError
                if now - ping > 25:
                    ws.ping()
                    ping = now
                if frame is None:
                    continue
                last = now
                kind = frame.get("type")
                if kind == "disconnect":
                    raise ConnectionError
                if kind == "hello":
                    ready = True
                    online()
                if frame.get("envelope_id"):
                    if ready and kind == "events_api":
                        self._message(frame["payload"].get("event", {}), receive)
                    ws.send(json.dumps({"envelope_id": frame["envelope_id"]}))

    def _message(self, msg, receive):
        if (msg.get("type") != "message" or msg.get("channel_type") != "im"
                or msg.get("channel") != self.dm or msg.get("subtype") or msg.get("bot_id")
                or msg.get("files") or msg.get("attachments") or msg.get("edited")):
            return
        self._deliver(receive, msg.get("user"), msg.get("ts"), msg.get("text"),
                      float(msg.get("ts", 0)))


PROVIDERS = {"telegram": Telegram, "discord": Discord, "slack": Slack}
