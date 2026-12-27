"""Exercise the foreground/background transitions without logging in to Weixin."""
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import tkinter as tk
import unittest
import time

import resident
import tray
import weixin


class ResidentTests(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("WXCODEX_TRAY_INTEGRATION")=="1",
                         "requires an interactive Windows session")
    def test_record_search_recovery_channel_states_and_limit_dialog(self):
        import desktop
        root=tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window=Mock(root=root,chat=Mock(),bound=True,count=3,last_poll=time.time(),u=round)
        chat=window.chat
        chat.stopped.return_value=False
        chat.desktop_snapshot.return_value=dict(root=r"D:\Demo\Studio",provider="codex",
            budget=dict(counts=dict(codex=3),used=3,limit=3,keep=True,exhausted=True))
        record=dict(number=17,source="钉钉",provider="codex",agent="Codex",when="12-23 14:29",
            project="Studio",root=r"D:\Demo\Studio",thread="mock",title="检查构建",status="已完成",
            delivery="已回传",outcome="ok",result="生成成功",usage=dict(input_tokens=130))
        chat.desktop_records.return_value=[record]
        chat.desktop_clear_preview.return_value=dict(completed=1,interrupted=0,outbox=2,held=1)
        window.hub.details.return_value=dict(
            dingtalk=dict(state="online",verified=True,reason=""),
            feishu=dict(state="error",verified=False,rejected=True,reason="验证失败"),
            discord=dict(state="connecting",verified=False,validating=True,reason=""),
            telegram=dict(state="online",verified=True,rejected=True,reason="已保留原账号"))
        ui=desktop.Workbench(window)
        self.assertEqual(ui.labels["feishu"].cget("text"),"验证失败")
        self.assertEqual(ui.labels["discord"].cget("text"),"验证中")
        self.assertEqual(ui.labels["telegram"].cget("text"),"换号失败")
        self.assertIn("3 / 6",ui.status.cget("text"))
        window.last_poll-=86400
        ui.sync(True)
        self.assertIn("待确认",ui.labels["weixin"].cget("text"))
        self.assertIn("等待微信",ui.labels["dingtalk"].cget("text"))
        self.assertIn("0 / 6",ui.status.cget("text"))
        self.assertIn("-",ui.connection_time.cget("text"))
        window.last_poll=time.time()
        ui.sync(True)
        self.assertEqual(ui.metrics[1].cget("text"),"3/3")
        ui.show_tab(4)
        root.geometry("762x491+-5000+0")
        root.attributes("-alpha",0)
        root.deiconify()
        root.update()
        widths=sum(ui.table.column(col,"width") for col in ui.table["columns"])
        self.assertLessEqual(widths,ui.table.winfo_width())
        root.withdraw()
        ui.search.set("不匹配")
        self.assertFalse(ui.rows)
        ui.search.set("成功")
        self.assertEqual(ui.table.get_children(),("17",))
        ui.table.selection_set("17")

        def controls(parent):
            for child in parent.winfo_children():
                yield child
                yield from controls(child)

        def click(title):
            top=root.grab_current()
            next(b for b in controls(top) if isinstance(b,desktop.Button) and b.text==title).invoke()
            self.assertFalse(top.winfo_exists())

        ui.row_action()
        click("接续会话")
        chat.desktop_resume_record.assert_called_once_with(17)
        record.update(delivery="待回传")
        ui.refresh()
        ui.row_action()
        with patch.object(ui,"confirm",return_value=True):
            click("补发结果")
        chat.desktop_resend.assert_called_once_with(17)
        ui.usage()
        entry=next(b for b in controls(root.grab_current()) if isinstance(b,tk.Entry))
        entry.delete(0,"end")
        entry.insert(0,"8")
        click("保存")
        chat.desktop_preferences.assert_called_once_with(8,True)
        with patch.object(ui,"confirm",return_value=True) as confirm:
            ui.clear_history()
        self.assertIn("2 条待回传",confirm.call_args.args[0])
        self.assertIn("交付文件",confirm.call_args.args[0])
        chat.desktop_clear_records.assert_called_once_with(chat.desktop_clear_preview.return_value)
        with patch.object(ui,"confirm",side_effect=lambda _:setattr(window,"chat",Mock()) or True):
            ui.clear_history()
        window.chat.desktop_clear_records.assert_not_called()

    @unittest.skipUnless(os.environ.get("WXCODEX_TRAY_INTEGRATION")=="1","requires Windows")
    def test_search_worker_coalesces_input_and_drops_stale_rows(self):
        import desktop
        import threading
        import test_tasks as fixtures
        t=fixtures.TaskRelayTests()
        self.addCleanup(t.doCleanups)
        t.setUp()
        t.relay.poll()
        root=tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        release=threading.Event()
        started=threading.Event()
        self.addCleanup(release.set)
        window=Mock(root=root,chat=t.tasks,bound=True,count=0,hub=None,last_poll=time.time(),u=round)
        ui=desktop.Workbench(window)
        errors=[]
        root.report_callback_exception=lambda typ,error,tb:errors.append(typ.__name__)
        calls=[]
        def slow(query,page,**options):
            calls.append((query,threading.current_thread()))
            if not query:
                started.set()
                release.wait(3)
            return [dict(t.row,title=query or "old")]
        t.catalog.list.side_effect=slow
        def pump(done):
            end=time.monotonic()+4
            while not done() and time.monotonic()<end:
                root.update()
                time.sleep(.005)
            self.assertTrue(done(),errors)
        ui.show_tab(2)
        pump(started.is_set)
        for word in ("项","项目","项目名"):
            ui.search.set(word)
            root.update()
        self.assertEqual(ui.rows,[])
        release.set()
        pump(lambda:ui.session_search.applied==("项目名",1))
        self.assertEqual([q for q,_ in calls],["","项目名"])
        self.assertNotIn(threading.current_thread(),[th for _,th in calls])
        self.assertEqual(ui.rows[0][1][0],"项目名")
        self.assertFalse(ui.previous_page.enabled)
        self.assertFalse(ui.next_page.enabled)
        ui.table.selection_set(fixtures.THREAD)
        ui.refresh()
        pump(lambda:ui.session_search.applied==("项目名",1))
        self.assertEqual(ui.table.selection(),(fixtures.THREAD,))
        with patch.object(ui,"notice") as notice:
            t.row.update(cwd=str(t.default))
            ui.row_action()
            self.assertIn("目录已改变",notice.call_args.args[0])
            self.assertIsNone(t.tasks.thread_id)
        from uuid import UUID
        t.catalog.list.side_effect=None
        t.catalog.list.return_value=[dict(t.row,id=str(UUID(int=i+1))) for i in range(9)]
        ui.search.set("分页")
        pump(lambda:ui.session_search.applied==("分页",1))
        self.assertEqual(len(ui.rows),8)
        self.assertTrue(ui.next_page.enabled)
        t.catalog.list.return_value=t.catalog.list.return_value[:8]
        ui.next_page.invoke()
        pump(lambda:ui.session_search.applied==("分页",2))
        self.assertTrue(ui.previous_page.enabled)
        self.assertFalse(ui.next_page.enabled)
        self.assertIn("2",ui.tab_title.cget("text"))
        ui.next_page.invoke()
        self.assertEqual(ui.page,2)
        ui.search.set("旧账号")
        window.chat=None
        ui.sync(True)
        self.assertEqual(ui.rows,[])
        self.assertIsNone(ui.session_search.timer)
        ui.show_tab(1)
        self.assertFalse(errors)

    @unittest.skipUnless(os.environ.get("WXCODEX_TRAY_INTEGRATION")=="1","requires Windows")
    def test_diagnostic_copy_contains_no_project_title_token_or_chat(self):
        import desktop
        import test_tasks as fixtures
        t=fixtures.TaskRelayTests()
        self.addCleanup(t.doCleanups)
        t.setUp()
        t.receive("private phrase")
        root=tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        window=Mock(root=root,chat=t.tasks,bound=True,count=0,hub=None,last_poll=time.time(),u=round)
        ui=desktop.Workbench(window)
        with patch.object(ui,"copy") as copy:
            ui.diagnostics()
            top=root.grab_current()
            def controls(widget):
                for child in widget.winfo_children():
                    yield child
                    yield from controls(child)
            self.assertTrue(top.bind("<Control-c>"))
            next(b for b in controls(top) if isinstance(b,desktop.Button) and b.text=="复制诊断").invoke()
            result=copy.call_args.args[0]
            self.assertIn("微信在线",result)
            self.assertIn("排队 1",result)
            for secret in [str(t.base),"private phrase","mock-token","ctx-1",fixtures.THREAD]:
                self.assertNotIn(secret,result)
            top.destroy()

    def test_restart_budget_and_normal_exit(self):
        normal=Mock(return_value=0)
        self.assertTrue(resident.supervise(normal))
        normal.assert_called_once()
        sleeper=Mock()
        crash=Mock(side_effect=[1,2,0])
        self.assertTrue(resident.supervise(crash,wait=sleeper))
        self.assertEqual([call.args[0] for call in sleeper.call_args_list],[2,5])
        failing=Mock(return_value=1)
        self.assertFalse(resident.supervise(failing,wait=lambda _:None))
        self.assertEqual(failing.call_count,len(resident.DELAYS)+1)

    def test_login_opt_in_and_other_file_preserved(self):
        with TemporaryDirectory() as d:
            link=Path(d)/"source.lnk"
            target=Path(d)/"autostart.lnk"
            link.write_bytes(b"sample")
            with patch.object(resident,"LINK",link),patch.object(resident,"startup_link",return_value=target):
                self.assertFalse(resident.autostart_enabled())
                self.assertTrue(resident.toggle_autostart())
                self.assertFalse(resident.toggle_autostart())
                self.assertFalse(target.exists())
                target.write_bytes(b"unrelated")
                with self.assertRaises(FileExistsError):
                    resident.toggle_autostart()
                self.assertEqual(target.read_bytes(),b"unrelated")

    @unittest.skipUnless(os.environ.get("WXCODEX_TRAY_INTEGRATION")=="1",
                         "requires an interactive Windows session")
    def test_native_events_during_tk_mainloop_exit_cleanly(self):
        # An update() loop alone does not exercise Tk's GIL release in mainloop().
        script = """
import os, tkinter as tk, weixin, tray
from pathlib import Path
weixin.ACCOUNT=Path.cwd()
weixin.autostart_enabled=lambda: False
weixin.post_status=lambda *args,**kwargs: None
weixin.Window.start=lambda self: None
weixin.Tray=lambda *a: tray.Tray(*a,class_name='WeixinNativeTest'+str(os.getpid()))
root=tk.Tk()
w=weixin.Window(root)
events=[]
w.show=lambda:events.append('show')
w.switch_startup=lambda: events.append('startup')
root.after(120,lambda: tray._post(w.tray.hwnd,tray.SHOW_MESSAGE,0,0))
root.after(250,lambda: w.tray.callbacks[tray._STARTUP]())
root.after(450,lambda: tray._post(w.tray.hwnd,0x10,0,0))
root.after(4000,root.quit)
root.mainloop()
assert events==['show','startup'] and w.stop.is_set() and not w.tray.hwnd
"""
        proc=subprocess.run([sys.executable,"-B","-c",script],cwd=Path(__file__).parent,
                            capture_output=True,timeout=12,creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(proc.returncode,0,proc.stderr[:500])

    @unittest.skipUnless(os.environ.get("WXCODEX_TRAY_INTEGRATION")=="1",
                         "requires an interactive Windows session")
    def test_tray_hidden_and_exit(self):
        root=tk.Tk()
        root.withdraw()
        name="WeixinTestHidden"+str(os.getpid())
        with patch.object(weixin,"Tray",side_effect=lambda *a: tray.Tray(*a,class_name=name)), \
                patch.object(weixin,"post_status") as status, \
                patch.object(weixin,"autostart_enabled",return_value=False), \
                patch.object(weixin,"ACCOUNT") as account, \
                patch.object(weixin.Window,"start",return_value=None):
            account.exists.return_value=True
            window=weixin.Window(root)
            try:
                root.update()
                self.assertEqual(root.state(),"withdrawn")
                self.assertTrue(window.tray.registered)
                window.last_poll=time.time()
                window.display("ready")
                window.chat=Mock(root=Path(r"D:\Demo\Studio"),blocked=False)
                window.chat.stopped.return_value=False
                window.chat.desktop_snapshot.side_effect=lambda:dict(root=str(window.chat.root),
                    queue=[],active=False,provider="codex")
                window.emit("workspace")
                root.after_cancel(window.tick_id)
                window.tick()
                self.assertEqual(window.ui.snapshot["root"],str(window.chat.root))
                self.assertEqual(window.stage,"ready")
                self.assertEqual(window.count,0)
                window.chat.root=Path(r"D:\Demo\新项目")
                window.display("replied")
                self.assertEqual(window.ui.name.cget("text"),"新项目")
                self.assertEqual(window.count,1)
                self.assertEqual(len(window.ui.icons),6)
                self.assertEqual(window.ui.labels["weixin"].cget("text"),"●  已接入")
                for tab in (1,0):
                    window.ui.show_tab(tab)
                window.emit("activity",("任务","已处理"))
                root.after_cancel(window.tick_id)
                window.tick()
                self.assertIn("已处理",window.ui.log.get("1.0","end"))
                window.display("expired","测试")
                self.assertEqual(window.ui.sign.winfo_manager(),"place")
                window.display("ready")
                self.assertEqual(root.protocol("WM_DELETE_WINDOW")[-4:],"hide")
                window.hide()
                self.assertFalse(window.stop.is_set())
                self.assertEqual(root.state(),"withdrawn")
                self.assertTrue(window.tray.registered)
                self.assertTrue(status.called)
            finally:
                window.close()
            self.assertTrue(window.stop.is_set())
            self.assertFalse(tray._find(name,None))


if __name__=="__main__":
    unittest.main()
