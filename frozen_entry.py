"""Windows GUI entry. Self-test deliberately runs before either production entry."""
import json
import os
from pathlib import Path
import sys
import tempfile
import traceback
from app_version import VERSION, REVISION


def _check():
    from unittest.mock import Mock, patch
    import socket
    import subprocess

    def forbidden(*args, **kwargs):
        raise AssertionError("external operation during offline test")

    # Windows asyncio implements socketpair using two loopback TCP sockets.
    connect = socket.socket.connect

    def loopback_only(sock, address):
        if isinstance(address, tuple) and address[0] in ("127.0.0.1", "::1"):
            return connect(sock, address)
        forbidden()

    with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, {
        "LOCALAPPDATA": temp, "APPDATA": temp, "USERPROFILE": temp, "HOME": temp,
        "CODEX_HOME": temp,
    }), patch.object(socket.socket, "connect", loopback_only), patch.object(socket, "getaddrinfo", forbidden), \
            patch.object(subprocess, "Popen", forbidden):
        import resident
        import weixin
        import desktop
        from channel_auth import Registration
        import bridge
        import tasks
        import other_agents
        import media
        import tray
        import certifi
        import dingtalk_stream
        import lark_oapi
        import websocket
        import websockets
        from channel_hub import FIELDS, adapter
        from Crypto.Cipher import AES
        from PIL import ImageTk

        assert bridge.HOME.parent == Path(temp)
        assert resident.FROZEN and resident.worker_command() == [sys.executable, "--worker"]
        assert resident.APP.samefile(Path(sys.executable).parent)
        with patch.object(weixin, "main") as worker, patch.object(resident, "launch") as supervisor:
            with patch.object(sys, "argv", [sys.executable]):
                assert main() == 0
            with patch.object(sys, "argv", resident.worker_command()):
                assert main() == 0
            supervisor.assert_called_once()
            worker.assert_called_once()
        assert resident.supervise(Mock(side_effect=[1, 0]), wait=lambda _: None)
        assert Path(certifi.where()).is_file()
        assert len(AES.new(bytes(16), AES.MODE_ECB).encrypt(bytes(16))) == 16
        assert dingtalk_stream.DingTalkStreamClient and lark_oapi.ws.Client
        assert websocket.create_connection and websockets.connect
        assert other_agents.OtherAgent and tasks and media
        assert all(adapter(key) for key in FIELDS)
        icon = tray._chat_icon()
        assert icon
        tray._free_icon(icon)

        root = weixin.tk.Tk()
        root.withdraw()
        with patch.object(weixin, "Tray"), patch.object(weixin.Window, "start", forbidden), \
                patch.object(weixin.Window, "show", lambda _: None), \
                patch.object(weixin, "post_status"), patch.object(weixin, "autostart_enabled", return_value=False), \
                patch.object(resident, "startup_link", return_value=Path(temp) / "startup.lnk"):
            try:
                window = weixin.Window(root)
                assert all(window.ui.icons.values()) and len(window.ui.icons) == len(FIELDS) + 1
                assert Registration("feishu").events.empty() and Registration("dingtalk").events.empty()
                for dark in (False, True):
                    with patch.object(desktop, "system_dark", return_value=dark):
                        window.ui.refresh()
                        assert desktop.theme.dark == dark and root.cget("bg") == desktop.theme.BASE
                image = ImageTk.PhotoImage(weixin.qr_image("offline", 160), master=root)
                assert image.width() > 0 and root.state() == "withdrawn"
                window.close()
            finally:
                if getattr(root, "_tclCommands", None) is not None:
                    root.destroy()
        assert REVISION and desktop.VERSION==VERSION and desktop.REVISION==REVISION
        return {"ok": True, "version":VERSION,"commit":REVISION,
                "channels": ["weixin", *FIELDS], "python": sys.version.split()[0]}


def main():
    if sys.argv[1:2] == ["--status"] and len(sys.argv)==3:
        from bridge import STATUS
        from health import current_status
        with Path(sys.argv[2]).open("x",encoding="utf-8") as report:
            json.dump(current_status(STATUS),report)
        return 0
    if sys.argv[1:2] == ["--self-test"]:
        try:
            result = _check()
        except Exception:
            result = {"ok": False, "error": traceback.format_exc()}
        if len(sys.argv) == 3:
            with Path(sys.argv[2]).open("x", encoding="utf-8") as report:
                json.dump(result, report, ensure_ascii=False)
        return 0 if result["ok"] else 1
    if sys.argv[1:] == ["--worker"]:
        import weixin
        weixin.main()
    elif len(sys.argv) == 1:
        import resident
        resident.launch()
    else:
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
