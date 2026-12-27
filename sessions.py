"""Read-only local Codex catalog. Never start or resume a thread in this module."""
from contextlib import closing
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sqlite3
import threading
import time


_ID = re.compile(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", re.I)
_SOURCE = {"cli", "exec", "vscode", "desktop", "app_server", "appserver", "unknown"}
_INTERNAL = re.compile(
    r"<(?:environment_context|permissions instructions|system|developer|tool|private|"
    r"subagent|think|analysis|oai-mem-citation|oai-mem-context|collaboration|"
    r"turn_aborted|send_user_message_question_reply|INSTRUCTIONS|user_instructions|"
    r"skill|untrusted|local-command|command-name|session_meta|app-context|"
    r"function_call|function_call_output|tool_call|tool_result|reasoning|"
    r"multi_agent|context_summary)\b|# AGENTS\.md instructions|"
    r"^\s*(?:system|developer|tool|analysis)\s*[:：]|"
    r"-----BEGIN [^\r\n]*PRIVATE KEY-----|<\|(?:start|im_start|channel)\|>", re.I | re.M)
_SECRET = re.compile(
    r"(?i)(?:password|passwd|pwd|api[_ -]?key|token|secret|cookie|authorization|bearer|"
    r"private[_ -]?key|credential|登录码|密码|口令|密钥|秘钥|验证码|凭据|令牌|授权码|"
    r"(?:sk-|ghp_|github_pat_|xox[bpa]-|AKIA)[A-Za-z0-9_-]{8,}|"
    r"[a-z][a-z0-9+.-]{0,30}://\S+[@?]|[a-z0-9+/=_-]{32,})")
_PII = re.compile(r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}|(?<!\d)(?:\+?86[ -]?)?1[3-9]\d{9}(?!\d)")
_READ_ERRORS = (OSError, sqlite3.Error, ValueError, TypeError, OverflowError, RecursionError)


def _clean(text):
    if not isinstance(text, str) or _INTERNAL.search(text):
        return ""
    # Only display plain text. Hide whole credential-bearing lines, including long URLs.
    lines, length = [], 0
    for line in text.splitlines():
        if not line.strip():
            continue
        if _SECRET.search(line):
            line = "[敏感内容已隐藏]"
        else:
            line = _PII.sub("[已隐藏]", line)
        lines.append(line)
        length += len(line)
        if length > 2800:
            break
    return "\n".join(lines).strip()


def _winpath(path):
    if not isinstance(path, str):
        return ""
    if path.startswith("\\\\?\\UNC\\"):
        return "\\\\" + path[8:]
    return path.removeprefix("\\\\?\\")


def _user_thread(row):
    return (str(row.get("source") or "unknown").lower() in _SOURCE
            and row.get("thread_source") != "subagent"
            and not any(row.get(k) for k in ("agent_path", "agent_role", "agent_nickname")))


def _visible(obj):
    """Allow only rendered user text and final replies. Never stringify a structured item."""
    if not isinstance(obj, dict) or obj.get("role") not in (None,"user","assistant"):
        return None
    kind = obj.get("type")
    if kind == "userMessage":
        parts = obj.get("content")
        if not isinstance(parts, list):
            return None
        text = "\n".join(t["text"] for t in parts if isinstance(t, dict)
                         and t.get("type") == "text" and isinstance(t.get("text"), str))
        role = "你"
    elif kind == "agentMessage" and obj.get("phase") in ("final_answer", "finalAnswer", None):
        text, role = obj.get("text"), "Codex"
    else:
        return None
    text = _clean(text)
    return (role, text) if text else None


def _legacy_item(record):
    if not isinstance(record, dict) or record.get("type") != "event_msg":
        return None
    data = record.get("payload")
    if not isinstance(data, dict) or data.get("role") not in (None,"user","assistant"):
        return None
    if data.get("type") == "user_message":
        return _visible({"type": "userMessage", "content": [
            {"type": "text", "text": data.get("message")}]})
    if data.get("type") == "agent_message":
        return _visible({"type": "agentMessage", "phase": data.get("phase"),
                         "text": data.get("message")})
    return None


def _stamp(row):
    for col in ("updated_at_ms", "updated_at", "created_at_ms", "created_at"):
        if row.get(col):
            return float(row[col]) / (1000 if col.endswith("_ms") else 1)
    return 0


class Catalog:
    PAGE_SIZE = 8

    def __init__(self, home=None):
        self.home = Path(home or os.environ.get("CODEX_HOME") or Path.home()/".codex").resolve()
        self._index_lock=threading.Lock()
        self._index=None
        self._grouped=None

    def _database_path(self, name):
        options = [(int(p.stem.split("_")[-1]), p) for p in self.home.glob(name + "_*.sqlite")
                   if re.fullmatch(name + r"_\d+\.sqlite", p.name) and not p.is_symlink()]
        if not options:
            raise FileNotFoundError
        return max(options)[1]

    def _db(self, name):
        path = self._database_path(name)
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=.75)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        return closing(db)

    def _records(self, thread_id=None):
        try:
            with self._db("state") as db:
                fields = {r["name"] for r in db.execute("PRAGMA table_info(threads)")}
                cols = ("id", "title", "name", "cwd", "created_at", "created_at_ms",
                        "updated_at", "updated_at_ms", "archived", "source", "agent_path",
                        "agent_role", "agent_nickname", "thread_source", "rollout_path")
                sql = "SELECT " + ",".join(c for c in cols if c in fields) + " FROM threads"
                rows = (db.execute(sql + " WHERE id=?", (thread_id,))
                        if thread_id else db.execute(sql))
                found = []
                for row in rows:
                    raw = dict(row)
                    if not _ID.fullmatch(str(raw.get("id"))) or not _user_thread(raw):
                        continue
                    stamp = _stamp(raw)
                    title = _clean(raw.get("name") or raw.get("title"))
                    metadata = dict(id=raw["id"], title=" ".join(title.split())[:120] or "未命名会话",
                                    cwd=_winpath(raw.get("cwd")), archived=bool(raw.get("archived")),
                                    updated=datetime.fromtimestamp(stamp).strftime("%Y-%m-%d %H:%M")
                                    if stamp else "")
                    found.append((stamp, metadata, raw.get("rollout_path")))
                return sorted(found, key=lambda r: (r[0], r[1]["id"]), reverse=True)
        except _READ_ERRORS:
            return []

    def _generation(self):
        path=self._database_path("state")
        def stamp(file):
            try:
                stat=file.stat()
                return stat.st_ino,stat.st_size,stat.st_mtime_ns
            except FileNotFoundError:
                return None
        return path,stamp(path),stamp(Path(str(path)+"-wal"))

    def _search_records(self):
        """Cache only display metadata. Authoritative get/resume never consult this index."""
        try:
            with self._index_lock:
                generation=self._generation()
                if self._index and self._index[0]==generation and time.monotonic()<self._index[1]:
                    return self._index[2]
                rows=[(m,tuple(m[k].casefold() for k in ("id","title","cwd")))
                      for _,m,_ in self._records()]
                self._index=self._grouped=None
                if 0<len(rows)<=30000 and self._generation()==generation:
                    self._index=generation,time.monotonic()+4,rows
                return rows
        except _READ_ERRORS:
            return []

    def list(self, query="", page=1, *, lookahead=False):
        needle = str(query).strip().casefold()
        start = (max(1, int(page))-1) * self.PAGE_SIZE
        limit = self.PAGE_SIZE + int(lookahead)
        records=[]
        for meta,fields in self._search_records():
            if needle and not any(needle in field for field in fields):
                continue
            if start:
                start-=1
                continue
            records.append(meta.copy())
            if len(records)==limit:
                break
        return records

    def projects(self):
        """Group user threads in most-recent-first order without reading rollouts."""
        counts = {}
        rows=self._search_records()
        with self._index_lock:
            if self._index and self._index[2] is rows and self._grouped is not None:
                return list(self._grouped)
        for meta,_ in rows:
            cwd = meta["cwd"]
            if not re.fullmatch(r"[A-Za-z]:[\\/][^:\x00-\x1f]*", cwd):
                continue
            path = Path(cwd)
            if ".." in path.parts or path.is_reserved():
                continue
            counts[path] = counts.get(path, 0) + 1
        groups=list(counts.items())
        with self._index_lock:
            if self._index and self._index[2] is rows:
                self._grouped=groups
        return groups.copy()

    def latest_for_project(self, root):
        """The newest non-archived user thread in this exact directory."""
        return next((meta for _, meta, _ in self._records()
                     if not meta["archived"] and Path(meta["cwd"]) == root), None)

    def _one(self, thread_id):
        if isinstance(thread_id, str) and _ID.fullmatch(thread_id):
            rows = self._records(thread_id.lower())
            if rows:
                return rows[0]
        return None

    def get(self, thread_id):
        row = self._one(thread_id)
        return row[1] if row else None

    def is_busy(self, thread_id):
        """Advisory only. The writer can change immediately after the read."""
        meta = self.get(thread_id)
        if not meta:
            return None
        ident = meta["id"]
        if os.name == "nt":
            # An exclusive LockFileEx writer blocks a simple read. Never acquire,
            # truncate or remove its lock. An unlocked empty file is harmless.
            try:
                with (self.home / "thread-writer-locks" / (ident+".lock")).open("rb") as handle:
                    handle.read(1)
            except FileNotFoundError:
                pass
            except PermissionError:
                return True
            except OSError:
                return None
        try:
            with self._db("thread_history") as db:
                row = db.execute("SELECT status FROM thread_turns WHERE thread_id=? "
                                 "ORDER BY rollout_ordinal DESC LIMIT 1", (ident,)).fetchone()
                if row and row[0] in ("inProgress","in_progress","running","pending"):
                    return True
                if row and row[0] in ("completed","failed","interrupted","cancelled"):
                    return False
        except _READ_ERRORS:
            pass
        return None

    def completed_reply(self, thread_id, turn_id, root):
        """Recover a dropped stream by exact IDs, never by latest message."""
        if not isinstance(turn_id, str) or not _ID.fullmatch(turn_id):
            return None
        meta = self.get(thread_id)
        if not meta or not meta["cwd"] or Path(meta["cwd"]) != root:
            return None
        try:
            with self._db("thread_history") as db:
                row = db.execute(
                    "SELECT i.item_json FROM thread_turns t JOIN thread_items i "
                    "ON i.thread_id=t.thread_id AND i.turn_id=t.turn_id AND i.item_id=t.final_agent_item_id "
                    "WHERE t.thread_id=? AND t.turn_id=? AND t.status='completed' "
                    "AND i.item_type='agentMessage' AND length(i.item_json)<1048576",
                    (thread_id, turn_id)).fetchone()
            item = json.loads(row[0]) if row else None
            if (isinstance(item, dict) and item.get("type") == "agentMessage"
                    and item.get("phase") in (None, "final_answer", "finalAnswer")
                    and isinstance(item.get("text"), str)):
                return item["text"].strip() or None
        except _READ_ERRORS:
            pass
        return None

    def _legacy(self, ident, raw_path, limit):
        if not raw_path:
            return []
        path = Path(_winpath(raw_path)).resolve()
        if (not path.name.endswith(ident + ".jsonl") or not path.name.startswith("rollout-")
                or not any(path.is_relative_to(self.home / d) for d in ("sessions", "archived_sessions"))):
            return []
        with path.open("rb") as stream:
            head = json.loads(stream.readline(4 * 1024 * 1024))
            if not isinstance(head,dict) or head.get("type") != "session_meta":
                return []
            meta = head.get("payload")
            if not isinstance(meta,dict) or meta.get("id") != ident or not _user_thread(meta):
                return []
            stream.seek(0, 2)
            start = max(0,stream.tell()-4*1024*1024)
            stream.seek(start)
            if start:
                stream.readline()
            tail = stream.read(4*1024*1024)
        items = []
        for line in reversed(tail.splitlines()):
            if b'"event_msg"' not in line:
                continue
            try:
                item = _legacy_item(json.loads(line))
            except _READ_ERRORS:
                continue
            if item:
                items.append(item)
                if len(items) >= limit:
                    break
        return items

    def history(self, thread_id, limit=4):
        record = self._one(thread_id)
        if not record or limit <= 0:
            return ""
        limit = min(int(limit), 20)
        _, meta, path = record
        items = []
        try:
            with self._db("thread_history") as db:
                rows = db.execute(
                    "SELECT item_type,item_json FROM thread_items WHERE thread_id=? "
                    "AND item_type IN ('userMessage','agentMessage') AND length(item_json)<1048576 "
                    "ORDER BY rollout_ordinal DESC LIMIT 256", (meta["id"],))
                for row in rows:
                    try:
                        obj = json.loads(row["item_json"])
                    except _READ_ERRORS:
                        continue
                    if not isinstance(obj, dict) or obj.get("type") != row["item_type"]:
                        continue
                    item = _visible(obj)
                    if item:
                        items.append(item)
                        if len(items) >= limit:
                            break
        except _READ_ERRORS:
            pass
        if not items:
            try:
                items = self._legacy(meta["id"], path, limit)
            except _READ_ERRORS:
                return ""
        if not items:
            return ""
        budget = 2800 // len(items) - 12
        return "\n\n".join(role + "：" + (text[:budget]+"…" if len(text)>budget else text)
                           for role,text in reversed(items))[:2800]
