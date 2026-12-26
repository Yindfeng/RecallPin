"""Read-only, account-scoped Codex App Server access. No auth file contents."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import threading
import uuid
from runtime import cli, local_volume

try:
    from compression import zstd  # Python 3.14+
except ImportError:
    zstd = None

_BAD_HEADER = (OSError, ValueError, KeyError, AttributeError, TypeError, EOFError)
if zstd is not None:
    _BAD_HEADER += (zstd.ZstdError,)


class HistoryError(RuntimeError):
    """Sanitized error safe for display. Never echo raw responses or RPC errors."""


class AccountChanged(HistoryError):
    pass


def _local(s):
    """Normalize Windows extended drive paths and junctions. Never follow UNC roots."""
    if os.name == "nt":
        s = str(s).removeprefix("\\\\?\\")
        if not re.match(r"^[A-Za-z]:[\\/]", s):
            raise ValueError
    p = local_volume(local_volume(Path(s)).resolve())
    if os.name == "nt" and not re.fullmatch(r"[A-Za-z]:", p.drive):
        raise ValueError
    return p


def _fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def _stat(p):
    st = p.stat()
    return st.st_ino, st.st_mtime_ns, st.st_size


def _owner(path, thread_id):
    # Older records can pass currentAccountOnly even without creator IDs. Check
    # just the first metadata record, without extracting or retaining the log.
    compressed = path.suffix == ".zst"
    if compressed and zstd is None:
        return None
    with (zstd.open if compressed else open)(path, "rb") as stream:
        header = json.loads(stream.readline(512 * 1024))
    meta = header.get("payload") or {}
    identity = meta.get("creator_user_id"), meta.get("creator_account_id")
    if (header.get("type") == "session_meta" and meta.get("id") == thread_id
            and all(isinstance(i, str) and i.strip() for i in identity)):
        return identity, meta.get("account_scoped") is True


_HIDDEN = re.compile(
    r"<(?:environment_context|user_instructions|developer(?:_instructions)?|turn_aborted|"
    r"system(?:_instructions)?|app-context|subagent_notification|collaboration_mode|"
    r"permissions instructions|skills_instructions|attachment(?:s|_content)?|"
    r"file_attachment|file_content|ide_context|image|audio|tool_output|"
    r"(?:private_)?reasoning|untrusted_text)(?:\s|>)", re.I)


def _visible(item):
    # This is deliberately an allowlist of leaf fields. Never recurse through
    # arbitrary content, annotations, metadata, tools, reasoning or file objects.
    if item.get("type") == "userMessage":
        for block in item.get("content", []):
            if block.get("type") == "text":
                s = block.get("text")
                if isinstance(s, str) and s.strip() and not _HIDDEN.search(s):
                    yield s
    elif item.get("type") == "agentMessage":
        mod = item.get("moderation") or {}
        display = (mod.get("display") or {}).get("mode", "show")
        s = item.get("text")
        if not mod.get("moderated") and display == "show" and isinstance(s, str) and s.strip():
            if not _HIDDEN.search(s):
                yield s


class History:
    """One short-lived stdio connection. Discard the connection on identity changes."""
    def __init__(self, work: Path):
        self.work = Path(work).resolve()
        self.proc = None
        self._lock = threading.RLock()
        self._identity = None
        self._anchor = None
        self._serial = 0
        self._authorized = {}
        self._legacy = set()
        self.skipped = 0

    def __enter__(self):
        exe = cli()
        if not exe:
            raise HistoryError("找不到 Codex CLI")
        self.home = _local(os.getenv("CODEX_HOME") or Path.home()/".codex")
        self._stamp = self._auth_stamp()
        if not self._stamp:
            raise AccountChanged("无法确认本地账号")
        self.work.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        # App Server can otherwise retry directly after a proxy error, notably
        # during workspace discovery. No online account/read or model requests.
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY"):
            env[name] = env[name.lower()] = "" if name == "NO_PROXY" else "http://127.0.0.1:0"
        env.update(TEMP=str(self.work), TMP=str(self.work))
        args = [exe, "app-server", "--stdio", "--log-dir", str(self.work),
                "-c", "analytics.enabled=false", "-c", "check_for_update_on_startup=false",
                "--disable", "apps", "--disable", "remote_plugin", "--disable", "plugins",
                "--disable", "system_proxy_fallback", "--disable", "respect_system_proxy"]
        try:
            self.proc = subprocess.Popen(
                args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                cwd=self.work, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            init = self._call("initialize", {
                "clientInfo": {"name": "recallpin", "version": "0.2.2"},
                "capabilities": {"experimentalApi": True, "explicitGatewayOauth": True}})
            self.proc.stdin.write(b'{"method":"initialized","params":{}}\n')
            self.proc.stdin.flush()
            # Older App Servers silently ignore unsupported filters.
            version = re.search(r"/(\d+)\.(\d+)\.(\d+)", init.get("userAgent", ""))
            if not version or tuple(map(int, version.groups())) < (0, 180, 0):
                raise HistoryError("此 Codex CLI 版本无法确认账号隔离")
            if self.home != _local(init["codexHome"]) or self._stamp != self._auth_stamp():
                raise AccountChanged("账号已变化")
            self.roots = [_local(self.home / name) for name in ("sessions", "archived_sessions")]
            self.account()
            return self
        except Exception:
            self.close()
            raise

    def close(self):
        p, self.proc = self.proc, None
        if p:
            try:
                p.stdin.close()
                p.wait(timeout=0.4)
            except (OSError, subprocess.TimeoutExpired):
                if p.poll() is None:
                    p.kill()
                p.wait(timeout=3)
            finally:
                p.stdout.close()

    def __exit__(self, *exc):
        self.close()

    def _call(self, method, params):
        with self._lock:
            p = self.proc
            if p is None or p.poll() is not None:
                raise HistoryError("Codex 本地服务已停止")
            self._serial += 1
            request = {"method": method, "params": params, "id": self._serial}
            timer = threading.Timer(25, p.kill)
            timer.daemon = True
            timer.start()
            try:
                p.stdin.write(json.dumps(request).encode() + b"\n")
                p.stdin.flush()
                while True:
                    line = p.stdout.readline(16 * 1024 * 1024)
                    if not line.endswith(b"\n"):
                        p.kill()
                        raise HistoryError("Codex 本地响应中断或过大")
                    response = json.loads(line)
                    if response.get("id") != self._serial:
                        continue
                    if not isinstance(response.get("result"), dict):
                        raise HistoryError(f"Codex 读取失败 ({method})")
                    return response["result"]
            except (ValueError, OSError):
                raise HistoryError("无法读取 Codex 本地响应") from None
            finally:
                timer.cancel()

    def _auth_stamp(self):
        # A stdio server may hold cached auth. Detect replacement without ever
        # opening the credential file or triggering a refresh.
        try:
            return _stat(self.home / "auth.json")
        except FileNotFoundError:
            return None

    def account(self):
        with self._lock:
            # A scoped thread with *both* creator IDs is only returned when
            # both match the current ChatGPT login. API key logins see every
            # thread, so reject those before asking for a scoped anchor.
            info = self._call("getAuthStatus", {"includeToken": False, "refreshToken": False})
            if (info.get("authMethod") != "chatgpt" or not self._stamp
                    or self._stamp != self._auth_stamp() or not self._check_anchor()
                    or self._stamp != self._auth_stamp()):
                self._authorized.clear()
                raise AccountChanged("无法确认当前 Codex 账号，请重新打开 RecallPin")
            return _fingerprint(*self._identity)

    def _check_anchor(self):
        if self._anchor:
            tid, archived = self._anchor
            for t in self._threads(archived, includedThreadIds=[tid]):
                if t["id"] == tid and self._verify(t, archived, scoped=True):
                    return True
        else:
            # An empty inclusion filter must match nothing.
            if next(self._threads(False, includedThreadIds=[]), None) is not None:
                return False
        # Initial login, or anchor moved/deleted. An unscoped legacy record
        # can never establish an identity, even when both creator IDs exist.
        for archived in (False, True):
            for t in self._threads(archived, limit=8):
                if self._verify(t, archived, scoped=True):
                    self._anchor = (t["id"], archived)
                    return True
        return False

    def _pages(self, method, **params):
        cursors = set()
        while True:
            response = self._call(method, {"limit": 100, **params})
            data = response.get("data")
            if not isinstance(data, list) or "nextCursor" not in response:
                raise HistoryError("Codex 分页响应不完整")
            yield from data
            cursor = response["nextCursor"]
            if cursor is None:
                return
            if not isinstance(cursor, str) or not cursor or cursor in cursors:
                raise HistoryError("Codex 分页游标无效")
            params["cursor"] = cursor
            cursors.add(cursor)

    def _threads(self, archived, **params):
        yield from self._pages("thread/list", archived=archived, currentAccountOnly=True,
                               useStateDbOnly=True, modelProviders=[],
                               sourceKinds=["cli", "vscode", "appServer"], **params)

    def _verify(self, t, archived, scoped=False):
        if (t.get("parentThreadId") or t.get("ephemeral") or not t.get("path")
                or t.get("source") not in ("cli", "vscode", "appServer")):
            return None
        try:
            tid = str(uuid.UUID(t["id"]))
            path = _local(t["path"])
            if not path.is_file():
                path = _local(str(path) + ".zst")
            if (tid != t["id"] or not path.is_relative_to(self.roots[int(archived)])
                    or not path.name.endswith((tid + ".jsonl", tid + ".jsonl.zst"))):
                return None
            stamp = _stat(path)
            owner = _owner(path, tid)
            if not owner or (scoped and not owner[1]):
                return None
            if self._identity is None and scoped:
                self._identity = owner[0]
            return stamp if self._identity == owner[0] else None
        except _BAD_HEADER:
            return None

    def catalog(self):
        self.account()
        projects = {p["id"]: p["name"] for p in self._pages("project/list")}
        rows = {}
        legacy = set()
        self.skipped = 0
        for archived in (False, True):
            for t in self._threads(archived):
                stamp = self._verify(t, archived)
                if not stamp:
                    self.skipped += 1
                    continue
                tid = t["id"]
                if t.get("historyMode") == "legacy":
                    legacy.add(tid)
                title = t.get("name") or "未命名对话"
                project = projects.get(t.get("projectId")) or Path(t.get("cwd") or "").name
                date = dt.datetime.fromtimestamp(t["createdAt"]).date().isoformat()
                version = _fingerprint(stamp, t["updatedAt"], title, project, date, archived)
                rows[tid] = dict(id=tid, title=title, project=project, date=date,
                                 archived=archived, version=version)
        self.account()
        self._legacy = legacy
        self._authorized = {k: row["version"] for k, row in rows.items()}
        return list(rows.values())

    def messages(self, row):
        self.account()
        tid = row["id"]
        if tid not in self._authorized or self._authorized[tid] != row["version"]:
            raise HistoryError("此对话不在当前账号的历史列表中")
        # Turn summaries can omit follow-ups in the same turn. Page through the
        # item API instead, deferring images and command/MCP output.
        if tid in self._legacy:
            # Older stores lack item paging. Limit a full turn page to one turn.
            for turn in self._pages("thread/turns/list", threadId=tid, sortDirection="asc",
                                    deferImages=True, itemsView="full", limit=1):
                for item in turn["items"]:
                    yield from _visible(item)
        else:
            for entry in self._pages("thread/items/list", threadId=tid, sortDirection="asc",
                                     deferImages=True,
                                     deferOutput={"commandExecution": True, "mcpToolCall": True}):
                yield from _visible(entry["item"])
        self.account()

    def allowed(self, id):
        try:
            if str(uuid.UUID(id)) != id:
                return False
            self.account()
            for archived in (False, True):
                for t in self._threads(archived, includedThreadIds=[id]):
                    if t["id"] == id and self._verify(t, archived):
                        self.account()
                        return True
        except (ValueError, AttributeError, TypeError, HistoryError, OSError):
            pass
        return False
