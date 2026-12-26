"""On-demand index worker. A hidden or idle panel does not retain an App Server."""
import hashlib
import os
import tempfile
import threading
import time
import uuid
from contextlib import closing, contextmanager
from pathlib import Path

import index
from history import History
from runtime import local_volume, no_redirect, protect


def data_path():
    configured = os.getenv("RECALLPIN_DATA_HOME")
    if configured:
        root = Path(configured)
        if not root.is_absolute():
            raise ValueError("Use an absolute data directory")
    else:
        root = Path("D:/RecallPinData")
        if not root.anchor or not Path(root.anchor).is_dir():
            raise RuntimeError("请指定 RECALLPIN_DATA_HOME")
    root = local_volume(local_volume(root).resolve())
    home = local_volume(Path(os.getenv("CODEX_HOME") or Path.home()/".codex")).resolve()
    owner = hashlib.sha256(f"{Path.home()}|{home}".encode()).hexdigest()[:24]
    return root / owner


def data_dir():
    folder = data_path()
    no_redirect(folder)
    protect(folder)
    return folder


@contextmanager
def writer(folder):
    # Serialize independent MCP hosts / previews sharing the same cache.
    no_redirect(folder)
    folder.mkdir(parents=True, exist_ok=True)
    no_redirect(folder / "write.lock")
    for suffix in ("","-shm","-wal","-journal"):
        no_redirect(folder / ("recallpin.sqlite3"+suffix))
    with (folder / "write.lock").open("a+b") as f:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            for attempt in range(120):
                try:
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if attempt == 119:
                        raise
                    time.sleep(.25)
        yield  # Closing the handle releases the OS lock, even after a crash.


class Engine:
    def __init__(self, root=None, source=History, demo=False, idle=50, panel_thread=None):
        self.root = root
        self.make_source = source
        self.demo = demo
        self.idle = idle
        self.panel_thread = panel_thread
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.invalid = threading.Event()
        self.thread = None
        self.source = self.path = self.owner = None
        self.ready = self.busy = self.failed = False
        self.last_use = self.updated = 0
        self.recent = {}

    def _check(self):
        if self.stop.is_set() or self.invalid.is_set():
            raise InterruptedError

    def _available(self):
        with self.lock:
            self.ready = True

    def _run(self):
        try:
            root = self.root or data_dir()
            root.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="runtime-", dir=root,
                                             ignore_cleanup_errors=True) as scratch:
                with self.make_source(Path(scratch)) as source:
                    owner = source.account()
                    if not (len(owner)==64 and all(c in "0123456789abcdef" for c in owner)):
                        raise ValueError
                    path = root / owner / "recallpin.sqlite3"
                    with self.lock:
                        self.source, self.owner, self.path = source, owner, path
                    while not self.stop.is_set():
                        with writer(path.parent), closing(index.prepare(path)) as db:
                            index.refresh(db, source, self._check, self._available)
                        with self.lock:
                            self.busy = False
                            self.updated = time.monotonic()
                        while not self.stop.wait(.4):
                            with self.lock:
                                if self.invalid.is_set() or time.monotonic()-self.last_use > self.idle:
                                    self.ready = False
                                    return
                                if self.busy:
                                    break
        except Exception:
            with self.lock:
                self.failed = not self.stop.is_set() and not self.invalid.is_set()
        finally:
            with self.lock:
                self.source = self.path = self.owner = None
                self.ready = self.busy = False
                if self.failed or self.stop.is_set():
                    self.recent.clear()
                self.thread = None

    def _verify(self):
        try:
            if not self.source or self.source.account() != self.owner:
                raise PermissionError
        except Exception:
            self.invalid.set()
            self.recent.clear()
            self.last_use = 0
            self.ready = False
            raise

    def _can_open(self, tid, owner):
        if self.ready:
            self._verify()
            return self.owner == owner and self.source.allowed(tid)
        # A result can remain visible after the idle worker exits. Revalidate
        # ownership on a fresh connection, without reindexing to open it.
        with tempfile.TemporaryDirectory(dir=self.root or data_dir(),
                                         ignore_cleanup_errors=True) as tmp:
            with self.make_source(Path(tmp)) as source:
                return source.account() == owner and source.allowed(tid)

    def call(self, method, params):
        with self.lock:
            if self.stop.is_set():
                raise RuntimeError
            now = time.monotonic()
            if method == "open":
                tid = params["id"]
                expiry, owner = self.recent.get(tid,(0,None))
                if str(uuid.UUID(tid)) != tid or expiry < now or not self._can_open(tid, owner):
                    raise PermissionError
                if self.demo:
                    return {"demo":True}
                os.startfile("codex://threads/"+tid)
                self.recent.clear()
                return {"ok":True}
            if method != "search" or not isinstance(params["q"], str) or len(params["q"]) > 256:
                raise ValueError
            query = params["q"].strip()
            self.last_use = now
            if self.failed:
                self.failed = False
                raise RuntimeError("未能读取本机账号或对话")
            if not self.thread:
                self.invalid.clear()
                self.busy = True
                self.thread = threading.Thread(target=self._run, daemon=True, name="RecallPin")
                self.thread.start()
            elif self.ready and (now-self.updated > 45 or (not query and now-self.updated > 10)):
                self.busy = True
            if not self.ready or not query:
                return {"busy":self.busy or not self.ready,"results":[]}
            self._verify()
            no_redirect(self.path.parent)
            no_redirect(self.path)
            with closing(index.connect(self.path)) as db:
                db.execute("PRAGMA query_only=ON")
                rows = index.search(db,query)
            if self.panel_thread:
                # The thread hosting a reusable panel often quotes queries used
                # to find earlier work. Keep it accessible after the other hits.
                rows.sort(key=lambda row: hashlib.sha256(row["id"].encode()).hexdigest()
                          == self.panel_thread)
            self._verify()
            self.recent = {r["id"]:(now+900,self.owner) for r in rows}
            return {"results":rows,"busy":self.busy}

    def close(self):
        self.stop.set()
        worker = self.thread
        if worker:
            worker.join(timeout=6)

