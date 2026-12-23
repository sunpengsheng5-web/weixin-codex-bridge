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
