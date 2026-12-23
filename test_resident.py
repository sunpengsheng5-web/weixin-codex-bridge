"""Exercise the foreground/background transitions without logging in to Weixin."""
import os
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
