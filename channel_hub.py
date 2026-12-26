"""Per-owner channel profiles. Secrets and immutable return routes stay under DPAPI."""
import importlib
import json
import queue
import secrets
import threading

from bridge import HOME, atomic, dpapi

LABELS={"weixin":"微信","dingtalk":"钉钉","feishu":"飞书","telegram":"Telegram",
        "discord":"Discord","slack":"Slack"}
FIELDS={
    "dingtalk":(("app_id","Client ID"),("app_secret","Client Secret"),("owner_id","我的 Staff ID")),
    "feishu":(("app_id","App ID"),("app_secret","App Secret"),("owner_id","我的 Open ID")),
    "telegram":(("token","Bot Token"),("owner_id","我的用户 ID")),
    "discord":(("token","Bot Token"),("owner_id","我的用户 ID")),
    "slack":(("token","Bot Token"),("app_token","App Token"),("owner_id","我的成员 ID")),
}
STATES={"offline":"未连接","connecting":"连接中","online":"在线","error":"连接失败"}


def adapter(name):
    module="channels_cn" if name in ("dingtalk","feishu") else "channels_intl"
    return importlib.import_module(module).PROVIDERS[name]


class ChannelHub:
    def __init__(self, chat, emit, base=HOME, factory=adapter):
        self.chat,self.emit,self.factory=chat,emit,factory
        self.path=base/(chat.owner_key+".channels")
        self.lock=threading.RLock()
        self.live={}
        self.states={}
        self.pending={}  # Uncommitted profiles never own a route.
        self.timers={}
        self.challenges={}  # In memory only. A manual identity must prove receipt locally.
        self.failed={}   # Retry only in this process.
        self.verified=set()
        self.closed=False
        self.broken=False
        self.profiles={}
        try:
            data=json.loads(dpapi(self.path.read_bytes(),True))
            if data["owner"]!=chat.owner_key or not isinstance(data["profiles"],dict):
                raise ValueError()
            limited=data.get("status_profiles",{})
            if not isinstance(limited,dict) or any(k in data["profiles"] or not isinstance(p,dict)
                    or p.get("access")!="status" for k,p in limited.items()):
                raise ValueError()
            profiles={**data["profiles"],**limited}
            for kind,p in profiles.items():
                if (kind not in FIELDS or p.get("access","shared") not in ("shared","status")
                        or not isinstance(p["route"],str) or not p["route"]
                        or not all(isinstance(p["config"][k],str) and p["config"][k] for k,_ in FIELDS[kind])):
                    raise ValueError()
            self.profiles=profiles
        except FileNotFoundError:
            pass
        except (RuntimeError,ValueError,OSError,TypeError,KeyError):
            self.broken=True
            emit("activity",("异常","渠道配置读取失败，已保留原文件"))
        chat.bind_channels(self)
        for kind in list(self.profiles):
            self._start(kind)

    def _save(self, profiles):
        if self.broken or self.closed:
            raise RuntimeError("渠道配置不可用")
        # Pre-permissions clients know only "profiles". Never expose a read-only
        # channel to those clients as if it were a full-control account.
        shared={k:p for k,p in profiles.items() if p.get("access","shared")=="shared"}
        limited={k:p for k,p in profiles.items() if p.get("access")=="status"}
        raw=json.dumps(dict(owner=self.chat.owner_key,profiles=shared,status_profiles=limited)).encode()
        atomic(self.path,dpapi(raw))
        self.profiles=profiles

    def configure(self,kind,values,*,access="shared",verify_owner=False):
        """QR enrolment already verifies the sender. Manual enrolment needs a local code."""
        if kind not in FIELDS or access not in ("shared","status"):
            raise ValueError()
        values={k:values.get(k,"").strip() for k,_ in FIELDS[kind]}
        if not all(values.values()) or any(len(v)>2048 or any(c.isspace() for c in v)
                                           for v in values.values()):
            raise ValueError("账号信息不完整")
        client=self.factory(kind)(values.copy())
        with self.lock:
            if self.closed or self.broken:
                raise RuntimeError("渠道配置不可用")
            self._cancel(kind)
            old=self.profiles.get(kind)
            if old and old["config"]==values and old.get("access","shared")==access:
                if self.states.get(kind)!="online":
                    self.reconnect(kind)
                return
            if verify_owner:
                self.challenges[kind]=f"{secrets.randbelow(1_000_000):06}"
            try:
                self._start(kind,dict(route=secrets.token_hex(20),config=values,access=access),client)
            except Exception:
                self._cancel(kind)
                raise
            return self.challenges.get(kind)

    def challenge(self,kind):
        with self.lock:
            return self.challenges.get(kind)

    def pending_delivery(self,kind):
        with self.lock:
            route=self.profiles.get(kind,{}).get("route")
        return self.chat.delivery_count(route) if route else 0

    def change_access(self,kind,access):
        with self.lock:
            if kind not in self.profiles:
                raise ValueError("账号未接入")
            config=self.profiles[kind]["config"].copy()
            if access!="status":
                return self.configure(kind,config,access=access,verify_owner=True)
            # Downgrades take effect even when the provider cannot reconnect.
            self._cancel(kind)
            self._save({**self.profiles,kind:dict(config=config,access="status",route=secrets.token_hex(20))})
            self._stop(kind)
            self._start(kind)
        self.chat.prune_routes()

    def remove(self,kind):
        with self.lock:
            self._save({k:p for k,p in self.profiles.items() if k!=kind})
            self._cancel(kind)
            self._stop(kind)
        self.chat.prune_routes()
        self.emit("activity",("系统",LABELS[kind]+"已断开"))

    def reconnect(self,kind):
        with self.lock:
            if self.closed or kind in self.pending:
                return
            if kind in self.failed:
                config,_,access,verify=self.failed[kind]
                return self.configure(kind,config,access=access,verify_owner=verify)
            elif kind in self.profiles:
                self._stop(kind)
                self._start(kind)

    def _cancel(self,kind):
        self.challenges.pop(kind,None)
        trial=self.pending.pop(kind,None)
        if trial:
            trial.set()
            self.timers.pop(kind).cancel()
        self.failed.pop(kind,None)

    def _start(self,kind,candidate=None,client=None):
        profile=candidate or self.profiles[kind]
        config,route=profile["config"],profile["route"]
        stop=threading.Event()
        inbox=queue.Queue(maxsize=256)
        challenge=self.challenges.get(kind) if candidate else None
        ready=threading.Event()
        attempts=0
        if candidate:
            self.pending[kind]=stop
        else:
            self.states[kind]="connecting"
            self.live[kind]=(stop,None)

        def status(code):
            with self.lock:
                if stop.is_set() or self.closed:
                    return
                if code not in STATES or (code=='offline' and self.pending.get(kind) is stop):
                    code="error"
                if self.pending.get(kind) is stop:
                    if code=="connecting":
                        ready.clear()
                        return
                    if code=="online" and kind in self.challenges:
                        ready.set()
                        return
                    self.challenges.pop(kind,None)
                    self.pending.pop(kind)
                    self.timers.pop(kind).cancel()
                    reason="验证失败，请检查凭据和网络"
                    if code=="online":
                        try:
                            self._save({**self.profiles,kind:profile})
                        except Exception:
                            reason="本机保存失败"
                            code="error"
                    if code!="online":
                        stop.set()
                        if kind in self.live:
                            reason="新账号"+reason+"，原账号已保留"
                        self.failed[kind]=(config,reason,profile.get("access","shared"),bool(challenge))
                    else:
                        self._stop(kind)
                        self.live[kind]=(stop,client)
                if not stop.is_set():
                    if self.live.get(kind,(None,))[0] is not stop:
                        return
                    previous=self.states.get(kind)
                    if previous==code or (previous=="error" and code=="connecting"):
                        return
                    self.states[kind]=code
                    if code=="online":
                        self.verified.add(kind)
                    reason=STATES[code]
            self.emit("activity",("异常" if code=="error" else "系统",LABELS[kind]+" · "+reason))
            if code=="online":
                # Never wait on a chat lock on the socket heartbeat thread.
                threading.Thread(target=wake,daemon=True).start()

        def wake():
            self.chat.prune_routes()
            with self.chat.lock:
                if not stop.is_set():
                    self.chat.retry_routes.add(route)
                    self.chat.retry.set()
                    self.chat.wake.set()

        def receive(sender,mid,text):
            nonlocal attempts
            with self.lock:
                if (stop.is_set() or not mid or str(sender)!=config["owner_id"]
                        or not isinstance(text,str) or not text.strip()):
                    return False
                if self.pending.get(kind) is stop and challenge and ready.is_set():
                    attempts+=1
                    if text.strip()!=challenge:
                        if attempts>=5:
                            status("error")
                        return False
                    self.challenges.pop(kind,None)
                    status("online")
                    return True
                if (self.live.get(kind,(None,))[0] is not stop or self.states.get(kind)!="online"
                        or (challenge and text.strip()==challenge)):
                    return False
            # Never acquire the task journal lock under a channel lock. The
            # callback must not return success until durable intake succeeds.
            if not self.chat.stage_channel(route, str(mid), text):
                return False
            inbox.put_nowait((str(mid),text))
            return True

        def dispatch():
            while not stop.is_set():
                try:
                    mid,text=inbox.get(timeout=.5)
                except queue.Empty:
                    continue
                for delay in (1,2,5,None):
                    if stop.is_set() or not self.owns(route):
                        return
                    try:
                        self.chat.channel_message(route,mid,text)
                        break
                    except Exception:
                        if delay is None:
                            self.emit("activity",("异常",LABELS[kind]+" · 接收消息失败"))
                        else:
                            stop.wait(delay)

        def loop():
            nonlocal client
            while not stop.is_set():
                try:
                    if client is None:
                        client=self.factory(kind)(config.copy())
                    with self.lock:
                        if stop.is_set() or self.closed:
                            return
                        if self.pending.get(kind) is not stop:
                            self.live[kind]=(stop,client)
                    client.run(stop,receive,status)
                except Exception:
                    status("error")
                if stop.is_set():
                    return
                status("error")
                if stop.wait(30):
                    return
                status("connecting")

        def timeout():
            with self.lock:
                if self.pending.get(kind) is stop:
                    status("error")

        if candidate:
            timer=threading.Timer(300 if challenge else 60,timeout)
            timer.daemon=True
            self.timers[kind]=timer
            timer.start()
        threading.Thread(target=dispatch,daemon=True,name="Inbox-"+kind).start()
        threading.Thread(target=loop,daemon=True,name="Channel-"+kind).start()

    def _stop(self,kind):
        entry=self.live.pop(kind,None)
        if entry:
            entry[0].set()
        self.verified.discard(kind)
        self.states.pop(kind,None)

    def details(self):
        with self.lock:
            if self.closed and self.chat.expired:
                return {key:dict(state="offline",verified=False,validating=False,rejected=False,
                                 access=p.get("access","shared"),paused=True,reason="微信主账号需要重新授权")
                        for key,p in self.profiles.items()}
            result={}
            for kind in self.states.keys() | self.pending.keys() | self.failed.keys():
                state=self.states.get(kind,"connecting" if kind in self.pending else "error")
                reason="连接中断，正在重试" if state=="error" else ""
                if kind in self.failed:
                    reason=self.failed[kind][1]
                elif kind in self.pending:
                    reason="正在验证新账号，原账号仍保留" if kind in self.live else "正在验证连接"
                    if kind in self.challenges:
                        reason="等待本人私聊配对"
                result[kind]=dict(state=state,verified=kind in self.verified,
                                  validating=kind in self.pending,rejected=kind in self.failed,
                                  access=self.profiles.get(kind,{}).get("access","shared"),reason=reason)
            return result

    def snapshot(self):
        return {kind:d["state"] for kind,d in self.details().items()}

    def _kind(self,route):
        if not self.closed:
            return next((k for k,p in self.profiles.items() if p["route"]==route),None)

    def label(self,route):
        with self.lock:
            return LABELS.get(self._kind(route),"其他渠道")

    def owns(self,route):
        with self.lock:
            return self._kind(route) is not None

    def can_execute(self,route):
        with self.lock:
            kind=self._kind(route)
            return bool(kind and self.profiles[kind].get("access","shared")=="shared")

    def authorizations(self):
        with self.lock:
            if self.closed or self.broken:
                return None
            return {p["route"]:p.get("access","shared") for p in self.profiles.values()}

    def send(self,route,text):
        with self.lock:
            kind=self._kind(route)
            entry=self.live.get(kind)
            if (not entry or entry[0].is_set() or not entry[1] or kind not in self.verified
                    or self.states.get(kind)!="online"):
                raise RuntimeError("渠道不可用")
            client=entry[1]
        try:
            client.send(text)
        except Exception:
            raise RuntimeError("渠道回传失败") from None

    def close(self):
        with self.lock:
            self.closed=True
            for kind in list(self.pending):
                self._cancel(kind)
            self.failed.clear()
            for kind in list(self.live):
                self._stop(kind)
