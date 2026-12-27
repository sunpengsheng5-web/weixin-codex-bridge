"""Local file references are data. Only the original Weixin owner can authorize a transfer."""
from dataclasses import dataclass
from itertools import islice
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
                   r"|^[ \t]*(?:(?:[-*•·]|\d{1,2}[.)、])[ \t]*)?"
                   r"(?:(?:点击下载|下载链接|下载|(?:截图|图片|附件|文件|压缩包)(?:路径|链接|已保存至|已保存到)?)[：: \t]+)?"
                   r"<?((?:[A-Za-z]:[/\\]|file:///)[^<>\r\n]{1,2048}?\.[a-z0-9]{1,5})>?"
                   r"(?:[，, \t]+请?点击下载)?[。 \t]*$",re.I|re.M)
_CODE = re.compile(r"\x60{3}[^\n]*\n.*?(?:\x60{3}|\Z)",re.S)
_CLAIM = re.compile(
    r"(?:图片|截图|原图|照片|附件|文件|压缩包|图像).{0,40}?"
    r"(?:已(?:经)?(?:为你|给你|直接|通过微信|重新|全部|成功|单独|经由对话){0,4}(?:发给|发在|发到|发出|发了|发送|回传|附上|传到)|发送(?:成功|完毕|完成))"
    r"|已(?:经)?(?:为你|帮你)?(?:把|将).{0,20}(?:图片|截图|原图|文件|附件|压缩包).{0,12}(?:发给|发送给|发到|发出|传给)"
    r"|(?:已(?:经)?(?:直接|重新|全部)?(?:发送|附上|回传|发给你|发到微信)).{0,16}(?:图片|截图|原图|文件|附件|压缩包)"
    r"|点击(?:上方|下面的?)?(?:图片|截图|附件)即可(?:查看|下载)")
_GENERIC_CLAIM = re.compile(r"已(?:经)?(?:为你|帮你|直接|通过微信|重新|全部)?(?:发给你|发送给你|发到微信|发在上面|发出|发送了|发送成功|发好了)")
_PHOTO = re.compile(r"截[张个]?图|截屏|屏幕快照|照片|图片|原图|效果图|运行图|预览图|海报|图像|张图|发图")
_ZIP = re.compile(r"压缩包|[zZ][iI][pP]")
_FILE = re.compile(r"文件|附件|表格|报告|文档|报表|pdf|ppt|excel|word",re.I)
_DECLINE = re.compile(r"不要|别(?:把|将|再|先|直接|给|发|传|回传|提供)|不发|不用|无需|禁止|先不|不需要|"
                      r"不能|不准|只问|不必|勿(?:发|传|把|将)|只(?:要|发|看)(?:路径|文字|链接)")
_MENTION = re.compile(r"(?:怎么|如何|为什么).{0,16}(?:发|传|下载)|能否教|教我|翻译.{0,6}[「‘“'\x60]|原话|这句话|提示词|示例|举例|假设|假如|如果|"
                      r"[「“‘\x60][^」”’\x60]{0,64}(?:发我|发给我|给我发|截个图)")
_EXCLUDE_EXTRA = re.compile(
    r"(?:请|也)?(?:别|不要|不用|无需|不需要)(?:再|直接)?(?:给我|发给我|发我|给|发|提供|附上)?"
    r"(?:(?:本地|下载|本机)?(?:路径|链接)|压缩包|zip|打包)(?:了|啦)?",re.I)
_MISSING = re.compile(
    r"(?:我|微信|手机|这里|这边)?(?:还是|依然|一直|刚才|还|都)?"
    r"(?:没(?:有)?(?:收到|看见|看到)|收不到|看不到)(?:图|图片|截图|照片|文件|附件|压缩包)?(?:啊|呀|呢)?"
    r"|(?:图|图片|截图|照片|文件|附件|压缩包)(?:还是|还)?(?:没(?:有)?收到|没到|收不到|看不到|呢)")
_URGE = re.compile(
    r"(?:请|麻烦|你)?(?:抓紧|赶快|赶紧|快点|快|直接|再|重新)(?:把|将)?"
    r"(?:我要的|刚才的|剩下的|那几张|这几张|之前的)?(?:图片|截图|照片|原图|压缩包|附件|文件)?"
    r"(?:给我)?(?:发过来|发来|发给我|发我|发一下|发一遍|发一次|发出来|发)(?:吧|啊|呀)?")


def _compact(text):
    return re.sub(r"[\s，,。！!？?]+","",text) if len(text)<=80 else ""


def agrees_to_files(text):
    return not re.search(r"[?？]",text) and _compact(text) in ("好","好的","行","行啊","可以","可以发","发吧","好发吧","给我发吧",
                              "发给我吧","发送吧","确认发送","直接发吧","对发吧","确认")


def delivery_feedback(text):
    """A courtesy reply is not an instruction to discard unconfirmed items."""
    cmd=_compact(text)
    if re.fullmatch(r"(?:好[的啦]?|都?收到了?|谢谢你?){0,3}(?:不用|别|不要|无需|停止|取消)"
                    r"(?:再|继续)?(?:补发|重发|发|发送|回传)(?:图片|附件|文件)?了?(?:谢谢你?)?",cmd):
        return "stop"
    if not re.search(r"[?？]",text) and re.fullmatch(
            r"(?:好的?|嗯)?(?:已(?:经)?)?(?:都|全部)?收到了?(?:谢谢你?|辛苦了)?",cmd):
        return "ack"
    return None


# Only a stand-alone follow-up can use previous files. New instructions go through normally.
_RESEND = re.compile(
    r"(?:下载不了|无法下载|打不开|链接(?:不对|打不开|失效了?)|没收到)?(?:请|麻烦)?(?:你)?"
    r"(?:(?:只|再|直接|重新|还是|就|把|将|给我|麻烦|上次的?|刚才的?|[这那][几一二两三四五六1-6]张|"
    r"通过对话|通过微信|在微信里?|在对话里?|用微信|用对话|原图|截图|图片|照片|附件|文件|压缩包|zip|"
    r"发给我|发我|发来|发过来|发一下|发送|补发|重发|发一遍|发一次|发|图|给我看看|看看)){1,12}", re.I)


@dataclass(frozen=True)
class Followup:
    category: str
    explicit: bool = False
    positions: tuple[int,...] = ()
    received: tuple[int,...] = ()
    ambiguous: bool = False
    pending_only: bool = False

    def select(self,files):
        """Positions always refer to the original order, never the unsent suffix."""
        matches=choose(files,self.category)
        if self.ambiguous:
            raise Notice("哪张没收到？可以说「第二张」。")
        if len(matches)>MAX_FILES:
            raise Notice(f"一次最多发 {MAX_FILES} 个附件。可以单独要图片或压缩包。")
        if self.positions or self.received:
            numbers=self.positions or self.received
            if any(i==0 or abs(i)>len(matches) for i in numbers):
                raise Notice(f"这批共有 {len(matches)} 张图片，请核对序号。")
            indices={i-1 if i>0 else len(matches)+i for i in numbers}
            return [entry for i,entry in enumerate(matches) if (i in indices)==bool(self.positions)]
        return matches


_COUNT_ONLY = re.compile(
    r"(?:我)?(?:只|就)(?:收到|看到|有)了?[一二两三四五六七八九十\d]{1,2}张(?:图|图片|截图)?"
    r"(?:剩下的呢|还有呢|其他的呢)?")
_NUMERAL = r"(?:[一二两三四五六七八九十]|\d{1,2})"
_POSITION = rf"(?:第{_NUMERAL}|最后一)张(?:图片|截图|图|照片)?"
_ORDINALS = re.compile(rf"最后一|{_NUMERAL}")
_RECEIVED = re.compile(
    rf"我?(?:(?:就|只)(?:收到|看到|有)了?(?P<one>[第前]{_NUMERAL})张|"
    rf"(?P<two>前{_NUMERAL})张(?:都|已经)?收到了)(?:图|图片|截图)?"
    r"(?:剩下的呢|还有两张呢|还有呢|其他的呢|再发剩下的|把剩下的发(?:我|过来))?")
_TAIL = re.compile(rf"(?:只|再|重新)?(?:发|补发|重发)(?:最后|后)({_NUMERAL})张(?:图片|图|截图)?")
_NUMBERED = re.compile(
    r"(?:我|请|麻烦|帮我)?(?:把|我)?"
    r"(?P<before>(?:只|再|重新|直接|给我)?(?:补发|重发|发送|发给我|发我|发一下|发来|发|要)|漏了|少了|没收到)?"
    rf"(?P<which>{_POSITION}(?:(?:和|跟|、|还有)?{_POSITION}){{0,5}}|"
    rf"第{_NUMERAL}(?:(?:和|跟|、)第?{_NUMERAL}){{1,5}}张(?:图|图片|截图)?)"
    r"(?P<after>(?:还|还是|也)?(?:没(?:有)?(?:收到|看到|看见|到)|看不到|收不到|漏了|呢)"
    r"|(?:请|麻烦)?(?:给我|再|重新|单独|只)?(?:补发|重发|发送|发过来|发给我|发我|发)(?:一次|一遍|一下)?)?"
    r"(?:吧|啊|呀)?")


def _ordinal(value):
    if value=="最后一":
        return -1
    if value.isdecimal():
        return int(value)
    return "零一二三四五六七八九十".index(value.replace("两","二"))


def without_extras(text):
    """Only strip a complete exclusion of links or ZIPs from a positive image request."""
    if len(text)>256 or not _PHOTO.search(text) or not _EXCLUDE_EXTRA.search(text):
        return text
    pieces=re.split(r"[，,。；;！!]",text)
    keep=[p for p in pieces if not _EXCLUDE_EXTRA.fullmatch(p.strip())]
    cleaned="，".join(keep)
    cleaned=re.sub(r"(发我|发给我|发过来)(?:不要|别|不用)打包了?$",r"\1",cleaned)
    return cleaned if _PHOTO.search(cleaned) else text


_FORMATS={"pdf":{".pdf"},"word":{".doc",".docx"},"excel":{".csv",".xls",".xlsx"},
          "ppt":{".ppt",".pptx"}}


def kind(text):
    if re.search(r"(?:报告|报表|文件|表格|文档|附件)的?(?:页面)?截图",text) and not _ZIP.search(text):
        return "images"
    if re.search(r"(?:图|照片|文件|附件)的?(?:压缩包|zip)",text,re.I):
        return "archive"
    if ("图" in text or _PHOTO.search(text)) and not (_ZIP.search(text) or _FILE.search(text)):
        return "images"
    if _ZIP.search(text) and not (_PHOTO.search(text) or _FILE.search(text)):
        return "archive"
    if not _ZIP.search(text) and not _PHOTO.search(text):
        formats=[name for name in _FORMATS if name in text.lower()]
        if len(formats)==1:
            return formats[0]
    return "all"


def resend(text):
    if len(text)>80:
        return None
    text=re.sub(r"(?<=[\d一二三四五六])[，,]\s*(?=第?[\d一二三四五六])","、",text)
    compact=_compact(without_extras(text))
    if match:=_RECEIVED.fullmatch(compact):
        part=match["one"] or match["two"]
        n=_ordinal(part[1:])
        numbers=tuple(range(1,n+1)) if n and part.startswith("前") else (n,)
        return Followup("images",received=numbers)
    if _COUNT_ONLY.fullmatch(compact):
        return Followup("images",ambiguous=True)
    if match:=_TAIL.fullmatch(compact):
        n=_ordinal(match[1])
        return Followup("images",True,tuple(range(-n,0)) or (0,))
    if match:=_NUMBERED.fullmatch(compact):
        numbers=tuple(_ordinal(i) for i in _ORDINALS.findall(match["which"]))
        return Followup("images","发" in compact,numbers)
    if re.fullmatch(r"(?:剩下|其余|其他)的(?:图片|附件)?呢",compact):
        return Followup("same",pending_only=True)
    category=kind(compact) if re.search(r"图|截屏|照片|压缩包|附件|文件|zip",compact,re.I) else "same"
    if _MISSING.fullmatch(compact):
        return Followup(category)
    if _URGE.fullmatch(compact) or re.fullmatch(
            r"(?:请|帮我|麻烦)?(?:重发|补发|重新发|再发)(?:一次|一遍|一下|给我|过来)?(?:吧|啊)?",compact):
        return Followup(category,explicit=True)
    if not _RESEND.fullmatch(compact) or "发" not in compact:
        return None
    if not re.search(r"图|照片|附件|文件|压缩包|zip|下载|链接|对话|微信|重发|补发|没收到|直接发",compact,re.I):
        return None
    return Followup(category,explicit=True)


@dataclass(frozen=True)
class PendingChoice:
    """Only a named earlier delivery or numbers from a displayed list."""
    numbers: tuple[int,...] = ()
    photos: Followup | None = None
    count: int = 0


_PRIOR = re.compile(
    r"(?:请|麻烦)?(?:帮我|给我)?(?:把|将)?(?P<verb>补发|重发|再发)?"
    r"(?:之前|此前|先前|上次(?=那)|上回(?=那))的?(?:那(?:一?批|(?P<count>[一二两三四五六几1-6])张))?"
    r"(?P<what>截图|图片|照片|原图|图|附件)?(?P<tail>.*)")


def pending_choice(text):
    if len(text)>80:
        return None
    text=re.sub(r"(?<=[\d一二两三四五六])(?:[,，]|\s+)\s*(?=第?[\d一二两三四五六])","、",text)
    cmd=_compact(text)
    if cmd in ("待发","待发附件","待发送附件","查看附件","查看待发","查看待发附件","还有哪些附件没发"):
        return PendingChoice()
    n=r"(?:\d{1,3}|[一二两三四五六])"
    if match:=re.fullmatch(rf"补发?({n}(?:(?:、|和|跟){n}){{0,5}})",cmd):
        return PendingChoice(tuple(dict.fromkeys(map(_ordinal,re.findall(n,match[1])))))
    match=_PRIOR.fullmatch(cmd)
    if not match:
        return None
    tail=match["tail"]
    if tail in ("","呢","没收到","没发完","还有吗","发我","发给我","发过来"):
        return PendingChoice() if match["what"] or match["count"] else None
    photos=resend((match["verb"] or "")+tail)
    if photos and (photos.positions or photos.received or photos.ambiguous):
        count=match["count"]
        return PendingChoice(photos=photos,count=_ordinal(count) if count and count!="几" else 0)
    return None


def declined(text):
    return bool(_DECLINE.search(without_extras(text)) or _MENTION.search(text))


def requested(text):
    if declined(text) or re.search(r"怎么|如何|为什么",text):
        return None
    text=without_extras(text)
    if not re.search(r"发我|发给我|给我发|发到微信|发过来|回传|发来|发送|发一下|给我看|给我瞧|让我看|截[个张]图|发[一两几三]?张",text):
        return None
    if _PHOTO.search(text) or _ZIP.search(text) or _FILE.search(text):
        return kind(text)
    return None


def screenshot_folder(text,root,ident):
    """A direct request can authorize just the screenshots made for this reply."""
    if (declined(text) or len(text)>128 or not re.search(r"截[张个]?图|截屏",text)
            or not re.search(r"发我|发给我|发到微信|给我发|发过来|发来|直接回传",text)
            or re.search(r"[\n\r\x60「」“”‘’<>：:？?]|能不能|提示词|示例|假如|如果|比如|翻译|原文|改写|权限|自动发",text)):
        return None
    target=root/"微信交付"/("截图-"+ident)
    try:
        if target.resolve()!=target or target.parent.is_junction() or target.parent.is_symlink():
            return None
        target.mkdir(parents=True,exist_ok=False)
        return target
    except (OSError,RuntimeError,ValueError):
        return None


def fresh_screenshots(folder,files):
    if not folder or not files:
        return False
    from PIL import Image
    for name,digest in files:
        path=Path(name)
        if path.parent!=folder or path.suffix.lower() not in {".png",".jpg",".jpeg"}:
            return False
        try:
            if fingerprint(path)!=digest:
                return False
            with Image.open(path,formats=["PNG","JPEG"]) as image:
                image.verify()
        except (Notice,OSError,ValueError,RuntimeError,SyntaxError,Image.DecompressionBombError):
            return False
    return True


def unlinked_screenshots(folder,root):
    """Only the one empty output folder created for this turn. Never search a project."""
    if not folder or folder.parent!=root/"微信交付":
        return [],0
    try:
        if (folder.parent.is_junction() or folder.parent.is_symlink() or folder.is_junction()
                or folder.is_symlink() or folder.resolve(strict=True)!=folder):
            return [],1
        paths=list(islice(folder.iterdir(),MAX_FILES*4+1))
    except (OSError,RuntimeError,ValueError):
        return [],1
    if len(paths)>MAX_FILES*4:
        return [],1
    files=[]
    skipped=0
    for path in sorted(paths):
        if path.suffix.lower() not in (".png",".jpg",".jpeg") or path.name.startswith((".","~")):
            continue
        try:
            checked=_inside(str(path),root)
            if checked is not None:
                entry=[str(checked),fingerprint(checked)]
                if fresh_screenshots(folder,[entry]):
                    files.append(entry)
                    if len(files)>MAX_FILES:
                        return [],len(files)
                    continue
        except (Notice,OSError,RuntimeError,ValueError):
            pass
        skipped+=1
    return files,skipped


def choose(files,category):
    suffixes={"images":IMAGE_SUFFIXES,"archive":ARCHIVES}.get(category,_FORMATS.get(category))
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
            # An explicit download caption is equivalent to a Markdown link.
            # Preserve ordinary code spans, bare paths and directory diagnostics.
            prefix=match.string[max(0,match.start()-20):match.start()]
            caption=bool((bare and re.search(r"下载|图片|截图|附件|文件|压缩包",match[0].split(bare,1)[0]))
                         or re.search(r"(?:下载链接|点击下载|下载|附件)[：: \t]*$",prefix))
            if (not quoted and not caption) or Path(unquote(inline)).suffix.lower() not in OUTPUTS:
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


def previous(records,root,thread):
    """Only this thread's last answer, or its immediate pre-RC3 false receipt."""
    if not thread:
        return [],None,False
    skipped_receipt=False
    for record in records:
        if (record.get("scope")!="weixin" or record.get("provider")!="codex"
                or record.get("thread")!=thread or Path(record["root"])!=root):
            continue
        if record.get("outcome")!="ok":
            return [],None,False
        if "artifacts" in record:
            return record["artifacts"],record,False
        # Older replies contain Markdown only. Pin current bytes and always ask
        # the owner before sending anything recovered from such a record.
        text=record.get("result","")
        _,files,_=references(text,root)
        if files:
            return files,None,True
        if skipped_receipt or not _CLAIM.search(text):
            break
        skipped_receipt=True
    return [],None,False
