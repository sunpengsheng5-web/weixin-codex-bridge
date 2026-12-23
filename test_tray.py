import ctypes as ct
import os
import tkinter as tk
import unittest
from unittest.mock import patch

import tray


class TrayTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.tray = tray.Tray(
            lambda: self.events.append("show"),
            lambda: self.events.append("exit"),
            lambda: self.events.append("startup"),
            class_name="WeixinCodexTestTray" + str(os.getpid()),
        )

    def test_message_routing(self):
        item = self.tray
        item._dispatch(0, tray.SHOW_MESSAGE, 0, 0)
        item._dispatch(0, tray._NOTIFY, 1, 0x202)
        item._dispatch(0, 0x10, 0, 0)
        self.assertEqual(self.events, ["show", "show", "exit"])

    def test_menu_labels_and_commands(self):
        item = self.tray
        item.update("正在连接", True)
        with (patch.object(tray, "_foreground"),
              patch.object(tray, "_cursor", return_value=True),
              patch.object(tray, "_post"),
              patch.object(tray, "_append", wraps=tray._append) as append,
              patch.object(tray, "_track", side_effect=[tray._STARTUP, tray._EXIT, tray._SHOW, 0])):
            for _ in range(4):
                item._dispatch(0, tray._NOTIFY, 1, 0x205)
            self.assertEqual(append.call_args_list[3].args[1:],
                             (8, tray._STARTUP, "登录 Windows 时启动"))
        self.assertEqual(self.events, ["startup", "exit", "show"])

    @unittest.skipUnless(os.environ.get("WXCODEX_TRAY_INTEGRATION") == "1",
                         "requires an interactive Windows session")
    def test_windows_explorer(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        item = self.tray
        self.addCleanup(item.stop)
        self.assertTrue(item.start())
        self.assertTrue(item.update("测试", False))
        hwnd = item.hwnd
        self.assertEqual(tray._find(item.class_name, None), hwnd)
        self.assertTrue(tray.show_existing(item.class_name))
        root.update()
        self.assertEqual(self.events, ["show"])
        self.assertTrue(tray._notify(2, ct.byref(item._data)))
        self.assertTrue(tray._post(hwnd, item.taskbar_created, 0, 0))
        root.update()
        self.assertTrue(tray._notify(1, ct.byref(item._data)))
        self.assertTrue(tray._post(hwnd, 0x10, 0, 0))
        root.update()
        self.assertEqual(self.events, ["show", "exit"])
        item.stop()
        self.assertFalse(tray._find(item.class_name, None))
        self.assertFalse(tray._notify(1, ct.byref(item._data)))
        self.assertTrue(item.start())


if __name__ == "__main__":
    unittest.main()
