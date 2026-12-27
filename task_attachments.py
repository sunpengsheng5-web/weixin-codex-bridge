"""Local file references are data. Only the original Weixin owner can authorize a transfer."""
from pathlib import Path
import re
from urllib.parse import unquote

from task_files import Notice, fingerprint

MAX_FILES = 6
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tif", ".tiff"}
ARCHIVES = {".zip", ".7z", ".rar"}
OUTPUTS = IMAGE_SUFFIXES | ARCHIVES | {
    ".svg", ".pdf", ".doc", ".docx",
    ".ppt", ".pptx", ".xls", ".xlsx", ".csv", ".txt", ".md", ".mp4", ".mov",
    ".wav", ".mp3",
}
# A Windows path can include spaces and parentheses. Keep the match bounded and
# flat, and do not interpret URLs, file://remote shares or code examples as paths.
_LINK = re.compile(r"!?\[([^\]\r\n]{0,512})\]\((<[^<>\r\n]{1,2048}>|"
                   r"(?:[^()\r\n]|\([^()\r\n]{0,255}\)){1,2048})\)"
                   r"|\x60((?:[A-Za-z]:[/\\]|file:///)[^\x60\r\n]{1,2048})\x60"
                   r"|^[ \t]*(?:(?:下载链接|下载|截图|图片|附件|文件|压缩包)[：: \t]+)?"
                   r"<?((?:[A-Za-z]:[/\\]|file:///)[^<>\r\n]{1,2048}?\.[a-z0-9]{1,5})>?[。 \t]*$",re.I|re.M)
_CODE = re.compile(r"\x60{3}[^\n]*\n.*?(?:\x60{3}|\Z)",re.S)
_CLAIM = re.compile(
    r"(?:图片|截图|原图|照片|附件|文件|压缩包|图像).{0,40}?"
    r"(?:已(?:经)?(?:为你|给你|直接|通过微信|重新|全部|成功|单独|经由对话){0,4}(?:发给|发在|发到|发出|发了|发送|回传|附上|传到)|发送成功)"
    r"|(?:已(?:经)?(?:直接|重新|全部)?(?:发送|附上|回传|发给你|发到微信)).{0,16}(?:图片|截图|原图|文件|附件|压缩包)"
    r"|点击(?:上方|下面的?)?(?:图片|截图|附件)即可(?:查看|下载)")
_GENERIC_CLAIM = re.compile(r"已(?:经)?(?:直接|通过微信|重新|全部)?(?:发给你|发送给你|发到微信|发在上面|发出|发送了|发送成功|发好了)")
_PHOTO = re.compile(r"截[张个]?图|截屏|屏幕快照|照片|图片|原图|效果图|运行图|预览图|海报|图像|张图|发图")
_ZIP = re.compile(r"压缩包|[zZ][iI][pP]")
_FILE = re.compile(r"文件|附件|表格|报告|文档|报表|pdf|ppt|excel",re.I)
_DECLINE = re.compile(r"不要|别发|不发|不用|无需|禁止|先不|只要路径|只发链接|不需要")
# Only a stand-alone follow-up can use previous files. New instructions go through normally.
_RESEND = re.compile(
    r"(?:下载不了|无法下载|打不开|链接(?:不对|打不开|失效了?)|没收到)?(?:请|麻烦)?(?:你)?"
    r"(?:(?:只|再|直接|重新|还是|就|把|将|给我|麻烦|上次的?|刚才的?|[这那][几一二两三四五六1-6]张|"
    r"通过对话|通过微信|在微信里?|在对话里?|用微信|用对话|原图|截图|图片|照片|附件|文件|压缩包|zip|"
    r"发给我|发我|发来|发过来|发一下|发送|补发|重发|发一遍|发|图|给我看看|看看)){1,12}", re.I)


def kind(text):
    if _PHOTO.search(text) and not (_ZIP.search(text) or _FILE.search(text)):
        return "images"
    if _ZIP.search(text) and not (_PHOTO.search(text) or _FILE.search(text)):
        return "archive"
    return "all"


def resend(text):
    if len(text)>80:
        return None
    compact=re.sub(r"[\s，,。！!？?]+","",text)
    if not _RESEND.fullmatch(compact) or "发" not in compact:
        return None
    if not re.search(r"图|照片|附件|文件|压缩包|zip|下载|链接|对话|微信|重发|补发|没收到|直接发",compact,re.I):
        return None
    return kind(compact)


def declined(text):
    return bool(_DECLINE.search(text))


def requested(text):
    if declined(text):
        return None
    if not re.search(r"发我|发给我|给我发|发到微信|发过来|回传|发来|发送|发一下|给我看|给我瞧|让我看|截[个张]图|发[一两几三]?张",text):
        return None
    if _PHOTO.search(text) or _ZIP.search(text) or _FILE.search(text):
        return kind(text)
    return None


def choose(files,category):
    suffixes={"images":IMAGE_SUFFIXES,"archive":ARCHIVES}.get(category)
    return [entry for entry in files if not suffixes or Path(entry[0]).suffix.lower() in suffixes]


def _local(value):
    raw=value.strip().strip("<>")
    if re.match(r"(?i)^(?:https?|mailto|ftp|data|tel):",raw) or raw.startswith("#"):
        return None
    name=unquote(raw).strip()
    name=re.sub(r"(?i)^sandbox:","",name)
    name=re.sub(r"(?i)^file:(?://(?=/))?","",name)
    name=re.sub(r"^/(?=[a-zA-Z]:[/\\])","",name)
    return name


def _inside(name,root):
    if not name or any(ord(ch)<32 for ch in name) or name.startswith(("/","\\")):
        return None
    path=Path(name)
    if (path.suffix.lower() not in OUTPUTS or ".." in path.parts or path.is_reserved()
            or ":" in name[2:] or (path.drive and not path.is_absolute())):
        return None
    path=root/path
    # Check containment before touching the filesystem and again after resolving aliases.
    if not path.is_relative_to(root) or any(p.endswith((" ",".")) for p in path.parts):
        return None
    for parent in reversed(path.relative_to(root).parents):
        if (root/parent).is_junction() or (root/parent).is_symlink():
            return None
    if path.is_symlink() or path.resolve(strict=True)!=path:
        return None
    return path


def references(text,root=None,*,quoted=False):
    """Strip inaccessible links. Resolve files only for an active owner's Codex task."""
    text=re.sub(r"<oai-mem-citation>.*?(?:</oai-mem-citation>|\Z)","",str(text),flags=re.S)
    paths={}
    missed=0
    def replace(match):
        nonlocal missed
        label,url,inline,bare=match.groups()
        inline=inline or bare
        if inline:
            if not quoted or Path(unquote(inline)).suffix.lower() not in OUTPUTS:
                return match[0]
            label,url="",inline
        name=_local(url)
        if name is None:
            return match[0]
        if root is not None:
            try:
                path=_inside(name,root) if len(paths)<MAX_FILES else None
                if path is not None:
                    if path not in paths:
                        paths[path]=[str(path),fingerprint(path)]
                else:
                    missed+=1
            except (Notice,ValueError,OSError,RuntimeError):
                missed+=1
        # Keep prose intact but remove download calls to action and image placeholders.
        if match[0].startswith("!") or re.search(r"下载|打开|点击|查看|[/\\]",label):
            return ""
        return label

    output=[]
    start=0
    for code in _CODE.finditer(text):
        output.extend((_LINK.sub(replace,text[start:code.start()]),code[0]))
        start=code.end()
    output.append(_LINK.sub(replace,text[start:]))
    clean=re.sub(r"(?m)^[ \t*#_]+$","","".join(output))
    if paths or missed:
        clean=re.sub(r"(?m)^[ \t]*(?:下载|打开|点击查看)(?:图片|附件|文件|压缩包)?[：: \t]*$","",clean)
    return re.sub(r"\n{3,}","\n\n",clean).strip(),list(paths.values()),missed


def clean_claims(text,*,requested=False):
    parts=re.split(r"(?<=[。！？\n])",text)
    remaining=[p for p in parts if not (_CLAIM.search(p) or (requested and _GENERIC_CLAIM.search(p)))]
    return "".join(remaining).strip(),len(parts)!=len(remaining)


def previous(records,root,thread,category):
    """Only this thread's last answer, or its immediate pre-RC3 false receipt."""
    if not thread:
        return [],False
    skipped_receipt=False
    for record in records:
        if (record.get("scope")!="weixin" or record.get("provider")!="codex"
                or record.get("thread")!=thread or Path(record["root"])!=root):
            continue
        if record.get("outcome")!="ok":
            return [],False
        if "artifacts" in record:
            return choose(record["artifacts"],category),False
        # Older replies contain Markdown only. Pin current bytes and always ask
        # the owner before sending anything recovered from such a record.
        text=record.get("result","")
        _,files,_=references(text,root)
        if files:
            return choose(files,category),True
        if skipped_receipt or not _CLAIM.search(text):
            break
        skipped_receipt=True
    return [],False
