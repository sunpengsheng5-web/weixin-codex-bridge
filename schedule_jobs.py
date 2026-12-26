"""Encrypted local schedule for one owner. The host calls due() and runs its results."""
from __future__ import annotations

import json
import re
import threading
from datetime import datetime, timedelta
from pathlib import Path

# A short restart is recoverable. Do not send stale reminders after a long sleep.
GRACE = timedelta(minutes=15)
RETRY_WINDOW = timedelta(minutes=30)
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


def _record(data,job,state,*,missed=0):
    """Keep minimal execution metadata. No copy of the task body or directory."""
    event=dict(id=job["id"],when=job["when"],state=state,count=missed or 1)
    events=data.setdefault("events",[])
    events.insert(0,event)
    del events[60:]
    if missed:
        data.setdefault("missed",[]).append(event)


def _offer(data, job, when, now):
    # Keep a short-lived, encrypted choice separate from the content-free event log.
    # Never replay a file delivery, a retry, or multiple missed days.
    if (not GRACE < now-when < timedelta(days=1) or job.get("retry_of")
            or job["text"].startswith(("交付 ","/deliver "))):
        return
    offers=data.setdefault("offers",{})
    offers[job["id"]]=dict(job, daily=False, offered=now.isoformat())
    while len(offers)>30:
        del offers[next(iter(offers))]


def _available(data, now):
    return {key:job for key,job in data.get("offers",{}).items()
            if timedelta(0)<=now-datetime.fromisoformat(job["offered"])<RETRY_WINDOW}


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

    def command(self, text: str, root: Path, *, on_export=None) -> str | None:
        text = text.strip()
        if not re.match(r"^(?:定时列表|取消定时|定时)(?:\s|$)", text):
            return None
        with _LOCK:
            data = self._load()
            jobs = data["jobs"]
            if text == "定时列表":
                claims={j["id"] for j in data.get("claims",[])}
                jobs = jobs + [j for j in data.get("claims", [])
                               if not any(k["id"] == j["id"] for k in jobs)]
                if not jobs:
                    return "暂无定时任务。"
                lines = []
                for job in sorted(jobs, key=lambda j: j["when"]):
                    summary = " ".join(job["text"].split())
                    if len(summary) > 80:
                        summary = summary[:79] + "…"
                    phase="排队中" if job["id"] in claims else "待执行"
                    lines.append(f'#{job["id"]}  {_label(job)}  {phase} · [{Path(job["root"]).name}]  {summary}')
                return "\n".join(lines)
            if text.startswith("取消定时"):
                match = re.fullmatch(r"取消定时\s+[#＃]?([0-9]+)", text)
                if not match:
                    return "请发送“取消定时 编号”，编号可在“定时列表”查看。"
                removed = False
                if data.get("offers",{}).pop(match[1],None):
                    removed=True
                for field in ("jobs", "claims"):
                    rows = data.get(field, [])
                    for hit in rows:
                        if hit["id"]==match[1]:
                            _record(data,hit,"已取消")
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
            if on_export and task.startswith(("交付 ","/deliver ")):
                on_export()
            job = dict(id=str(data["next"]), root=str(Path(root).absolute()), text=task,
                       when=when.isoformat(timespec="microseconds"), daily=daily)
            jobs.append(job)
            data["next"] += 1
            self._save(data)
            return f'已添加定时任务 #{job["id"]}，{_label(job)}，项目为 {Path(root).name}。'

    def list_desktop(self):
        with _LOCK:
            data=self._load()
            claims={j["id"] for j in data.get("claims",[])}
            rows=data["jobs"]+[r for r in data.get("claims",[])
                              if not any(a["id"]==r["id"] for a in data["jobs"])]
            return [dict(r,state="排队中" if r["id"] in claims else "待执行")
                    for r in sorted(rows,key=lambda r:r["when"])]

    def events(self):
        with _LOCK:
            return self._load().get("events",[])

    def retryable(self, number):
        with _LOCK:
            return number in _available(self._load(),_now())

    def clear_offers(self):
        with _LOCK:
            data=self._load()
            if data.pop("offers",None):
                self._save(data)

    def retry_once(self, number, root):
        """Atomically consume one owner choice without changing a recurring schedule."""
        with _LOCK:
            data=self._load()
            now=_now()
            offers=_available(data,now)
            if not number and len(offers)==1:
                number=next(iter(offers))
            if not number and offers:
                return "请指定要补做的编号，例如「补做 "+next(iter(offers))+"」。"
            choice=offers.get(number)
            if not choice:
                return "没有可补做的任务，可能已处理或确认时间已过。"
            path=Path(choice["root"])
            if path!=Path(root) or not path.is_dir() or path.resolve()!=path:
                return "原项目不可用或已切换，未补做。请先核对项目。"
            new_id=str(data["next"])
            data["next"]+=1
            data["offers"].pop(number)
            data["jobs"].append(dict(id=new_id,root=str(path),text=choice["text"],
                                     when=now.isoformat(timespec="microseconds"),daily=False,retry_of=number))
            self._save(data)
            return f"已安排补做 #{number} 一次，新任务 #{new_id}。"

    def missed(self):
        with _LOCK:
            return self._load().get("missed",[])

    def acknowledge(self,event):
        with _LOCK:
            data=self._load()
            pending=data.get("missed",[])
            if event in pending:
                pending.remove(event)
                self._save(data)

    def finish(self,job,state):
        with _LOCK:
            data=self._load()
            claims=data.get("claims",[])
            if job in claims:
                claims.remove(job)
            if any(r["id"]==job["id"] and r["when"]==job["when"] for r in data.get("events",[])):
                return
            _record(data,job,state)
            self._save(data)

    def due(self, capacity=1000, *, allow_retry=True) -> list[dict]:
        with _LOCK:
            data = self._load()
            now = _now()
            keep, ready = [], []
            current=_available(data,now) if allow_retry else {}
            changed = current!=data.get("offers",{})
            if changed:
                data["offers"]=current
            for job in sorted(data["jobs"], key=lambda j: j["when"]):
                when = datetime.fromisoformat(job["when"])
                if when > now:
                    keep.append(job)
                    continue
                original=when
                if job["daily"]:
                    # Check only the latest scheduled time, including a run before midnight.
                    when = now.replace(hour=when.hour, minute=when.minute, second=0, microsecond=0)
                    if when > now:
                        when -= timedelta(days=1)
                within=now-when<=GRACE
                if within and len(ready)>=capacity:
                    keep.append(job)
                    continue
                changed = True
                skipped=(when.date()-original.date()).days+(0 if within else 1)
                if skipped:
                    _record(data,job,"已错过",missed=skipped)
                    if allow_retry and not within:
                        _offer(data,job,when,now)
                if job["daily"]:
                    job["when"] = (when + timedelta(days=1)).isoformat(timespec="microseconds")
                    keep.append(job)
                if within:
                    ready.append(dict(job, when=when.isoformat(timespec="microseconds"), daily=False))
            if changed:
                data["jobs"] = keep
                data.setdefault("claims", []).extend(ready)
                self._save(data)
            return ready

    def claims(self):
        with _LOCK:
            return self._load().get("claims", [])

    def start(self, job, *, allow_retry=True):
        """Consume exactly one trigger, under the same lock as cancellation."""
        with _LOCK:
            data = self._load()
            claims = data.get("claims", [])
            if job not in claims:
                return False
            claims.remove(job)
            now=_now()
            when=datetime.fromisoformat(job["when"])
            valid=timedelta(0) <= now - when <= GRACE
            if not valid:
                _record(data,job,"已错过")
                if allow_retry:
                    _offer(data,job,when,now)
            self._save(data)
            return valid
