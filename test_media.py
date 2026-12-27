"""Offline wire tests with in-memory iLink and CDN replies."""
import base64
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad

from ilink import ILink
from media import Media, _CDN, _leaf


class CDNReply(io.BytesIO):
    def __init__(self, raw=b"", status=200, param="download+param="):
        super().__init__(raw)
        self.status = status
        self.param = param

    @property
    def length(self):
        return self.getbuffer().nbytes - self.tell()

    def getheader(self, name, default):
        return self.param if name == "x-encrypted-param" else default


class TestMedia(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)
        self.folder = self.root / "received"
        self.client = ILink()
        self.client.connect(dict(owner="me", bot_id="bot", base_url="https://ilinkai.weixin.qq.com",
                                 token="private"))
        self.api = self.client._session.request = Mock()
        self.media = Media(self.client)
        conns = patch("media.http.client.HTTPSConnection")
        self.cdn = conns.start()
        self.addCleanup(conns.stop)
        self.conn = self.cdn.return_value
        self.key = b"0" * 16
        self.image = b"\x89PNG\r\n\x1a\n" + b"abcdefgh"

    @staticmethod
    def api_response(value):
        resp = Mock(status_code=200)
        resp.json.return_value = value
        return resp

    def test_attachment_wire_roundtrip(self):
        raw = self.image
        file = self.root / "举例.bin"
        file.write_bytes(raw)
        self.api.side_effect = [self.api_response(dict(upload_param="upload+param=")),
                                self.api_response(dict(ret=0))]
        self.conn.getresponse.return_value = CDNReply()
        self.media.send("me", "ctx", file)
        request, reply = self.api.call_args_list
        self.assertTrue(request.args[1].endswith("/getuploadurl"))
        upload = request.kwargs["json"]
        self.assertEqual(upload["media_type"], 3)
        self.assertEqual(upload["to_user_id"], "me")
        self.assertEqual(upload["rawfilemd5"], hashlib.md5(raw).hexdigest())
        self.assertEqual(upload["rawsize"], len(raw))
        self.assertEqual(upload["filesize"], 32)
        self.assertTrue(upload["no_need_thumb"])
        post = self.conn.request.call_args
        self.assertEqual(post.args[0], "POST")
        self.assertEqual(post.args[1], "/c2c/upload?encrypted_query_param=upload%2Bparam%3D&filekey="
                         + upload["filekey"])
        self.assertEqual(post.kwargs["headers"], {"Content-Type": "application/octet-stream"})
        ciphertext = post.kwargs["body"]
        self.assertEqual(len(ciphertext), 32)
        self.assertNotEqual(ciphertext[:16], raw)
        self.assertTrue(reply.args[1].endswith("/sendmessage"))
        msg = reply.kwargs["json"]["msg"]
        self.assertEqual((msg["context_token"], msg["to_user_id"]), ("ctx", "me"))
        item = msg["item_list"][0]
        self.assertEqual(item["type"], 4)
        data = item["file_item"]
        self.assertEqual((data["file_name"], data["len"]), ("举例.bin", "16"))
        self.assertEqual(base64.b64decode(data["media"]["aes_key"]).decode(), upload["aeskey"])
        data.update(file_name="../../举例.png", md5=upload["rawfilemd5"])
        self.folder.mkdir()
        existing = self.folder / "举例.png"
        existing.write_bytes(b"keep")
        self.conn.getresponse.return_value = CDNReply(ciphertext)
        dest = self.media.receive(item, self.folder)
        self.assertEqual(self.conn.request.call_args.args,
                         ("GET", "/c2c/download?encrypted_query_param=download%2Bparam%3D"))
        self.assertEqual(dest.parent, self.folder.resolve())
        self.assertEqual(dest.read_bytes(), raw)
        self.assertEqual(existing.read_bytes(), b"keep")

    def test_image_encodings_and_full_url(self):
        encoded = AES.new(self.key, AES.MODE_ECB).encrypt(pad(self.image, 16))
        for hexkey, b64key, content in [
            (self.key.hex(), "invalid", encoded),
            (None, base64.b64encode(self.key).decode(), encoded),
            (None, None, self.image),
        ]:
            ref = dict(full_url=_CDN + "/download?signed=true", aes_key=b64key)
            item = dict(type=2, image_item=dict(aeskey=hexkey, media=ref))
            self.conn.getresponse.return_value = CDNReply(content)
            dest = self.media.receive(item, self.folder)
            self.assertEqual(dest.suffix, ".png")
            self.assertEqual(dest.read_bytes(), self.image)
            self.assertEqual(self.conn.request.call_args.args, ("GET", "/c2c/download?signed=true"))

    def test_reject_unsafe_domains_and_redirects(self):
        for full in ("https://localhost/image", "https://a.cdn.weixin.qq.com.evil.test/a",
                     "https://evil@a.cdn.weixin.qq.com/path", "https://a.cdn.weixin.qq.com:4433/path",
                     "http://novac2c.cdn.weixin.qq.com/image"):
            with self.assertRaises(RuntimeError):
                self.media.receive(dict(type=2, image_item=dict(media=dict(full_url=full))), self.folder)
        self.cdn.assert_not_called()
        self.conn.getresponse.return_value = CDNReply(status=302)
        with self.assertRaises(RuntimeError):
            self.media.receive(dict(type=2, image_item=dict(media=dict(full_url=_CDN))), self.folder)
        self.assertEqual(self.conn.request.call_count, 1)

    def test_no_upload_to_other_users_or_over_limit(self):
        p = self.root / "data"
        p.write_bytes(b"123")
        for peer, ctx in [("other", "ctx"), ("me", "")]:
            with self.assertRaises(RuntimeError):
                self.media.send(peer, ctx, p)
        with patch("media.LIMIT", 2):
            with self.assertRaises(RuntimeError):
                self.media.send("me", "ctx", p)
            self.conn.getresponse.return_value = CDNReply(b"a" * 19)
            with self.assertRaises(RuntimeError):
                self.media.receive(dict(type=2, image_item=dict(media=dict(full_url=_CDN))), self.folder)
        self.api.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_reject_invalid_file_data(self):
        ref = dict(full_url=_CDN, aes_key=base64.b64encode(self.key).decode())
        details = dict(media=ref, file_name="invalid.bin")
        for data in [b"bad", AES.new(self.key, AES.MODE_ECB).encrypt(pad(b"ok", 16))]:
            self.conn.getresponse.return_value = CDNReply(data)
            with self.assertRaises(RuntimeError):
                self.media.receive(dict(type=4, file_item={**details, "md5": "wrong"}), self.folder)
        self.assertFalse(self.folder.exists())

    def test_send_real_image_item_and_receive_original_bytes(self):
        for name,raw in [("示例.png",self.image),("截图.jpg",b"\xff\xd8\xffsample")]:
            p=self.root/name
            p.write_bytes(raw)
            self.api.side_effect=[self.api_response({"upload_param":"example"}),self.api_response({"ret":0})]
            self.conn.getresponse.return_value=CDNReply()
            result=self.media.send("me","ctx",p,expected_digest=hashlib.sha256(raw).hexdigest(),client_id="stable")
            self.assertEqual(result,"image")
            request,reply=self.api.call_args_list[-2:]
            upload=request.kwargs["json"]
            self.assertEqual(upload["media_type"],1)
            msg=reply.kwargs["json"]["msg"]
            self.assertEqual(msg["client_id"],"stable")
            item=msg["item_list"][0]
            self.assertEqual(item["type"],2)
            self.assertEqual(item["image_item"]["mid_size"],upload["filesize"])
            self.assertNotIn("file_item",item)
            self.conn.getresponse.return_value=CDNReply(self.conn.request.call_args.kwargs["body"])
            self.assertEqual(self.media.receive(item,self.folder).read_bytes(),raw)

    def test_changed_bytes_and_rejected_image_are_never_acknowledged(self):
        p=self.root/"截图.png"
        p.write_bytes(self.image)
        with self.assertRaises(RuntimeError):
            self.media.send("me","ctx",p,expected_digest="0"*64)
        self.api.assert_not_called()
        self.conn.getresponse.return_value=CDNReply()
        for reply in ({"ret":1},{},{"ret":False},{"ret":0,"errcode":12},
                      {"message_id":0},{"message_id":False},{"message_id":" "},
                      {"message_id":123,"ret":1},{"message_id":123,"errcode":-1},
                      {"message_id":123,"errcode":False}):
            self.api.side_effect=[self.api_response({"upload_param":"example"}),self.api_response(reply)]
            with self.assertRaises(RuntimeError):
                self.media.send("me","ctx",p)

    def test_message_id_alone_is_a_receipt_for_images_and_files(self):
        for name,data,ident,expected in [("test.png",self.image,321,"image"),
                                          ("test.zip",b"archive","id-abc","file")]:
            with self.subTest(expected=expected):
                target=self.root/name
                target.write_bytes(data)
                self.conn.getresponse.return_value=CDNReply()
                self.api.side_effect=[self.api_response({"upload_param":"example"}),
                                      self.api_response({"message_id":ident})]
                self.assertEqual(self.media.send("me","ctx",target),expected)

    def test_upload_without_confirmation_never_sends_message(self):
        p = self.root / "file.txt"
        p.write_bytes(b"test")
        self.api.return_value = self.api_response(dict(upload_full_url=_CDN + "/upload?signed=1"))
        self.conn.getresponse.return_value = CDNReply(param="")
        with self.assertRaises(RuntimeError):
            self.media.send("me", "ctx", p)
        self.assertEqual(self.api.call_count, 1)
        self.assertEqual(self.conn.request.call_args.args, ("POST", "/c2c/upload?signed=1"))

    def test_windows_names(self):
        for name in (r"C:\outside\report.txt", r"..\..\a.txt:stream", "../b.pdf", "NUL.txt", " .", ".."):
            safe = _leaf(name)
            self.assertFalse(set(safe) & set('/\\:'))
            self.assertFalse(Path(safe).is_reserved())
            self.assertNotIn(safe, ("", ".", ".."))


if __name__ == "__main__":
    unittest.main()
