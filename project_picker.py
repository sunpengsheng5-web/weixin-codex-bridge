"""Single-use local project menu for one paired chat. No model output enters here."""
from itertools import count
from pathlib import Path
import re
import secrets
import time

PAGE_SIZE = 10
TTL = 300
_LIST = re.compile(
    r"(?:请)?(?:帮我|给我)?(?:项目|项目列表|项目清单|所有项目|全部项目|(?:列出|显示|查看|看看|有哪些)(?:一下)?(?:本机|我的)?(?:所有|全部)?项目(?:列表|目录)?|(?:我|本机)?有哪些项目|/projects)"
    r"(?:\s*(?:第\s*)?(\d+)\s*页?)?[。？?！!]?")
_STALE = "编号已失效。发「项目列表」重新选，或直接说要去哪个项目。"
_PREFIX = re.compile(
    r"^(?:麻烦|请)?(?:你)?(?:帮我|给我|带我|我要|我想|我们)?(?:直接|现在|正式)?"
    r"(?:(?:把|将)?(?:当前)?(?:微信端|微信)?(?:的)?(?:工作目录|工作区|项目|目录))?"
    r"(?:切换至|切换到|切回到?|切到|换到|转到|切至|进入|切换项目|切换目录|切换|进|去)"
    r"(?:一下)?(?:到|至)?\s*")
_NUMBER = re.compile(r"(?:第\s*)?([0-9]{1,6}|[一二三四五六七八九十])\s*(?:号|个)?(?:项目|目录)?")
_CONTROL = re.compile(r"(?:切换|切换会话|继续会话|/resume)\s+(?:[0-9]+|[0-9a-fA-F-]{32,36})")


def intent(cmd, in_menu=False):
    """Recognize an owner request, never a path embedded in an assistant answer."""
    if _LIST.fullmatch(cmd) or cmd in ("上一页","下一页"):
        return None
    if re.match(r"^(?:切换目录|切换项目)\s+['\"“]?(?:[A-Za-z]:|[.~/\\])",cmd):
        return None  # Preserve explicit path commands, including relative paths.
    if re.match(r"^切换目录\s+",cmd) and not re.match(r"^切换目录\s+(?:到|至)",cmd):
        return None
    if cmd.startswith(("切换会话","继续会话","切换对话")):
        return None
    if _CONTROL.fullmatch(cmd) and not (in_menu and re.fullmatch(r"切换\s+\d+",cmd)):
        return None
    primary, follow = (re.split(r"[，,。；;\n]",cmd,maxsplit=1)+[""])[:2]
    primary=primary.strip().rstrip("！!")
    verb=_PREFIX.match(primary)
    if not verb and not (in_menu and _NUMBER.fullmatch(primary)):
        return None
    target=primary[verb.end():].strip() if verb else primary
    if not target or target.startswith(("会话 ","对话 ")) or target=="目录":
        return None
    if verb and verb[0].endswith(("去","进")) and target.startswith((
            "看看","看","找","查","搜","做","写","帮","分析","整理","访问",
            "行","度","程","化","掉","除","重","年","步","一步","入")):
        return None
    target=re.sub(r"(?:里面|里)?(?:吧|一下|就行)?$","",target).strip(" \"“”「」‘’")
    if not target:
        return None
    return target,follow.strip()


def matches(projects, name):
    def key(s):
        return "".join(s.casefold().split())
    term=key(name)
    if re.match(r"^[a-z]:[\\/]",term):
        return [(Path(name),0)]
    exact=[row for row in projects if key(row[0].name)==term]
    if exact:
        return exact
    if len(term)>=2:
        partial=[row for row in projects if term in key(row[0].name)]
        if partial:
            return partial
    term=re.sub(r"(?:那个|这个|的)?(?:项目|目录|文件夹)$","",term)
    if len(term)<2:
        return []
    return [row for row in projects if term in key(row[0].name)]


class ProjectPicker:
    def __init__(self):
        self.sequence = count(secrets.randbits(64))
        self.menu = None

    def received(self):
        # Count immediate controls too. A queued reply can predate actual delivery.
        menu=self.menu
        return next(self.sequence), menu[0] if menu and menu[1] is not None else None

    def delivered(self, receipt):
        menu=self.menu
        if menu and receipt and menu[0]==receipt[0] and menu[1] is None:
            self.menu=(menu[0],time.monotonic(),*menu[2:])

    def handle(self, cmd, receipt, catalog, root):
        previous, self.menu = self.menu, None
        number, seen = receipt
        listing = _LIST.fullmatch(cmd)
        choice = intent(cmd, previous is not None or seen is not None)
        chosen = _NUMBER.fullmatch(choice[0]) if choice else None
        projects = None
        heading = ""
        follow = ""
        paging = cmd in ("上一页", "下一页")
        if listing:
            raw = listing[1] or "1"
            page = int(raw) if len(raw) <= 5 else 0
        elif chosen or (previous and (cmd.isdecimal() or paging)):
            if not previous:
                return _STALE
            serial, sent, page, paths, projects, follow = previous
            if (sent is None or number != serial + 1 or seen != serial
                    or time.monotonic() - sent >= TTL):
                return _STALE
            if not paging:
                raw = chosen[1] if chosen else cmd
                if not raw.isdecimal():
                    raw = str("一二三四五六七八九十".index(raw)+1)
                target = paths.get(int(raw)) if len(raw) <= 6 else None
                if target is None:
                    return "编号不在刚显示的这一页，请重新发「项目列表」。"
                return target,(choice[1] if choice else "") or follow
            page += 1 if cmd == "下一页" else -1
        elif choice:
            name, follow = choice
            projects = matches(catalog.projects(),name)
            if len(projects)==1:
                return projects[0][0],follow
            if not projects:
                return "没找到对应的项目，任务已暂停。发「项目」看看有哪些可选项。"
            page = 1
            heading = "有多个匹配项，回复编号选择。"+("选好后会继续刚才的任务。" if follow else "")+"\n"
        else:
            return False

        # Failed delivery must never authorize a number or pass it to Codex.
        self.menu = (number, None, page, {}, [], "")
        if projects is None:
            projects = catalog.projects()
        pages = (len(projects) + PAGE_SIZE - 1) // PAGE_SIZE
        if not projects:
            return f"当前目录  {root}\n本机会话中没有可列出的项目。"
        if not 1 <= page <= pages:
            return f"页码超出范围，共 {pages} 页。请发「项目列表 1」查看。"
        start = (page - 1) * PAGE_SIZE
        lines = [heading+f"本机项目 · 共 {len(projects)} 个 · 第 {page}/{pages} 页",
                 f"当前目录  {root}"]
        paths = {}
        for i, (path, total) in enumerate(projects[start:start+PAGE_SIZE], start+1):
            paths[i] = path
            lines.append(f"{i}. {path.name or path.drive} · {total} 个会话\n    {path}")
        lines.append(f"5 分钟内回复编号即可切换。也可以直接说「切到{projects[start][0].name}」。")
        if pages > 1:
            lines.append("发「下一页」「上一页」翻页，或发「项目列表 2」指定页码。")
        self.menu = (number, None, page, paths, projects, follow)
        return "\n".join(lines)
