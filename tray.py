"""Windows notification icon. All calls, including callbacks, run on the Tk thread."""
import ctypes as ct
from ctypes import wintypes as w
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw


CLASS_NAME = "WeixinCodexChatTrayV1"
SHOW_MESSAGE = 0x8000 + 73                    # WM_APP + 73
_NOTIFY = SHOW_MESSAGE + 1
_SHOW, _STARTUP, _EXIT = 101, 102, 103
_PROC = ct.WINFUNCTYPE(ct.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_user = ct.WinDLL("user32", use_last_error=True)
_shell = ct.WinDLL("shell32", use_last_error=True)
_kernel = ct.WinDLL("kernel32", use_last_error=True)


class _Class(ct.Structure):
    _fields_ = [
        ("style", w.UINT), ("proc", _PROC), ("class_extra", ct.c_int),
        ("window_extra", ct.c_int), ("instance", w.HINSTANCE), ("icon", w.HICON),
        ("cursor", w.HANDLE), ("background", w.HBRUSH), ("menu", w.LPCWSTR),
        ("name", w.LPCWSTR),
    ]


class _Data(ct.Structure):
    _fields_ = [
        ("size", w.DWORD), ("hwnd", w.HWND), ("uid", w.UINT), ("flags", w.UINT),
        ("message", w.UINT), ("icon", w.HICON), ("tip", w.WCHAR * 128),
        ("state", w.DWORD), ("mask", w.DWORD), ("info", w.WCHAR * 256),
        ("version", w.UINT), ("title", w.WCHAR * 64), ("info_flags", w.DWORD),
        ("guid", w.DWORD * 4), ("balloon_icon", w.HICON),
    ]


class _Identifier(ct.Structure):
    _fields_ = [("size", w.DWORD), ("hwnd", w.HWND), ("uid", w.UINT),
                ("guid", w.DWORD * 4)]


def _api(fn, restype, *args):
    fn.restype, fn.argtypes = restype, args
    return fn


_module = _api(_kernel.GetModuleHandleW, w.HINSTANCE, w.LPCWSTR)
_register = _api(_user.RegisterClassW, w.ATOM, ct.POINTER(_Class))
_unregister = _api(_user.UnregisterClassW, w.BOOL, w.LPCWSTR, w.HINSTANCE)
_message = _api(_user.RegisterWindowMessageW, w.UINT, w.LPCWSTR)
_create = _api(_user.CreateWindowExW, w.HWND, w.DWORD, w.LPCWSTR, w.LPCWSTR,
               w.DWORD, ct.c_int, ct.c_int, ct.c_int, ct.c_int, w.HWND, w.HMENU,
               w.HINSTANCE, ct.c_void_p)
_destroy = _api(_user.DestroyWindow, w.BOOL, w.HWND)
_default = _api(_user.DefWindowProcW, ct.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_post = _api(_user.PostMessageW, w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_find = _api(_user.FindWindowW, w.HWND, w.LPCWSTR, w.LPCWSTR)
_notify = _api(_shell.Shell_NotifyIconW, w.BOOL, w.DWORD, ct.POINTER(_Data))
_icon_rect = _api(_shell.Shell_NotifyIconGetRect, ct.c_long,
                  ct.POINTER(_Identifier), ct.POINTER(w.RECT))
_create_icon = _api(_user.CreateIconFromResourceEx, w.HICON, ct.c_void_p, w.DWORD,
                    w.BOOL, w.DWORD, ct.c_int, ct.c_int, w.UINT)
_free_icon = _api(_user.DestroyIcon, w.BOOL, w.HICON)
_metric = _api(_user.GetSystemMetrics, ct.c_int, ct.c_int)
_cursor = _api(_user.GetCursorPos, w.BOOL, ct.POINTER(w.POINT))
_new_menu = _api(_user.CreatePopupMenu, w.HMENU)
_append = _api(_user.AppendMenuW, w.BOOL, w.HMENU, w.UINT, w.WPARAM, w.LPCWSTR)
_foreground = _api(_user.SetForegroundWindow, w.BOOL, w.HWND)
_track = _api(_user.TrackPopupMenu, w.UINT, w.HMENU, w.UINT, ct.c_int, ct.c_int,
              ct.c_int, w.HWND, ct.c_void_p)
_free_menu = _api(_user.DestroyMenu, w.BOOL, w.HMENU)


def _chat_icon():
    # Draw large, then resample at the taskbar's actual small-icon size.
    size = max(16, _metric(49))               # SM_CXSMICON
    load = _api(_user.LoadImageW, w.HANDLE, w.HINSTANCE, w.LPCWSTR,
                w.UINT, ct.c_int, ct.c_int, w.UINT)
    path = Path(__file__).resolve().parent / "assets" / "weiqiao.ico"
    icon = load(None, str(path), 1, size, size, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
    if icon:
        return icon
    image = Image.new("RGBA", (128, 128))
    draw = ImageDraw.Draw(image)
    draw.ellipse((3, 6, 124, 112), fill="#05875e", outline="#f4fffa", width=4)
    draw.polygon([(23, 87), (16, 122), (57, 103)], fill="#f4fffa")
    draw.polygon([(27, 85), (22, 115), (59, 99)], fill="#05875e")
    for x in (43, 84):
        draw.ellipse((x-10, 47, x+10, 67), fill="white")
    stream = BytesIO()
    image.resize((size, size), Image.Resampling.LANCZOS).save(stream, "PNG")
    data = stream.getvalue()
    return _create_icon(data, len(data), True, 0x30000, size, size, 0)


def show_existing(class_name=CLASS_NAME):
    hwnd = _find(class_name, None)
    return bool(hwnd and _post(hwnd, SHOW_MESSAGE, 0, 0))


def icon_rect(hwnd):
    """Query Explorer directly. A hidden overflow icon may have no rectangle."""
    ident = _Identifier(ct.sizeof(_Identifier), hwnd, 1)
    rect = w.RECT()
    if hwnd and _icon_rect(ct.byref(ident), ct.byref(rect)) >= 0:
        return rect.left, rect.top, rect.right, rect.bottom
    return None


class Tray:
    def __init__(self, on_show, on_exit, on_autostart, class_name=CLASS_NAME):
        self.callbacks = {_SHOW: on_show, _EXIT: on_exit, _STARTUP: on_autostart}
        self.class_name = class_name
        self.hwnd = self.icon = self.atom = 0
        self.label, self.autostart = "正在连接", False
        self.instance = _module(None)
        self.taskbar_created = _message("TaskbarCreated")
        self._proc = _PROC(self._dispatch)
        self._data = _Data()
        self.registered = False

    def start(self):
        if self.hwnd:
            return self.update(self.label, self.autostart)
        cls = _Class(proc=self._proc, instance=self.instance, name=self.class_name)
        self.atom = _register(ct.byref(cls))
        if not self.atom:
            return False
        # A hidden top-level window receives Explorer's TaskbarCreated broadcast.
        self.hwnd = _create(0x80, self.class_name, "", 0x80000000,
                            0, 0, 0, 0, None, None, self.instance, None)
        self.icon = _chat_icon()
        if self.hwnd and self.icon:
            self._data = _Data(ct.sizeof(_Data), self.hwnd, 1, 7, _NOTIFY, self.icon)
            if self.update(self.label, self.autostart):
                return True
        self.stop()
        return False

    def update(self, label, autostart):
        self.label, self.autostart = str(label)[:50], bool(autostart)
        if not self.hwnd:
            return False
        self._data.tip = "微桥 · 微信 × Codex\n" + self.label
        # NIM_MODIFY also tests whether Explorer still owns our icon. On shell
        # restart the old registration is lost, so register again with NIM_ADD.
        ref = ct.byref(self._data)
        self.registered = bool(_notify(1, ref) or _notify(0, ref))
        return self.registered

    def _menu(self):
        pos = w.POINT()
        if not _cursor(ct.byref(pos)):
            return
        menu = _new_menu()
        if not menu:
            return
        try:
            _append(menu, 1, 0, "微桥 · 微信 × Codex   " + self.label.replace("&", "&&"))
            _append(menu, 0x800, 0, None)
            _append(menu, 0, _SHOW, "打开窗口")
            _append(menu, 8 if self.autostart else 0, _STARTUP, "登录 Windows 时启动")
            _append(menu, 0x800, 0, None)
            _append(menu, 0, _EXIT, "退出程序")
            _foreground(self.hwnd)
            cmd = _track(menu, 0x102, pos.x, pos.y, 0, self.hwnd, None)
            _post(self.hwnd, 0, 0, 0)       # WM_NULL for taskbar popup dismissal
        finally:
            _free_menu(menu)
        if cmd in self.callbacks:
            self.callbacks[cmd]()

    def _dispatch(self, hwnd, msg, wp, lp):
        if msg == SHOW_MESSAGE:
            self.callbacks[_SHOW]()
            return 0
        if self.taskbar_created and msg == self.taskbar_created and self.hwnd:
            self.update(self.label, self.autostart)
            return 0
        if msg == _NOTIFY and wp == 1:
            if lp in (0x202, 0x401):         # WM_LBUTTONUP / NIN_KEYSELECT
                self.callbacks[_SHOW]()
            elif lp in (0x205, 0x7b):        # WM_RBUTTONUP / WM_CONTEXTMENU
                self._menu()
            return 0
        if msg == 0x10:                     # WM_CLOSE
            self.callbacks[_EXIT]()
            return 0
        return _default(hwnd, msg, wp, lp)

    def stop(self):
        if self.hwnd:
            _notify(2, ct.byref(self._data))  # NIM_DELETE
            _destroy(self.hwnd)
            self.hwnd = 0
        self.registered = False
        if self.icon:
            _free_icon(self.icon)
            self.icon = 0
        if self.atom:
            _unregister(self.class_name, self.instance)
            self.atom = 0
