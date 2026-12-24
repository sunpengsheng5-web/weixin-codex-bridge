"""In-memory bot registration. No browser cookies, account passwords or public callback."""
import asyncio
import queue
import secrets
import threading
import time
from urllib.parse import urlsplit

import requests

from channels_cn import PROVIDERS


class Abort(Exception):
    """Fixed UI message only. Provider responses can contain credentials."""


def _field(data, key):
    value = data.get(key)
    if (not isinstance(value, str) or not value or len(value) > 2048
            or any(c.isspace() for c in value)):
        raise Abort("平台未返回完整的授权信息")
    return value


def _seconds(value, default):
    return value if type(value) is int and value > 0 else default


class Registration:
    def __init__(self, kind):
        if kind not in ("feishu", "dingtalk"):
            raise ValueError("Unsupported channel")
        self.kind = kind
        self.stop = threading.Event()
        self.events = queue.SimpleQueue()

    def start(self, candidate=None):
        threading.Thread(target=self._run, args=(candidate,), daemon=True,
                         name="Registration-" + self.kind).start()

    def _emit(self, event, value=None):
        if not self.stop.is_set():
            self.events.put((event, value))

    def _run(self, candidate):
        try:
            config = candidate or self._register()
            if not config or self.stop.is_set():
                return
            if not config.get("owner_id"):
                self._emit("pairing", config)
                owner = self._pair(config)
                if not owner:
                    return
                config = dict(config, owner_id=owner)
            self._emit("confirm", config)
        except Abort as exc:
            self._emit("error", str(exc))
        except Exception:
            self._emit("error", "连接失败，请检查网络和机器人权限")

    def _request(self, action, **fields):
        if self.stop.is_set():
            raise Abort("已取消")
        if self.kind == "dingtalk":
            url = "https://oapi.dingtalk.com/app/registration/" + action
            body = {"json": fields}
        else:
            url = "https://accounts.feishu.cn/oauth/v1/app/registration"
            body = {"data": dict(action=action, **fields)}
        response = requests.post(url, **body, allow_redirects=False, timeout=(5, 10))
        pending = self.kind == "feishu" and action == "poll" and response.status_code == 400
        if response.status_code != 200 and not pending:
            raise Abort("平台暂时无法授权，请稍后重试")
        data = response.json()
        if not isinstance(data, dict) or (pending and not data.get("error")):
            raise Abort("平台返回的授权信息无效")
        if self.kind == "dingtalk" and data.get("errcode") != 0:
            raise Abort("钉钉未能授权，请检查组织权限")
        return data

    def _register(self):
        if self.kind == "dingtalk":
            init = self._request("init", source="DING_DWS_CLAW")
            data = self._request("begin", nonce=_field(init, "nonce"))
            hosts = {"open-dev.dingtalk.com", "open.dingtalk.com", "oapi.dingtalk.com"}
        else:
            init = self._request("init")
            if "client_secret" not in (init.get("supported_auth_methods") or ()):
                raise Abort("当前组织不支持扫码创建机器人")
            data = self._request("begin", archetype="PersonalAgent", auth_method="client_secret",
                                 request_user_info="open_id")
            hosts = {"open.feishu.cn", "accounts.feishu.cn"}
        link = _field(data, "verification_uri_complete")
        url = urlsplit(link)
        if url.scheme != "https" or url.netloc not in hosts or "\\" in link:
            raise Abort("无法确认二维码来源")
        device = _field(data, "device_code")
        interval = _seconds(data.get("interval"), 5)
        ttl = min(7200, _seconds(data.get("expires_in", data.get("expire_in")), 600))
        until = time.monotonic() + ttl
        self._emit("qr", (link, until))
        failures = 0
        while not self.stop.wait(max(0, min(interval, until - time.monotonic()))):
            if time.monotonic() >= until:
                break
            try:
                result = self._request("poll", device_code=device)
            except (requests.Timeout, requests.ConnectionError):
                failures += 1
                if failures >= 3:
                    raise Abort("网络中断，请刷新二维码") from None
                continue
            failures = 0
            if time.monotonic() >= until or self.stop.is_set():
                break
            state = result.get("status") if self.kind == "dingtalk" else result.get("error")
            if state in ("WAITING", "authorization_pending"):
                continue
            if state == "slow_down":
                interval += 5
                continue
            if state in ("EXPIRED", "expired_token"):
                break
            if state in ("FAIL", "access_denied"):
                raise Abort("授权已取消或未获批准")
            if state != ("SUCCESS" if self.kind == "dingtalk" else None):
                raise Abort("未能完成授权，请检查组织权限")
            config = dict(app_id=_field(result, "client_id"), app_secret=_field(result, "client_secret"))
            if self.kind == "feishu":
                info = result.get("user_info") or {}
                if info.get("tenant_brand") == "lark":
                    raise Abort("请使用中国大陆版飞书扫码")
                if info.get("open_id"):
                    config["owner_id"] = _field(info, "open_id")
            return config
        raise Abort("二维码已过期")

    def _pair(self, config):
        # A temporary socket has no task dispatcher and cannot send messages.
        client = PROVIDERS[self.kind](dict(config, owner_id="pending-pairing"))
        code = f"{secrets.randbelow(1_000_000):06d}"
        done = threading.Event()
        attempts = set()
        owner = None
        until = None

        def ready(state):
            nonlocal until
            if state == "online" and not self.stop.is_set():
                until = time.monotonic() + 180
                self._emit("code", (code, until))

        def check(event):
            nonlocal owner
            if done.is_set() or self.stop.is_set() or until is None or time.monotonic() >= until:
                return
            parsed = client._private_text(event)
            if not parsed:
                return
            sender, mid, _, text = parsed
            if mid in attempts or len(text) != 6 or not text.isascii() or not text.isdigit():
                return
            attempts.add(mid)
            if secrets.compare_digest(text, code):
                owner = sender
                done.set()
            elif len(attempts) >= 8:
                done.set()

        class SocketStop:
            def is_set(inner):
                return (self.stop.is_set() or done.is_set()
                        or (until is not None and time.monotonic() >= until))

        asyncio.run(client._events(SocketStop(), check, ready))
        if self.stop.is_set():
            return None
        if not owner:
            raise Abort("配对码已失效，请重新配对")
        return owner
