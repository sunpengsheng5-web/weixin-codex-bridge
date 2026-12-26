"""Owner-only relay, protected account state and message deduplication."""
import ctypes as ct
from ctypes import wintypes as wt
import hashlib
import json
import os
import tempfile
from pathlib import Path
import time

from health import MAX_TIMEOUTS, fresh

HOME = Path(os.environ["LOCALAPPDATA"]) / "WeixinCodexChat"
ACCOUNT = HOME / "wechat.dat"
STATUS = HOME / "status.json"


class Blob(ct.Structure):
    _fields_ = [("size", wt.DWORD), ("data", ct.POINTER(ct.c_ubyte))]


def dpapi(raw: bytes, decrypt=False) -> bytes:
    """Protect with current-user Windows DPAPI, no UI or machine-wide scope."""
    source = Blob(len(raw), (ct.c_ubyte * len(raw)).from_buffer_copy(raw))
    result = Blob()
    fn = ct.windll.crypt32.CryptUnprotectData if decrypt else ct.windll.crypt32.CryptProtectData
    fn.argtypes = [ct.POINTER(Blob), ct.c_void_p, ct.c_void_p, ct.c_void_p,
                   ct.c_void_p, wt.DWORD, ct.POINTER(Blob)]
    fn.restype = wt.BOOL
    if not fn(ct.byref(source), None, None, None, None, 1, ct.byref(result)):
        raise RuntimeError("无法使用当前 Windows 账户保护登录信息")
    free = ct.windll.kernel32.LocalFree
    free.argtypes = [ct.c_void_p]
    free.restype = ct.c_void_p
    try:
        return ct.string_at(result.data, result.size)
    finally:
        ct.memset(result.data, 0, result.size)
        free(result.data)


def atomic(path, raw):
    path.parent.mkdir(exist_ok=True, parents=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name+".",suffix=".tmp",dir=path.parent)
    try:
        with os.fdopen(fd,"wb") as file:
            file.write(raw)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def save(state):
    atomic(ACCOUNT, dpapi(json.dumps(state, ensure_ascii=False).encode("utf-8")))


def load():
    if not ACCOUNT.exists():
        return None
    state = json.loads(dpapi(ACCOUNT.read_bytes(), True))
    if not valid(state.get("account")):
        raise RuntimeError("当前登录信息不可用")
    return state


def valid(account):
    return isinstance(account, dict) and all(
        isinstance(account.get(k), str) and account[k].strip()
        for k in ("owner", "token", "bot_id", "base_url"))


def extract(message, account, since_ms, attachments=None):
    if not isinstance(message, dict) or not valid(account):
        return None
    if message.get("message_type") != 1 or message.get("from_user_id") != account["owner"]:
        return None
    if any(message.get(key) for key in ("group_id", "room_id", "chatroom_id", "delete_time_ms")):
        return None
    if message.get("message_state") == 1:
        return None
    context = message.get("context_token")
    if not isinstance(context, str) or not context.strip():
        return None
    try:
        stamp = int(message.get("create_time_ms", 0))
    except (TypeError, ValueError, OverflowError):
        return None
    if stamp and stamp < since_ms:
        return None
    items = message.get("item_list")
    if not isinstance(items, list) or not items:
        return None
    texts = []
    for item in items:
        if not isinstance(item, dict):
            return None
        if attachments is not None and item.get("type") in (2, 4):
            attachments.append(item)
            continue
        if item.get("type") != 1:
            return None
        data = item.get("text_item")
        if not isinstance(data, dict) or not isinstance(data.get("text"), str):
            return None
        texts.append(data["text"].strip())
    text = "\n".join(texts).strip()
    if not text and not attachments:
        return None
    uid = message.get("message_id") or message.get("client_id")
    if not uid or str(uid) == "0":
        uid = json.dumps([stamp, message.get("seq"), context, text], ensure_ascii=False)
    key = hashlib.sha256(str(uid).encode()).hexdigest()
    return key, context, text


def chunks(text, limit=1850):
    # Keep each text below 2,000 UTF-16 units, including non-BMP characters.
    part, size = [], 0
    for ch in text:
        width = 2 if ord(ch) > 65535 else 1
        if size + width > limit:
            yield "".join(part)
            part, size = [], 0
        part.append(ch)
        size += width
    if part:
        yield "".join(part)


class Relay:
    def __init__(self, client, chat, state, stop, status, persist=save, dispatch=None):
        self.client, self.chat, self.state = client, chat, state
        self.stop, self.status, self.persist = stop, status, persist
        self.since = int(time.time() * 1000) - 30_000
        self.resuming = None
        self.timeouts = 0
        self.last_valid = 0
        self.reconnecting = False
        self.count = 0
        self.dispatch = dispatch
        self.tasks = (chat or getattr(dispatch, "__self__", None)) if dispatch else None

    def poll(self):
        from ilink import Expired
        tasks = self.tasks
        if tasks and tasks.stopped():
            return
        try:
            self._poll()
        except (OSError, RuntimeError) as exc:
            if tasks:
                tasks.connection(False, expired=isinstance(exc, Expired))
            self.reconnecting = True
            raise
        if not tasks or self.stop.is_set():
            return
        if getattr(self.client,"poll_valid",True):
            self.timeouts = 0
            self.last_valid = time.time()
            self.reconnecting = False
            tasks.connection(True)
        else:
            self.timeouts += 1
            if self.timeouts >= MAX_TIMEOUTS or (self.last_valid and not fresh(self.last_valid)):
                tasks.connection(False)
                if not self.reconnecting:
                    self.status("stale")
                self.reconnecting = True

    def _poll(self):
        state = self.state
        if self.resuming is None:
            self.resuming = bool(state.get("cursor"))
        cursor, messages = self.client.updates(state.get("cursor", ""), self.stop)
        if self.stop.is_set():
            return
        if self.reconnecting and state.get("cursor"):
            self.resuming = True
            self.since = int(time.time()*1000)-30_000
        for message in messages:
            if self.stop.is_set():
                return
            attachments = [] if self.dispatch is not None else None
            recover = self.resuming and self.tasks and hasattr(self.tasks, "defer_message")
            match = extract(message, state["account"], 0 if recover else self.since, attachments)
            if not match:
                continue
            key, context, text = match
            seen = state.get("seen", [])
            if key in seen:
                continue
            # The durable queue must own the message before advancing receipt.
            if self.dispatch is not None:
                stamp = int(message.get("create_time_ms", 0))
                if stamp and stamp < state.get("paired_ms",0):
                    continue
                now = int(time.time()*1000)
                if stamp < max(self.since, now-900_000) or stamp > now+30_000:
                    if not recover:
                        continue
                    self.tasks.defer_message(key, text, context, attachments)
                else:
                    self.dispatch(text, context, attachments, key=key)
            updated = dict(state, seen=(seen + [key])[-256:])
            self.persist(updated)
            state.update(updated)
            if self.dispatch is not None:
                continue
            self.status("thinking")
            is_answer = False
            if text in ("/new", "新对话", "清空上下文"):
                self.chat.clear()
                reply = "已清空本次对话的上下文。"
            elif len(text) > 8192:
                reply = "这条消息太长了，请分段发送，每条不超过 8,192 字。"
            else:
                try:
                    reply = self.chat.ask(text)
                    if not reply or not reply.strip():
                        raise RuntimeError("empty")
                    is_answer = True
                except RuntimeError:
                    if self.stop.is_set():
                        return
                    self.status("model_error")
                    reply = "本机 Codex 暂时没有返回结果，请稍后重新发送。"
            if len(reply) > 7000:
                reply = reply[:6950] + "\n（回复过长，发送“继续”可接着聊。）"
            for part in chunks(reply):
                if self.stop.is_set():
                    return
                self.client.send(state["account"]["owner"], context, part)
            if is_answer:
                self.count += 1
                self.status("replied")
            elif not self.stop.is_set():
                self.status("waiting")
        if cursor and cursor != state.get("cursor"):
            updated = dict(state, cursor=cursor)
            self.persist(updated)
            state.update(updated)
