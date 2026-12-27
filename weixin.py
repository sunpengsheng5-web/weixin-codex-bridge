"""Interactive Windows launcher. QR codes and verification digits stay in memory."""
import ctypes as ct
import json
import os
from pathlib import Path
import queue
import sys
import threading
import time
if __name__ == "__main__" and "--worker" not in sys.argv:
    if "--status" in sys.argv:
        from bridge import STATUS
        from health import current_status
        print(json.dumps(current_status(STATUS)))
        raise SystemExit(0)
    from resident import launch
    launch()
    raise SystemExit(0)

import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

extras=Path(__file__).resolve().parent/"channel_libs"
if extras.is_dir() and sys.prefix==sys.base_prefix and not getattr(sys,"frozen",False):
    sys.path.insert(1,str(extras))

from bridge import HOME, STATUS, ACCOUNT, Relay, atomic, save, load, valid
from ilink import ILink, Expired, QRExpired
from tray import Tray
from resident import autostart_enabled, toggle_autostart
from health import fresh
from app_version import VERSION, REVISION

if sys.prefix == sys.base_prefix and not getattr(sys,"frozen",False):
    sys.path.append(str(HOME / "libs"))
import qrcode
from desktop import Workbench
from channel_hub import ChannelHub

TITLE = "微桥 · Weixin Codex Bridge"


def post_status(stage, count=0, **details):
    try:
        atomic(STATUS, json.dumps(dict(stage=stage, replies=count, pid=os.getpid(),version=VERSION,
                                        commit=REVISION,
                                        timestamp=int(time.time()), **details)).encode("ascii"))
    except OSError:
        pass


def qr_image(value, max_pixels):
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,
                         box_size=1, border=4)
    code.add_data(value)
    code.make(fit=True)
    code.box_size = max(1, max_pixels // (code.modules_count + 8))
    return code.make_image(fill_color="#101816", back_color="white").get_image()


class Window:
    def __init__(self, root):
        self.root, self.pipe = root, queue.Queue()
        root.withdraw()
        root.title(TITLE)
        sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
        self.scale=min(root.winfo_fpixels("1i")/96,(sw-24)/772,(sh-98)/501)
        self.u=lambda n:max(1,round(n*self.scale)) if n else 0
        width,height=min(sw-40,self.u(1040)),min(sh-100,self.u(684))
        root.geometry(f"{width}x{height}+{(sw-width)//2}+{max(8,(sh-height-42)//2)}")
        self.stop,self.chat,self.hub=threading.Event(),None,None
        self.bound=ACCOUNT.exists()
        self.rebind=threading.Event()
        self.count = 0
        self.running = False
        self.stage = "start"
        self.last_poll = 0
        self.autostart = autostart_enabled()
        # The Win32 window proc runs inside Tk's event pump. Calling Tk from
        # that ctypes callback can corrupt Tcl's Python thread state.
        self.tray = Tray(lambda: self.emit("tray_show"),
                         lambda: self.emit("tray_exit"),
                         lambda: self.emit("tray_startup"))
        self.tray.start()
        self.next_heartbeat = 0
        self.ui=Workbench(self)
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.bind("<Unmap>", self.minimized, add=True)
        self.tick_id=root.after(80, self.tick)
        self.start_id=root.after(180, self.start)
        if not (self.tray.registered and ACCOUNT.exists()):
            self.show()

    def choose_directory(self):
        chat = self.chat
        if not chat or chat.stopped():
            return
        target=filedialog.askdirectory(parent=self.root,title="选择微信任务的工作目录",
                                       initialdir=str(chat.root),mustexist=True)
        if not target or self.stop.is_set() or self.chat is not chat:
            return
        from tasks import Notice
        try:
            chat.choose_directory(target)
        except Notice as exc:
            messagebox.showinfo(TITLE,str(exc),parent=self.root)
        except (RuntimeError,OSError,ValueError):
            messagebox.showerror(TITLE,"未能保存新目录，请检查访问权限。",parent=self.root)

    def switch_account(self):
        if not self.chat or self.rebind.is_set():
            return
        self.chat.prune_routes()
        state=self.chat.desktop_snapshot()
        if state["active"] or state["waiting"] or state.get("staged"):
            self.ui.notice("请等正在处理的任务完成后再切换账号。")
            return
        note="待确认的任务只留在原账号。\n" if state.get("held") else ""
        if state["outbox"]:
            note+=f"将放弃原账号的 {state['outbox']} 条待回传，关闭历史时内容也将清除。\n"
        if self.ui.confirm(note+"切换微信主账号？其他渠道将随主账号切换。"):
            from tasks import Notice
            try:
                with self.chat.lock:
                    if self.chat.active or self.chat.session_wait or self.chat.pending.unfinished_tasks or self.chat.staged:
                        self.ui.notice("有新任务，请处理后再切换。")
                        return
                    self.chat.discard_pending(state["deliveries"])
                    self.chat.close()
            except Notice as exc:
                self.ui.notice(str(exc))
                return
            except (RuntimeError,OSError):
                self.ui.notice("未能保存旧账号的状态，未切换。")
                return
            self.rebind.set()
            self.ui.event("微信","正在切换账号")

    def show(self):
        if self.stop.is_set():
            return
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.focus_force()
        self.ui.refresh()
        self.record()

    def hide(self):
        if self.tray.registered:
            self.root.withdraw()
            self.record()
        else:
            self.close()

    def minimized(self, event):
        if (event.widget is self.root and not self.stop.is_set()
                and self.tray.registered and self.root.state() == "iconic"):
            self.root.after_idle(self.hide)

    def switch_startup(self):
        try:
            toggle_autostart()
        except OSError:
            self.show()
            messagebox.showwarning(TITLE,"无法更改当前用户的启动快捷方式。",parent=self.root)
        self.record()
        self.ui.refresh()

    def record(self):
        if self.stop.is_set():
            return
        label = {"qr":"等待扫码", "scanned":"等待确认", "start":"正在连接",
                 "ready":"微信在线", "thinking":"正在处理任务", "replied":"微信在线",
                 "waiting":"等待消息", "network":"断线重连中", "model_error":"Codex 暂时不可用",
                 "schedule_error":"定时任务异常", "receiving":"正在接收附件","delivery":"微信回传失败",
                 "error":"需要检查连接", "storage":"请重新登录", "expired":"微信授权过期",
                 "connecting":"正在接收消息"}.get(self.stage, "连接中")
        enabled = self.autostart = autostart_enabled()
        linked=bool(self.chat and not self.chat.stopped() and self.chat.online.is_set())
        connected=linked and fresh(self.last_poll)
        stale=self.stage=="stale" or (linked and self.last_poll and not connected)
        if stale:
            label="收件未确认，正在重连"
        elif not connected and self.stage in ("ready","replied","waiting"):
            label="正在确认收件"
        if not self.tray.hwnd:
            self.tray.start()
        self.tray.update(label,enabled)
        if not self.tray.registered and self.root.state() == "withdrawn":
            self.root.deiconify()
        post_status("stale" if stale else self.stage,self.count,tray=self.tray.registered,connected=connected,
                    hidden=self.root.state()=="withdrawn",last_poll=self.last_poll,
                    last_message=getattr(self.chat,"last_message",0),
                    last_delivery=getattr(self.chat,"last_delivery",0),
                    supervisor=os.getppid(),autostart=enabled,
                    tasks=self.chat.task_counts() if self.chat and not self.chat.stopped() else None)
        self.next_heartbeat=time.monotonic()+20

    def emit(self, stage, value=None):
        if not self.stop.is_set():
            self.pipe.put((stage, value))

    def pin(self):
        reply = queue.Queue()
        self.emit("pin",reply)
        while not self.stop.is_set():
            try:
                return reply.get(timeout=0.3)
            except queue.Empty:
                continue

    def authorize(self):
        response=queue.Queue()
        self.emit("authorize", response)
        while not self.stop.is_set():
            try:
                return response.get(timeout=.3)
            except queue.Empty:
                continue
        return False

    def display(self, stage, value=None):
        self.stage=stage
        if stage == "authorize":
            self.show()
            value.put(messagebox.askyesno(TITLE,
                "确认是你本人刚才扫码，并允许此微信账号操作本机 Codex 吗？\n\n"
                "该账号可以查看本机会话和文件、切换工作目录、执行命令、联网、调用已配置的工具和创建定时任务。"
                "工作目录内允许写入。回复和请求回传的文件将发送到微信。\n\n"
                "只在你的私人电脑上授权。若扫码者不是本人，请选否。",
                parent=self.root,default=messagebox.NO,icon=messagebox.WARNING))
            return
        if stage == "pin":
            self.show()
            value.put(simpledialog.askstring(TITLE,"请输入手机微信上显示的登录数字",
                                             show="●",parent=self.root))
            return
        if stage=="replied":
            self.count+=1
        if stage in ("error","storage","expired","qr") and self.root.state()=="withdrawn":
            self.show()
        self.ui.stage(stage,value)
        self.record()

    def tick(self):
        if self.stop.is_set():
            return
        while True:
            try:
                stage,value=self.pipe.get_nowait()
            except queue.Empty:
                break
            if stage == "tray_exit":
                self.close()
                return
            if stage == "tray_show":
                self.show()
                continue
            if stage=="workspace":
                self.ui.refresh()
                continue
            if stage=="activity":
                self.ui.event(*value)
                continue
            if stage=="rebind":
                self.rebind.clear()
                self.last_poll=0
                self.count=0
                self.chat=None
                self.hub=None
                self.start(True)
                continue
            if stage == "tray_startup":
                self.switch_startup()
                continue
            if stage == "poll":
                self.last_poll = value
                if self.stage in ("connecting","network","stale"):
                    self.display("ready")
                else:
                    self.record()
                continue
            self.display(stage,value)
        if self.root.state()!="withdrawn":
            self.ui.sync()
        if time.monotonic() >= self.next_heartbeat:
            if (self.chat and self.last_poll and not fresh(self.last_poll)
                    and self.chat.online.is_set() and not self.chat.stopped()):
                self.chat.connection(False)
                self.display("stale")
            self.record()
        self.tick_id=self.root.after(100,self.tick)

    def start(self, force=False):
        if self.running:
            return
        self.running=True
        self.display("start")
        threading.Thread(target=self.worker,args=(force,),daemon=True).start()

    def worker(self, force):
        try:
            from tasks import Tasks
            client = ILink()
            client.ask_pin = self.pin
            try:
                state = None if force else load()
            except Exception:
                self.emit("storage","无法读取本机登录记录，请重新扫码。")
                return
            if not state:
                for attempt in range(4):
                    if self.stop.is_set():
                        return
                    code,url=client.qr()
                    self.emit("qr",url)
                    try:
                        account=client.wait(code,self.stop,lambda s:self.emit("scanned",s))
                        break
                    except QRExpired:
                        if attempt==3:
                            raise
                if self.stop.is_set():
                    return
                if not valid(account):
                    raise RuntimeError("无法验证扫码账号。")
                state=dict(account=account,cursor="",seen=[])
            if state.get("tasks_allowed") is not True:
                if not self.authorize():
                    self.emit("storage","未启用任务权限。请确认是本人扫码后再连接。")
                    return
                state["tasks_allowed"]=True
                state["paired_ms"]=int(time.time()*1000)
                save(state)
            client.connect(state["account"])
            self.chat=Tasks(state["account"],self.stop,self.emit)
            self.bound=True
            self.hub=ChannelHub(self.chat,self.emit)
            relay=Relay(client,self.chat,state,self.stop,self.emit,dispatch=self.chat.dispatch)
            self.emit("connecting")
            errors=0
            while not self.stop.is_set() and not self.rebind.is_set():
                try:
                    if self.chat.storage_error:
                        self.emit("error","任务记录保存失败，请检查磁盘后重试。")
                        return
                    if self.chat.expired:
                        raise Expired()
                    relay.poll()
                    if client.poll_valid and client.last_response!=self.last_poll:
                        self.emit("poll",client.last_response)
                    errors=0
                    self.stop.wait(.2)
                except Expired:
                    raise
                except (RuntimeError,OSError):
                    self.emit("network")
                    errors=min(5,errors+1)
                    self.stop.wait(2**errors)
        except Expired:
            self.emit("expired","微信授权已失效，其他渠道已暂停。请本人重新扫码。")
        except RuntimeError as exc:
            self.emit("error",str(exc)[:90])
        except Exception:
            self.emit("error","无法启动，请检查运行环境和本机网络。")
        finally:
            if self.hub:
                self.hub.close()
            if self.chat:
                self.chat.close()
            self.running=False
            if self.rebind.is_set():
                self.emit("rebind")

    def close(self):
        if self.stop.is_set():
            return
        self.stop.set()
        self.root.after_cancel(self.tick_id)
        self.root.after_cancel(self.start_id)
        self.tray.stop()
        if self.hub:
            self.hub.close()
        if self.chat:
            self.chat.close()
        post_status("stopped",self.count)
        self.root.destroy()


def main():
    kernel=ct.windll.kernel32
    kernel.CreateMutexW.restype=ct.c_void_p
    mutex=kernel.CreateMutexW(None,False,"Local\\WeixinCodexChatLauncherV1")
    if not mutex or kernel.GetLastError()==183:
        user=ct.windll.user32
        user.FindWindowW.restype=ct.c_void_p
        hwnd=user.FindWindowW(None,TITLE)
        if hwnd:
            user.ShowWindow(ct.c_void_p(hwnd),9)
            user.SetForegroundWindow(ct.c_void_p(hwnd))
        return
    ct.windll.user32.SetProcessDPIAware()
    root=tk.Tk()
    Window(root)
    root.mainloop()


if __name__=="__main__":
    main()
