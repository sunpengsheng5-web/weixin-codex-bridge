"""Durable channel intake, original-route acknowledgements and bounded redelivery."""
import hashlib
import json
from pathlib import Path
import time

from bridge import chunks
from ilink import Expired
from media import TransferCancelled, UploadInterrupted
from task_attachments import Followup, choose, clean_claims, references, requested
from task_files import Notice, fingerprint
from task_recovery import MAX_HELD, pause, route as route_of

TEXT_RETRY = (5, 20, 60)
UPLOAD_RETRY = (3, 12, 30)
MAX_STAGED = 256
MAX_RESULTS = 64


def file_order(row):
    """Older releases retained the original links and the unsent suffix separately."""
    if row.get("file_batch"):
        return row["file_batch"]
    pending=row["files"]
    sent=row.get("image_count",0)+row.get("file_count",0)
    attempt=row.get("attempt",{})
    if sent and attempt.get("artifacts"):
        files=choose(attempt["artifacts"],requested(attempt.get("title","")))
        if len(files)==sent+len(pending) and all(entry in files for entry in pending):
            return files
    return list(pending)


def missing_receipts(row):
    names=set(row.get("missing_receipts",()))
    if row.get("unconfirmed"):
        names.add(row["unconfirmed"])
    elif (row.get("file_warning") and "file_version" not in row
          and not row.get("upload_retries") and row.get("files")):
        # RC3 stopped at the first unconfirmed sendmessage, without a filename.
        names.add(row["files"][0][0])
    return [name for name,_ in row.get("files",()) if name in names]


def reopen_named_files(row,wanted,batch):
    """An owner can report a specific missing photo even after API acceptance."""
    for entry in wanted:
        name=entry[0]
        kind=row.get("accepted_types",{}).get(name)
        if entry not in row.get("accepted_files",()) or kind not in ("image","file"):
            continue
        row["accepted_files"].remove(entry)
        row[kind+"_count"]-=1
        row["files"].append(entry)
        # Only a new copy of a confirmed item gets a new id. Retry the same
        # ambiguous request with its previous id across retries and restarts.
        copies=row.setdefault("copies",{})
        copies[name]=copies.get(name,0)+1
    row["files"].sort(key=batch.index)


def channel_key(route, mid):
    digest = json.dumps([route, str(mid)], ensure_ascii=False).encode()
    return "channel:" + hashlib.sha256(digest).hexdigest()


class Delivery:
    def changing_selection(self):
        return any(r.get("switch") and r["id"]!=self.selection
                   for r in self.journal.rows.values() if r["state"] in ("waiting","running"))

    def current_delivery(self,row,route,*,include_previous=False):
        """Never use the rotating Weixin token as a project or chat identity."""
        return (not self.blocked and not self.reselect and not row.get("job")
                and (include_previous or not row.get("superseded"))
                and route_of(row["ctx"])==route and row.get("provider","codex")==self.provider
                and row.get("selection")==self.selection and row.get("thread")==self.thread_id
                and row.get("root") and Path(row["root"])==self.root)

    def restore_file_scope(self):
        """Carry the boundary forward when upgrading a pre-RC5 journal or clearing history."""
        for row in self.journal.by_state("held")+self.journal.by_state("outbox"):
            if (not (row.get("files") or row.get("file_reply")) or row.get("job")
                    or isinstance(row["ctx"],dict) or row.get("superseded")):
                continue
            for item in self.ledger.completed:
                if (item.get("scope")!="weixin" or item.get("provider")!=row.get("provider","codex")
                        or item.get("thread")!=row.get("thread") or item.get("outcome")!="ok"
                        or item.get("root")!=row.get("root")):
                    continue
                newer=(item["number"]>row["attempt"]["number"] if "attempt" in row
                       else item.get("started",0)>row["created"])
                if newer:
                    row["superseded"]=True
                    row.pop("retry_at",None)
                break

    def newer_answer(self,row):
        """Disarm older file prompts and retries without deleting their local records."""
        if ("attempt" not in row or row.get("job") or isinstance(row["ctx"],dict)
                or row["attempt"]["provider"]!="codex"):
            return
        self.file_menu=None
        for older in self.journal.by_state("held")+self.journal.by_state("outbox"):
            if (older is not row and (older.get("file_reply") or older.get("files"))
                    and self.current_delivery(older,None) and older["created"]<=row["created"]):
                older["superseded"]=True
                older.pop("retry_at",None)
                self.retry_requests.pop(older["key"],None)
                self.holds.sent.pop(older["id"],None)

    def active_files(self):
        if self.sending_batch is None and not self.retry_requests:
            return None
        return next((r for r in self.journal.by_state("outbox")
                     if (r["id"]==self.sending_batch or (self.sending_batch is None
                         and self.retry_requests.get(r["key"],(None,None))[1]))
                     and r.get("files") and self.current_delivery(r,None,include_previous=True)),None)

    def stop_files(self):
        """Cancel this Weixin batch only, even while an upload is in progress."""
        with self.lock:
            held=next((r for r in reversed(self.holds.rows(None))
                       if r.get("file_reply") and self.current_delivery(r,None)),None)
            active=self.active_files()
            row=active or self.pending_files()
            if held and not active and (not row or held["created"]>row["created"]):
                self.holds.sent.pop(held["id"],None)
                self.journal.finish(held,"cancelled")
            elif row:
                self.retry_requests.pop(row["key"],None)
                self._archive(row)
            else:
                return "当前没有待发送的附件。"
            self.store()
            return "已停止发送这批附件。"

    def paused_files(self,row):
        return bool(row.get("file_warning") and row["id"]!=self.sending_batch)

    def desktop_files(self,batch):
        """Owner preview. A filename never goes into the status or activity log."""
        with self.lock:
            row=next((r for r in self.journal.by_state("outbox") if r["id"]==batch and r.get("files")
                      and not r.get("job") and not isinstance(r["ctx"],dict)),None)
            if not row:
                raise Notice("附件列表已更新。")
            original=file_order(row)
            entries=tuple((i,Path(name).name) for i,(name,digest) in enumerate(original,1)
                          if [name,digest] in row["files"])
            unknown=missing_receipts(row)
            root=Path(row["root"])
            return dict(batch=batch,project=root.name or root.drive,entries=entries,
                        unknown=tuple(i for i,(name,_) in enumerate(original,1) if name in unknown),
                        paused=self.paused_files(row),current=self.pending_files() is row,
                        same_chat=(not self.changing_selection()
                                   and self.current_delivery(row,None,include_previous=True)),
                        created=row["created"],
                        selection=self.selection,version=row.get("file_version",0))

    def desktop_update_files(self,preview,numbers=None):
        with self.lock:
            batch=preview["batch"]
            if self.desktop_files(batch)!=preview:
                raise Notice("附件或会话已变化，请重新查看。")
            row=next(r for r in self.journal.by_state("outbox") if r["id"]==batch)
            if numbers is None:
                self.retry_requests.pop(row["key"],None)
                self._archive(row)
                self.store()
                return "已停止发送这批附件"
            if not preview["paused"] or not preview["same_chat"] or row["key"] in self.retry_requests:
                raise Notice("附件正在发送或会话已变更。")
            available={i for i,_ in preview["entries"]}
            if not numbers or any(type(n) is not int or n not in available for n in numbers):
                raise Notice("请选择待发附件。")
            self._queue_preview(row,preview,Followup("all",True,tuple(numbers)))
            return "已请求补发所选附件"

    def _queue_preview(self,row,preview,request):
        self.retry_requests[row["key"]]=(request,dict(preview))
        self.retry.set()
        self.wake.set()

    def prior_file_note(self):
        if not self.changing_selection() and any(
                r.get("superseded") and r.get("files") and self.paused_files(r)
                and self.current_delivery(r,None,include_previous=True)
                for r in self.journal.by_state("outbox")):
            return "此前有附件暂停发送，发「待发」查看。"
        return ""

    def _phone_choice(self,choice,menu):
        if self.changing_selection() or self.blocked or self.reselect or self.provider!="codex":
            raise Notice("请先选中原 Codex 会话。")
        if choice.numbers:
            if not menu or not 0<=time.monotonic()-menu[0]<300:
                raise Notice("发「待发」查看当前列表。")
            lookup=menu[1]
            if not all(i in lookup for i in choice.numbers):
                raise Notice("序号不在列表里，发「待发」重新查看。")
            preview=lookup[choice.numbers[0]][0]
            if not all(lookup[i][0] is preview for i in choice.numbers):
                raise Notice("请一次只选同一批附件。发「待发」重新查看。")
            self.desktop_update_files(preview,tuple(lookup[i][1] for i in choice.numbers))
            return "",None
        rows=[r for r in reversed(self.journal.by_state("outbox"))
              if r.get("files") and self.paused_files(r) and r["key"] not in self.retry_requests
              and self.current_delivery(r,None,include_previous=True)]
        if not rows:
            raise Notice("当前会话没有暂停发送的附件。")
        # Only one already-authorized photo batch can be resolved by description.
        # Never match by guessing a filename, scanning the workspace, or opening a held offer.
        request=choice.photos
        if (len(rows)==1 and rows[0].get("superseded") and request and not request.ambiguous
                and not self.incoming and not self.sending_batch and not self.holds.rows(None)):
            row=rows[0]
            batch=file_order(row)
            if (len(choose(batch,"images"))==len(batch) and choice.count in (0,len(batch))
                    and len(batch)==len(row["files"])+row.get("image_count",0)+row.get("reported_count",0)):
                wanted=request.select(batch)
                preview=self.desktop_files(row["id"])
                if request.received:
                    self._queue_preview(row,preview,request)
                else:
                    self.desktop_update_files(preview,tuple(batch.index(item)+1 for item in wanted))
                return "",None
        lookup={}
        lines=[]
        offset=0
        for row in rows:
            preview=self.desktop_files(row["id"])
            lines.append(time.strftime("%m-%d %H:%M",time.localtime(preview["created"])))
            for i,name in preview["entries"]:
                number=offset+i
                lookup[number]=(preview,i)
                flag=" · 未确认" if i in preview["unknown"] else ""
                lines.append(f"{number}  {' '.join(name.split())}{flag}")
            offset+=len(file_order(row))
        if not lookup:
            raise Notice("当前没有可选的附件。")
        first=next(iter(lookup))
        lines.append(f"回「补{first}」补发，多个序号用顿号隔开。" if len(lookup)>1 else f"回「补{first}」补发。")
        return "\n".join(lines),lookup

    def phone_files(self,ctx,choice,menu):
        # Never replay an obsolete selection prompt from the persistent outbox.
        with self.lock:
            self.holds.last_file_prompt=None
            try:
                text,lookup=self._phone_choice(choice,menu)
            except Notice as exc:
                text,lookup=str(exc),None
        if text and self.reply(ctx,text) and lookup:
            with self.lock:
                if self.context==ctx and self.online.is_set():
                    self.file_menu=(time.monotonic(),lookup)

    def file_progress(self,ctx=None,*,compact=False):
        if isinstance(ctx,dict):
            return ""
        row=self.active_files() or self.pending_files()
        if not row:
            return ""
        left=len(row["files"])
        sent=row.get("image_count",0)+row.get("file_count",0)+row.get("reported_count",0)
        if self.paused_files(row):
            if compact:
                return f"发送暂停  {sent}/{sent+left}"
            return f"附件发送已暂停，已确认 {sent}/{sent+left}"
        if row.get("retry_at"):
            seconds=max(1,int(row["retry_at"]-time.time()+1))
            if compact:
                return f"附件重试  {seconds}s"
            return f"还有 {left} 个附件，{seconds} 秒后自动重试"
        if compact:
            return f"发送附件  {sent}/{sent+left}"
        return f"正在发送附件，已确认 {sent}/{sent+left}"

    def results_full(self,origin):
        return self.delivery_count(origin)>=MAX_RESULTS

    def bind_channels(self,hub):
        with self.lock:
            self.hub=hub
            self.channels_ready.set()
            self.prune_routes()
            self.retry_routes.update(route_of(row["ctx"]) for row in self.journal.by_state("outbox")
                                     if isinstance(row["ctx"],dict))
            if self.retry_routes:
                self.retry.set()
                self.wake.set()

    def can_execute(self,route):
        hub=self.hub
        return not route or bool(hub and getattr(hub,"can_execute",hub.owns)(route))

    def _archive(self,row):
        """Only the local owner may keep this record. Remove any remote cache."""
        origin=route_of(row["ctx"])
        self.ledger.finish(row,archived=True)
        self.journal.finish(row,"cancelled")
        result=row.get("result")
        provider=row.get("provider","codex")
        if provider==self.provider:
            if origin and self.channel_results.get(origin)==result:
                self.channel_results.pop(origin,None)
            elif not origin and self.last_result==result:
                self.last_result=""
        else:
            profile=self.profiles.get(provider,{})
            cache=profile.get("channel_results",{})
            if origin and cache.get(origin)==result:
                cache.pop(origin,None)
            elif not origin and profile.get("last")==result:
                profile["last"]=""

    def desktop_discard_delivery(self,number):
        if not self.delivery_lock.acquire(False):
            raise Notice("正在回传，请稍后再试。")
        try:
            with self.lock:
                row=next((r for r in self.journal.by_state("outbox")
                          if r.get("attempt",{}).get("number")==number and number is not None),None)
                if not row:
                    raise Notice("此任务没有待回传的结果。")
                self._archive(row)
                self.store()
            return "已放弃回传"
        finally:
            self.delivery_lock.release()

    def discard_pending(self,expected):
        """The desktop confirmed this precise set, never a later arrival."""
        if not self.delivery_lock.acquire(False):
            raise Notice("正在回传，请稍后再试。")
        try:
            with self.lock:
                pending=self.journal.by_state("outbox")
                if tuple(r["id"] for r in pending)!=expected:
                    raise Notice("待回传列表已更新，请重新确认。")
                for row in pending:
                    self._archive(row)
                self.store()
        finally:
            self.delivery_lock.release()

    def delivery_count(self,route):
        with self.lock:
            return sum(route_of(r["ctx"])==route for r in self.journal.by_state("outbox"))

    def prune_routes(self):
        """A closed hub or unreadable config is not an account removal."""
        with self.lock:
            hub=self.hub
            if not hub or getattr(hub,"broken",False) or getattr(hub,"closed",False) or self.stopped():
                return
            if hasattr(hub,"authorizations"):
                scopes=hub.authorizations()
                if scopes is None:
                    return
                owns=lambda origin:origin in scopes
                allowed=lambda origin:not origin or scopes.get(origin)=="shared"
            else:
                owns=hub.owns
                allowed=self.can_execute
            changed=False
            archived=0
            for row in list(self.journal.rows.values()):
                origin=route_of(row.get("ctx"))
                if not origin or allowed(origin):
                    continue
                if row["state"]=="outbox":
                    if row.get("status_only") and owns(origin):
                        continue
                    self._archive(row)
                    archived+=1
                elif row["state"] in ("waiting","held"):
                    self.journal.finish(row,"cancelled")
                    self.holds.sent.pop(row["id"],None)
                elif row["state"]=="running" and self.active and not self.cancelled:
                    self.desktop_stop()
                else:
                    continue
                changed=True
            if self.session_wait and not allowed(self.wait_route):
                self.session_wait.set()
            for key,entry in list(self.staged.items()):
                if not owns(entry["route"]):
                    self.staged.pop(key)
                    if key not in self.journal.rows:
                        self.journal.receipt(key)
                    changed=True
            for cache in [self.channel_results,*(p.get("channel_results",{}) for p in self.profiles.values()),
                          *(m[1] for m in self.menus.values())]:
                for origin in list(cache):
                    if not allowed(origin):
                        cache.pop(origin)
                        changed=True
            if changed:
                self.store()
        if archived:
            self.activity("系统",f"原渠道已移除，已停止回传 {archived} 条结果")

    def stage_channel(self, route, message_id, text):
        """Commit to the owner's encrypted snapshot before the SDK acknowledges."""
        key = channel_key(route, message_id)
        with self.lock:
            if self.stopped() or not self.hub or not self.hub.owns(route):
                return False
            if key in self.journal.rows or key in self.staged:
                return False
            if len(self.staged) >= MAX_STAGED:
                raise RuntimeError("接收暂存区已满，请稍后重试。")
            self.staged[key] = dict(route=route, mid=str(message_id),
                                    text=text[:32001] if self.can_execute(route) else "状态",
                                    root=str(self.root), thread=self.thread_id, provider=self.provider,
                                    selection=self.selection, created=time.time())
            self.store()
            return True

    def recover_staged(self,*,stalled=False):
        """An interrupted handoff cannot authorize executing stale commands."""
        if not self.channel_lock.acquire(False):
            return
        try:
            with self.lock:
                changed=False
                for key, entry in list(self.staged.items()):
                    if stalled and time.time()-entry["created"]<120:
                        continue
                    if key not in self.journal.rows:
                        self.defer_message(key, entry["text"], {"route":entry["route"]}, [], entry)
                    self.staged.pop(key, None)
                    changed=True
                if changed:
                    self.store()
        finally:
            self.channel_lock.release()

    def defer_message(self, key, text, ctx, items, saved=None):
        with self.lock:
            if key in self.journal.rows:
                return
            if not isinstance(ctx,dict):
                self.context=ctx
                self.last_message=int(time.time())
            saved=saved or {}
            if not items and self.transient_command(text.strip()):
                self.notice_result(key,ctx,"离线期间的操作已过期，未执行。需要时请重新发送。",flush=False)
                return
            if (len(text)>32000 or len(items)>6
                    or len(self.journal.by_state("held"))>=MAX_HELD):
                reason="离线任务过多或消息过长，本条未执行。请处理待确认任务后重发。"
                self.notice_result(key,ctx,reason,flush=False)
                return
            row=self.journal.add(key,text,ctx,items,None,saved.get("root",self.root),
                                 saved.get("thread",self.thread_id),saved.get("selection",self.selection))
            row["provider"]=saved.get("provider",self.provider)
            row.update(depends_on=None,switch=False)
            pause(row,"offline")
            self.store()
            self.wake.set()

    def channel_message(self,route,message_id,text):
        if (not isinstance(route,str) or not route or not isinstance(text,str) or not text.strip()
                or not isinstance(message_id,(str,int)) or not str(message_id).strip()):
            return False
        key=channel_key(route,message_id)
        with self.channel_lock:
            if self.stopped() or not self.hub or not self.hub.owns(route):
                return False
            with self.lock:
                if key in self.journal.rows:
                    if self.staged.pop(key,None):
                        self.store()
                    return False
                entry=self.staged.get(key)
                if entry:
                    text=entry["text"]
                    if (entry["provider"]!=self.provider or entry["selection"]!=self.selection
                            or time.time()-entry["created"]>900):
                        self.defer_message(key,text,{"route":route},[],entry)
            if key not in self.journal.rows:
                if not self.can_execute(route):
                    state=("微信已离线，任务暂停" if not self.online.is_set()
                           else "正在处理任务" if self.active or self.session_wait else "在线，空闲")
                    self.notice_result(key,{"route":route},"仅查看状态 · "+state,status_only=True)
                elif not self.online.is_set():
                    self.defer_message(key,text,{"route":route},[],entry)
                    if self.journal.rows.get(key,{}).get("state")=="held":
                        self.reply({"route":route},"微信主账号暂时离线。已暂停，恢复后请确认。")
                else:
                    self.dispatch(text,{"route":route},[],key=key)
            with self.lock:
                if self.stopped():
                    return False
                self.staged.pop(key,None)
                if key not in self.journal.rows:
                    self.journal.receipt(key)
                self.store()
            return True

    def control(self,key,ctx,message,*,status=False):
        requested_at=time.monotonic()
        if self.reply(ctx,message):
            if status and not isinstance(ctx,dict):
                self.feedback.observed(requested_at)
            return
        if self.stopped():
            return
        # Coalesce transient progress checks per origin and regenerate on delivery.
        self.notice_result(key,ctx,"状态待更新" if status else message,
                           flush=False,refresh=status,delayed=True)

    def recall(self,key,ctx,message):
        """A history lookup can span messages. Only retry the unsent suffix."""
        if not isinstance(ctx,dict):
            # RC2 records may still contain local links and model-written receipts.
            message,_,_=references(message)
            message,claimed=clean_claims(message)
            if claimed or not message:
                message+="\n如需附件，可发「补发附件」。"
        parts=list(chunks(self._safe_text(message)))
        for index,part in enumerate(parts):
            if not self.reply(ctx,part):
                if not self.stopped() and not self.results_full(route_of(ctx)):
                    self.notice_result(key,ctx,"".join(parts[index:]),flush=False,
                                       delayed=True,recalled=True)
                return

    def notice_result(self,key,ctx,message,*,flush=True,status_only=False,refresh=False,delayed=False,
                      recalled=False):
        """A refusal is a durable result too. Coalesce duplicate delivery failures."""
        with self.lock:
            if key in self.journal.rows:
                return
            prior=next((r for r in self.journal.by_state("outbox")
                        if r.get("notice") and r.get("result")==message
                        and bool(r.get("recalled"))==recalled and route_of(r["ctx"])==route_of(ctx)),None)
            if prior:
                if refresh:
                    prior["refresh_status"]=refresh
                self.journal.receipt(key)
                self.store()
                return
            row=self.journal.add(key,"本机操作提示",ctx,[],None,self.root,self.thread_id,self.selection)
            row.update(state="outbox",answer=False,result=message,offset=0,notice=True,
                       status_only=status_only,refresh_status=refresh,recalled=recalled,provider=self.provider,
                       retry_at=time.time()+(TEXT_RETRY[0] if delayed else 0))
            self.store()
        if flush:
            self.flush_results(key)

    def reply(self, ctx, text, *, client_id=None, status_only=False):
        if not ctx or self.stopped():
            return False
        try:
            with self.outgoing:
                for part in chunks(self._safe_text(text)):
                    if self.stopped():
                        return False
                    if part.strip():
                        if isinstance(ctx,dict):
                            hub=self.hub
                            if (not hub or not hub.owns(ctx["route"])
                                    or (not status_only and not self.can_execute(ctx["route"]))):
                                return False
                            hub.send(ctx["route"],part)
                        elif client_id:
                            self.sender.send(self.peer,ctx,part,client_id=client_id)
                        else:
                            self.sender.send(self.peer,ctx,part)
                        if not isinstance(ctx,dict):
                            self.last_delivery=int(time.time())
            return True
        except Expired:
            self.connection(False,expired=True)
        except (RuntimeError,OSError):
            self.emit("delivery")
        return False

    def flush_results(self,key=None,routes=None,refresh_context=False,due_only=False,*,
                      selected_chat=False,request=None,preview=None,exclude=()):
        with self.delivery_lock:
            self.prune_routes()
            with self.lock:
                rows=self.journal.by_state("outbox")
            for row in rows:
                if row["key"] in exclude:
                    continue
                if self.journal.rows.get(row["key"]) is not row:
                    continue
                if due_only and row.get("retry_at",float("inf"))>time.time():
                    continue
                if key and row["key"]!=key:
                    continue
                if self.stopped() or not self.online.is_set():
                    return
                if routes is not None and route_of(row["ctx"]) not in routes:
                    continue
                ctx=row["ctx"] if (key and not refresh_context) or isinstance(row["ctx"],dict) else self.context
                if not ctx:
                    self.emit("delivery")
                    continue
                with self.lock:
                    if preview:
                        # Compare the exact owner preview again after waiting for the worker.
                        if (not preview["same_chat"] or not request or not (request.positions or request.received)
                                or not row.get("files") or self.desktop_files(row["id"])!=preview):
                            continue
                    else:
                        if selected_chat and (self.changing_selection()
                                              or not self.current_delivery(row,route_of(row["ctx"]))):
                            continue
                        if request and self.pending_files() is not row:
                            continue
                    if (not key and row.get("files") and not row.get("job")
                            and not self.current_delivery(row,None)):
                        if row.pop("retry_at",None) is not None:
                            self.store()
                        continue
                try:
                    if row.get("files") and (refresh_context or not row.get("file_warning")):
                        with self.lock:
                            self.sending_batch=row["id"]
                    ready=self.send_files(row,ctx,manual=refresh_context,request=request)
                except Notice as exc:
                    self.reply(ctx,str(exc))
                    continue
                finally:
                    with self.lock:
                        self.sending_batch=None
                if not ready:
                    continue
                refresh=row.get("refresh_status")
                message=self.report(ctx,brief=refresh!="full") if refresh else row["result"]
                if row.get("superseded") and row.get("file_batch"):
                    # Preserve the old answer in the ledger without echoing it into today's chat.
                    message=message.split("\n",1)[0] if row.get("accepted_files") or row.get("reported_count") else ""
                parts=list(chunks(message))
                for part in parts[row["offset"]:]:
                    if self.journal.rows.get(row["key"]) is not row:
                        break
                    # Reuse the same per-part client ID even after a reconnect or restart.
                    ident=None
                    if not isinstance(ctx,dict):
                        seed=f"{self.owner_key}:{row['id']}:{row['offset']}"
                        ident="weixin-codex-"+hashlib.sha256(seed.encode()).hexdigest()[:32]
                    if not self.reply(ctx,part,client_id=ident,status_only=row.get("status_only",False)):
                        if not self.stopped() and (ident or row.get("notice") or "attempt" in row):
                            with self.lock:
                                count=row.get("text_retries",0)
                                row.pop("retry_at",None)
                                if count<len(TEXT_RETRY):
                                    row["text_retries"]=count+1
                                    row["retry_at"]=time.time()+TEXT_RETRY[count]
                                self.store()
                        break
                    with self.lock:
                        row["offset"]+=1
                        row.pop("retry_at",None)
                        row.pop("text_retries",None)
                        self.store()
                else:
                    with self.lock:
                        if self.journal.rows.get(row["key"]) is not row:
                            continue
                        self.ledger.finish(row)
                        self.journal.finish(row)
                        self.store()
                        if row.get("provider","codex")==self.provider:
                            self.picker(ctx).delivered(row.get("receipt"))
                    self.activity("任务" if isinstance(ctx,dict) else "微信",
                                  "结果已回传" if row["answer"] else "已回复本机操作提示")
                    if row["answer"]:
                        self.emit("replied")

    def _can_upload(self,row):
        return (not self.stopped() and self.online.is_set()
                and self.journal.rows.get(row["key"]) is row and row["state"]=="outbox")

    def _submit_file(self,row,name,*,manual=False):
        # The CDN upload alone never delivers a chat message. Persist exactly
        # which item is about to be submitted before contacting sendmessage.
        with self.lock:
            if (not self._can_upload(row) or (manual and not row.get("job") and
                    (self.changing_selection() or not self.current_delivery(row,None,include_previous=True)))):
                return False
            row["submitting"]=name
            self.store()
            return True

    def send_files(self,row,ctx,*,manual=False,request=None):
        if isinstance(ctx,dict) and row.get("files"):
            return False
        if not row.get("files"):
            return True
        with self.lock:
            if not self._can_upload(row):
                return False
            batch=row.setdefault("file_batch",file_order(row))
            row["missing_receipts"]=missing_receipts(row)
            selected=list(row["files"])
            received=[]
            if request:
                wanted=request.select(batch)
                if request.positions and request.category=="images":
                    reopen_named_files(row,wanted,batch)
                    selected=list(row["files"])
                if request.received:
                    received=[item for item in choose(batch,"images") if item not in wanted]
                    wanted=choose(batch,"images")
                selected=[item for item in selected if item in wanted]
                if not selected:
                    raise Notice("这批待发附件中没有你指定的文件。")
            partial=len(selected)<len(row["files"])
            row["file_version"]=row.get("file_version",0)+1
            row.pop("retry_at",None)
            if manual:
                # Manual choices are one-shot. A crash cannot expand a partial
                # selection, or undo the owner's report that a photo arrived.
                row["file_warning"]=True
                if not partial or any(name==row.get("unconfirmed") for name,_ in selected):
                    row.pop("unconfirmed",None)
                row.pop("upload_retries",None)
                self.store()
        for entry in selected:
            name,digest=entry
            path=Path(name)
            delivered=None
            reported=entry in received
            try:
                if not path.is_relative_to(Path(row["root"])) or fingerprint(path)!=digest:
                    raise Notice("文件已变更。")
            except (OSError,Notice,RuntimeError):
                problem=f"\n附件 {path.name} 已失效或变更，未发送。"
                reported=False
            else:
                try:
                    if row.get("file_warning") and not manual:
                        # A reconnect alone cannot establish whether sendmessage
                        # succeeded. Do not replay an uncertain batch on startup.
                        return False
                    if reported:
                        delivered="reported"
                    else:
                        with self.media_lock:
                            with self.lock:
                                if not self._can_upload(row):
                                    return False
                            seed=f"{self.owner_key}:{row['id']}:file:{name}:{digest}"
                            if copy:=row.get("copies",{}).get(name):
                                seed+=f":copy:{copy}"
                            ident="weixin-codex-"+hashlib.sha256(seed.encode()).hexdigest()[:32]
                            delivered=self.media.send(self.peer,ctx,path,expected_digest=digest,client_id=ident,
                                                      before_submit=lambda:self._submit_file(row,name,manual=manual))
                            if delivered not in ("image","file"):
                                raise RuntimeError("微信未确认附件发送。")
                except TransferCancelled:
                    return False
                except Expired:
                    self.connection(False,expired=True)
                    return False
                except UploadInterrupted:
                    # No sendmessage request was made. Continue this batch and
                    # leave only the failed uploads for the timer.
                    continue
                except (OSError,RuntimeError):
                    with self.lock:
                        row.pop("submitting",None)
                        row["unconfirmed"]=name
                    break
            with self.lock:
                if self.journal.rows.get(row["key"]) is not row:
                    return False
                row.pop("submitting",None)
                if delivered:
                    count=delivered+"_count"
                    row[count]=row.get(count,0)+1
                    if delivered!="reported":
                        row.setdefault("accepted_files",[]).append(entry)
                        row.setdefault("accepted_types",{})[name]=delivered
                        self.last_delivery=int(time.time())
                else:
                    row["result"]+=problem
                row["files"].remove(entry)
                if not row["files"]:
                    row.pop("file_warning",None)
                    counts=[f"{row[k]} {label}" for k,label in
                            (("image_count","张图片"),("file_count","个文件")) if row.get(k)]
                    if counts:
                        body=row["result"].removeprefix("附件已准备好。").strip()
                        row["result"]=("已发送"+"、".join(counts)+"。\n"+body).strip()
                    elif row.get("reported_count"):
                        row["result"]="已按你的反馈停止补发。"
                self.store()
            if (partial or row.get("superseded")) and not delivered:
                self.reply(ctx,problem.strip())
        with self.lock:
            if self.journal.rows.get(row["key"]) is not row:
                return False
            if not row["files"]:
                return True
            if partial and not any(item in row["files"] for item in selected):
                return False
            index=row.get("upload_retries",0)
            if (not partial and not row.get("superseded")
                    and not row.get("unconfirmed") and index<len(UPLOAD_RETRY)):
                row.pop("file_warning",None)
                row.update(retry_at=time.time()+UPLOAD_RETRY[index],upload_retries=index+1)
                self.store()
                return False
            row["file_warning"]=True
            self.store()
            sent=row.get("image_count",0)+row.get("file_count",0)+row.get("reported_count",0)
            prefix=f"已确认 {sent}/{sent+len(row['files'])}。"
            if row.get("unconfirmed"):
                n=next((i for i,(name,_) in enumerate(batch,1) if name==row["unconfirmed"]),None)
                subject=f"第 {n} 个附件" if n else "附件"
                note=subject+"未收到微信确认，已暂停重发。"
            else:
                note=f"还有 {len(row['files'])} 个附件上传失败。"
        self.emit("delivery")
        self.reply(ctx,prefix+note)
        return False
