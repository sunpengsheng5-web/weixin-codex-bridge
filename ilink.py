"""iLink self-binding and owner-only replies. Never persist or log HTTP data.

Wire reference: https://github.com/Tencent/openclaw-weixin/blob/main/docs/protocol.md
"""
from __future__ import annotations

import base64
import re
import secrets
import threading
import time
from collections.abc import Callable

import requests


_BASE = "https://ilinkai.weixin.qq.com"
_VERSION = (2, 4, 10)  # Tencent wire format used by this client
_HEADERS = {
    "iLink-App-Id": "bot",
    "iLink-App-ClientVersion": str(int.from_bytes(bytes(_VERSION), "big")),
}
_INFO = {"channel_version": ".".join(map(str, _VERSION)), "bot_agent": "WeixinCodex/1.0"}


class Expired(RuntimeError):
    """The bot session is no longer valid."""


class QRExpired(RuntimeError):
    """The pending QR code has expired. No existing account should be erased."""


def _base(value: str) -> str:
    # Do not accept a path, userinfo, non-default port, or an HTTP redirect.
    if not isinstance(value, str) or not re.fullmatch(
        r"https://(?:[a-z0-9][a-z0-9-]{0,62}\.)+weixin\.qq\.com(?::443)?/?",
        value, flags=re.ASCII | re.IGNORECASE,
    ):
        raise RuntimeError("微信返回的服务地址不受信任，连接已停止。")
    return value.lower().rstrip("/")


def _required(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or not value.isprintable():
        raise RuntimeError("微信返回的登录信息不完整，请重新扫码。")
    return value.strip()


def _account(token, owner, base_url, bot_id) -> dict:
    if not owner:
        raise RuntimeError("微信未返回扫码用户身份，无法限定私聊联系人。请重新扫码。")
    return dict(token=_required(token), owner=_required(owner),
                base_url=_base(base_url), bot_id=_required(bot_id))


class ILink:
    def __init__(self):
        self._session = requests.Session()
        self._session.trust_env = False  # skip implicit netrc credentials and proxies
        self._account = None
        self.last_response = 0
        self._poll_seconds = 35
        self.ask_pin: Callable[[], str | None] | None = None

    def _call(self, base, method, *, data=None, query=None, token=None, timeout=15):
        """Only QR status uses GET. A held poll can normally end with a read timeout."""
        headers = _HEADERS.copy()
        if data is not None:
            uin = str(secrets.randbits(32)).encode("ascii")
            headers.update({
                "Content-Type": "application/json",
                "AuthorizationType": "ilink_bot_token",
                "X-WECHAT-UIN": base64.b64encode(uin).decode("ascii"),
            })
        if token:
            headers["Authorization"] = "Bearer " + token
            data = {**data, "base_info": _INFO}
        try:
            response = self._session.request(
                "POST" if data is not None else "GET", _base(base) + "/ilink/bot/" + method,
                params=query, json=data, headers=headers, timeout=(min(8, timeout) if method=="sendmessage" else 8, timeout),
                allow_redirects=False,
            )
            if not 200 <= response.status_code < 300:
                raise RuntimeError(f"微信服务请求失败（HTTP {response.status_code}）。")
            payload = response.json()
        except requests.ReadTimeout:
            if method in ("get_qrcode_status", "getupdates"):
                return None
            raise RuntimeError("微信请求超时，未自动重发。") from None
        except (requests.RequestException, ValueError, OSError, RecursionError):
            # Requests exceptions can contain the full URL, PIN or response body.
            raise RuntimeError("无法获取微信服务响应，请检查网络后重试。") from None
        if not isinstance(payload, dict):
            raise RuntimeError("微信服务返回的数据格式异常。")
        codes = (payload.get("ret", 0), payload.get("errcode", 0))
        if any(code in (-14, "-14") for code in codes):
            raise Expired("微信登录已失效，请重新扫码。")
        if any(type(code) not in (int,str) or code not in (0, "0") for code in codes):
            raise RuntimeError("微信服务未接受请求，请稍后重试。")
        return payload

    def qr(self) -> tuple[str, str]:
        payload = self._call(_BASE, "get_bot_qrcode", query={"bot_type": "3"},
                             data={"local_token_list": []})
        return _required(payload.get("qrcode")), _required(payload.get("qrcode_img_content"))

    def wait(self, qrcode: str, stop: threading.Event, status: Callable[[str], None]) -> dict:
        base = _BASE
        query = {"qrcode": _required(qrcode)}
        deadline = time.monotonic() + 480
        scanned = False
        while not stop.is_set():
            if time.monotonic() >= deadline:
                raise QRExpired("二维码已超时，请刷新后重新扫码。")
            result = self._call(base, "get_qrcode_status", query=query.copy(), timeout=35)
            if stop.is_set():
                break
            if result is None:
                continue
            state = result.get("status")
            if state == "confirmed":
                return _account(result.get("bot_token"), result.get("ilink_user_id"),
                                result.get("baseurl") or base, result.get("ilink_bot_id"))
            if state == "expired":
                raise QRExpired("二维码已过期，请刷新后重新扫码。")
            if state == "binded_redirect":
                raise RuntimeError("微信提示已绑定，但没有下发新的登录信息。请在微信检查绑定状态。")
            if state == "verify_code_blocked":
                raise RuntimeError("验证次数过多，请稍后再扫码。")
            if isinstance(state, str) and "need_verifycode" in state:
                if self.ask_pin is None:
                    raise RuntimeError("本次登录需要在电脑上输入微信显示的数字。")
                status("请在本机输入手机微信显示的数字。")
                pin = self.ask_pin()
                if pin is None or stop.is_set():
                    break
                if not isinstance(pin, str) or not re.fullmatch("[0-9]{1,16}", pin):
                    raise RuntimeError("请输入手机微信显示的数字。")
                query["verify_code"] = pin
                continue
            if state == "scaned_but_redirect":
                base = _base("https://" + _required(result.get("redirect_host")))
                continue
            if state == "scaned":
                query.pop("verify_code", None)
                if not scanned:
                    status("已扫码，请在手机微信上确认。")
                    scanned = True
            elif state != "wait":
                raise RuntimeError("微信未确认本次登录，请重新扫码。")
            stop.wait(1)
        raise RuntimeError("已取消扫码。")

    def connect(self, account: dict) -> None:
        self._account = None
        if not isinstance(account, dict):
            raise RuntimeError("本机登录信息无效，请重新扫码。")
        self.poll_valid = False
        self.last_response = 0
        self._account = _account(account.get("token"), account.get("owner"),
                                 account.get("base_url"), account.get("bot_id"))
        self._poll_seconds = 35

    def _connected(self) -> dict:
        if not self._account:
            raise RuntimeError("请先扫码连接微信。")
        return self._account

    def updates(self, cursor: str, stop: threading.Event) -> tuple[str, list[dict]]:
        self.poll_valid = False
        if stop.is_set():
            return cursor, []
        account = self._connected()
        result = self._call(account["base_url"], "getupdates", token=account["token"],
                            data={"get_updates_buf": cursor}, timeout=self._poll_seconds)
        if result is None or stop.is_set():
            return cursor, []
        suggested = result.get("longpolling_timeout_ms")
        if type(suggested) is int and suggested > 0:
            self._poll_seconds = min(60, max(5, suggested / 1000))
        new_cursor = result.get("get_updates_buf", cursor)
        messages = result.get("msgs", [])
        if not any(k in result for k in ("ret", "errcode", "msgs", "get_updates_buf")):
            raise RuntimeError("微信轮询响应缺少有效字段。")
        if (not isinstance(new_cursor, str) or not isinstance(messages, list)
                or not all(isinstance(msg, dict) for msg in messages)):
            raise RuntimeError("微信消息格式异常，已保留原接收位置。")
        self.last_response = int(time.time())
        self.poll_valid = True
        return new_cursor or cursor, messages

    def _reply_account(self, peer: str, context_token: str) -> dict:
        account = self._connected()
        if peer != account["owner"] or not isinstance(context_token, str) or not context_token.strip():
            raise RuntimeError("仅可回复扫码用户的有效私聊。")
        return account

    def _send_item(self, peer: str, context_token: str, item: dict, *, client_id=None, timeout=15) -> None:
        account = self._reply_account(peer, context_token)
        msg = {
            "from_user_id": "", "to_user_id": peer,
            "client_id": client_id or "weixin-codex-" + secrets.token_hex(16),
            "message_type": 2, "message_state": 2,
            "context_token": context_token,
            "item_list": [item],
        }
        result=self._call(account["base_url"], "sendmessage", token=account["token"], data={"msg": msg},
                          timeout=timeout)
        if item["type"] in (2,4):
            # iLink also returns a message_id alone. _call already rejected
            # any explicit error, including an error alongside an ID.
            mid=result.get("message_id")
            accepted=(type(mid) is int and mid>0) or (
                isinstance(mid,str) and mid.strip() not in ("","0") and mid.isprintable())
            if not accepted and "ret" not in result and "errcode" not in result:
                raise RuntimeError("微信未确认附件发送。")

    def send(self, peer: str, context_token: str, text: str, *, client_id=None, timeout=15) -> None:
        if not isinstance(text, str) or not text.strip():
            raise RuntimeError("回复内容不能为空。")
        self._send_item(peer, context_token, {"type": 1, "text_item": {"text": text}},
                        client_id=client_id,timeout=timeout)
