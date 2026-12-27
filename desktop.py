"""Native Windows workbench. All UI mutation runs on the Tk thread."""
from collections import deque
from datetime import datetime
import os
from pathlib import Path
import queue
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk, font
from uuid import UUID

from PIL import Image, ImageTk
from channel_hub import LABELS, FIELDS, STATES
from health import fresh, diagnostics as diagnostic_rows
from app_version import VERSION, REVISION
from desktop_search import SessionSearch

from windows_theme import palette, repaint, system_dark, title_bar

theme=palette(system_dark())
FONT="Microsoft YaHei UI"
SYMBOL="Segoe MDL2 Assets"
ASSETS=Path(__file__).resolve().parent/"assets"
AGENTS={"codex":"Codex","claude":"Claude Code","deepseek":"DeepSeek"}
TAB_NAMES=("运行日志","任务队列","会话","定时任务","任务记录")


class Panel(tk.Canvas):
    """A scalable Tk surface. Its children remain native controls."""
    def __init__(self,ui,parent,fill=None,edge=None,radius=8,**kw):
        super().__init__(parent,bg=parent.cget("bg"),bd=0,highlightthickness=0,
                         width=1,height=1,**kw)
        self.radius=ui.u(radius)
        self.edge=edge or theme.BORDER
        self.inside=tk.Frame(self,bg=fill or theme.PANEL)
        margin=max(1,self.radius//3)
        self.inside.place(x=margin,y=margin,relwidth=1,relheight=1,width=-2*margin,height=-2*margin)
        self.bind("<Configure>",self.draw)

    def theme_changed(self,mapping):
        self.edge=mapping.get(self.edge,self.edge)
        self.draw()

    def draw(self,event=None):
        self.delete("all")
        x,y,r=self.winfo_width()-1,self.winfo_height()-1,self.radius
        if min(x,y)<2*r:
            return
        self.create_polygon(r,0,x-r,0,x,0,x,r,x,y-r,x,y,x-r,y,r,y,0,y,0,y-r,0,r,0,0,
                            smooth=True,fill=self.inside.cget("bg"),outline=self.edge)


class Button(tk.Canvas):
    """Keyboard and mouse button with a Segoe glyph and a CJK label."""
    def __init__(self,ui,parent,text,command,icon="",primary=False,flat=False,w=0,h=32):
        self.ui,self.text,self.cmd,self.icon=ui,text,command,icon
        self.primary,self.flat,self.enabled=primary,flat,True
        self.over=False
        self.bg=parent.cget("bg")
        self.px=ui.u(w or (32 if not text else 24+len(text)*13+(22 if icon else 0)))
        self.py=ui.u(h)
        super().__init__(parent,bg=self.bg,width=self.px,height=self.py,bd=0,highlightthickness=0,
                         takefocus=True,cursor="hand2")
        self.bind("<Enter>",lambda e:self.hover(True))
        self.bind("<Leave>",lambda e:self.hover(False))
        self.bind("<ButtonRelease-1>",lambda e:self.invoke() if 0<=e.x<self.px and 0<=e.y<self.py else None)
        for key in ("<space>","<Return>"):
            self.bind(key,lambda e:self.invoke())
        self.bind("<FocusIn>",lambda e:self.hover(True))
        self.bind("<FocusOut>",lambda e:self.hover(False))
        self.draw()

    def invoke(self):
        if self.enabled:
            self.cmd()

    def theme_changed(self,mapping):
        self.bg=self.master.cget("bg")
        self.draw()

    def hover(self,yes):
        self.over=yes
        self.draw()

    def enable(self,enabled):
        if self.enabled!=enabled:
            self.enabled=enabled
            self.configure(cursor="hand2" if enabled else "arrow",takefocus=enabled)
            self.draw()

    def draw(self):
        u=self.ui.u
        self.delete("all")
        x,y,r=self.px-1,self.py-1,u(4)
        over=self.over and self.enabled
        fill=(theme.PRESSED if over else theme.PRIMARY) if self.primary else (
            theme.HOVER if over else (self.bg if self.flat else theme.SURFACE))
        if not self.enabled:
            fill=self.bg if self.flat else theme.SURFACE
        edge=fill if self.primary or self.flat else theme.EDGE
        fg=(theme.ON if self.primary else theme.TEXT) if self.enabled else theme.FAINT
        self.create_polygon(r,0,x-r,0,x,0,x,r,x,y-r,x,y,x-r,y,r,y,0,y,0,y-r,0,r,0,0,
                            smooth=True,fill=fill,outline=edge,width=1)
        if self.icon:
            self.create_text(u(18) if self.text else x/2,y/2,text=self.icon,fill=fg,font=(SYMBOL,-u(14)))
        if self.text:
            self.create_text(x/2+(u(10) if self.icon else 0),y/2,text=self.text,fill=fg,font=self.ui.f(13))


class Workbench:
    def __init__(self,window):
        self.w=window
        self.root,self.u=window.root,window.u
        u=self.u
        self.icons={}
        self.labels={}
        self.log_rows=deque(maxlen=800)
        self.snapshot={}
        self.tab=0
        self.page=1
        self.rows=[]
        self.last_rows=None
        self.session_search=SessionSearch(self.root)
        self.session_roots={}
        self.view_owner=None
        self.bound=None
        self.model=""
        self.last_sync=0
        self.next_refresh=0
        self.last_stage=None
        self.root.configure(bg=theme.BASE)
        self.root.minsize(u(762),u(491))
        self.root.resizable(True,True)
        title_bar(self.root,theme.dark)
        try:
            self.root.iconbitmap(str(ASSETS/"weiqiao.ico"))
        except tk.TclError:
            pass
        self.style()
        bar=self.row(self.root,theme.LOG,52)
        self.brand=self.icon("weiqiao.ico",28)
        tk.Label(bar,image=self.brand,bg=theme.LOG,bd=0).pack(side="left",padx=(u(19),u(9)))
        self.label(bar,"微桥",theme.TEXT,17,True).pack(side="left")
        tk.Frame(bar,bg=theme.BORDER,width=1,height=u(18)).pack(side="left",padx=u(15))
        self.menu_btns={}
        for name,key in (("文件","F"),("项目","P"),("任务","T"),("视图","V"),("帮助","H")):
            label=self.label(bar,name,theme.DIM,13)
            label.pack(side="left",ipadx=u(11),ipady=u(6))
            label.bind("<Enter>",lambda e:e.widget.configure(bg=theme.SURFACE,fg=theme.TEXT))
            label.bind("<Leave>",lambda e:e.widget.configure(bg=theme.LOG,fg=theme.DIM))
            label.bind("<Button-1>",lambda e,k=key:self.menu(k))
            self.root.bind("<Alt-"+key.lower()+">",lambda e,k=key:self.menu(k))
            self.menu_btns[key]=label
        self.hide=Button(self,bar,"后台运行",window.hide,"\ue921",h=30)
        self.hide.pack(side="right",padx=(u(20),u(18)))
        self.device=self.label(bar,os.environ.get("COMPUTERNAME","Windows")[:18],theme.DIM,12)
        self.device.pack(side="right",padx=(u(7),0))
        self.label(bar,"\ue7f4",theme.DIM,14,face=SYMBOL).pack(side="right")
        self.rule(self.root)

        strip=Panel(self,self.root)
        strip.configure(height=u(72))
        strip.pack(fill="x",padx=u(18),pady=u(12))
        self.channels=strip.inside
        self.channel_tiles={}
        for idx,(key,name) in enumerate(LABELS.items()):
            self.channels.grid_columnconfigure(idx,weight=1,uniform="channel")
            tile=Panel(self,self.channels,edge=theme.PANEL,cursor="hand2",takefocus=True)
            self.channel_tiles[key]=tile
            tile.grid(row=0,column=idx,sticky="nsew",padx=u(2),pady=u(3))
            cell=tile.inside
            cell.grid_columnconfigure(1,weight=1)
            cell.grid_rowconfigure((0,1),weight=1)
            self.icons[key]=self.icon("channels/"+key+(".ico" if key=="feishu" else ".png"),29)
            icon=tk.Label(cell,image=self.icons[key],text=name[:1],fg=theme.ACCENT,bg=theme.PANEL,bd=0)
            icon.grid(row=0,column=0,rowspan=2,padx=(u(10),u(8)))
            self.label(cell,name,theme.TEXT,13,True).grid(row=0,column=1,sticky="sw")
            self.labels[key]=self.label(cell,"未接入",theme.MUTED,11)
            self.labels[key].grid(row=1,column=1,sticky="nw",pady=(u(3),0))
            for widget in (tile,cell,*cell.winfo_children()):
                widget.bind("<Button-1>",lambda e,k=key:self.channel(k))
                for event in ("<Return>","<space>"):
                    widget.bind(event,lambda e,k=key:self.channel(k))
                for event,over in (("<Enter>",True),("<Leave>",False),("<FocusIn>",True),("<FocusOut>",False)):
                    widget.bind(event,lambda e,k=key,v=over:self.highlight_channel(k,v))
        self.channels.grid_rowconfigure(0,weight=1)

        summary=Panel(self,self.root)
        summary.configure(height=u(122))
        summary.pack(fill="x",padx=u(18))
        workspace=self.row(summary.inside,theme.PANEL,72)
        folder=tk.Canvas(workspace,bg=theme.PANEL,bd=0,highlightthickness=0,width=u(35),height=u(32),cursor="hand2")
        folder.pack(side="left",padx=(u(17),u(13)))
        folder.create_polygon(*[u(n) for n in (1,4,3,2,14,2,18,6,32,6,34,8,34,28,1,28)],fill="#e69b26")
        folder.create_rectangle(u(4),u(8),u(31),u(16),fill="#fff7df",outline="")
        folder.create_polygon(*[u(n) for n in (1,11,34,11,34,28,32,30,3,30,1,28)],fill="#ffcf55")
        folder.bind("<Button-1>",lambda e:self.open_dir())
        self.choose=Button(self,workspace,"切换项目",self.projects,"\ue8ab",True,h=34)
        self.choose.pack(side="right",padx=(u(9),u(14)))
        self.fresh=Button(self,workspace,"新会话",self.new_session,"\ue710",h=34)
        self.fresh.pack(side="right",padx=(u(9),0))
        self.agent_button=Button(self,workspace,"Codex  ▾",self.agents,w=122,h=34)
        self.agent_button.pack(side="right")
        project=tk.Frame(workspace,bg=theme.PANEL)
        project.pack(side="left",expand=True,fill="x",padx=(0,u(12)))
        self.name=self.label(project,"—",theme.TEXT,18,True)
        self.name.pack(anchor="w",fill="x")
        self.path=self.label(project,"",theme.DIM,12)
        self.path.pack(anchor="w",fill="x",pady=(u(3),0))
        self.path.configure(cursor="hand2")
        self.path.bind("<Button-1>",lambda e:self.open_dir())
        self.path.bind("<Button-3>",lambda e:self.copy(self.snapshot.get("root","")))
        self.path.bind("<Configure>",lambda e:self.render_path())
        tk.Frame(summary.inside,bg=theme.BORDER,height=1).pack(fill="x",padx=u(14))
        tools=tk.Frame(summary.inside,bg=theme.PANEL)
        tools.pack(expand=True,fill="both")
        self.run_dot=self.label(tools,"●",theme.MUTED,12)
        self.run_dot.pack(side="left",padx=(u(17),u(7)))
        self.run=self.label(tools,"等待连接",theme.TEXT,13,True)
        self.run.pack(side="left",padx=(0,u(19)))
        self.stop=Button(self,tools,"停止任务",self.stop_task,"\ue71a",h=28,flat=True)
        self.stop.pack(side="right",padx=(u(4),u(14)))
        self.stop.enable(False)
        self.open_chat=Button(self,tools,"在 Codex 中打开",self.open_codex,"\ue8a7",w=140,h=28,flat=True)
        self.metrics=[]
        for title in ("排队","今日任务","已回复"):
            tk.Frame(tools,bg=theme.BORDER,width=1,height=u(14)).pack(side="left")
            name=self.label(tools,title,theme.DIM,12)
            name.pack(side="left",padx=(u(14),u(7)))
            val=self.label(tools,"0",theme.TEXT,14,True,face="Segoe UI")
            val.pack(side="left",padx=(0,u(15)))
            if title=="今日任务":
                name.config(text="今日任务 ▾",fg=theme.ACCENT)
                for control in (name,val):
                    control.config(cursor="hand2")
                    control.bind("<Button-1>",lambda e:self.usage())
            self.metrics.append(val)
        self.status_bar=self.row(self.root,theme.BASE,34,side="bottom")
        self.status=self.label(self.status_bar,"正在连接微信",theme.DIM,12)
        self.status.pack(side="left",padx=u(20))
        self.autostart=self.label(self.status_bar,"",theme.ACCENT,11)
        self.autostart.config(cursor="hand2",takefocus=True)
        self.autostart.pack(side="left")
        for action in ("<Button-1>","<Return>","<space>"):
            self.autostart.bind(action,lambda _:self.w.switch_startup())
        self.connection_time=self.label(self.status_bar,"",theme.MUTED,11)
        self.connection_time.configure(cursor="hand2",takefocus=True)
        for action in ("<Button-1>","<Return>","<space>"):
            self.connection_time.bind(action,lambda _:self.diagnostics())
        self.connection_time.pack(side="right",padx=u(20))
        self.thread=self.label(self.status_bar,"",theme.MUTED,11)
        self.thread.pack(side="right")

        lower=tk.Frame(self.root,bg=theme.BASE)
        lower.pack(fill="both",expand=True,padx=u(18),pady=(u(13),0))
        rail=tk.Frame(lower,width=u(140),bg=theme.BASE)
        rail.pack_propagate(False)
        rail.pack(side="left",fill="y",padx=(0,u(12)))
        self.tabs=[]
        self.markers=[]
        glyphs=("\ue9d5","\ue8fd","\ue8bd","\ue823","\ue81c")
        for i,title in enumerate(TAB_NAMES):
            tab=Panel(self,rail,fill=theme.BASE,edge=theme.BASE,radius=5,cursor="hand2",takefocus=True)
            tab.configure(height=u(37))
            tab.pack(pady=(0,u(3)),fill="x")
            marker=tk.Frame(tab.inside,bg=theme.ACCENT,width=u(3),height=u(16))
            self.markers.append(marker)
            glyph=self.label(tab.inside,glyphs[i],theme.DIM,15,face=SYMBOL)
            glyph.pack(side="left",padx=(u(15),u(12)))
            lbl=self.label(tab.inside,title,theme.DIM,13)
            lbl.pack(side="left")
            for widget in (tab,tab.inside,marker,lbl,glyph):
                for key in ("<Button-1>","<Return>","<space>"):
                    widget.bind(key,lambda e,n=i:self.show_tab(n))
                for event,on in (("<Enter>",True),("<Leave>",False),("<FocusIn>",True),("<FocusOut>",False)):
                    widget.bind(event,lambda e,n=i,v=on:self.paint_tab(n,v))
            self.tabs.append((tab,lbl,glyph))
        rail.bind("<Configure>",self.fit_rail,add=True)
        content=Panel(self,lower,fill=theme.LOG)
        content.pack(fill="both",expand=True)
        self.toolbar=self.row(content.inside,theme.LOG,51)
        self.tab_title=self.label(self.toolbar,"",theme.TEXT,15,True)
        self.tab_title.pack(side="left",padx=u(16))
        self.options=tk.Frame(self.toolbar,bg=theme.LOG)
        self.options.pack(side="right",padx=(u(4),u(9)))
        self.search=tk.StringVar()
        self.search.trace_add("write",self.filter)
        self.rule(content.inside)
        self.body=tk.Frame(content.inside,bg=theme.LOG)
        self.body.pack(fill="both",expand=True)
        self.log=tk.Text(self.body,bg=theme.LOG,fg=theme.TEXT,bd=0,highlightthickness=0,wrap="none",state="disabled",
                         padx=u(16),pady=u(8),spacing1=u(5),spacing3=u(5),cursor="xterm",
                         insertbackground=theme.TEXT,selectbackground=theme.PRIMARY,selectforeground=theme.ON,font=self.f(13),
                         tabs=(u(90),u(156)))
        self.log_styles()
        self.table=ttk.Treeview(self.body,show="headings",selectmode="browse")
        self.table.bind("<Configure>",lambda e:self.fit_table(e.width))
        self.table.bind("<Double-1>",lambda e:self.row_action())
        self.table.bind("<Return>",lambda e:self.row_action())
        self.scroll=ttk.Scrollbar(self.body,orient="vertical")
        self.horizontal=ttk.Scrollbar(self.body,orient="horizontal",command=self.log.xview)
        self.log.configure(xscrollcommand=self.hscroll,yscrollcommand=lambda a,b:self.vscroll(self.log,a,b))
        self.table.configure(yscrollcommand=lambda a,b:self.vscroll(self.table,a,b))
        self.empty=self.label(self.body,"",theme.MUTED,13)
        self.sign=tk.Frame(self.root,bg=theme.BASE)
        self.scan=self.label(self.sign,"",theme.TEXT,17,True)
        self.scan.pack(pady=(u(14),u(10)))
        self.qr=self.label(self.sign,"",theme.DIM,13)
        self.qr.pack(pady=u(8))
        self.retry=Button(self,self.sign,"重新连接",lambda:self.w.start(self.w.stage!="error"),primary=True)
        self.show_tab(0)
        for key,fn in {"<Control-o>":self.projects,"<Control-n>":self.new_session,
                       "<Control-f>":self.focus_search,"<Control-l>":self.clear_logs,
                       "<F5>":self.refresh,"<F1>":self.help,"<Escape>":self.escape}.items():
            self.root.bind(key,lambda e,f=fn:f())
        self.event("系统","工作台已启动")
        self.event("系统","托盘已就绪" if self.w.tray.registered else "系统托盘不可用")
        self.refresh()

    def log_styles(self):
        self.log.tag_configure("time",foreground=theme.MUTED,font=self.f(13,face="Consolas"))
        colors={"微信":theme.GREEN,"项目":theme.ACCENT,"任务":theme.ACCENT,"定时":theme.PURPLE,"系统":theme.DIM,"异常":theme.RED}
        for name,color in colors.items():
            self.log.tag_configure(name,foreground=color)

    def icon(self,filename,size):
        try:
            with Image.open(ASSETS/filename) as im:
                pixels=self.u(size)
                img=im.convert("RGBA").resize((pixels,pixels),Image.Resampling.LANCZOS)
                return ImageTk.PhotoImage(img,master=self.root)
        except OSError:
            return None

    def fit_rail(self,event):
        height=min(self.u(39),max(1,(event.height-self.u(17))//len(self.tabs)))
        for tab,_,_ in self.tabs:
            tab.configure(height=height)

    def paint_tab(self,index,over=False):
        tab,label,glyph=self.tabs[index]
        active=index==self.tab
        tab.edge=theme.SELECT if active else theme.HOVER if over else theme.BASE
        self.tint(tab.inside,tab.edge)
        tab.draw()
        if active:
            self.markers[index].configure(bg=theme.PRIMARY)
            self.markers[index].place(x=0,rely=.5,anchor="w")
        else:
            self.markers[index].place_forget()
        label.config(fg=theme.TEXT if active or over else theme.DIM,font=self.f(13,active))
        glyph.config(fg=theme.ACCENT if active else theme.DIM)

    def highlight_channel(self,key,over):
        tile=self.channel_tiles[key]
        tile.edge=theme.HOVER if over else theme.PANEL
        self.tint(tile.inside,theme.HOVER if over else theme.PANEL)
        tile.draw()

    def f(self,size,bold=False,face=FONT):
        return (face,-self.u(size),"bold" if bold else "normal")

    def label(self,parent,text,color=None,size=13,bold=False,face=FONT):
        return tk.Label(parent,text=text,bg=parent.cget("bg"),fg=color or theme.TEXT,font=self.f(size,bold,face),
                        anchor="w",bd=0,padx=0,pady=0)

    def row(self,parent,color,height,side="top"):
        frame=tk.Frame(parent,bg=color,height=self.u(height))
        frame.pack(side=side,fill="x")
        frame.pack_propagate(False)
        frame.grid_propagate(False)
        return frame

    def rule(self,parent,side="top"):
        tk.Frame(parent,bg=theme.BORDER,height=1).pack(side=side,fill="x")

    @staticmethod
    def tint(cell,bg):
        for w in (cell,*cell.winfo_children()):
            w.configure(bg=bg)

    def style(self):
        st=ttk.Style(self.root)
        st.theme_use("clam")
        st.layout("Treeview",[("Treeview.treearea",{"sticky":"nswe"})])
        st.configure("Treeview",background=theme.LOG,fieldbackground=theme.LOG,foreground=theme.TEXT,borderwidth=0,
                     rowheight=self.u(34),font=self.f(13),lightcolor=theme.LOG,darkcolor=theme.LOG)
        st.configure("Treeview.Heading",background=theme.PANEL,foreground=theme.DIM,borderwidth=0,
                     lightcolor=theme.PANEL,darkcolor=theme.PANEL,relief="flat",font=self.f(12),padding=self.u(6))
        st.map("Treeview",background=[("selected",theme.SELECT)],foreground=[("selected",theme.TEXT)])
        st.map("Treeview.Heading",background=[("active",theme.SURFACE)])
        for style in ("Vertical.TScrollbar","Horizontal.TScrollbar"):
            st.configure(style,gripcount=0,troughcolor=theme.LOG,background=theme.BORDER,bordercolor=theme.LOG,
                         lightcolor=theme.BORDER,darkcolor=theme.BORDER,arrowcolor=theme.DIM,arrowsize=self.u(12))

    def vscroll(self,widget,a,b):
        if not widget.winfo_manager():
            return
        if float(a)>0 or float(b)<.999:
            if not self.scroll.winfo_manager():
                self.scroll.pack(side="right",fill="y",before=widget)
            self.scroll.set(a,b)
        else:
            self.scroll.pack_forget()

    def hscroll(self,a,b):
        if float(a)>0 or float(b)<.999:
            if self.tab==0 and self.log.winfo_manager() and not self.horizontal.winfo_manager():
                self.horizontal.pack(side="bottom",fill="x",before=self.log)
            self.horizontal.set(a,b)
        else:
            self.horizontal.pack_forget()

    def copy(self,value):
        if value:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)

    def event(self,kind,text):
        row=(time.strftime("%H:%M:%S"),kind,text)
        self.log_rows.append(row)
        if self.tab==0 and self.match(row):
            self.draw_log([row],False)

    def match(self,row):
        return self.search.get().strip().casefold() in " ".join(row).casefold()

    def draw_log(self,rows,replace=True):
        tail=replace or self.log.yview()[1]>.98
        self.log.config(state="normal")
        if replace:
            self.log.delete("1.0","end")
        for stamp,kind,msg in rows:
            self.log.insert("end",stamp+"\t","time",kind+"\t",kind,msg+"\n","body")
        self.log.delete("1.0",f"{max(1,int(self.log.index('end-1c').split('.')[0])-800)}.0")
        self.log.config(state="disabled")
        if tail:
            self.log.see("end")

    def clear_logs(self):
        if self.tab==0:
            self.log_rows.clear()
            self.draw_log([])

    def focus_search(self):
        if self.tab not in (0,2,4):
            self.show_tab(0)
        self.find.focus_set()
        self.find.select_range(0,"end")

    def escape(self):
        self.search.set("")
        self.root.focus_set()

    def show_tab(self,index):
        self.session_search.cancel()
        self.session_roots={}
        self.tab=index
        self.page=1
        self.last_rows=None
        self.tab_title.configure(text=TAB_NAMES[index])
        for i in range(len(self.tabs)):
            self.paint_tab(i)
        self.table.pack_forget()
        self.log.pack_forget()
        self.horizontal.pack_forget()
        self.scroll.pack_forget()
        self.empty.place_forget()
        for item in self.options.winfo_children():
            item.destroy()
        u=self.u
        if index in (0,2,4):
            search=tk.Frame(self.options,bg=theme.SURFACE,highlightbackground=theme.BORDER,highlightthickness=1)
            search.pack(side="left",padx=u(5))
            self.label(search,"\ue721",theme.DIM,13,face=SYMBOL).pack(side="left",padx=u(8))
            self.find=tk.Entry(search,bd=0,width=10 if index==2 else 15,bg=theme.SURFACE,fg=theme.TEXT,insertbackground=theme.TEXT,
                               font=self.f(12),textvariable=self.search)
            self.find.pack(side="left",pady=u(5))
            self.find.bind("<Return>",lambda e:self.filter())
        buttons=[
            [("复制",self.copy_log),("清空",self.clear_logs)],
            [("清空队列",self.clear_queue)],
            [("上一页",lambda:self.move_page(-1)),("下一页",lambda:self.move_page(1)),
             ("打开",self.open_selected),("接续会话",self.row_action)],
            [("刷新",self.refresh),("取消定时",self.row_action),("新建定时",self.schedule)],
            [("查看",self.row_action),("清除记录",self.clear_history)]
        ]
        tools=[]
        for title,fn in buttons[index]:
            button=Button(self,self.options,title,fn,flat=True,h=29)
            button.pack(side="left")
            tools.append(button)
        if index==2:
            self.previous_page,self.next_page=tools[:2]
        if index==0:
            self.log.pack(expand=True,fill="both")
            self.scroll.configure(command=self.log.yview)
        else:
            cols=((),("状态","项目","任务"),("会话","项目","最近更新"),("编号","计划","项目","任务"),
                  ("时间","来源","项目","任务","智能体","状态","回传"))[index]
            self.table.configure(columns=cols)
            for col in cols:
                self.table.heading(col,text="   "+col,anchor="w")
            self.fit_table(self.table.winfo_width())
            self.table.pack(expand=True,fill="both")
            self.scroll.configure(command=self.table.yview)
        self.search.set("")

    def fit_table(self,width):
        """Keep action and delivery fields on screen even at minimum window size."""
        if not self.tab:
            return
        columns=self.table["columns"]
        base=((),(77,120,176),(126,110,146),(53,150,90,147),(93,59,74,88,95,59,59))[self.tab]
        weight=((),(1,3,6),(6,3,1),(0,1,3,6),(1,1,2,5,1,1,1))[self.tab]
        if len(columns)!=len(base):
            return
        widths=[self.u(n) for n in base]
        available=max(sum(widths),width-self.u(3))
        extra=available-sum(widths)
        widths=[n+int(extra*w/sum(weight)) for n,w in zip(widths,weight)]
        widths[weight.index(max(weight))]+=available-sum(widths)
        for col,value in zip(columns,widths):
            self.table.column(col,anchor="w",width=value,minwidth=self.u(42),stretch=False)

    def copy_log(self):
        s=self.log.get("sel.first","sel.last") if self.log.tag_ranges("sel") else self.log.get("1.0","end-1c")
        self.copy(s)

    def filter(self,*_):
        self.page=1
        if self.tab==0:
            self.draw_log(row for row in self.log_rows if self.match(row))
        else:
            self.fill_table(debounce=self.tab==2 and bool(self.search.get()) and bool(_))

    def move_page(self,amount):
        if self.tab==2 and (self.previous_page if amount<0 else self.next_page).enabled:
            self.page=max(1,self.page+amount)
            self.fill_table()

    def fill_table(self,*,debounce=False):
        if self.tab==0:
            return
        chat=self.w.chat
        if chat and chat.stopped():
            chat=None
        data=[]
        empty=("","暂无任务","暂无会话","暂无定时任务","暂无任务记录")[self.tab]
        if self.tab==2:
            self.previous_page.enable(False)
            self.next_page.enable(False)
            self.session_roots={}
            self.tab_title.configure(text=f"会话 · {self.page}")
        try:
            if self.tab==1:
                data=[(str(i),row) for i,row in enumerate(self.snapshot.get("queue",()))]
            elif self.tab==2 and chat:
                if self.snapshot.get("provider","codex")!="codex":
                    self.session_search.cancel()
                    empty="本地会话列表仅支持 Codex"
                else:
                    query,page=self.search.get(),self.page
                    selected=self.table.selection() if self.session_search.applied==(query,page) else ()
                    def deliver(result):
                        if (self.tab!=2 or self.w.chat is not chat or chat.stopped()
                                or self.snapshot.get("provider","codex")!="codex"
                                or self.search.get()!=query or self.page!=page):
                            return False
                        rows,self.session_roots,more=result if result is not None else ([],{},False)
                        self.previous_page.enable(page>1)
                        self.next_page.enable(more)
                        self.render_rows(rows,"读取失败" if result is None else
                                         "没有匹配的会话" if query else "暂无会话")
                        if selected and self.table.exists(selected[0]):
                            self.table.selection_set(selected[0])
                            self.table.see(selected[0])
                        return True
                    self.render_rows([],"正在读取会话…")
                    self.session_search.request(chat.catalog,query,page,deliver,debounce=debounce)
                    return
            elif self.tab==3 and chat:
                for job in chat.jobs.list_desktop():
                    when=datetime.fromisoformat(job["when"])
                    label=when.strftime("每天 %H:%M" if job["daily"] else "%Y-%m-%d %H:%M")
                    data.append((job["id"],("#"+job["id"],label,Path(job["root"]).name,
                                            job["state"]+" · "+" ".join(job["text"].split())[:80])))
                for index,event in enumerate(chat.jobs.events()):
                    label=datetime.fromisoformat(event["when"]).strftime("%Y-%m-%d %H:%M")
                    count=f" · {event['count']} 次" if event["count"]>1 else ""
                    data.append(("event-"+str(index),("#"+event["id"],label,"",event["state"]+count)))
            elif self.tab==4 and chat:
                if self.search.get().strip():
                    empty="没有匹配的任务"
                for r in chat.desktop_records():
                    row=tuple(r[k] for k in ("when","source","project","title","agent","status","delivery"))
                    if self.match((*row,"#"+str(r["number"]),r["root"],r["result"])):
                        data.append((str(r["number"]),row))
        except (OSError,RuntimeError,ValueError):
            empty="读取失败"
        self.render_rows(data,empty)

    def render_rows(self,data,empty):
        if (data,empty)==self.last_rows:
            return
        self.last_rows=(data,empty)
        self.rows=data
        selected=self.table.selection()
        self.table.delete(*self.table.get_children())
        for key,values in data:
            self.table.insert("","end",iid=key,values=["  "+str(v) for v in values])
        if self.tab==4 and selected and self.table.exists(selected[0]):
            self.table.selection_set(selected[0])
        if not data:
            self.empty.config(text=empty)
            self.empty.place(relx=.5,rely=.52,anchor="center")
        else:
            self.empty.place_forget()

    def row_action(self):
        sel=self.table.selection()
        if not sel or not self.w.chat:
            return
        if self.tab==1:
            batch=self.snapshot.get("batches",{}).get(sel[0])
            if batch:
                self.attachments(batch)
        elif self.tab==2:
            expected=self.session_roots.get(sel[0])
            if expected:
                self.perform(lambda c:c.desktop_session(sel[0],expected))
        elif self.tab==3 and sel[0].isdecimal() and self.confirm("取消定时任务 #"+sel[0]+"？"):
            self.perform(lambda c:c.desktop_schedule("取消定时 "+sel[0]))
            self.fill_table()
        elif self.tab==4:
            self.record(int(sel[0]))

    def render_path(self):
        path=self.snapshot.get("root","")
        item=Path(path)
        name=item.name or item.drive or "—"
        if path and self.w.chat and item==self.w.chat.default:
            name="默认工作区"
        if self.snapshot.get("blocked"):
            name="等待选择项目"
        width=self.path.winfo_width()
        def fit(value,field):
            if width<50:
                return value
            ft=font.Font(root=self.root,font=field.cget("font"))
            if ft.measure(value)<=width:
                return value
            lo,hi=0,len(value)
            while lo+1<hi:
                mid=(lo+hi)//2
                if ft.measure(value[:3]+"…"+value[-mid:])<=width:
                    lo=mid
                else:
                    hi=mid
            return value[:3]+"…"+value[-lo:] if lo else "…"
        self.name.config(text=fit(name,self.name))
        self.path.config(text=fit(path,self.path))

    def refresh(self):
        self.sync(True)
        if self.tab:
            self.fill_table()

    def sync(self,force=False):
        global theme
        if not force and time.monotonic()<self.next_refresh:
            return
        self.next_refresh=time.monotonic()+.85
        dark=system_dark()
        if theme.dark!=dark:
            theme=palette(dark)
            repaint(self.root,dark)
            self.style()
            self.log_styles()
        chat=self.w.chat
        ok=bool(chat and not chat.stopped())
        stamp=self.w.last_poll
        online=ok and bool(chat.online.is_set()) and fresh(stamp)
        stage=getattr(self.w,"stage",None)
        stale=stage=="stale" or (ok and stamp and not fresh(stamp))
        snapshot=chat.desktop_snapshot() if ok else {}
        if not isinstance(snapshot,dict):
            snapshot={}
        prev=self.snapshot
        self.snapshot=snapshot
        owner=chat if ok else None
        if owner is not self.view_owner:
            self.view_owner=owner
            self.session_search.cancel()
            if self.tab:
                self.fill_table()
        if force or (prev.get("root"),prev.get("blocked"))!=(snapshot.get("root"),snapshot.get("blocked")):
            self.render_path()
        agent=snapshot.get("provider","codex")
        if agent!=self.model:
            self.model=agent
            self.agent_button.text=AGENTS[agent]+"  ▾"
            self.agent_button.draw()
            if self.tab==2:
                self.fill_table()
        busy=bool(snapshot.get("active"))
        transfer=snapshot.get("transfer") if not busy else None
        paused=bool(transfer and snapshot.get("transfer_paused"))
        self.stop.cmd=(lambda:self.attachments(transfer)) if transfer else self.stop_task
        action,icon=("查看附件","\ue723") if transfer else ("停止任务","\ue71a")
        if self.stop.text!=action:
            self.stop.text,self.stop.icon=action,icon
            self.stop.draw()
        self.stop.enable(busy or bool(transfer))
        if agent=="codex" and snapshot.get("thread"):
            if not self.open_chat.winfo_manager():
                self.open_chat.pack(side="right")
            self.open_chat.enable(not busy)
        else:
            self.open_chat.pack_forget()
        for b in (self.choose,self.fresh,self.agent_button):
            b.enable(ok and not busy and not snapshot.get("waiting"))
        self.hide.enable(self.w.tray.registered)
        elapsed=snapshot.get("elapsed",0)
        progress=snapshot.get("progress","空闲") if ok else "未连接"
        if ok and not busy:
            if not online:
                progress="收件未确认" if stale else "等待微信"
            elif not transfer and (held:=snapshot.get("current_held",snapshot.get("held"))):
                progress=f"{held} 项待确认"
        if busy:
            progress={"正在调用已连接的工具":"正在调用工具",
                      "正在修改工作目录内的文件":"正在修改文件"}.get(progress,progress)
            progress=(progress if len(progress)<=12 else progress[:11]+"…")+f"  {elapsed//60:02}:{elapsed%60:02}"
        self.run.config(text=progress)
        self.run_dot.config(fg=theme.AMBER if paused else theme.ACCENT if busy or transfer
                            else theme.GREEN if online else theme.MUTED)
        budget=snapshot.get("budget",{})
        total=str(budget.get("used",snapshot.get("calls",0)))
        if budget.get("limit"):
            total+="/"+str(budget["limit"])
        self.metrics[1].config(fg=theme.AMBER if budget.get("exhausted") else theme.TEXT)
        for label,value in zip(self.metrics,[snapshot.get("waiting",0),total,self.w.count]):
            label.config(text=value)
        hub=self.w.hub
        details=hub.details() if hub else {}
        bound=bool(self.w.bound)
        for key,lbl in self.labels.items():
            detail=details.get(key,{})
            joined=bound if key=="weixin" else detail.get("verified")
            state=("online" if online else "offline") if key=="weixin" else detail.get("state")
            msg="未接入"
            color=theme.MUTED
            if key=="weixin" and stage=="expired":
                msg,color="授权已过期",theme.RED
            elif key=="weixin" and stale:
                msg,color="收件待确认",theme.AMBER
            elif key!="weixin" and detail.get("paused"):
                msg,color="主账号暂停",theme.AMBER
            elif detail.get("validating"):
                msg,color=("验证新账号" if joined else "验证中"),theme.AMBER
            elif detail.get("rejected"):
                msg,color=("换号失败",theme.AMBER) if joined else ("验证失败",theme.RED)
            elif joined:
                msg="●  仅状态" if detail.get("access")=="status" else "●  已接入"
                color=theme.GREEN
                if key!="weixin" and not online:
                    msg,color="等待微信",theme.AMBER
                elif state!="online":
                    msg=STATES.get(state,"离线")
                    color=theme.AMBER
            elif detail:
                msg,color=("验证失败",theme.RED) if state=="error" else ("连接中",theme.AMBER)
            if lbl.cget("text")!=msg or lbl.cget("fg")!=color:
                lbl.config(text=msg,fg=color)
                self.highlight_channel(key,False)
        count=1+sum(v["state"]=="online" and v["verified"] for v in details.values()) if online else 0
        self.autostart.config(text="登录启动 · 开" if getattr(self.w,"autostart",False) else "登录启动 · 关")
        self.status.config(text=f"在线渠道  {count} / {len(LABELS)}    ·    "+(
            "托盘已启用" if self.w.tray.registered else "托盘不可用"))
        self.thread.config(text=("会话  "+snapshot["thread"][:8]) if snapshot.get("thread") else "新会话")
        received=time.strftime("%H:%M:%S" if fresh(stamp) else "%m-%d %H:%M",time.localtime(stamp)) if stamp else "—"
        self.connection_time.config(text="服务器响应  "+received)
        if self.tab in (1,4):
            self.fill_table()
        if self.tab==3 and time.monotonic()-self.last_sync>10:
            self.last_sync=time.monotonic()
            self.fill_table()

    def stage(self,name,value=None):
        labels={"start":("系统","正在启动服务"),"connecting":("微信","正在连接"),
                "stale":("异常","多次未收到微信响应，已暂停新任务"),
                "ready":("微信","连接成功"),"network":("异常","微信连接中断，正在重试"),
                "model_error":("异常","智能体执行失败"),"schedule_error":("异常","定时任务异常"),
                "delivery":("异常","消息回传失败"),"expired":("异常","微信授权已过期"),
                "error":("异常","连接失败"),"storage":("异常","登录记录不可用"),
                "qr":("微信","等待扫码"),"scanned":("微信","等待手机确认")}
        if name in labels and name!=self.last_stage:
            self.event(*labels[name])
        self.last_stage=name
        if name in ("qr","scanned","expired","storage","error"):
            self.sign.place(x=0,y=self.u(148),relwidth=1,relheight=1,height=-self.u(182))
            self.sign.lift()
            self.retry.pack_forget()
            if name=="qr":
                from weixin import qr_image
                size=min(self.u(240),max(126,self.root.winfo_height()-self.u(254)))
                self.scan.config(text="微信扫码登录")
                self.photo=ImageTk.PhotoImage(qr_image(value,size),master=self.root)
                self.qr.config(image=self.photo,text="")
            else:
                self.qr.config(image="",text=str(value or "")[:100],wraplength=self.u(590))
                self.photo=None
                self.scan.config(text="请在手机上确认" if name=="scanned" else "连接需要处理")
                if name!="scanned":
                    self.retry.pack(pady=self.u(20))
        else:
            self.sign.place_forget()
            self.qr.config(image="",text="")
            self.photo=None
        self.sync(True)

    def popup(self,parent,items):
        if hasattr(self,"active_menu"):
            self.active_menu.destroy()
        menu=tk.Menu(self.root,tearoff=False,bg=theme.SURFACE,fg=theme.TEXT,font=self.f(13),
                     activebackground=theme.PRIMARY,activeforeground=theme.ON)
        self.active_menu=menu
        for item in items:
            if item is None:
                menu.add_separator()
            else:
                title,cmd,*short=item
                menu.add_command(label=title,command=cmd,accelerator=short[0] if short else "")
        try:
            menu.tk_popup(parent.winfo_rootx(),parent.winfo_rooty()+parent.winfo_height())
        finally:
            menu.grab_release()

    def menu(self,key):
        from resident import autostart_enabled
        items={
            "F":[("打开工作目录",self.open_dir),("选择目录…",self.w.choose_directory,"Ctrl+O"),
                 None,(("✓  " if autostart_enabled() else "")+"登录时启动",self.w.switch_startup),
                 ("最小化到托盘",self.w.hide),None,("退出",self.quit)],
            "P":[("最近项目",self.projects),("切换目录…",self.w.choose_directory,"Ctrl+O"),
                 ("新会话",self.new_session,"Ctrl+N"),("历史会话",lambda:self.show_tab(2)),
                 ("选择智能体",self.agents)],
            "T":[("停止当前任务",self.stop_task),("清空队列",self.clear_queue),
                 ("任务记录",lambda:self.show_tab(4)),("用量与限额…",self.usage),
                 None,("新建定时任务…",self.schedule),("定时任务",lambda:self.show_tab(3))],
            "V":[(n,lambda j=i:self.show_tab(j)) for i,n in enumerate(TAB_NAMES)]+[
                 None,("搜索",self.focus_search,"Ctrl+F"),("刷新",self.refresh,"F5")],
            "H":[("使用说明",self.help,"F1"),("连接诊断…",self.diagnostics),("关于微桥",self.about)]
        }
        self.popup(self.menu_btns[key],items[key])

    def projects(self):
        if not self.w.chat or not self.choose.enabled:
            return
        entries=[("选择其他目录…",self.w.choose_directory),None]
        for path,_ in self.w.chat.catalog.projects()[:12]:
            name=(path.name or path.drive)+"    "+str(path.parent)
            entries.append((name[:90].replace("&","&&"),lambda p=path:self.perform(lambda c:c.choose_directory(str(p)))))
        self.popup(self.choose,entries)

    def perform(self,fn):
        from tasks import Notice
        if not self.w.chat or self.w.chat.stopped():
            self.notice("微信主账号尚未连接。")
            return False
        try:
            result=fn(self.w.chat)
        except Notice as exc:
            self.notice(str(exc))
            return False
        except (OSError,RuntimeError,ValueError,ImportError):
            self.notice("操作失败，请检查本机配置。")
            return False
        self.refresh()
        if isinstance(result,str) and result:
            self.event("系统",result)
        return True

    def notice(self,text):
        messagebox.showinfo("微桥",text,parent=self.root)

    def confirm(self,text):
        return messagebox.askyesno("微桥",text,parent=self.root,default=messagebox.NO)

    def open_dir(self):
        path=self.snapshot.get("root")
        try:
            if path and Path(path).is_dir():
                os.startfile(path)
            elif path:
                self.notice("工作目录已不存在。")
        except OSError:
            self.notice("无法打开工作目录。")

    def open_selected(self):
        selected=self.table.selection()
        if self.tab==2 and selected:
            self.open_codex(selected[0])

    def open_codex(self,thread_id=None):
        if self.snapshot.get("provider","codex")!="codex":
            return
        try:
            ident=str(UUID(str(thread_id or self.snapshot.get("thread"))))
            os.startfile("codex://threads/"+ident)
        except ValueError:
            self.notice("没有可打开的 Codex 会话。")
        except OSError:
            self.notice("无法打开会话，请检查是否已安装 Codex 桌面版。")

    def new_session(self):
        self.perform(lambda c:c.desktop_session())

    def stop_task(self):
        if self.snapshot.get("active"):
            self.perform(lambda c:c.desktop_stop())

    def attachments(self,batch):
        from tasks import Notice
        chat=self.w.chat
        if not chat or chat.stopped():
            return
        try:
            preview=chat.desktop_files(batch)
        except Notice as exc:
            self.notice(str(exc))
            self.refresh()
            return
        u=self.u
        win,box=self.dialog("微信附件")
        can_send=preview["paused"] and preview["same_chat"]
        heading="待补发" if can_send else "正在发送" if preview["same_chat"] else "已搁置"
        if can_send and not preview["current"]:
            heading="此前任务"
        self.label(box,heading+f"  ·  {len(preview['entries'])} 个附件",theme.TEXT,16,True).pack(anchor="w")
        when=datetime.fromtimestamp(preview["created"]).strftime("%m-%d %H:%M")
        project=self.label(box,preview["project"]+"   ·   "+when,theme.DIM,12)
        project.config(wraplength=u(410),justify="left")
        project.pack(anchor="w",pady=(u(4),u(13)))
        self.rule(box)
        choices={}
        first=None
        def apply(numbers):
            if self.w.chat is chat:
                self.perform(lambda c:c.desktop_update_files(preview,numbers))
            win.destroy()

        def selected():
            return tuple(n for n,value in choices.items() if value.get())
        for number,name in preview["entries"]:
            line=tk.Frame(box,bg=theme.PANEL)
            line.pack(fill="x",pady=u(7))
            if number in preview["unknown"]:
                self.label(line,"未确认",theme.AMBER,12).pack(side="right",padx=(u(12),0))
            title=name if len(name)<=45 else name[:25]+"…"+name[-17:]
            if not name.startswith((f"{number}-",f"{number}_",f"{number}.")):
                title=f"{number}   {title}"
            if can_send:
                choices[number]=tk.BooleanVar(win,value=False)
                control=tk.Checkbutton(line,text=title,variable=choices[number],
                        command=lambda:send.enable(bool(selected())),bg=theme.PANEL,fg=theme.TEXT,
                        activebackground=theme.SURFACE,activeforeground=theme.TEXT,selectcolor=theme.LOG,
                        anchor="w",font=self.f(13),wraplength=u(395),justify="left",borderwidth=0,
                        highlightthickness=1,highlightbackground=theme.PANEL,highlightcolor=theme.ACCENT)
            else:
                control=self.label(line,title,theme.TEXT,13)
                control.config(wraplength=u(395),justify="left")
            control.pack(side="left",fill="x",expand=True)
            first=first or control
        self.rule(box)
        footer=tk.Frame(box,bg=theme.PANEL)
        footer.pack(fill="x",pady=(u(15),0))
        Button(self,footer,"停止发送",lambda:apply(None),flat=True).pack(side="left",padx=(0,u(65)))
        if can_send:
            send=Button(self,footer,"补发所选",lambda:apply(selected()),primary=True)
            send.pack(side="right",padx=(u(8),0))
            send.enable(False)
        close=Button(self,footer,"关闭",win.destroy)
        close.pack(side="right")
        self.present(win,first if can_send else close)

    def clear_queue(self):
        if self.snapshot.get("waiting") and self.confirm("清空全部排队任务？"):
            self.perform(lambda c:c.desktop_clear())

    def quit(self):
        if not self.snapshot.get("active") or self.confirm("当前任务将中断。确认退出？"):
            self.w.close()

    def help(self):
        self.notice("发「项目」后回复编号，或说「回到网站项目，接着整理周报」。\n"
                    "发「任务记录」查看结果，「今日用量」查次数，「停止」中断任务。\n\n"
                    "共用会话的账号可以操作同一项目。文字结果回到原私聊。\n"
                    "附件和定时任务目前通过微信处理。")

    def about(self):
        from resident import APP
        build=REVISION[:12] or "源码运行"
        self.notice(f"微桥   {VERSION}\nWeixin Codex Bridge · {build}\nMIT License\n\n{APP}")

    def diagnostics(self):
        win,box=self.dialog("连接诊断")
        u=self.u
        fields=tk.Frame(box,bg=theme.PANEL)
        fields.pack(fill="x")
        values=[]
        for index,(label,_) in enumerate(diagnostic_rows({})):
            self.label(fields,label,theme.MUTED,13).grid(row=index,column=0,sticky="w",pady=u(6),padx=(0,u(32)))
            value=self.label(fields,"",theme.TEXT,13,index==1)
            value.grid(row=index,column=1,sticky="w")
            values.append(value)
        self.rule(box)
        footer=tk.Frame(box,bg=theme.PANEL)
        footer.pack(fill="x",pady=(u(14),0))

        def refresh():
            chat=self.w.chat
            info=dict(provider=chat.provider,**chat.task_counts()) if chat and not chat.stopped() else {}
            info.update(connected=bool(chat and not chat.stopped() and chat.online.is_set()),
                        last_poll=self.w.last_poll,last_message=getattr(chat,"last_message",0),
                        last_delivery=getattr(chat,"last_delivery",0))
            rows=diagnostic_rows(info)
            for field,(_,text) in zip(values,rows):
                field.configure(text=text)
            return rows

        def copy(*_):
            self.copy("\n".join(f"{name}  {value}" for name,value in refresh()))
            save.text="已复制"
            save.draw()
            return "break"

        timer=None

        def tick():
            nonlocal timer
            refresh()
            timer=win.after(1000,tick)

        def dispose(event):
            if event.widget is win and timer:
                win.after_cancel(timer)

        save=Button(self,footer,"复制诊断",copy,primary=True)
        save.pack(side="right")
        Button(self,footer,"关闭",win.destroy).pack(side="right",padx=u(8))
        win.bind("<Control-c>",copy)
        win.bind("<Destroy>",dispose,add=True)
        tick()
        self.present(win,save)

    def confirm_clear(self,chat,*,disable=False):
        preview=chat.desktop_clear_preview()
        title="关闭历史留存并清理记录？" if disable else "清除本机任务记录？"
        text=(f"{title}\n\n删除 {preview['completed']} 条历史、{preview['interrupted']} 条中断记录和上次结果。\n"
              f"保留 {preview['outbox']} 条待回传、{preview['held']} 条待确认及用量。\n"
              "补做选项将清除，原生会话、收件箱和交付文件保留。")
        if self.confirm(text) and self.w.chat is chat:
            return preview

    def clear_history(self):
        chat=self.w.chat
        if not chat or chat.stopped():
            self.notice("微信主账号尚未连接。")
            return
        preview=self.confirm_clear(chat)
        if preview is not None:
            self.perform(lambda c:c.desktop_clear_records(preview))

    def record(self,number):
        chat=self.w.chat
        item=next((r for r in chat.desktop_records() if r["number"]==number),None)
        if not item:
            self.refresh()
            return
        u=self.u
        win,box=self.dialog("任务记录  #"+str(number),True)
        win.minsize(u(460),u(310))
        title=self.label(box,item["title"] or "附件任务",theme.TEXT,15,True)
        title.config(wraplength=u(557),justify="left")
        title.pack(fill="x")
        meta=[item[k] for k in ("when","source","agent","status","delivery")]
        if "duration" in item:
            meta.append(str(item["duration"])+" 秒")
        self.label(box,"   ·   ".join(meta),theme.DIM,12).pack(fill="x",pady=(u(8),u(4)))
        path=self.label(box,item["root"],theme.ACCENT,12)
        path.config(cursor="hand2",wraplength=u(557),justify="left")
        path.pack(fill="x",pady=(0,u(12)))
        path.bind("<Button-1>",lambda _:self.copy(item["root"]))
        result=item["result"]
        footer=tk.Frame(box,bg=theme.PANEL)
        footer.pack(side="bottom",fill="x",pady=(u(13),0))
        def run(fn):
            if self.w.chat is not chat:
                win.destroy()
                return
            if self.perform(fn):
                win.destroy()
        if item["delivery"]=="待回传":
            def resend():
                if self.confirm("将缓存结果补发至原私聊？"):
                    run(lambda c:c.desktop_resend(number))
            Button(self,footer,"补发结果",resend,primary=True).pack(side="right")
            def discard():
                if self.confirm("停止回传这条结果？关闭历史记录时，内容将一并清除。"):
                    run(lambda c:c.desktop_discard_delivery(number))
            Button(self,footer,"放弃回传",discard,flat=True).pack(side="right",padx=u(6))
        elif item.get("thread") and item["provider"]=="codex" and item["outcome"]!="running":
            Button(self,footer,"接续会话",lambda:run(lambda c:c.desktop_resume_record(number)),
                   primary=True).pack(side="right")
        if result:
            Button(self,footer,"复制结果",lambda:self.copy(result)).pack(side="right",padx=(0,u(8)))
        usage=item.get("usage",{})
        tokens=[f"{name} {usage[k]:,}" for k,name in
                (("input_tokens","输入"),("output_tokens","输出")) if k in usage]
        if tokens:
            self.label(footer,"   ".join(tokens)+" tokens",theme.DIM,11).pack(side="left",fill="y")
        body=tk.Text(box,bg=theme.LOG,fg=theme.TEXT,relief="flat",wrap="char",font=self.f(13),
                     padx=u(12),pady=u(10),width=66,height=13,spacing3=u(4),
                     selectbackground=theme.PRIMARY,selectforeground=theme.ON,cursor="xterm",highlightthickness=0)
        scroll=ttk.Scrollbar(box,orient="vertical",command=body.yview)
        body.pack(fill="both",expand=True)
        def scroll_changed(start,end):
            if float(start)<=0 and float(end)>=1:
                scroll.pack_forget()
            elif not scroll.winfo_manager():
                scroll.pack(side="right",fill="y",before=body)
            scroll.set(start,end)
        body.configure(yscrollcommand=scroll_changed)
        body.insert("1.0",result or item["status"])
        body.configure(state="disabled")
        self.present(win,body)

    def usage(self):
        chat=self.w.chat
        if not chat or chat.stopped():
            self.notice("请先连接微信主账号。")
            return
        budget=chat.desktop_snapshot()["budget"]
        u=self.u
        win,box=self.dialog("用量与限额")
        self.label(box,f"今日模型任务    {budget['used']} 次",theme.TEXT,16,True).pack(anchor="w")
        line="     ".join(f"{name}  {budget['counts'].get(k,0)}" for k,name in AGENTS.items())
        self.label(box,line,theme.DIM,12).pack(anchor="w",pady=(u(6),u(18)))
        self.rule(box)
        row=tk.Frame(box,bg=theme.PANEL)
        row.pack(fill="x",pady=(u(16),u(10)))
        self.label(row,"每日任务上限    0 为不限",theme.TEXT,13).pack(side="left")
        limit=tk.Entry(row,bd=0,width=9,bg=theme.LOG,fg=theme.TEXT,insertbackground=theme.TEXT,
                       font=self.f(14),justify="center",highlightthickness=1,
                       highlightbackground=theme.BORDER,highlightcolor=theme.ACCENT)
        limit.insert(0,str(budget["limit"]))
        limit.pack(side="right",ipady=u(4),padx=(u(28),0))
        keep=tk.BooleanVar(win,value=budget["keep"])
        tk.Checkbutton(box,text="保留最近 30 条任务记录",variable=keep,bg=theme.PANEL,fg=theme.TEXT,
                       activebackground=theme.PANEL,activeforeground=theme.TEXT,selectcolor=theme.LOG,
                       font=self.f(13),borderwidth=0,highlightthickness=0).pack(anchor="w")
        counts="   ·   ".join(f"{name} {budget.get(key,0)}" for name,key in (
            ("尝试","attempted"),("已提交","submitted"),("预留","reserved"),("未知","unknown")))
        self.label(box,counts,theme.DIM,12).pack(anchor="w",pady=(u(10),u(16)))
        self.rule(box)
        footer=tk.Frame(box,bg=theme.PANEL)
        footer.pack(fill="x",pady=(u(14),0))
        def save(*_):
            raw=limit.get().strip()
            if not raw.isdecimal() or len(raw)>5:
                messagebox.showinfo("用量与限额","请输入 0 到 99999 之间的整数。",parent=win)
                return
            if self.w.chat is not chat:
                win.destroy()
                return
            opts={}
            if budget["keep"] and not keep.get():
                preview=self.confirm_clear(chat,disable=True)
                if preview is None:
                    return
                opts["preview"]=preview
            if self.perform(lambda c:c.desktop_preferences(int(raw),keep.get(),**opts)):
                win.destroy()
        Button(self,footer,"保存",save,primary=True).pack(side="right")
        Button(self,footer,"取消",win.destroy).pack(side="right",padx=u(8))
        win.bind("<Return>",save)
        limit.select_range(0,"end")
        self.present(win,limit)

    def dialog(self,title,resizable=False):
        win=tk.Toplevel(self.root,bg=theme.PANEL)
        win.withdraw()
        win.title(title)
        win.resizable(resizable,resizable)
        win.transient(self.root)
        title_bar(win,theme.dark)
        u=self.u
        box=tk.Frame(win,bg=theme.PANEL,padx=u(22),pady=u(18))
        box.pack(fill="both",expand=True)
        return win,box

    def present(self,win,focus):
        win.bind("<Escape>",lambda e:win.destroy())
        win.update_idletasks()
        x=self.root.winfo_rootx()+(self.root.winfo_width()-win.winfo_reqwidth())//2
        y=self.root.winfo_rooty()+(self.root.winfo_height()-win.winfo_reqheight())//2
        win.geometry(f"+{max(x,0)}+{max(y,0)}")
        win.deiconify()
        win.grab_set()
        focus.focus_set()

    def form(self,title,fields,action,submit="保存",note=""):
        win,box=self.dialog(title)
        u=self.u
        inputs={}
        for key,label in fields:
            self.label(box,label,theme.DIM,12).pack(anchor="w",pady=(u(5),u(3)))
            entry=tk.Entry(box,width=39,relief="flat",bg=theme.LOG,fg=theme.TEXT,insertbackground=theme.TEXT,
                           show="●" if key in ("token","app_secret","app_token","api_key") else "",
                           font=self.f(14),highlightthickness=1,highlightcolor=theme.ACCENT,highlightbackground=theme.BORDER)
            entry.pack(fill="x",ipady=u(6),pady=(0,u(9)))
            inputs[key]=entry
        if note:
            self.label(box,note,theme.AMBER,12).pack(anchor="w",pady=(u(3),u(12)))
        self.rule(box)
        footer=tk.Frame(box,bg=theme.PANEL)
        footer.pack(fill="x",pady=(u(14),0))
        def accept(*_):
            values={k:v.get().strip() for k,v in inputs.items()}
            if not all(values.values()):
                messagebox.showinfo(title,"请填写所有字段。",parent=win)
                return
            if action(values):
                win.destroy()
        Button(self,footer,submit,accept,primary=True).pack(side="right")
        Button(self,footer,"取消",win.destroy).pack(side="right",padx=u(8))
        win.bind("<Return>",accept)
        self.present(win,next(iter(inputs.values())))

    def schedule(self):
        def create(values):
            if values["task"].startswith(("交付 ","/deliver ")) and not self.confirm(
                    "允许这项计划按指定时间将生成的文件发送到微信主账号？"):
                return False
            return self.perform(lambda c:c.desktop_schedule("定时 "+values["when"]+" "+values["task"]))
        self.form("新建定时任务",(("when","执行时间（每天 09:00 或 10分钟后）"),("task","任务内容")),
                  create,"添加","由 Codex 在当前目录执行，结果发送到微信。")

    def agents(self):
        def change(key):
            self.perform(lambda c:c.desktop_agent(key))
        def secret():
            self.form("DeepSeek",(("api_key","API Key"),),
                lambda v:self.perform(lambda c:c.desktop_agent("deepseek",v["api_key"])),"保存并切换",
                "任务将通过 Claude Code 发送给 DeepSeek。")
        items=[]
        for key,name in AGENTS.items():
            fn=secret if key=="deepseek" and not self.snapshot.get("deepseek_key_set") else lambda k=key:change(k)
            items.append((("✓  " if key==self.model else "     ")+name,fn))
        if self.snapshot.get("deepseek_key_set"):
            items.extend([None,("更换 DeepSeek 密钥…",secret)])
        self.popup(self.agent_button,items)

    def scan_channel(self,kind,hub,save,manual):
        from channel_auth import Registration
        from weixin import qr_image

        u=self.u
        name=LABELS[kind]
        win,box=self.dialog(name+" · 接入机器人")
        header=self.row(box,theme.PANEL,36)
        header.configure(width=u(326))
        tk.Label(header,image=self.icons[kind],bg=theme.PANEL,bd=0).pack(side="left",padx=(0,u(10)))
        title=self.label(header,name+"扫码接入",theme.TEXT,17,True)
        title.pack(side="left")
        timer=self.label(header,"",theme.MUTED,12,face="Consolas")
        timer.pack(side="right")
        area=self.row(box,theme.PANEL,246)
        picture=self.label(area,"\ue895",theme.ACCENT,34,face=SYMBOL)
        picture.place(relx=.5,rely=.5,anchor="center")
        hint=self.label(box,"",theme.DIM,13)
        hint.configure(anchor="center",justify="center",wraplength=u(318),height=2)
        hint.pack(fill="x",pady=(0,u(14)))
        self.rule(box)
        footer=self.row(box,theme.PANEL,48,side="bottom")
        job=None
        candidate=None
        until=0
        approved=None
        poll_id=None

        def stop():
            nonlocal job
            if job:
                job.stop.set()
                job=None

        def close(event):
            nonlocal candidate,approved
            if event.widget==win:
                stop()
                if poll_id:
                    win.after_cancel(poll_id)
                candidate=approved=None

        def other():
            win.destroy()
            manual()

        def button(label,command):
            for child in footer.winfo_children():
                child.destroy()
            Button(self,footer,"手动配置",other,flat=True).pack(side="left",anchor="s")
            action=Button(self,footer,label,command,primary=True,w=108)
            action.pack(side="right",anchor="s")
            Button(self,footer,"取消",win.destroy,flat=True).pack(side="right",anchor="s",padx=u(4))
            return action

        def message(icon,text,color=None,face=SYMBOL):
            nonlocal until
            until=0
            timer.config(text="")
            picture.config(image="",text=icon,bg=theme.PANEL,fg=color or theme.ACCENT,font=self.f(36,True,face))
            picture.photo=None
            hint.config(text=text)

        def begin():
            nonlocal job,approved
            stop()
            approved=None
            message("\ue895","正在连接机器人…" if candidate else "正在获取二维码…")
            title.config(text=name+("私聊配对" if candidate else "扫码接入"))
            button("连接中",begin).enable(False)
            job=Registration(kind)
            job.start(candidate)

        def accept():
            if self.w.hub is hub and approved and save(approved):
                win.destroy()

        def poll():
            nonlocal until,candidate,approved,poll_id
            poll_id=None
            if self.w.hub is not hub or hub.closed:
                win.destroy()
                return
            try:
                stage,value=job.events.get_nowait()
            except queue.Empty:
                stage=None
            if stage=="qr":
                url,until=value
                try:
                    picture.photo=ImageTk.PhotoImage(qr_image(url,u(208)),master=win)
                    picture.config(image=picture.photo,text="",bg="white",padx=u(5),pady=u(5))
                    hint.config(text="用"+name+"扫一扫，在手机上授权机器人")
                except (ValueError,OverflowError,tk.TclError):
                    job.stop.set()
                    message("\ue783","二维码生成失败",theme.AMBER)
                button("刷新二维码",begin)
            elif stage=="pairing":
                candidate=value
                title.config(text=name+"私聊配对")
                message("\ue895","已授权，正在连接机器人…")
                button("连接中",begin).enable(False)
            elif stage=="code":
                code,deadline=value
                message(code,"把这 6 位数字私聊发给刚授权的机器人",theme.TEXT,"Consolas")
                until=deadline
                button("更换配对码",begin)
            elif stage=="confirm":
                approved=value
                title.config(text="确认接入"+name)
                message("\ue73e","已验证私聊账号 · "+value["owner_id"][-4:],theme.GREEN)
                button("选择权限",accept)
            elif stage=="error":
                message("\ue783",value,theme.AMBER)
                button("重新配对" if candidate else "重试",begin)
            if until:
                left=max(0,int(until-time.monotonic()+.99))
                timer.config(text=f"{left//60:02d}:{left%60:02d}")
            poll_id=win.after(200,poll)

        win.bind("<Destroy>",close,add=True)
        begin()
        self.present(win,win)
        poll_id=win.after(100,poll)

    def channel(self,kind):
        if kind=="weixin":
            if not self.w.running:
                self.w.start(True)
            elif self.w.chat:
                self.popup(self.labels[kind],[("切换微信账号…",self.w.switch_account),
                                               ("最小化到托盘",self.w.hide)])
            return
        hub=self.w.hub
        if not hub:
            self.notice("请先接入微信主账号。")
            return
        name=LABELS[kind]
        detail=hub.details().get(kind)
        connected=detail and detail["verified"]
        def code(value):
            if value:
                self.notice(f"在 5 分钟内用本人账号私聊 {name} 机器人，发送\n\n{value}")
        def delivery_note():
            count=hub.pending_delivery(kind)
            return f"\n原账号 {count} 条结果将停止回传。" if count else ""
        def save(values,manual_id=False):
            if self.w.hub is not hub:
                return False
            root=self.snapshot.get("root","")
            shared=messagebox.askyesnocancel(name+" · 账号 …"+values["owner_id"][-4:],
                "与微信共用会话？\n"+root+"\n\n是　可读写项目、切换目录和控制队列\n否　仅查看在线与忙闲状态"
                +delivery_note(),parent=self.root,default=messagebox.CANCEL)
            if shared is None or self.w.hub is not hub:
                return False
            try:
                code(hub.configure(kind,values,access="shared" if shared else "status",verify_owner=manual_id))
            except (ValueError,KeyError):
                self.notice("账号或 ID 格式不正确。")
                return False
            except Exception:
                self.notice("无法启用该渠道，请检查组件和账号配置。")
                return False
            self.refresh()
            return True
        def manual():
            self.form(("切换账号 · " if connected else "接入 · ")+name,FIELDS[kind],
                      lambda values:save(values,True),"选择权限","仅填写本人的私聊 ID。")
        def configure():
            if kind in ("dingtalk","feishu"):
                self.scan_channel(kind,hub,save,manual)
            else:
                manual()
        def remove():
            if self.confirm("断开 "+name+" 并移除本机凭据？"+delivery_note()) and self.w.hub is hub:
                try:
                    hub.remove(kind)
                    self.refresh()
                except (OSError,RuntimeError):
                    self.notice("移除失败。")
        def reconnect():
            try:
                if self.w.hub is hub:
                    code(hub.reconnect(kind))
                    self.refresh()
            except Exception:
                self.notice("重新连接失败，请检查账号和网络。")
        def access():
            share=detail["access"]=="status"
            question=("允许这个账号共用微信会话，读写项目、切换目录和控制队列？" if share
                      else "只允许查看在线与忙闲状态？")
            if self.confirm(question+delivery_note()) and self.w.hub is hub:
                try:
                    code(hub.change_access(kind,"shared" if share else "status"))
                    self.refresh()
                except Exception:
                    self.notice("权限未更改，请重新连接。")
        if detail:
            menu=[("切换账号…" if connected else "重新配置…",configure),
                  ("重试新账号" if connected and detail.get("rejected") else "重新连接",reconnect)]
            if hub.challenge(kind):
                menu.insert(0,("查看配对码…",lambda:code(hub.challenge(kind))))
            elif connected and not detail.get("validating"):
                menu.insert(0,(("改为共用会话…" if detail["access"]=="status" else "改为仅查看状态…"),access))
            if detail["reason"]:
                menu.append(("连接详情…",lambda:self.notice(detail["reason"])))
            self.popup(self.labels[kind],menu+[None,("断开并移除…",remove)])
        else:
            configure()
