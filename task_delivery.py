"""Durable channel intake, original-route acknowledgements and bounded redelivery."""
import hashlib
import json
from pathlib import Path
import time

from bridge import chunks
from ilink import Expired
from media import UploadInterrupted
from task_attachments import clean_claims, references
from task_files import Notice, fingerprint
from task_recovery import MAX_HELD, pause, route as route_of

TEXT_RETRY = (5, 20, 60)
UPLOAD_RETRY = (3, 12, 30)
MAX_STAGED = 256
MAX_RESULTS = 64


def channel_key(route, mid):
    digest = json.dumps([route, str(mid)], ensure_ascii=False).encode()
    return "channel:" + hashlib.sha256(digest).hexdigest()


class Delivery:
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
        if self.reply(ctx,message) or self.stopped():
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

    def flush_results(self,key=None,routes=None,refresh_context=False,due_only=False,*,skip_first=False,exclude=()):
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
                if not self.send_files(row,ctx,manual=refresh_context,skip_first=skip_first):
                    continue
                refresh=row.get("refresh_status")
                message=self.report(ctx,brief=refresh!="full") if refresh else row["result"]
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

    def send_files(self,row,ctx,*,manual=False,skip_first=False):
        if isinstance(ctx,dict) and row.get("files"):
            return False
        if not row.get("files"):
            return True
        with self.lock:
            row.pop("retry_at",None)
            # RC3 could leave the first image queued after the owner saw it.
            # Only an explicit report about the first image can resolve that ambiguity.
            reported=(skip_first and row.get("file_warning") and not row.get("image_count")
                      and row.get("unconfirmed",row["files"][0][0])==row["files"][0][0])
            if manual:
                row.pop("file_warning",None)
                row.pop("unconfirmed",None)
                row.pop("upload_retries",None)
        for entry in list(row["files"]):
            name,digest=entry
            path=Path(name)
            delivered=None
            try:
                if not path.is_relative_to(Path(row["root"])) or fingerprint(path)!=digest:
                    raise Notice("文件已变更。")
            except (OSError,Notice,RuntimeError):
                problem=f"\n附件 {path.name} 已失效或变更，未发送。"
                reported=False
            else:
                try:
                    if row.get("file_warning"):
                        # A reconnect alone cannot establish whether sendmessage
                        # succeeded. Do not replay an uncertain batch on startup.
                        return False
                    if reported:
                        delivered="image"
                        reported=False
                    else:
                        with self.outgoing:
                            if self.stopped() or not self.online.is_set():
                                return False
                            seed=f"{self.owner_key}:{row['id']}:file:{name}:{digest}"
                            ident="weixin-codex-"+hashlib.sha256(seed.encode()).hexdigest()[:32]
                            delivered=self.media.send(self.peer,ctx,path,expected_digest=digest,client_id=ident)
                            if delivered not in ("image","file"):
                                raise RuntimeError("微信未确认附件发送。")
                except Expired:
                    self.connection(False,expired=True)
                    return False
                except UploadInterrupted:
                    # No sendmessage request was made. Continue this batch and
                    # leave only the failed uploads for the timer.
                    continue
                except (OSError,RuntimeError):
                    with self.lock:
                        row["unconfirmed"]=name
                    break
            with self.lock:
                if delivered:
                    count=delivered+"_count"
                    row[count]=row.get(count,0)+1
                    self.last_delivery=int(time.time())
                else:
                    row["result"]+=problem
                row["files"].remove(entry)
                if not row["files"]:
                    counts=[f"{row[k]} {label}" for k,label in
                            (("image_count","张图片"),("file_count","个文件")) if row.get(k)]
                    if counts:
                        body=row["result"].removeprefix("附件已准备好。").strip()
                        row["result"]=("已发送"+"、".join(counts)+"。\n"+body).strip()
                self.store()
        with self.lock:
            if not row["files"]:
                return True
            index=row.get("upload_retries",0)
            if not row.get("unconfirmed") and index<len(UPLOAD_RETRY):
                row.update(retry_at=time.time()+UPLOAD_RETRY[index],upload_retries=index+1)
                self.store()
                return False
            row["file_warning"]=True
            self.store()
            sent=row.get("image_count",0)+row.get("file_count",0)
            prefix=f"微信已确认 {sent} 个附件。" if sent else ""
            note=("微信未返回发送结果，已暂停重发以免重复。" if row.get("unconfirmed")
                  else f"重试后仍有 {len(row['files'])} 个附件上传失败。")
        self.emit("delivery")
        self.reply(ctx,prefix+note)
        return False
