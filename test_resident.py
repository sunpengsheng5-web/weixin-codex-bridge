"""Exercise the foreground/background transitions without logging in to Weixin."""
import os
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
import tkinter as tk
import unittest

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
        window=Mock(root=root,chat=Mock(),bound=True,count=3,last_poll=0,u=round)
        chat=window.chat
        chat.stopped.return_value=False
        chat.desktop_snapshot.return_value=dict(root=r"D:\Demo\Studio",provider="codex",
            budget=dict(counts=dict(codex=3),used=3,limit=3,keep=True,exhausted=True))
        record=dict(number=17,source="钉钉",provider="codex",agent="Codex",when="12-23 14:29",
            project="Studio",root=r"D:\Demo\Studio",thread="mock",title="检查构建",status="已完成",
            delivery="已回传",outcome="ok",result="生成成功",usage=dict(input_tokens=130))
        chat.desktop_records.return_value=[record]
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
        self.assertEqual(ui.metrics[1].cget("text"),"3/3")
        ui.show_tab(4)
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
        with patch.object(ui,"confirm",return_value=True):
            ui.clear_history()
        chat.desktop_clear_records.assert_called_once()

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
