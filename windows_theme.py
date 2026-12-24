"""Windows app appearance. Read the user's preference without changing it."""
import ctypes as ct
from types import SimpleNamespace
import winreg


def system_dark():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def title_bar(window, dark):
    try:
        hwnd = ct.windll.user32.GetParent(ct.c_void_p(window.winfo_id()))
        flag = ct.c_int(dark)
        ct.windll.dwmapi.DwmSetWindowAttribute(ct.c_void_p(hwnd), 20, ct.byref(flag), ct.sizeof(flag))
    except (AttributeError, OSError):
        pass


# The same role is used for the same widget in both modes. Colors in each
# column are distinct so a live repaint can preserve edits, selections and QR.
COLORS = {
    "BASE":    ("#f3f3f3", "#202020"),
    "PANEL":   ("#fbfbfb", "#2b2b2b"),
    "LOG":     ("#ffffff", "#272727"),
    "SURFACE": ("#f7f7f7", "#353535"),
    "HOVER":   ("#ededed", "#3e3e3e"),
    "BORDER":  ("#dedede", "#414141"),
    "EDGE":    ("#d1d1d1", "#4a4a4a"),
    "TEXT":    ("#1a1a1a", "#f5f5f5"),
    "DIM":     ("#525252", "#cecece"),
    "MUTED":   ("#686868", "#adadad"),
    "FAINT":   ("#888888", "#919191"),
    "ACCENT":  ("#005a9e", "#72c7ff"),
    "PRIMARY": ("#0067c0", "#60cdff"),
    "ON":      ("#fefefe", "#001b27"),
    "PRESSED": ("#1975c5", "#75d5ff"),
    "SELECT":  ("#eaeaea", "#383838"),
    "GREEN":   ("#08774c", "#70d6a3"),
    "AMBER":   ("#915900", "#f8c478"),
    "RED":     ("#c42b1c", "#ff9898"),
    "PURPLE":  ("#744da9", "#cbb6ff"),
}


def palette(dark):
    return SimpleNamespace(dark=dark, **{k: v[int(dark)] for k, v in COLORS.items()})


def repaint(root, dark):
    mapping = {v[int(not dark)]: v[int(dark)] for v in COLORS.values()}

    def visit(widget):
        keys = widget.keys()
        options = ("background", "foreground", "activebackground", "activeforeground",
                   "highlightbackground", "highlightcolor", "selectbackground",
                   "selectforeground", "insertbackground", "selectcolor")
        changes = {}
        for key in options:
            if key in keys:
                color = str(widget.cget(key)).lower()
                if color in mapping:
                    changes[key] = mapping[color]
        if changes:
            widget.configure(**changes)
        if widget.winfo_toplevel() is widget:
            title_bar(widget, dark)
        for child in widget.winfo_children():
            visit(child)
        update = getattr(widget, "theme_changed", None)
        if update:
            update(mapping)
    visit(root)
