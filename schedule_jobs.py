"""Encrypted local schedule for one owner. The host calls due() and runs its results."""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

# A short restart is recoverable. Do not send stale reminders after a long sleep.
GRACE = timedelta(minutes=15)
_LOCK = threading.RLock()  # includes multiple Jobs objects for the same file in this process
_USAGE = ("定时 每天 09:00 任务内容\n定时 2026-12-30 14:00 任务内容\n"
          "定时 10分钟后 任务内容\n定时列表\n取消定时 编号")
_CLOCK = r"([0-9]{1,2})[:：]([0-9]{2})"


def _now() -> datetime:
    return datetime.now()  # local wall clock, following the Windows time zone


def _parse(body, now):
    daily = re.fullmatch(r"每天\s*" + _CLOCK + r"\s+(.+)", body, re.S)
    dated = re.fullmatch(r"([0-9]{4}-[0-9]{2}-[0-9]{2})\s+" + _CLOCK + r"\s+(.+)", body, re.S)
    relative = re.fullmatch(r"([0-9]{1,10})\s*分钟后\s+(.+)", body, re.S)
    if daily:
        h, m, text = daily.groups()
        when = now.replace(hour=int(h), minute=int(m), second=0, microsecond=0)
        if when <= now:
            when += timedelta(days=1)
    elif dated:
        day, h, m, text = dated.groups()
        when = datetime.fromisoformat(day).replace(hour=int(h), minute=int(m))
    elif relative:
        minutes, text = relative.groups()
        when = datetime.fromtimestamp(now.timestamp() + int(minutes) * 60)
    else:
        return None
    return when, bool(daily), text.strip()


def _label(job):
    when = datetime.fromisoformat(job["when"])
    return when.strftime("每天 %H:%M" if job["daily"] else "%Y-%m-%d %H:%M:%S")


class Jobs:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _load(self):
        from bridge import dpapi
        try:
            data = json.loads(dpapi(self.path.read_bytes(), True))
            if not isinstance(data["next"], int) or not isinstance(data["jobs"], list):
                raise ValueError()
            for job in data["jobs"] + data.get("claims", []):
                datetime.fromisoformat(job["when"])
                if type(job["daily"]) is not bool or not all(
                    isinstance(job[field], str) and job[field] for field in ("id", "root", "text")
                ):
                    raise ValueError()
            return data
        except FileNotFoundError:
            return {"next": 1, "jobs": []}
        except (KeyError, TypeError, ValueError, RuntimeError, OSError):
            raise RuntimeError("无法读取定时任务，已保留原文件。") from None

    def _save(self, data):
        from bridge import atomic, dpapi
        try:
            atomic(self.path, dpapi(json.dumps(data, ensure_ascii=False).encode("utf-8")))
        except (ValueError, RuntimeError, OSError):
            raise RuntimeError("定时任务未能保存，请检查本机存储。") from None

    def command(self, text: str, root: Path) -> str | None:
        text = text.strip()
        if not re.match(r"^(?:定时列表|取消定时|定时)(?:\s|$)", text):
            return None
        with _LOCK:
            data = self._load()
            jobs = data["jobs"]
            if text == "定时列表":
                jobs = jobs + [j for j in data.get("claims", [])
                               if not any(k["id"] == j["id"] for k in jobs)]
                if not jobs:
                    return "暂无定时任务。"
                lines = []
                for job in sorted(jobs, key=lambda j: j["when"]):
                    summary = " ".join(job["text"].split())
                    if len(summary) > 80:
                        summary = summary[:79] + "…"
                    lines.append(f'#{job["id"]}  {_label(job)}  [{Path(job["root"]).name}]  {summary}')
                return "\n".join(lines)
            if text.startswith("取消定时"):
                match = re.fullmatch(r"取消定时\s+[#＃]?([0-9]+)", text)
                if not match:
                    return "请发送“取消定时 编号”，编号可在“定时列表”查看。"
                removed = False
                for field in ("jobs", "claims"):
                    rows = data.get(field, [])
                    data[field] = [j for j in rows if j["id"] != match[1]]
                    removed |= len(rows) != len(data[field])
                if removed:
                    self._save(data)
                    return f"已取消定时任务 #{match[1]}。"
                return "找不到该编号，请查看“定时列表”。"
            now = _now()
            try:
                parsed = _parse(text[2:].strip(), now)
            except (ValueError, OverflowError, OSError):
                return "日期或时间无效，请检查后重试。"
            if not parsed or not parsed[2]:
                return _USAGE
            when, daily, task = parsed
            if when <= now:
                return "请选择未来的时间。"
            job = dict(id=str(data["next"]), root=str(Path(root).absolute()), text=task,
                       when=when.isoformat(timespec="microseconds"), daily=daily)
            jobs.append(job)
            data["next"] += 1
            self._save(data)
            return f'已添加定时任务 #{job["id"]}，{_label(job)}，项目为 {Path(root).name}。'

    def list_desktop(self):
        with _LOCK:
            data=self._load()
            rows=data["jobs"]+[r for r in data.get("claims",[])
                              if not any(a["id"]==r["id"] for a in data["jobs"])]
            return sorted(rows,key=lambda r:r["when"])

    def due(self, capacity=1000) -> list[dict]:
        with _LOCK:
            data = self._load()
            now = _now()
            keep, ready = [], []
            changed = False
            for job in sorted(data["jobs"], key=lambda j: j["when"]):
                when = datetime.fromisoformat(job["when"])
                if when > now or len(ready)>=capacity:
                    keep.append(job)
                    continue
                changed = True
                if job["daily"]:
                    # Check only the latest scheduled time, including a run before midnight.
                    when = now.replace(hour=when.hour, minute=when.minute, second=0, microsecond=0)
                    if when > now:
                        when -= timedelta(days=1)
                    job["when"] = (when + timedelta(days=1)).isoformat(timespec="microseconds")
                    keep.append(job)
                if now - when <= GRACE:
                    ready.append(dict(job, when=when.isoformat(timespec="microseconds"), daily=False))
            if changed:
                data["jobs"] = keep
                data.setdefault("claims", []).extend(ready)
                self._save(data)
            return ready

    def claims(self):
        with _LOCK:
            return self._load().get("claims", [])

    def start(self, job):
        """Consume exactly one trigger, under the same lock as cancellation."""
        with _LOCK:
            data = self._load()
            claims = data.get("claims", [])
            if job not in claims:
                return False
            claims.remove(job)
            self._save(data)
            return timedelta(0) <= _now() - datetime.fromisoformat(job["when"]) <= GRACE
