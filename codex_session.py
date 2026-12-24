"""One interactive Codex turn over a private, local app-server stdio pipe."""

from datetime import datetime
import json
import os
from pathlib import Path
from uuid import UUID


class SessionBusy(RuntimeError):
    """Another client obtained the writer after the catalog check."""


class WorkspaceMismatch(ValueError):
    """Codex did not constrain the session to the selected project."""


_TOOLS = {
    "agentMessage": "agent_message",
    "commandExecution": "command_execution",
    "fileChange": "file_change",
    "mcpToolCall": "mcp_tool_call",
    "customToolCall": "custom_tool_call",
    "dynamicToolCall": "dynamic_tool_call",
    "webSearch": "web_search",
    "collabAgentToolCall": "collab_tool_call",
}
_EVENTS = ("item/started", "item/completed", "thread/tokenUsage/updated", "turn/completed")


class _Client:
    def __init__(self, proc):
        self.proc = proc
        self.serial = 0
        self.early = []

    def send(self, message):
        self.proc.stdin.write((json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def receive(self):
        while True:
            msg = json.loads(self.proc.stdout.readline())
            if "method" not in msg or "id" not in msg:
                return msg
            # This client has no approval or credential UI.
            self.send({"id": msg["id"], "error": {"code": -32601, "message": "Unsupported request"}})

    def request(self, method, **params):
        self.serial += 1
        self.send({"id": self.serial, "method": method, "params": params})
        while True:
            msg = self.receive()
            if "method" in msg:
                # Very short turns can emit events before the turn/start acknowledgement.
                if method == "turn/start" and msg["method"] in _EVENTS:
                    if len(self.early) >= 256:
                        raise ValueError
                    self.early.append(msg)
                continue
            if msg.get("id") != self.serial:
                raise ValueError
            if "error" in msg:
                if method == "thread/resume" and "active writer" in str(msg["error"]).lower():
                    raise SessionBusy
                raise ValueError
            return msg["result"]

    def events(self):
        yield from self.early
        self.early.clear()
        while True:
            yield self.receive()


def _path(value):
    return os.path.normcase(os.path.normpath(str(value).removeprefix("\\\\?\\")))


def _workspace(info, root):
    policy = info["sandbox"]
    roots = info.get("runtimeWorkspaceRoots") or ()
    if (_path(info["cwd"]) != _path(root) or info["approvalPolicy"] != "never"
            or policy["type"] != "workspaceWrite"
            or any(_path(p) != _path(root) for p in roots)
            or any(_path(p) != _path(root) for p in policy.get("writableRoots", ()))
            or not policy.get("excludeTmpdirEnvVar") or not policy.get("excludeSlashTmp")):
        raise WorkspaceMismatch
    return policy


def _input(text, images):
    if isinstance(images, (str, os.PathLike)):
        images = [images]
    parts = []
    for image in images or ():
        path = Path(image).resolve(strict=True)
        if not path.is_file():
            raise ValueError
        parts.append({"type": "localImage", "path": str(path)})
    parts.append({"type": "text", "text": text})
    return parts


def turn_events(proc, root, requested, text, images):
    """Never replay a failed turn or substitute a fresh thread on resume failure."""
    parts = _input(text, images)
    client = _Client(proc)
    client.request("initialize", clientInfo={"name": "weiqiao", "version": "0.3.0"},
                   capabilities={"experimentalApi": True})
    client.send({"method": "initialized"})
    # Desktop turns can persist an extra visualization directory. Replace the
    # inherited roots before validation, without granting access to that folder.
    options = dict(cwd=str(root), runtimeWorkspaceRoots=[str(root)], approvalPolicy="never")
    if requested:
        info = client.request("thread/resume", threadId=requested, excludeTurns=True,
                              sandbox="workspace-write", **options)
    else:
        info = client.request("thread/start", sandbox="workspace-write", **options)
    tid = str(UUID(info["thread"]["id"]))
    if requested and requested != tid:
        raise ValueError
    policy = _workspace(info, root)
    started = client.request("turn/start", threadId=tid, input=parts, sandboxPolicy=policy, **options)
    turn = started["turn"]["id"]
    if not turn:
        raise ValueError
    yield {"type": "thread.started", "thread_id": tid}
    usage = {}
    for msg in client.events():
        method, params = msg.get("method"), msg.get("params") or {}
        if method not in _EVENTS or params.get("threadId") != tid:
            continue
        if method == "turn/completed":
            result = params["turn"]
            if result["id"] != turn:
                continue
            if result["status"] != "completed":
                raise ValueError
            if not requested:
                # A title is optional. Do not lose a completed reply if naming fails.
                name = f"微桥 · {root.name or '工作区'} · {datetime.now():%m-%d %H:%M}"
                try:
                    client.request("thread/name/set", threadId=tid, name=name)
                except (OSError, ValueError, KeyError):
                    pass
            yield {"type": "turn.completed", "usage": usage}
            return
        if params.get("turnId") != turn:
            continue
        if method == "thread/tokenUsage/updated":
            last = (params.get("tokenUsage") or {}).get("last") or {}
            usage = {"input_tokens": last.get("inputTokens"), "output_tokens": last.get("outputTokens"),
                     "cached_input_tokens": last.get("cachedInputTokens")}
        else:
            item = params["item"]
            kind = _TOOLS.get(item.get("type"))
            if kind:
                yield {"type": method.replace("/", "."), "item": {**item, "type": kind}}
