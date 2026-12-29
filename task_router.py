"""Owner commands, menu receipts and local queries. No model/provider imports."""
import re
import secrets
import time

from project_picker import ProjectPicker, session_reply
from task_attachments import delivery_feedback, pending_choice, resend
from task_ledger import scope
from task_recovery import route as route_of

PROVIDERS = {"codex":"Codex", "claude":"Claude", "deepseek":"DeepSeek"}
SESSION_SWITCH = ("切换","切换会话","继续会话","/resume")
SESSION_LIST = ("会话","会话列表","/sessions","搜索","/search")
SESSION_COMMANDS = (*SESSION_SWITCH,*SESSION_LIST,"历史","/history")

HELP = r"""直接发任务即可操作本机 Codex，例如「在当前目录创建一个汇总表，写好后检查能否打开」。

会话
会话 / 会话 2 / 搜索 关键词
回编号接续，也可以发「第一个，检查构建」
下一页 / 上一页 / 历史 3 / 新对话
项目
说「切到网站项目」或「去网站项目，检查最近的修改」
接续最近的会话可说「回到网站项目，接着整理周报」
发「项目」后，直接回编号也可以切换
目录 / 目录 D:\Projects
切换目录 D:\Projects\demo
文件
直接发图片或文件，随后发处理要求。
发原图 / 发压缩包 / 补发附件 / 待发
发文件 路径
交付 任务描述（将本次新生成的文件发回微信）
进度和管理
任务记录 / 结果 3 / 今日用量
状态 / 停止 / 清空队列 / 上次结果 / 补发结果
定时 每天 09:00 任务内容
定时 10分钟后 任务内容
定时列表 / 定时记录 / 取消定时 编号 / 补做 编号

只处理扫码账号的私聊。定时任务需电脑保持唤醒，程序在线。"""

CHANNEL_HELP = """本渠道与微信共用当前目录、会话和任务队列。
发送文字即可执行任务。发「项目」「会话」选择目标，「新对话」开启新会话。
任务记录 / 结果 3 / 今日用量
状态 / 停止 / 清空队列 / 上次结果 / 补发结果
附件、文件交付和定时任务请使用微信。"""
CHANNEL_ONLY = "本渠道仅支持文字。附件、文件交付和定时任务请使用微信。"


SWITCH = (*SESSION_SWITCH,"切换目录","切换项目","/cd")
BLOCKED = "未切换，任务未执行。说「切到项目名」或发「项目」选择，再发送任务。"


def progress_query(text):
    """Only a standalone check-in is a control. Keep requests with a subject or a second action."""
    if len(text)>64:
        return False
    cmd="".join(text.split())
    if re.fullmatch(r"[?？]+",cmd):
        return True
    cmd=cmd.rstrip("?？!！。.…")
    # Bare questions about a submitted instruction are local controls. Preserve questions
    # about a subject ("订单成功了吗") and compound instructions for the actual agent.
    quiet=r"(?:怎么|为什么)?(?:又|还|一直)?(?:没(?:有)?(?:动静|反应|反馈|回复)|[不没]动了|卡(?:住|死)?了)"
    if re.fullmatch(
            rf"(?:请问[，,]?)?(?:{quiet}[，,])?"
            r"(?:我?(?:(?:刚才|刚刚|之前)的?)?(?:发了?(?:个|一[条个])?的?)?"
            r"(?:任务|指令|命令)[，,]?)?"
            rf"(?:{quiet}|你?(?:有没有|是否)(?:收到|执行成功|成功)(?:(?:我的?)?(?:指令|任务|命令))?"
            r"|你?(?:已(?:经)?)?(?:收到(?:(?:我的?)?(?:指令|任务|命令))?|(?:执行|提交|发送|处理)?成功)"
            r"(?:了?没(?:有)?|了?[吗嘛么]))[呢啊呀]?(?:[，,]?(?:至少|请)?给我?个(?:反馈|回复|回音)吧?)?",cmd
            ) and not inbound_query(cmd):
        return True
    return bool(re.fullmatch(
        r"(?:(?:请问|问一下|(?:请)?(?:帮我|给我)?(?:看一下|查一下|看看|查查|汇报一下|说一下|告诉我))[，,]?)?(?:现在|目前|当前)?"
        r"(?:(?:上|前)一(?:条|个)(?:的?任务)?|刚才(?:那个|的)?(?:任务)?|这个任务|任务)?"
        r"(?:(?:状态|进度|进展|处理情况|执行情况|处理进度|执行进度)(?:呢|如何了?|怎么样了?|到哪(?:一步|里)?了)?"
        r"|(?:已经)?(?:(?:做|弄|处理|执行|跑|查|搞|发|发送|传|上传)?(?:好|完)|发(?:送|出去)?|完成|结束|搞定|卡住?|卡死"
        r"|有结果|有进展|出结果|结果出来|查到)(?:了?没(?:有)?[啊呀]?|了?[吗嘛么])"
        r"|(?:还没|有没有)(?:做完|好|完成|结果|查到)(?:[吗么啊])?"
        r"|(?:还在|正在|在)(?:工作|处理|进行|执行|运行|跑|做|查)(?:中)?[吗么]"
        r"|(?:做|执行|进行|处理)?到哪(?:一步|里|儿)?了|(?:做|搞|弄|处理|执行|跑)[的得]?怎么样了?|怎么样了|咋样了"
        r"|还(?:需)?要等?多久|还得多久|还有多久(?:能)?(?:好|完成|做完|结束)?|多久了|什么时候(?:能)?(?:好|完成|做完|结束))",cmd))


def last_query(text):
    return bool(re.fullmatch(
        r"(?:请)?(?:帮我|给我)?(?:查看|看一下|看看|发一下)?(?:上次|上一个|上一条|刚才)的?(?:任务)?结果[?？。！!]*",
        text))


def inbound_query(text):
    if len(text)>64:
        return False
    return bool(re.fullmatch(
        r"(?:请问)?(?:我(?:刚才|刚刚)?发(?:给你)?的(?:图|图片|照片|截图|文件|附件))?"
        r"(?:你|微信|你那边)?(?:已经)?收到(?:图|图片|照片|截图|文件|附件)?"
        r"了?(?:(?:吗|没(?:有)?|么)[?？。!！]*|[?？]+)","".join(text.split())))


def is_switch(text):
    words=text.split()
    return bool(words and words[0] in SWITCH) or text.strip() in (
        "/new","新对话","新会话","清空上下文")


class Router:
    def last_answer(self,route):
        if self.blocked or self.reselect:
            return BLOCKED
        if self.changing_selection():
            return "正在切换项目或会话。"
        cached=self.last_result if route is None else self.channel_results.get(route)
        if cached or not self.thread_id or not self.ledger.data["keep"]:
            return cached
        origin=scope(route)
        return next((r.get("result") for r in self.ledger.completed
                     if r.get("scope")==origin and r.get("provider")==self.provider
                     and r.get("thread")==self.thread_id and r.get("root")==str(self.root)
                     and r.get("outcome")=="ok"),None)

    def picker(self,ctx):
        route=route_of(ctx)
        if route is None:
            return self.projects
        with self.lock:
            if route not in self.channel_projects:
                self.channel_projects[route]=ProjectPicker()
            return self.channel_projects[route]

    @staticmethod
    def transient_command(cmd):
        """Old choices and immediate controls must never be submitted to a model."""
        return (not cmd or cmd.isdecimal() or progress_query(cmd) or last_query(cmd)
                or bool(resend(cmd)) or bool(pending_choice(cmd)) or bool(delivery_feedback(cmd)) or inbound_query(cmd)
                or cmd in ("继续","确认","取消","放弃","待确认","跟随","留在原目录","允许","发送","下一页","上一页",
                           "停止","取消任务","停止任务","/stop","清空队列","/clearqueue",
                           "用量","今日用量","今天用了多少次","/usage","/status","补发结果",
                           "上次结果","任务记录","最近任务","最近的任务","/tasks","帮助","菜单","/help","/start")
                or cmd.split()[0] in ("取消定时","定时记录","历史","/history","结果","任务结果","查看结果")
                or bool(re.fullmatch(r"补做\s*[#＃]?\d*",cmd))
                or bool(re.fullmatch(r"(?:切换|切换会话|继续会话|/resume)\s+\d+",cmd)))

    def dispatch(self,text,ctx,items,*,key=None):
        if self.stopped():
            raise RuntimeError("任务服务已停止。")
        key=key or secrets.token_hex(16)
        with self.lock:
            if key in self.journal.rows:
                return
            route=route_of(ctx)
            if not self.can_execute(route):
                return
            if route is None:
                self.context=ctx
                self.last_message=int(time.time())
        cmd=text.strip()
        choice=pending_choice(cmd) if not items else None
        if route is None:
            with self.lock:
                menu,self.file_menu=self.file_menu,None
        if choice:
            if route is not None:
                self.control(key,ctx,CHANNEL_ONLY)
            else:
                self.phone_files(ctx,choice,menu)
            return
        if route is None and inbound_query(cmd):
            if items:
                # Receive it as a standalone attachment and retain it for real instructions.
                text=cmd=""
            else:
                task_status=False
                with self.lock:
                    self.holds.last_file_prompt=None
                    if self.attachment_error or (self.incoming and not 0<=time.time()-self.incoming_at<=300):
                        status="附件未收到或已过期。"
                    elif self.incoming:
                        status=f"收到 {len(self.incoming)} 个附件。"
                    elif any(r.get("items") for r in self.journal.by_state("waiting")):
                        status="正在接收附件。"
                    elif re.search(r"附件|图|照片|文件",cmd):
                        status="当前没有待处理的附件。"
                    elif self.active or self.session_wait or self.pending.qsize():
                        status=self.report(ctx,brief=True)
                        task_status="brief"
                    else:
                        status="收到你的消息了。"
                self.control(key,ctx,status,status=task_status)
                return
        feedback=delivery_feedback(cmd) if not items and route is None else None
        if feedback=="ack":
            with self.lock:
                self.holds.last_file_prompt=None
            return
        if feedback=="stop":
            self.control(key,ctx,self.stop_files())
            return
        if not items and self.holds.handle(cmd,ctx,key):
            return
        if not items and route is None and cmd in ("允许","发送") and not self.incoming:
            self.control(key,ctx,"没有可确认的发送请求，任务或会话可能已变更。")
            return
        retry_kind=resend(cmd) if not items else None
        if retry_kind:
            if isinstance(ctx,dict):
                self.control(key,ctx,CHANNEL_ONLY)
                return
            if self.request_redelivery(retry_kind):
                return
            with self.lock:
                busy=not self.incoming and (self.active or self.session_wait or self.sending_batch
                                            or self.pending.unfinished_tasks)
            if busy:
                self.control(key,ctx,self.report(ctx,brief=True),status="brief")
                return
        retry=re.fullmatch(r"补做\s*[#＃]?([0-9]{0,12})",cmd)
        if not items and (retry or cmd=="定时记录"):
            if route is not None:
                response=CHANNEL_ONLY
            elif retry:
                with self.lock:
                    if self.provider!="codex" or self.blocked or self.reselect or not self.online.is_set():
                        response="请先连接微信并选中原 Codex 项目，任务未补做。"
                    else:
                        response=self.jobs.retry_once(retry[1],self.root)
                        self.wake.set()
            else:
                recent=self.jobs.events()[:8]
                response="\n".join(f"#{e['id']}  {e['when'][5:16].replace('T',' ')}  {e['state']}"
                                  + (f" ×{e['count']}" if e["count"]>1 else "") for e in recent)
                response=response or "暂无定时记录。"
            self.control(key,ctx,response)
            return
        if not items and (cmd=="/status" or progress_query(cmd)):
            brief=cmd not in ("状态","/status")
            self.control(key,ctx,self.report(ctx,brief=brief),status="brief" if brief else "full")
            return
        if not items and cmd=="待确认":
            self.control(key,ctx,"当前没有待确认的任务。")
            return
        if not items and not route and cmd in ("取消","取消附件","放弃","停止") and not self.active and not self.session_wait:
            with self.lock:
                clear=bool(self.incoming or self.attachment_error)
                if clear:
                    self.incoming.clear()
                    self.attachment_error=False
                    self.store()
            if clear:
                self.control(key,ctx,"已取消待处理的附件。")
                return
        if route is None:
            self.activity("微信",f"收到 {len(items)} 个附件" if items else "收到文字消息")
        else:
            self.activity("任务","其他渠道收到文字消息")
        if not items and cmd in ("用量","今日用量","今天用了多少次","/usage"):
            self.control(key,ctx,self.usage_report())
            return
        lookup=re.fullmatch(r"(?:结果|任务结果|查看结果)\s*[#＃]?([0-9]{1,12})",cmd)
        if not items and (lookup or cmd in ("任务记录","最近任务","最近的任务","/tasks")):
            with self.lock:
                response=self.ledger.recent(self.journal,self.provider,route,
                                            int(lookup[1]) if lookup else None)
            self.recall(key,ctx,response)
            return
        if route is not None and (items or re.match(
                r"^(?:定时列表|取消定时|定时|发文件|回传|/sendfile|交付|/deliver)(?:\s|$)",cmd)):
            self.control(key,ctx,CHANNEL_ONLY)
            return
        if not items:
            if re.match(r"^取消定时(?:\s|$)",cmd):
                with self.lock:
                    response=self.jobs.command(cmd,self.root)
                    if self.active_job and re.fullmatch(
                            r"取消定时\s+[#＃]?"+self.active_job["id"],cmd):
                        response="已取消后续计划。本次仍在运行，发送「停止」可请求停止。"
                self.control(key,ctx,response)
                return
            if cmd in ("帮助","菜单","/help","/start"):
                if self.provider=="codex":
                    self.control(key,ctx,HELP if route is None else CHANNEL_HELP)
                else:
                    self.control(key,ctx,f"当前智能体为 {PROVIDERS[self.provider]}。直接发送文字即可执行任务。\n"
                                   "项目 / 新对话 / 状态 / 停止 / 清空队列 / 上次结果 / 补发结果\n"
                                   "已有 Codex 会话和新建定时任务请先切换到 Codex。")
                return
            if cmd in ("停止","取消任务","停止任务","/stop"):
                with self.lock:
                    # The waiting row itself will acknowledge cancellation on its route.
                    deferred=self.session_wait is not None and self.wait_route==route
                    if (route is None and not self.active and not self.session_wait
                            and (self.active_files() or self.pending_files())):
                        response=self.stop_files()
                    else:
                        response=self.desktop_stop()
                if not deferred:
                    self.control(key,ctx,response)
                return
            if cmd in ("清空队列","/clearqueue"):
                self.control(key,ctx,self.desktop_clear())
                return
            if cmd=="补发结果":
                with self.lock:
                    pending=self.pending_files() if route is None else None
                    waiting_delivery=[row for row in self.journal.by_state("outbox")
                                      if self.current_delivery(row,route) and not self.changing_selection()
                                      and (not row.get("files") or row is pending)]
                    for row in waiting_delivery:
                        self.retry_requests.setdefault(row["key"],(None,None))
                    prior=self.prior_file_note() if route is None and not waiting_delivery else ""
                if not waiting_delivery:
                    self.control(key,ctx,prior or "没有待回传的结果。")
                else:
                    self.retry.set()
                    self.wake.set()
                return
            if last_query(cmd):
                with self.lock:
                    last=self.last_answer(route)
                self.recall(key,ctx,last or "还没有可查看的任务结果。")
                return
        if len(text)>32000 or len(items)>6:
            if is_switch(text):
                with self.lock:
                    self.reselect=True
                    self.store()
            self.notice_result(key,ctx,"一次最多接收 32,000 个字符和 6 个附件。请分开发送。")
            return
        if self.results_full(route):
            self.notice_result(key,ctx,"待回传结果过多，本条未执行。请补发结果或在电脑上放弃回传。")
            return
        # Status, usage and help do not consume the one-shot project choice.
        with self.lock:
            picker=self.picker(ctx)
            receipt=picker.received()
            choice=session_reply(cmd) if not items and not picker.menu else None
            if choice and (picker.sessions or any(
                    r["state"] in ("waiting","running") and route_of(r["ctx"])==route
                    and (r["text"].split(maxsplit=1) or [""])[0] in SESSION_LIST
                    for r in self.journal.rows.values())):
                number,follow=choice
                text="切换会话 "+number+("，"+follow if follow else "")
            accepted=self.enqueue(key,text,ctx,items,receipt=receipt)
        if not accepted:
            self.notice_result(key,ctx,BLOCKED if is_switch(text) else "已有 15 条消息排队，本条未执行。请稍后重发。")
            return
        if route is not None and (self.active or self.session_wait):
            self.reply(ctx,"已排队。")
