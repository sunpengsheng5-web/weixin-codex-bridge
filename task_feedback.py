"""Short-lived receipts for the paired Weixin owner, never history or repeatable work."""
from dataclasses import dataclass
import hashlib
import threading
import time

from ilink import Expired
from task_ledger import NAMES

# Known states wake the worker immediately. Only a local command still being
# classified gets a short chance to answer with the result or refusal itself.
PREPARING_AFTER = .25


def progress_step(elapsed):
    # 30s, 90s, 3 minutes and every 3 minutes thereafter. Skip missed steps.
    return int(elapsed>=30)+int(elapsed>=90)+int(max(0,elapsed)//180)


@dataclass
class Watch:
    ident: str
    received: float
    preparing: bool = False
    last: str = ""
    sent_at: float = 0
    checked: float = float("-inf")
    failed: str = ""
    retry_at: float = 0


class TaskFeedback:
    """Observe the durable FIFO from a separate thread. Never hold the task lock over HTTP."""
    def __init__(self, chat):
        self.chat=chat
        self.wake=threading.Event()
        self.watches={}

    def watch(self,row,*,preparing=False):
        # Called with Tasks.lock, strictly after the queue snapshot has been saved.
        if row.get("job") or isinstance(row["ctx"],dict) or not row["ctx"]:
            return
        key=row["key"]
        if not preparing or key not in self.watches:
            self.watches[key]=Watch(row["id"],time.monotonic())
        self.watches[key].preparing=preparing
        self.wake.set()

    def observed(self,requested_at):
        """Don't repeat a progress report just requested by the owner."""
        with self.chat.lock:
            for key,watch in self.watches.items():
                row=self.chat.journal.rows.get(key)
                if (watch.preparing and watch.received<=requested_at and row
                        and row["state"] in ("waiting","running")):
                    watch.checked=requested_at

    def project_announced(self,row):
        with self.chat.lock:
            if watch:=self.watches.get(row["key"]):
                watch.last="project"

    def preparing_status(self):
        for key,watch in self.watches.items():
            row=self.chat.journal.rows.get(key)
            if not watch.preparing or not row or row["state"] not in ("waiting","running"):
                continue
            if row.get("items"):
                return "正在接收附件"
            if "attempt" not in row and not self.chat.transient_command(row["text"].strip()):
                return "已收到，正在准备"
        return ""

    def _notice(self,row,watch,now):
        c=self.chat
        age=now-watch.received
        if not watch.preparing:
            if c.active or c.session_wait or age>=PREPARING_AFTER:
                return "queue","已收到，正在排队。"
            return
        if row["state"]=="outbox":
            if (row.get("files") and not row.get("superseded") and not c.paused_files(row)
                    and (age>=60 or (not watch.last and age>=PREPARING_AFTER))):
                progress=c.file_progress() if c.active_files() is row or c.pending_files() is row else ""
                if progress:
                    return "upload",progress+"。"
            return
        if c.session_wait:
            if not c.session_wait.is_set():
                step=progress_step(now-c.started)
                if step:
                    return f"wait-{step}",c._running_report(row["ctx"],automatic=True)
                return "wait","已收到，电脑端正在使用这个会话，空闲后自动继续。"
            return
        attempt=row.get("attempt")
        if attempt:
            if not c.active or c.cancelled:
                return
            step=progress_step(now-c.started)
            if step:
                return f"progress-{step}",c._running_report(row["ctx"],automatic=True)
            if watch.last in ("prepare","project"):
                return
            prefix=f"任务 #{attempt['number']}"
            if watch.last=="queue" or watch.last.startswith("wait"):
                if now-watch.sent_at<1:
                    return
                return "start",f"{prefix} 开始处理。"
            name=NAMES[attempt["provider"]]
            stage=f"{name} 正在处理" if attempt.get("submission")=="submitted" else f"正在启动 {name}"
            return "start",f"已收到，{prefix} {stage}。"
        if watch.last in ("queue","project") or watch.last.startswith("wait"):
            return
        if row.get("items"):
            return "prepare","已收到消息，正在接收附件。"
        if age>=PREPARING_AFTER:
            return "prepare","已收到，正在准备。"

    def _next(self,now):
        c=self.chat
        for key,watch in list(self.watches.items()):
            row=c.journal.rows.get(key)
            if (not row or row["id"]!=watch.ident or row["state"] not in ("waiting","running","outbox")
                    or (row["state"]=="outbox" and (not row.get("files") or row.get("file_warning")
                                                   or row.get("superseded")))):
                self.watches.pop(key,None)
                continue
            if c.stopped() or not c.online.is_set():
                continue
            notice=self._notice(row,watch,now)
            if not notice:
                continue
            stage,message=notice
            if watch.last==stage or (watch.failed==stage and now<watch.retry_at):
                continue
            if now-watch.checked<12 and stage!="wait":
                watch.last=stage
                continue
            return row,watch,stage,message

    def pump(self):
        c=self.chat
        with c.lock:
            pending=self._next(time.monotonic())
            if not pending or not c.outgoing.acquire(False):
                return
        row,watch,stage,message=pending
        expired=False
        try:
            if c.stopped() or not c.online.is_set():
                return
            # Reuse the client ID only for a still-current retry. Keep the final reply independent.
            seed=f"{c.owner_key}:{watch.ident}:feedback:{stage}"
            ident="weixin-codex-"+hashlib.sha256(seed.encode()).hexdigest()[:32]
            c.sender.send(c.peer,row["ctx"],message,client_id=ident,timeout=3)
            c.last_delivery=int(time.time())
            watch.last=stage
            watch.sent_at=time.monotonic()
        except Expired:
            expired=True
        except (OSError,RuntimeError):
            watch.retry_at=float("inf") if watch.failed==stage else time.monotonic()+5
            watch.failed=stage
        finally:
            c.outgoing.release()
        if expired:
            c.connection(False,expired=True)

    def run(self):
        while not self.chat.stopped():
            self.wake.clear()
            try:
                self.pump()
            except Exception:
                self.chat.activity("微信","未能发送任务进度")
            self.wake.wait(.4 if self.watches else 30)
