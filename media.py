"""Weixin iLink owner-only attachments. Caller checks the sender and selects authorized paths.

Wire reference: https://github.com/Tencent/openclaw-weixin/blob/main/docs/protocol.md
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import re
import secrets
import time
from pathlib import Path, PureWindowsPath
from urllib.parse import quote, urlsplit

from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

from ilink import Expired, ILink

LIMIT = 25 * 1024 * 1024
_CDN = "https://novac2c.cdn.weixin.qq.com/c2c"
_SIZE_ERROR = "单个文件不能超过 25 MB。"


class TransferCancelled(RuntimeError):
    """The owner cancelled or the delivery was invalidated before sendmessage."""


class UploadInterrupted(RuntimeError):
    """The upload failed before sendmessage. No message could have been delivered."""


def _url(full, param, filekey=None):
    if full:
        if not isinstance(full, str):
            raise RuntimeError("微信附件地址格式异常。")
        return full
    if not isinstance(param, str) or not param:
        raise RuntimeError("微信未返回附件地址。")
    action = "upload" if filekey else "download"
    suffix = f"&filekey={filekey}" if filekey else ""
    return f"{_CDN}/{action}?encrypted_query_param={quote(param, safe='')}{suffix}"


def _transfer(url: str, body: bytes | None = None) -> bytes | str:
    """Separate connection for CDN. No bot token, cookies, proxies or automatic redirects."""
    failure = "微信附件传输失败，请稍后重试。"
    try:
        parsed = urlsplit(url)
        if (not url.isascii() or not url.isprintable() or "\\" in url or parsed.fragment
                or parsed.scheme != "https" or not parsed.path.startswith("/")
                or not re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+cdn\.weixin\.qq\.com(?::443)?",
                                    parsed.netloc, re.ASCII | re.IGNORECASE)):
            raise RuntimeError("微信附件地址不受信任。")
        target = parsed.path + (("?" + parsed.query) if parsed.query else "")
        connection = http.client.HTTPSConnection(parsed.hostname, timeout=35)
        try:
            if body is None:
                connection.request("GET", target)
            else:
                connection.request("POST", target, body=body,
                                   headers={"Content-Type": "application/octet-stream"})
            with connection.getresponse() as response:
                if response.status != 200:
                    raise RuntimeError(f"微信附件传输失败（HTTP {response.status}）。")
                if body is not None:
                    param = response.getheader("x-encrypted-param", "").strip()
                    if not param or not param.isprintable():
                        raise RuntimeError("微信未确认附件上传。")
                    return param
                # The protocol adds an entire padding block at the exact size boundary.
                cap = LIMIT + AES.block_size
                if response.length is not None and response.length > cap:
                    raise RuntimeError(_SIZE_ERROR)
                buf = bytearray()
                deadline = time.monotonic() + 120
                while chunk := response.read(64 * 1024):
                    if len(buf) + len(chunk) > cap:
                        raise RuntimeError(_SIZE_ERROR)
                    if time.monotonic() > deadline:
                        raise RuntimeError("下载附件超时，请重试。")
                    buf.extend(chunk)
                if response.length:
                    raise RuntimeError("附件下载不完整。")
                return bytes(buf)
        finally:
            connection.close()
    except (ValueError, http.client.HTTPException, OSError):
        # Never expose signed URLs, credentials, socket exceptions or server-provided messages.
        raise RuntimeError(failure) from None


def _key(image: bool, detail: dict, media: dict) -> bytes | None:
    try:
        if image and detail.get("aeskey"):
            value = detail["aeskey"]
            if isinstance(value, str) and re.fullmatch(r"[0-9a-fA-F]{32}", value):
                return bytes.fromhex(value)
        elif media.get("aes_key"):
            encoded = media["aes_key"]
            if isinstance(encoded, str) and len(encoded) <= 48:
                raw = base64.b64decode(encoded, validate=True)
                if len(raw) == 16:
                    return raw
                if re.fullmatch(rb"[0-9a-fA-F]{32}", raw):
                    return bytes.fromhex(raw.decode("ascii"))
        elif image:
            return None
    except ValueError:
        pass
    raise RuntimeError("微信文件密钥格式异常。")


def _image_name(raw: bytes) -> str:
    for magic, ext in ((b"\xff\xd8\xff", "jpg"), (b"\x89PNG\r\n\x1a\n", "png"),
                       (b"GIF8", "gif"), (b"BM", "bmp"), (b"II*\0", "tif"), (b"MM\0*", "tif")):
        if raw.startswith(magic):
            return "微信图片." + ext
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "微信图片.webp"
    if raw[4:12] in (b"ftypheic", b"ftypmif1"):
        return "微信图片.heic"
    return "微信图片.img"


def _leaf(name) -> str:
    if not isinstance(name, str) or not name:
        return "微信文件.bin"
    # Strip drive letters and both separators, disable NTFS streams and reserved names.
    leaf = re.sub(r'[\x00-\x1f<>:"/\\|?*\u202a-\u202e\u2066-\u2069]', "_",
                  PureWindowsPath(name).name).strip(" .")
    if not leaf or PureWindowsPath(leaf).is_reserved() or leaf.lower() in ("autorun.inf", "desktop.ini"):
        return "微信文件.bin"
    if len(leaf) > 100:
        suffix = Path(leaf).suffix[:20]
        leaf = leaf[:100 - len(suffix)] + suffix
    return leaf


def _store(folder: Path, name: str, raw: bytes) -> Path:
    folder = Path(folder)
    try:
        if folder.is_symlink() or folder.is_junction():
            raise RuntimeError("附件保存目录不能是链接。")
        folder.mkdir(parents=True, exist_ok=True)
        folder = folder.resolve(strict=True)
        original = folder / _leaf(name)
        if original.parent != folder:
            raise RuntimeError("附件文件名不安全。")
        for n in range(1000):
            dest = original if not n else original.with_stem(f"{original.stem} ({n})")
            try:
                stream = dest.open("xb")
            except FileExistsError:
                continue
            try:
                with stream:
                    stream.write(raw)
            except OSError:
                dest.unlink(missing_ok=True)
                raise
            return dest
        raise RuntimeError("同名附件太多，请整理本机保存目录。")
    except (OSError, ValueError):
        raise RuntimeError("无法将微信附件写入指定目录。") from None


class Media:
    def __init__(self, client: ILink):
        self.client = client

    def receive(self, item: dict, folder: Path) -> Path:
        if not isinstance(item, dict) or item.get("type") not in (2, 4):
            raise RuntimeError("仅支持微信图片和文件。")
        image = item["type"] == 2
        detail = item.get("image_item" if image else "file_item")
        if not isinstance(detail, dict) or not isinstance(detail.get("media"), dict):
            raise RuntimeError("微信附件缺少下载信息。")
        ref = detail["media"]
        size = None if image else detail.get("len")
        if size not in (None, ""):
            if not re.fullmatch("[0-9]{1,20}", str(size)):
                raise RuntimeError("微信附件大小格式异常。")
            size = int(size)
            if size > LIMIT:
                raise RuntimeError(_SIZE_ERROR)
        key = _key(image, detail, ref)
        raw = _transfer(_url(ref.get("full_url"), ref.get("encrypt_query_param")))
        if key is not None:
            try:
                raw = unpad(AES.new(key, AES.MODE_ECB).decrypt(raw), AES.block_size)
            except ValueError:
                raise RuntimeError("微信附件不完整或解密失败。") from None
        if len(raw) > LIMIT:
            raise RuntimeError(_SIZE_ERROR)
        if size not in (None, "") and len(raw) != size:
            raise RuntimeError("微信附件大小与消息不符。")
        if not image and detail.get("md5"):
            if hashlib.md5(raw, usedforsecurity=False).hexdigest() != str(detail["md5"]).lower():
                raise RuntimeError("微信附件内容校验失败。")
        name = _image_name(raw) if image else detail.get("file_name")
        return _store(folder, name, raw)

    def send(self, peer: str, context_token: str, path: Path, *, expected_digest=None,
             client_id=None, before_submit=None) -> str:
        account = self.client._reply_account(peer, context_token)
        path = Path(path)
        try:
            if (path.is_symlink() or path.is_junction() or not path.is_file()
                    or ":" in path.name or path.is_reserved()):
                raise RuntimeError("只能发送本机普通文件。")
            if path.stat().st_size > LIMIT:
                raise RuntimeError(_SIZE_ERROR)
            with path.open("rb") as stream:
                raw = stream.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise RuntimeError(_SIZE_ERROR)
        except (ValueError, OSError):
            raise RuntimeError("无法读取要发送的文件。") from None
        if expected_digest and hashlib.sha256(raw).hexdigest()!=expected_digest:
            raise RuntimeError("文件在发送前已改变。")
        image = (path.suffix.lower() in (".png",".jpg",".jpeg")
                 and _image_name(raw).endswith((".png",".jpg")))
        key = secrets.token_bytes(16)
        filekey = secrets.token_hex(16)
        ciphertext = AES.new(key, AES.MODE_ECB).encrypt(pad(raw, AES.block_size))
        # Upload media types and message item types are separate iLink enums.
        request = {"filekey": filekey, "media_type": 1 if image else 3, "to_user_id": peer, "rawsize": len(raw),
                   "rawfilemd5": hashlib.md5(raw, usedforsecurity=False).hexdigest(),
                   "filesize": len(ciphertext), "no_need_thumb": True, "aeskey": key.hex()}
        try:
            upload = self.client._call(account["base_url"], "getuploadurl",
                                       token=account["token"], data=request)
            url = _url(upload.get("upload_full_url"), upload.get("upload_param"), filekey)
            param = _transfer(url, ciphertext)
        except Expired:
            raise
        except (RuntimeError,OSError) as exc:
            raise UploadInterrupted("微信附件上传中断。") from exc
        ref = {"encrypt_query_param": param, "encrypt_type": 1,
               "aes_key": base64.b64encode(key.hex().encode("ascii")).decode("ascii")}
        if image:
            item = {"type": 2, "image_item": {"media": ref, "mid_size": len(ciphertext)}}
        else:
            attachment = {"media": ref, "file_name": path.name, "len": str(len(raw))}
            item = {"type": 4, "file_item": attachment}
        if before_submit and not before_submit():
            raise TransferCancelled("附件发送已停止。")
        self.client._send_item(peer, context_token, item, client_id=client_id)
        return "image" if image else "file"
