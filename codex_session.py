"""One interactive Codex turn over a private, local app-server stdio pipe."""

from datetime import datetime
import json
import os
from pathlib import Path
from uuid import UUID
from app_version import VERSION


class SessionBusy(RuntimeError):
    """Another client obtained the writer after the catalog check."""


class WorkspaceMismatch(ValueError):
    """Codex did not constrain the session to the selected project."""


class StartupInterrupted(RuntimeError):
    """The local server became unavailable before any turn was submitted."""


class NotStarted(RuntimeError):
    """Only fixed bridge-generated guidance is allowed in this exception."""


class DirectoryChanged(NotStarted):
    def __init__(self, target):
        super().__init__("会话目录已改变，任务未执行。")
        self.target = target


class ProviderFailure(RuntimeError):
    """Safe provider-specific guidance after a possible submission."""


class TurnFailed(ValueError):
    """Only fixed user-facing explanations, never raw server details."""

    def __init__(self, result):
        code = (result.get("error") or {}).get("codexErrorInfo")
        if isinstance(code, dict):
            code = next(iter(code), None)
        if result.get("status") == "interrupted":
            message = "这次任务已中断，已完成的修改会保留。"
        elif code == "unauthorized":
            message = "本机 Codex 登录已失效，请在电脑上重新登录。"
        elif code == "contextWindowExceeded":
            message = "会话已达到长度上限。发「新对话」可在当前项目继续，原记录会保留。"
        elif code in ("usageLimitExceeded", "sessionBudgetExceeded", "apiKeySpendLimitExceeded",
                      "projectSpendLimitExceeded", "organizationSpendLimitExceeded"):
            message = "Codex 已达到用量上限，任务未完成。"
        elif code in ("serverOverloaded", "rateLimitExceeded", "internalServerError"):
            message = "Codex 服务暂时繁忙，任务未完成。"
        elif code in ("httpConnectionFailed", "responseStreamConnectionFailed",
                      "responseStreamDisconnected", "responseTooManyFailedAttempts"):
            message = "Codex 与模型服务的连接中断，任务可能已部分执行。"
        elif code == "sandboxError":
            message = "Codex 无法在当前项目的权限范围内执行这次任务。"
        else:
            message = "Codex 未完成这次任务。可在微桥中点「在 Codex 中打开」查看详情。"
        super().__init__(message)


class TurnDisconnected(ValueError):
    """The turn may already have side effects. Never resubmit it."""

    def __init__(self, thread_id, turn_id=None):
        self.thread_id = thread_id
        self.turn_id = turn_id
        super().__init__("Codex 连接中断")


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
            line = self.proc.stdout.readline()
            if not line:
                raise EOFError
            msg = json.loads(line)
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
                if method in ("initialize", "thread/start", "thread/resume"):
                    error = str(msg["error"]).lower()
                    if any(label in error for label in ("database is locked", "database is busy",
                                                        "server overloaded", "server is busy")):
                        raise StartupInterrupted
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


def _open(client, requested, options):
    client.request("initialize", clientInfo={"name": "weiqiao", "version": VERSION},
                   capabilities={"experimentalApi": True})
    client.send({"method": "initialized"})
    if requested:
        return client.request("thread/resume", threadId=requested, excludeTurns=True,
                              sandbox="workspace-write", **options)
    return client.request("thread/start", sandbox="workspace-write", **options)


def turn_events(proc, root, requested, text, images):
    """Only transport failures before turn/start are safe to retry."""
    parts = _input(text, images)
    client = _Client(proc)
    # Desktop turns can persist an extra visualization directory. Replace it
    # before validation without granting access to that folder.
    options = dict(cwd=str(root), runtimeWorkspaceRoots=[str(root)], approvalPolicy="never")
    try:
        info = _open(client, requested, options)
    except (OSError, EOFError) as exc:
        raise StartupInterrupted from exc
    tid = str(UUID(info["thread"]["id"]))
    if requested and requested != tid:
        raise ValueError
    policy = _workspace(info, root)
    # The server has allocated and validated the thread, but has not received
    # any user input yet. Persist the binding before the first possible write.
    yield {"type": "thread.prepared", "thread_id": tid}
    turn = None
    try:
        started = client.request("turn/start", threadId=tid, input=parts, sandboxPolicy=policy, **options)
        turn = started["turn"]["id"]
        if not turn:
            raise ValueError
        yield {"type": "thread.started", "thread_id": tid, "turn_id": turn}
        yield from _result(client, root, tid, turn, requested)
    except (OSError, EOFError, json.JSONDecodeError) as exc:
        raise TurnDisconnected(tid, turn) from exc


def _result(client, root, tid, turn, requested):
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
                raise TurnFailed(result)
            if not requested:
                # A title is optional. Do not lose a completed reply if naming fails.
                name = f"微桥 · {root.name or '工作区'} · {datetime.now():%m-%d %H:%M}"
                try:
                    client.request("thread/name/set", threadId=tid, name=name)
                except (OSError, EOFError, ValueError, KeyError):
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
