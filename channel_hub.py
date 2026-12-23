"""Per-owner channel profiles. Secrets and immutable return routes stay under DPAPI."""
import importlib
import json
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
        self.closed=False
        self.broken=False
        self.profiles={}
        try:
            data=json.loads(dpapi(self.path.read_bytes(),True))
            if data["owner"]!=chat.owner_key or not isinstance(data["profiles"],dict):
                raise ValueError()
            for kind,p in data["profiles"].items():
                if (kind not in FIELDS or not isinstance(p["route"],str) or not p["route"]
                        or not all(isinstance(p["config"][k],str) and p["config"][k] for k,_ in FIELDS[kind])):
                    raise ValueError()
            self.profiles=data["profiles"]
        except FileNotFoundError:
            pass
        except (RuntimeError,ValueError,OSError,TypeError,KeyError):
            self.broken=True
            emit("activity",("异常","渠道配置读取失败，已保留原文件"))
        chat.bind_channels(self)
        for kind in self.profiles:
            self._start(kind)

    def _save(self, profiles):
        if self.broken or self.closed:
            raise RuntimeError("渠道配置不可用")
        raw=json.dumps(dict(owner=self.chat.owner_key,profiles=profiles)).encode()
        atomic(self.path,dpapi(raw))
        self.profiles=profiles

    def configure(self,kind,values):
        if kind not in FIELDS:
            raise ValueError()
        values={k:values.get(k,"").strip() for k,_ in FIELDS[kind]}
        if not all(values.values()) or any(len(v)>2048 or any(c.isspace() for c in v)
                                           for v in values.values()):
            raise ValueError("账号信息不完整")
        # Validate construction before replacing an existing binding.
        self.factory(kind)(values.copy())
        with self.lock:
            self._save({**self.profiles,kind:dict(route=secrets.token_hex(20),config=values)})
            self._stop(kind)
            self._start(kind)

    def remove(self,kind):
        with self.lock:
            self._save({k:p for k,p in self.profiles.items() if k!=kind})
            self._stop(kind)
        self.emit("activity",("系统",LABELS[kind]+"已断开"))

    def reconnect(self,kind):
        with self.lock:
            if kind in self.profiles and not self.closed:
                self._stop(kind)
                self._start(kind)

    def _start(self,kind):
        profile=self.profiles[kind]
        config,route=profile["config"],profile["route"]
        stop=threading.Event()
        self.states[kind]="connecting"
        self.live[kind]=(stop,None)

        def status(code):
            with self.lock:
                if stop.is_set() or self.closed:
                    return
                if code not in STATES:
                    code="error"
                if self.states.get(kind)==code:
                    return
                self.states[kind]=code
            self.emit("activity",("异常" if code=="error" else "系统",LABELS[kind]+" · "+STATES[code]))
            if code=="online":
                with self.chat.lock:
                    self.chat.retry_routes.add(route)
                    self.chat.retry.set()
                    self.chat.wake.set()

        def receive(sender,mid,text):
            if (stop.is_set() or not mid or str(sender)!=config["owner_id"]
                    or not isinstance(text,str) or not text.strip() or not self.owns(route)):
                return False
            return self.chat.channel_message(route,str(mid),text)

        def loop():
            while not stop.is_set():
                try:
                    client=self.factory(kind)(config.copy())
                    with self.lock:
                        if stop.is_set() or self.closed:
                            return
                        self.live[kind]=(stop,client)
                    client.run(stop,receive,status)
                except Exception:
                    status("error")
                if stop.is_set():
                    return
                if self.states.get(kind)!="error":
                    status("offline")
                if stop.wait(30):
                    return
                status("connecting")
        threading.Thread(target=loop,daemon=True,name="Channel-"+kind).start()

    def _stop(self,kind):
        entry=self.live.pop(kind,None)
        if entry:
            entry[0].set()
        self.states.pop(kind,None)

    def snapshot(self):
        with self.lock:
            return dict(self.states)

    def owns(self,route):
        with self.lock:
            return not self.closed and any(p["route"]==route for p in self.profiles.values())

    def send(self,route,text):
        with self.lock:
            kind=next((k for k,p in self.profiles.items() if p["route"]==route),None)
            entry=self.live.get(kind)
            if not entry or entry[0].is_set() or not entry[1] or self.closed:
                raise RuntimeError("渠道不可用")
            client=entry[1]
        try:
            client.send(text)
        except Exception:
            raise RuntimeError("渠道回传失败") from None

    def close(self):
        with self.lock:
            self.closed=True
            for kind in list(self.live):
                self._stop(kind)
