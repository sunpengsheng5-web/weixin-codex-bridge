"""Interactive Windows launcher. QR codes and verification digits stay in memory."""
import ctypes as ct
import json
import os
import queue
import sys
import threading
import time
if __name__ == "__main__" and "--worker" not in sys.argv:
    from resident import launch
    launch()
    raise SystemExit(0)

import tkinter as tk
from tkinter import messagebox, simpledialog

from bridge import HOME, STATUS, ACCOUNT, Relay, atomic, save, load, valid
from ilink import ILink, Expired, QRExpired
from tray import Tray
from resident import autostart_enabled, toggle_autostart

if sys.prefix == sys.base_prefix:
    sys.path.append(str(HOME / "libs"))
import qrcode
from PIL import ImageTk

TITLE = "微信 · Codex 私聊"
INK, MUTED, GREEN = "#142D2C", "#516966", "#007D59"
FAINT, BORDER, PAPER = "#EDF7F2", "#DDE8E5", "#FFFFFF"
FONT = "Microsoft YaHei UI"


def post_status(stage, count=0, **details):
    try:
        atomic(STATUS, json.dumps(dict(stage=stage, replies=count, pid=os.getpid(),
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
        root.configure(bg=PAPER)
        root.resizable(False, False)
        self.scale = min(root.winfo_fpixels("1i")/96, (root.winfo_screenheight()-94)/558)
        self.u = lambda n: int(n*self.scale)
        u = self.u
        width, height = u(434), u(558)
        x, y = (root.winfo_screenwidth()-width)//2, (root.winfo_screenheight()-height)//2
        root.geometry(f"{width}x{height}+{x}+{max(y,10)}")
        self.stop, self.chat, self.picture = threading.Event(), None, None
        self.count = 0
        self.running = False
        self.stage = "start"
        self.last_poll = 0
        # The Win32 window proc runs inside Tk's event pump. Calling Tk from
        # that ctypes callback can corrupt Tcl's Python thread state.
        self.tray = Tray(lambda: self.emit("tray_show"),
                         lambda: self.emit("tray_exit"),
                         lambda: self.emit("tray_startup"))
        self.tray.start()
        self.next_heartbeat = 0
        self.canvas = tk.Canvas(root, width=width, height=height, bg=PAPER,
                                highlightthickness=0)
        c = self.canvas
        c.pack()
        def text(x, y, label, size, color=INK, bold=False, anchor="center", **opts):
            return c.create_text(u(x), u(y), text=label, anchor=anchor, fill=color,
                                 font=(FONT, -u(size), "bold" if bold else "normal"), **opts)
        self.text = text
        c.create_oval(u(23),u(21),u(52),u(50), fill=GREEN, outline="")
        c.create_polygon(u(29),u(43),u(28),u(51),u(39),u(46), fill=GREEN)
        for x in (33,42):
            c.create_oval(u(x)-u(2),u(35)-u(2),u(x)+u(2),u(35)+u(2),fill=PAPER,outline="")
        text(64,36,"微信  ×  Codex",17,bold=True,anchor="w")
        self.pill = text(408,36,"本机任务助手",13,GREEN,True,"e")
        c.create_line(0,u(69),width,u(69),fill=BORDER)
        self.title = text(217,109,"正在连接微信",23,bold=True)
        self.caption = text(217,149,"请稍候",14,MUTED,width=u(382),justify="center")
        self.detail = text(217,443,"只接收扫码账号的私聊消息",13,MUTED,
                           width=u(392),justify="center")
        c.create_line(u(24),u(472),u(410),u(472),fill=BORDER)
        self.note = text(25,514,"关闭窗口后在托盘运行",13,MUTED,anchor="w")
        self.button = tk.Button(root,text="退出",fg="white",bg=GREEN,activebackground="#006144",
                       activeforeground=PAPER,relief="flat",bd=0,highlightthickness=0,
                       font=(FONT,-u(14),"bold"),cursor="hand2",command=self.close)
        self.button.place(x=u(293),y=u(493),width=u(117),height=u(41))
        root.protocol("WM_DELETE_WINDOW", self.hide)
        root.bind("<Unmap>", self.minimized, add=True)
        root.after(80, self.tick)
        root.after(180, self.start)
        if not (self.tray.registered and ACCOUNT.exists()):
            self.show()

    def show(self):
        if self.stop.is_set():
            return
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        self.root.focus_force()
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

    def record(self):
        if self.stop.is_set():
            return
        label = {"qr":"等待扫码", "scanned":"等待确认", "start":"正在连接",
                 "ready":"微信在线", "thinking":"正在处理任务", "replied":"微信在线",
                 "waiting":"等待消息", "network":"断线重连中", "model_error":"Codex 暂时不可用",
                 "schedule_error":"定时任务异常", "receiving":"正在接收附件","delivery":"微信回传失败",
                 "error":"需要检查连接", "storage":"请重新登录", "expired":"微信授权过期",
                 "connecting":"正在接收消息"}.get(self.stage, "连接中")
        enabled = autostart_enabled()
        if not self.tray.hwnd:
            self.tray.start()
        self.tray.update(label,enabled)
        if not self.tray.registered and self.root.state() == "withdrawn":
            self.root.deiconify()
        post_status(self.stage,self.count,tray=self.tray.registered,
                    hidden=self.root.state()=="withdrawn",last_poll=self.last_poll,
                    supervisor=os.getppid(),autostart=enabled)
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

    def icon(self, kind):
        c,u = self.canvas,self.u
        c.delete("body")
        self.picture = None
        warn = kind == "error"
        col = "#AC5225" if warn else GREEN
        c.create_oval(u(165),u(210),u(269),u(314),fill="#FFF1E6" if warn else FAINT,
                      outline="",tags="body")
        if kind in ("ready","replied","waiting"):
            c.create_line(u(195),u(262),u(211),u(278),u(241),u(246),fill=col,
                          width=u(6),joinstyle="round",capstyle="round",tags="body")
        else:
            self.text(217,258,"!" if warn else "···",40,col,True,tags="body")

    def display(self, stage, value=None):
        self.stage = stage
        c,u = self.canvas,self.u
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
        if stage == "replied":
            self.count += 1
        if stage in ("error","storage","expired","pin") and self.root.state()=="withdrawn":
            self.show()
        self.record()
        def labels(title, line, detail):
            for el, s in zip((self.title,self.caption,self.detail),(title,line,detail)):
                c.itemconfigure(el,text=s)
        c.itemconfigure(self.note,text="关闭窗口后在托盘运行")
        self.button.config(text="退出",command=self.close)
        if stage == "qr":
            labels("用手机微信扫一扫","仅用本人微信扫码。连接后可操作本机项目和会话。",
                    "请勿转发二维码。过期后会自动刷新。")
            c.delete("body")
            self.picture=ImageTk.PhotoImage(qr_image(value,u(250)),master=self.root)
            c.create_image(u(217),u(295),image=self.picture,tags="body")
            c.itemconfigure(self.note,text="任务和附件将交给 Codex 处理")
            self.button.config(text="取消连接")
        elif stage == "scanned":
            labels("请在手机上确认",value,"请在自己的设备上完成验证。")
            self.icon(stage)
            self.text(217,363,"等待授权",16,GREEN,True,tags="body")
        elif stage in ("error","expired","storage"):
            self.icon("error")
            labels("连接需要处理",value,"请勿向他人提供二维码、验证码或登录凭据。")
            self.text(217,363,"尚未连接",16,MUTED,True,tags="body")
            self.button.config(text="重新扫码" if stage!="error" else "重试",
                               command=lambda: self.start(stage!="error"))
        elif stage == "start":
            self.icon(stage)
            labels("正在连接微信","正在准备本机 Codex 任务服务。","只接收扫码账号的私聊。")
            self.text(217,363,"准备中",16,GREEN,True,tags="body")
        else:
            self.icon(stage)
            title={"thinking":"Codex 正在处理任务","network":"微信连接中断",
                   "connecting":"正在接收微信消息",
                   "receiving":"正在接收微信附件","delivery":"微信回传失败","schedule_error":"定时任务异常",
                   "model_error":"Codex 暂时不可用","waiting":"正在等待消息"}.get(stage,"已连接微信")
            line = "在微信 ClawBot 里发「帮助」查看可用操作。"
            if stage == "network":
                line = "将自动重试。若上条消息未收到回复，请稍后重发。"
            if stage == "thinking":
                line = "在微信发「状态」查询进度，发「停止」中断任务。"
            if stage == "model_error":
                line = "请检查本机 Codex 的登录状态和网络。"
            if stage == "delivery":
                line = "可在微信发送「上次结果」重新获取文字回复。"
            labels(title,line,"微信发送「会话」或「切换目录 路径」选择项目。")
            self.text(217,349,"当前工作目录",13,MUTED,True,tags="body")
            path=str(getattr(self.chat, "root", "正在加载"))
            path=path if len(path)<=47 else path[:12]+"…"+path[-32:]
            self.text(217,385,path,14,GREEN,True,tags="body",width=u(375),justify="center")
            if self.tray.registered:
                self.button.config(text="后台运行",command=self.hide)
                c.itemconfigure(self.note,text="右键托盘图标可退出程序")
            else:
                self.button.config(text="退出程序",command=self.close)
                c.itemconfigure(self.note,text="托盘不可用，请保持窗口开启")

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
            if stage == "tray_startup":
                self.switch_startup()
                continue
            if stage == "poll":
                self.last_poll = value
                if self.stage in ("connecting","network"):
                    self.display("ready")
                else:
                    self.record()
                continue
            self.display(stage,value)
        if time.monotonic() >= self.next_heartbeat:
            self.record()
        self.root.after(100,self.tick)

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
                save(state)
            client.connect(state["account"])
            self.chat=Tasks(state["account"],self.stop,self.emit)
            relay=Relay(client,self.chat,state,self.stop,self.emit,dispatch=self.chat.dispatch)
            self.emit("connecting")
            errors=0
            while not self.stop.is_set():
                try:
                    if self.chat.expired:
                        raise Expired()
                    relay.poll()
                    if client.last_response and client.last_response!=self.last_poll:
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
            self.emit("expired","微信授权已失效，请重新扫码。")
        except RuntimeError as exc:
            self.emit("error",str(exc)[:90])
        except Exception:
            self.emit("error","无法启动，请检查运行环境和本机网络。")
        finally:
            if self.chat:
                self.chat.close()
            self.running=False

    def close(self):
        if self.stop.is_set():
            return
        self.stop.set()
        self.tray.stop()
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
