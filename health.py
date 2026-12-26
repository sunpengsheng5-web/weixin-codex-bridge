"""An old status file, a live UI and a confirmed Weixin poll are different signals."""
import ctypes as ct
from ctypes import wintypes as wt
import json
import re
import time

POLL_TTL = 150
MAX_TIMEOUTS = 3
HEARTBEAT_TTL = 60


def fresh(stamp, ttl=POLL_TTL, now=None):
    now = time.time() if now is None else now
    return type(stamp) in (int,float) and stamp > 0 and -2 <= now-stamp < ttl


def process_alive(pid, stamp):
    if type(pid) is not int or not 0 < pid < 2**32:
        return False
    kernel = ct.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    handle = kernel.OpenProcess(0x1000 | 0x100000, False, pid)
    if not handle:
        return False
    handle = wt.HANDLE(handle)
    try:
        times = [wt.FILETIME() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ct.byref(t) for t in times)):
            return False
        started = (times[0].dwHighDateTime << 32 | times[0].dwLowDateTime)/10**7 - 11644473600
        return started < stamp + 1 and kernel.WaitForSingleObject(handle, 0) == 258
    finally:
        kernel.CloseHandle(handle)


def current_status(path, *, now=None, check=process_alive):
    """Return only public diagnostics. Missing, old and PID-reused snapshots fail closed."""
    down=dict(running=False,connected=False,stage="stopped")
    try:
        data=json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data,dict) or data.get("stage")=="stopped":
            return down
        stamp=data.get("timestamp")
        if not fresh(stamp,HEARTBEAT_TTL,now) or not check(data.get("pid"),stamp):
            return down
        valid=data.get("connected") is True and fresh(data.get("last_poll"),now=now)
        stage=data.get("stage","start")
        if stage not in {"start","connecting","qr","scanned","pin","authorize","ready","waiting",
                         "replied","thinking","receiving","delivery","model_error","schedule_error",
                         "network","stale","expired","error","storage"}:
            stage="unknown"
        if stage in {"network","stale","expired","error","storage","connecting","start","qr",
                     "scanned","pin","authorize","unknown"}:
            valid=False
        if not valid and stage in {"ready","waiting","replied"}:
            stage="stale"
        result=dict(running=True,connected=valid,stage=stage,pid=data["pid"],timestamp=stamp)
        for key in ("last_poll","last_delivery"):
            value=data.get(key)
            result[key]=value if type(value) in (int,float) and 0<=value<=stamp+2 else 0
        for key in ("tray","autostart"):
            result[key]=data.get(key) is True
        for key,pattern in (("version",r"\d+\.\d+\.\d+(?:-rc\.\d+)?"),("commit","[a-f0-9]{40}")):
            value=data.get(key)
            result[key]=value if isinstance(value,str) and re.fullmatch(pattern,value) else ""
        return result
    except (OSError,TypeError,ValueError):
        return down
