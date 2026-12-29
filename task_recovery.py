"""Origin-scoped, durable holds. No task is submitted by a recovery prompt."""
from pathlib import Path
import threading
import time

from task_attachments import agrees_to_files, resend
from task_files import Notice


MAX_WAIT = 15 * 60
PROMPT_TTL = 5 * 60
MAX_HELD = 64
PROMPT_RETRY = (5, 20, 60)


def route(ctx):
    return ctx.get("route") if isinstance(ctx, dict) else None


def same_scope(row, provider, origin):
    return row.get("provider", "codex") == provider and route(row["ctx"]) == origin


def pause(row, reason, **info):
    row.update(state="held", hold=reason, **info)


def barrier(row, rows, now):
    """Check just the dependency this row was queued behind, not older incidents."""
    if row.get("job") or row["state"] != "waiting":
        return None
    age = now - row.get("approved_at", row.get("created", 0))
    if age > MAX_WAIT or age < -60:
        return "age"
    if row.get("switch") or row.get("approved_at"):
        return None
    parent = rows.get(row.get("depends_on"))
    if parent and (parent["state"] in ("interrupted", "held", "cancelled") or parent.get("uncertain")):
        return "dependency"
    return None


def restore(journal):
    """Migrate pre-dependency snapshots once. Never infer a new link after restart."""
    tail = {}
    changed = False
    now = time.time()
    rows = {r["id"]: r for r in journal.rows.values()}
    for row in rows.values():
        if row["state"]=="outbox" and row.get("submitting"):
            # sendmessage may have been accepted right before process loss.
            row.update(file_warning=True,unconfirmed=row.pop("submitting"))
            row.pop("retry_at",None)
            changed=True
        if row["state"] not in ("interrupted", "held", "waiting") or row.get("job"):
            continue
        selection = (row.get("provider", "codex"), row.get("selection"))
        if row["state"] == "waiting" and "depends_on" not in row:
            row["depends_on"] = tail.get(selection)
            changed = True
        reason = barrier(row, rows, now)
        if reason:
            pause(row, reason)
            changed = True
        tail[selection] = row["id"]
    return changed


class HeldWork:
    """Choices expire with time, channel, selection, or application lifetime."""
    def __init__(self, chat):
        self.chat = chat
        self.sent = {}
        self.last_file_prompt = None
        self.failures = {}
        self.prompt_lock = threading.Lock()

    def rows(self, origin):
        c = self.chat
        return [r for r in c.journal.by_state("held") if same_scope(r, c.provider, origin)
                and (not r.get("file_reply") or (not c.changing_selection() and c.current_delivery(r,origin)))]

    def advance(self, parent):
        """A dependent item remains paused after its exact predecessor was confirmed."""
        c=self.chat
        for row in self.rows(route(parent["ctx"])):
            if row.get("hold")=="dependency" and row.get("depends_on")==parent["id"]:
                row.update(hold="follow",root=str(c.root),thread=c.thread_id,selection=c.selection)
                self.sent.pop(row["id"],None)
                c.wake.set()

    def prompt(self, row):
        c = self.chat
        reason = row["hold"]
        if reason == "export":
            if row.get("file_reply"):
                names="\n".join("· "+Path(name).name for name,_ in row["offered_files"])
                return ("发给你吗？\n"+names+
                        "\n回「好」或「发送」仅发这次。「允许」授权本项目。")
            target=row["export_target"]
            if row["outside"]:
                return f"这是当前项目以外的文件。仅本次发到微信？\n{target}\n回复「发送」或「取消」。"
            name=Path(row["root"]).name or row["root"]
            request=target if row["export_digest"] else (
                "该定时任务每次生成的文件" if row["text"].startswith("定时 ") else "本次任务生成的文件")
            return (f"允许项目「{name}」按你的指令回传文件到微信？\n{request}\n"
                    "回复「允许」或「取消」。切换项目后失效。")
        if reason == "moved":
            new = Path(row["moved_to"])
            old = Path(row["root"])
            a, b = new.name or str(new), old.name or str(old)
            if a == b:
                a, b = str(new), str(old)
            return (f"电脑端的会话目录已改变，任务未执行。\n"
                    f"1　跟随「{a}」\n2　在「{b}」新开会话\n也可回复「取消」。")
        label = {"offline":"离线期间收到", "dependency":"上一项未确认，后续任务已暂停",
                 "follow":"上一项已完成，后续任务待确认","channel":"原渠道已恢复，任务待确认",
                 "age":"等待超过时限，已暂停"}.get(reason, "任务已暂停")
        preview = " ".join(c._safe_text(row.get("text", "")).split())[:95] or "微信附件"
        name = Path(row.get("root") or c.root).name
        return f"{label} · {name}\n「{preview}」\n回复「继续」执行这一条，或「取消」放弃。"

    def notify(self, force=False, only=None):
        c = self.chat
        if not c.online.is_set() or c.stopped() or not self.prompt_lock.acquire(False):
            return
        try:
            with c.lock:
                pending=c.journal.by_state("held")
                origins = {route(r["ctx"]) for r in pending}
                known = {r["id"] for r in pending}
                for tracker in (self.sent,self.failures):
                    for stale in tracker.keys()-known:
                        tracker.pop(stale,None)
            for origin in origins:
                if only is not None and origin != route(only):
                    continue
                with c.lock:
                    rows = self.rows(origin)
                    if not rows:
                        continue
                    row = rows[0]
                    stamp = self.sent.get(row["id"])
                    attempts,due=self.failures.get(row["id"],(0,0))
                    if not force and (stamp is not None or time.monotonic()<due):
                        continue
                    ctx = row["ctx"] if origin else c.context or row["ctx"]
                    msg = self.prompt(row)
                ok=c.reply(ctx, msg)
                with c.lock:
                    if c.journal.rows.get(row["key"]) is not row or row["state"]!="held":
                        continue
                    if ok:
                        self.sent[row["id"]] = time.monotonic()
                        if origin is None:
                            self.last_file_prompt=row["id"] if row.get("file_reply") else None
                        self.failures.pop(row["id"],None)
                    else:
                        if force:
                            attempts=0
                        wait=PROMPT_RETRY[attempts] if attempts<len(PROMPT_RETRY) else float("inf")
                        self.failures[row["id"]]=(attempts+1,time.monotonic()+wait)
        finally:
            self.prompt_lock.release()

    def handle(self, cmd, ctx, key):
        """A reply consumes one delivered choice, never a later or unrelated menu."""
        c = self.chat
        retry=resend(cmd) if not isinstance(ctx,dict) else None
        yes=not isinstance(ctx,dict) and agrees_to_files(cmd)
        with c.lock:
            last_prompt=self.last_file_prompt
            if not isinstance(ctx,dict):
                self.last_file_prompt=None
        if not yes and not retry and cmd not in ("1", "2", "跟随", "留在原目录", "继续", "确认", "取消", "放弃", "待确认","允许","发送"):
            return False
        origin = route(ctx)
        with c.lock:
            rows = self.rows(origin)
            if not rows:
                return False
            row = rows[0]
            moved = row["hold"] == "moved"
            exporting = row["hold"] == "export"
            prepared=exporting and bool(row.get("file_reply"))
            if prepared and c.incoming and cmd not in ("取消","放弃","待确认"):
                return False
            if prepared and yes and last_prompt!=row["id"]:
                # A bare "好" after an unrelated message cannot grant file access.
                yes=False
            if (retry or (yes and cmd!="确认")) and not prepared:
                return False
            if not exporting and cmd in ("允许","发送"):
                return False
            if not moved and cmd in ("1","2","跟随","留在原目录"):
                return False
            choice = cmd in ("1","2","跟随","留在原目录")
            cancel = cmd in ("取消","放弃")
            previous = self.sent.get(row["id"])
            if moved and choice and cmd.isdecimal():
                picker=c.picker(ctx)
                if any(menu and menu[1] is not None and (previous is None or menu[1]>previous)
                       for menu in (picker.menu,picker.sessions)):
                    return False
            # A delivery complaint is not approval for a pending offer.
            once=prepared and (yes or cmd=="发送" or (retry and retry.explicit))
            grant = "发送" if row.get("outside") else "允许"
            refresh = (cmd == "待确认" or (moved and not choice and not cancel)
                       or (exporting and cmd!=grant and not once and not cancel)
                       or previous is None or time.monotonic() - previous >= PROMPT_TTL)
            selected=None
            if prepared and retry and once and not refresh:
                try:
                    selected=retry.select(row["offered_files"])
                except Notice:
                    selected=[]
            if refresh:
                result = None
            elif cancel:
                c.journal.finish(row, "cancelled")
                self.sent.pop(row["id"], None)
                result = "已取消附件发送。" if prepared else "已取消，任务未执行。"
            elif c.active or c.session_wait or c.pending.unfinished_tasks:
                result = "还有任务在处理，请在队列空闲后选择。"
            elif (row["selection"] != c.selection or row.get("thread") != c.thread_id
                    or not row.get("root") or Path(row["root"]) != c.root or c.blocked or c.reselect):
                result = "项目或会话已变更，任务未执行。回复「取消」放弃这条任务。"
            elif selected==[]:
                result="这批附件里没有你指定的文件。"
            else:
                row.update(state="waiting", approved_at=time.time(), ctx=ctx, depends_on=None)
                row.pop("hold", None)
                if moved:
                    row["decision"] = "follow" if cmd in ("1","跟随") else "new"
                if exporting:
                    row["export_ok"]=True
                    if prepared:
                        row["once"]=once
                        if selected:
                            row["offered_files"]=selected
                self.sent.pop(row["id"], None)
                result = ""
            # Make the choice and its receipt durable together. A repeated reply
            # cannot accidentally release the next paused task after a crash.
            c.journal.receipt(key)
            c.store()
            if result == "":
                c.pending.put_nowait(c.request(row))
                c.feedback.watch(row)
                c.wake.set()
        if result:
            c.reply(ctx, result)
        if refresh or cancel:
            self.notify(force=True, only=ctx)
        return True
