"""Small per-owner task history and daily start budget.

The owner holds Tasks.lock. The ledger is saved atomically with the queue, under
the same DPAPI encryption. Live rows remain solely in the task journal.
"""
from datetime import date
import hashlib
from pathlib import Path
import time

HISTORY_SIZE = 30
NAMES = {"codex": "Codex", "claude": "Claude Code", "deepseek": "DeepSeek"}
OUTCOME = {"ok":"已完成", "stopped":"已停止", "error":"失败", "interrupted":"已中断"}


def today():
    return date.today().isoformat()


def scope(route):
    # WeChat's rotating response context never becomes a history identifier.
    return hashlib.sha256(route.encode()).hexdigest() if route else "weixin"


def usage_fields(raw):
    if not isinstance(raw, dict):
        return {}
    return {k: raw[k] for k in ("input_tokens", "output_tokens", "cached_input_tokens",
                                "cache_read_input_tokens", "cache_creation_input_tokens")
            if type(raw.get(k)) is int and raw[k] >= 0}


class Ledger:
    def __init__(self, data=None):
        self.data = data or {}
        self.completed = self.data.setdefault("completed", [])
        self.data.setdefault("next", 1)
        self.data.setdefault("limit", 0)
        self.data.setdefault("keep", True)
        # A reservation surviving a crash is unknown, never a free retry.
        self.pending = set()

    def budget(self):
        day = today()
        if self.data.get("day") != day:
            self.data.update(day=day, counts={}, attempted=0, submitted=0)
            self.pending.clear()
        counts = self.data["counts"].copy()
        used = sum(counts.values())
        limit = self.data["limit"]
        submitted = self.data.get("submitted", 0)
        reserved = len(self.pending)
        return dict(day=day, counts=counts, used=used, limit=limit,
                    attempted=self.data.get("attempted", used), submitted=submitted,
                    reserved=reserved, unknown=max(0, used-submitted-reserved),
                    exhausted=bool(limit and used >= limit), keep=self.data["keep"])

    def begin(self, row, provider, source, route, title):
        # The caller checks the cap while holding the same lock, then persists
        # this reservation before starting a model. A crash cannot lose a count.
        budget = self.budget()
        self.data["attempted"] = budget["attempted"] + 1
        counts = self.data["counts"]
        counts[provider] = counts.get(provider, 0) + 1
        row["attempt"] = dict(number=self.data["next"], started=time.time(),
                              day=budget["day"], submission="reserved",
                              source=source, provider=provider, scope=scope(route),
                              title=" ".join(title.split())[:240] or "附件任务")
        self.pending.add(self.data["next"])
        self.data["next"] += 1

    def settle(self, row, state):
        """Release only a *confirmed* pre-submit failure, on its original day."""
        attempt = row["attempt"]
        if attempt.get("submission") != "reserved":
            return
        attempt["submission"] = state
        self.pending.discard(attempt["number"])
        if attempt["day"] != self.data["day"]:
            return
        if state == "submitted":
            self.data["submitted"] = self.data.get("submitted", 0) + 1
        elif state == "not_started":
            counts = self.data["counts"]
            key = attempt["provider"]
            counts[key] = max(0, counts.get(key, 0)-1)

    def finish(self, row, *, archived=False):
        if not self.data["keep"]:
            return
        item=None
        if "attempt" in row:
            item=self.describe(row, sent=not archived)
            if archived:
                item.update(delivery="仅本机",scope=None)
            self.completed.append(item)
            self.completed.sort(key=lambda item: item["number"], reverse=True)
            del self.completed[HISTORY_SIZE:]
        elif not archived and row.get("retry_of"):
            item=next((r for r in self.completed if r["number"]==row["retry_of"] and r["scope"]=="weixin"
                       and r.get("thread")==row.get("thread") and r["root"]==row["root"]
                       and r["provider"]=="codex"),None)
        if item and not archived and row.get("accepted_files"):
            # A plain "再发一次" repeats only the actual delivery, not every
            # linked file the model mentioned. Do not store another path list.
            item["last_files"]=[i for i,file in enumerate(item.get("artifacts",[]))
                                if file in row["accepted_files"]]
            item["file_selection"]=row.get("selection")

    @staticmethod
    def describe(row, sent=False):
        item = row["attempt"].copy()
        item.update(root=row["root"], thread=row.get("thread"), result=row.get("result", ""))
        if sent:
            item.update(delivery="已回传", sent=time.time())
        elif row["state"]=="held" and row.get("file_reply"):
            item.update(delivery="待确认",outcome="ok",result=row["file_reply"])
        elif row["state"] == "running":
            item.update(delivery="等待结果", outcome="running")
        elif row["state"] == "outbox":
            item["delivery"] = "待回传"
        else:
            item.update(delivery="未回传", outcome="interrupted")
        return item

    def records(self, journal):
        live = [self.describe(r) for r in journal.rows.values() if "attempt" in r]
        return sorted(live + self.completed, key=lambda r: r["number"], reverse=True)

    @staticmethod
    def view(item):
        info = {k: v for k, v in item.items() if k not in ("scope","artifacts","last_files","file_selection")}
        path = Path(item["root"])
        state = item["outcome"]
        info.update(project=path.name or path.drive, agent=NAMES[item["provider"]],
                    when=time.strftime("%m-%d %H:%M", time.localtime(item["started"])),
                    status=OUTCOME.get(state, "运行中"))
        return info

    def recent(self, journal, provider, route, number=None):
        # The desktop owner can see all results. A remote chat can only recall
        # its own results with the currently selected provider.
        items = [self.view(r) for r in self.records(journal)
                 if r["provider"] == provider and r["scope"] == scope(route)]
        if number is not None:
            item = next((i for i in items if i["number"] == number), None)
            if not item:
                return "当前会话渠道没有这条任务记录。"
            return (f"#{number}  {item['agent']} · {item['project']} · {item['status']}\n"
                    + (item["result"] or "暂无执行结果。"))
        if not items:
            return "暂无任务记录。"
        lines = [f"#{r['number']}  {r['when']}  {r['status']} · {r['project']}\n"
                 f"{r['title'][:44]}" for r in items[:5]]
        return "\n".join(lines) + f"\n发「结果 {items[0]['number']}」查看原回复。"
