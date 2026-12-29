"""Run with py -3.12 -m unittest test_ilink. All HTTP is mocked."""
import base64
import threading
import unittest
from unittest.mock import Mock

import requests

from ilink import Expired, ILink, QRExpired


BASE = "https://ilinkai.weixin.qq.com"
ACCOUNT = dict(owner="wx-user", bot_id="wx-bot", token="secret", base_url=BASE)
LOGIN = dict(status="confirmed", bot_token="secret", ilink_user_id="wx-user",
             ilink_bot_id="wx-bot", baseurl=BASE + "/")


def response(payload, code=200):
    result = Mock(status_code=code)
    result.json.return_value = payload
    return result


class TestILink(unittest.TestCase):
    def setUp(self):
        self.client = ILink()
        self.http = self.client._session.request = Mock()
        self.stop = threading.Event()
        self.stop.wait = Mock(return_value=False)
        self.status = Mock()

    def test_short_receipt_timeout_does_not_change_the_final_response(self):
        self.client.connect(ACCOUNT)
        self.http.return_value=response({"ret":0})
        self.client.send(ACCOUNT["owner"],"original","已收到",client_id="receipt",timeout=3)
        self.client.send(ACCOUNT["owner"],"original","结果",client_id="result")
        calls=[call.kwargs for call in self.http.call_args_list]
        self.assertEqual([c["timeout"] for c in calls],[(3,3),(8,15)])
        self.assertEqual([c["json"]["msg"]["client_id"] for c in calls],["receipt","result"])
        self.assertTrue(all(c["json"]["msg"]["context_token"]=="original" for c in calls))

    def test_self_login_and_pin(self):
        self.client.ask_pin = Mock(side_effect=["0123", "4321"])
        self.http.side_effect = [
            response(dict(qrcode="A+B", qrcode_img_content="display")),
            requests.ReadTimeout(), response(dict(status="wait")),
            response(dict(status="confirmed_but_need_verifycode")),
            response(dict(status="need_verifycode")),
            response(dict(status="scaned")), response(LOGIN)]
        self.assertEqual(self.client.qr(), ("A+B", "display"))
        self.assertEqual(self.client.wait("A+B", self.stop, self.status), ACCOUNT)
        first, *polls = self.http.call_args_list
        self.assertEqual(first.args, ("POST", BASE + "/ilink/bot/get_bot_qrcode"))
        self.assertEqual(first.kwargs["params"], {"bot_type": "3"})
        self.assertEqual(first.kwargs["json"], {"local_token_list": []})
        self.assertNotIn("Authorization", first.kwargs["headers"])
        for call in polls:
            self.assertEqual(call.args, ("GET", BASE + "/ilink/bot/get_qrcode_status"))
            self.assertFalse(call.kwargs["allow_redirects"])
            self.assertEqual(set(call.kwargs["headers"]), {"iLink-App-Id", "iLink-App-ClientVersion"})
            self.assertEqual(call.kwargs["params"]["qrcode"], "A+B")
        self.assertEqual([p.kwargs["params"].get("verify_code") for p in polls],
                         [None, None, None, "0123", "4321", None])

    def test_reject_missing_identity_or_expired_qr(self):
        for key in ("ilink_user_id", "ilink_bot_id", "bot_token"):
            self.http.return_value = response({**LOGIN, key: ""})
            with self.assertRaises(RuntimeError):
                self.client.wait("id", self.stop, self.status)
        self.http.return_value = response({"status": "expired"})
        with self.assertRaises(QRExpired):
            self.client.wait("id", self.stop, self.status)
        with self.assertRaises(RuntimeError):
            self.client.updates("", self.stop)

    def test_host_restrictions(self):
        for host in ("bad.example", "ilinkai.weixin.qq.com.example.org",
                     "evil.test@ilinkai.weixin.qq.com", "a.weixin.qq.com:80",
                     "ilinkai.weixin.qq.com@evil.org", "a.weixin.qq.com/different"):
            self.http.return_value = response({"status": "scaned_but_redirect", "redirect_host": host})
            with self.assertRaises(RuntimeError):
                self.client.wait("id", self.stop, self.status)
            with self.assertRaises(RuntimeError):
                self.client.connect({**ACCOUNT, "base_url": "https://" + host})
        with self.assertRaises(RuntimeError):
            self.client.connect({**ACCOUNT, "base_url": BASE.replace("https:", "http:")})
        self.http.side_effect = [response({"status": "scaned_but_redirect",
                                           "redirect_host": "region.weixin.qq.com"}), response(LOGIN)]
        self.assertEqual(self.client.wait("id", self.stop, self.status), ACCOUNT)
        self.assertTrue(self.http.call_args.args[1].startswith("https://region.weixin.qq.com/"))

    def test_receive_and_reply(self):
        self.client.connect(ACCOUNT)
        msg = {"message_id": 2**64 - 1}
        self.http.side_effect = [
            response(dict(ret=0, msgs=[msg], get_updates_buf="new", longpolling_timeout_ms=25000)),
            response(dict(ret=0, msgs=[], get_updates_buf="")), requests.ReadTimeout(),
            response({"ret": 0})]
        self.assertEqual(self.client.updates("old", self.stop), ("new", [msg]))
        self.assertEqual(self.http.call_args.kwargs["json"]["get_updates_buf"], "old")
        self.assertEqual(self.client.updates("new", self.stop), ("new", []))
        self.assertEqual(self.http.call_args.kwargs["timeout"][1], 25)
        self.assertEqual(self.client.updates("new", self.stop), ("new", []))
        self.client.send("wx-user", "ctx", "你好")
        call = self.http.call_args
        self.assertEqual(call.args, ("POST", BASE + "/ilink/bot/sendmessage"))
        self.assertEqual(call.kwargs["headers"]["Authorization"], "Bearer secret")
        self.assertTrue(base64.b64decode(call.kwargs["headers"]["X-WECHAT-UIN"]).isdigit())
        self.assertIn("base_info", call.kwargs["json"])
        sent = call.kwargs["json"]["msg"]
        self.assertEqual(sent["to_user_id"], "wx-user")
        self.assertEqual(sent["context_token"], "ctx")
        self.assertEqual(sent["item_list"], [{"type": 1, "text_item": {"text": "你好"}}])
        self.assertEqual((sent["message_type"], sent["message_state"]), (2, 2))

    def test_no_unauthorized_sends_or_calls_after_stop(self):
        self.client.connect(ACCOUNT)
        for args in [("stranger", "ctx", "text"), ("wx-user", "", "text"), ("wx-user", "ctx", "")]:
            with self.assertRaises(RuntimeError):
                self.client.send(*args)
        self.stop.set()
        self.assertEqual(self.client.updates("old", self.stop), ("old", []))
        with self.assertRaises(RuntimeError):
            self.client.wait("id", self.stop, self.status)
        self.http.assert_not_called()

    def test_retry_id_survives_context_change(self):
        self.client.connect(ACCOUNT)
        self.http.return_value=response({"ret":0})
        for ctx in ("original","fresh"):
            self.client.send("wx-user",ctx,"结果",client_id="weixin-codex-repeat")
            msg=self.http.call_args.kwargs["json"]["msg"]
            self.assertEqual(msg["client_id"],"weixin-codex-repeat")
            self.assertEqual(msg["context_token"],ctx)

    def test_errors_and_redaction(self):
        self.client.connect(ACCOUNT)
        for key in ("errcode", "ret"):
            self.http.return_value = response({key: -14})
            with self.assertRaises(Expired):
                self.client.updates("", self.stop)
            with self.assertRaises(Expired):
                self.client.send("wx-user", "ctx", "test")
        for failure in [requests.ConnectionError("url?secret"), response({"ret": -1, "errmsg": "secret"}),
                        response("secret", 302), response("secret", 500), response("secret")]:
            self.http.side_effect = [failure]
            with self.assertRaises(RuntimeError) as err:
                self.client.wait("secret", self.stop, self.status)
            self.assertNotIn("secret", str(err.exception))


    def test_only_valid_poll_confirms_connection(self):
        self.client.connect(ACCOUNT)
        self.http.side_effect = [requests.ReadTimeout(), response({"msgs":{}}),
                                 response({"ret":0,"msgs":[]}), response({"ret":-14})]
        self.client.updates("", self.stop)
        self.assertFalse(self.client.last_response)
        with self.assertRaises(RuntimeError):
            self.client.updates("", self.stop)
        self.assertFalse(self.client.last_response)
        self.client.updates("", self.stop)
        self.assertTrue(self.client.last_response)
        with self.assertRaises(Expired):
            self.client.updates("", self.stop)
        self.assertFalse(self.client.poll_valid)
        self.client.connect(dict(ACCOUNT,owner="other"))
        self.assertFalse(self.client.last_response)

if __name__ == "__main__":
    unittest.main()
