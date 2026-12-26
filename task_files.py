"""Windows path checks, safe file references, and redaction at the delivery boundary."""
import hashlib
from pathlib import Path
import re
import tempfile

from bridge import HOME
from media import LIMIT


class Notice(Exception):
    """A local message that is safe to display in the owner's chat."""


class ExportApproval(Exception):
    def __init__(self, request, target, digest, outside):
        self.request=request
        self.target=str(target)
        self.digest=digest
        self.outside=outside


def authorize_export(chat, row, command, path=None):
    """Bind a grant to one selected project. An outside file is always single-use."""
    target=path or chat.root
    outside=not target.is_relative_to(chat.root)
    digest=fingerprint(path) if path else ""
    if row.get("export_ok"):
        expected=(row.get("export_target"),row.get("export_digest"))
        if expected!=(str(target),digest):
            raise Notice("待发送文件或项目已经改变，未发送。请重新选择。")
        if not outside:
            chat.export_scope=chat.selection
            chat.store()
        return
    if not outside and chat.export_scope==chat.selection:
        return
    raise ExportApproval(command,target,digest,outside)


def local_path(value, root, directory=True):
    value = value.strip().strip('"').strip('“”')
    if not value or value in (".", "当前目录"):
        value = str(root)
    if value.startswith(("~\\","~/")) or value=="~":
        value = str(Path(value).expanduser())
    path = Path(value)
    if (value.startswith(("\\\\","//")) or ":" in value[2:] or "\x00" in value or
            path.is_reserved() or (path.drive and not path.is_absolute())):
        raise Notice("请指定本机磁盘上的正常路径。")
    try:
        path = (root / path).resolve(strict=True)
        if not re.fullmatch(r"[A-Za-z]:",path.drive) or not (
            path.is_dir() if directory else path.is_file()):
            raise Notice("找不到这个本机目录或文件。")
    except (OSError,ValueError,RuntimeError):
        raise Notice("路径不存在或无法访问，请检查后重试。") from None
    return path


def safe_attachment(path):
    """Refuse direct forwarding of credential files, local bot state and aliases."""
    path=Path(path)
    if (path.is_symlink() or path.is_junction() or not path.is_file()
            or path.is_relative_to(HOME) or path.stat().st_nlink>1
            or ("appdata" in {p.lower() for p in path.parts} and
                not path.is_relative_to(Path(tempfile.gettempdir()).resolve()))
            or any(part.lower() in (".ssh",".aws",".gnupg",".codex",".openclaw",".git",
                                    ".azure",".kube",".config",".docker") for part in path.parts)
            or path.name.lower().startswith((".env","id_rsa","id_ed25519","credentials."))
            or path.name.lower() in ("auth.json","wechat.dat","cookies","login data","ntuser.dat",
                                   ".npmrc",".pypirc",".netrc","_netrc",".git-credentials")
            or path.suffix.lower() in (".pem",".pfx",".key",".p12",".kdbx",".lnk",".url")):
        raise Notice("无法回传这个文件。请确认它是普通文件，且不包含凭据。")
    return path


def fingerprint(path):
    if safe_attachment(path).resolve()!=path or path.stat().st_size>LIMIT:
        raise Notice("附件已失效或超过 25 MB。")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def tidy(text):
    # Never forward ANSI, file attachment directives, or well-known access tokens.
    text = re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", str(text))
    text = re.sub(r"\b(?:sk-[a-zA-Z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9_]{24,}|github_pat_[A-Za-z0-9_]{28,})\b",
                  "[凭据已隐藏]",text)
    text = re.sub(r"(?i)(Bearer\s+|(?:api[_-]?key|access[_-]?token|bot[_-]?token|password)\s*[:=]\s*)[^\s,;]{6,}",
                  r"\1[已隐藏]",text)
    return text.strip()
