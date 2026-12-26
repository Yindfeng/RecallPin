"""One optional, bounded post-restart check. No navigation or scheduled task."""
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
from contextlib import closing

from diagnostic import Probe
from desktop_peer import desktop_session
from runtime import no_redirect


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


class Check:
    def __init__(self, folder):
        self.root = Path(folder)
        self.probe = Probe(self.root)
        self.pending = self.probe.folder/"restart-request.json"
        self.report = self.probe.folder/"restart-result.json"
        self.summary = self.probe.folder/"重启验证.md"
        self.last = None
        self.started = False
        self.before = 0

    def arm(self, thread):
        if not self.probe.active() or not desktop_session():
            raise RuntimeError("Requires a running Windows Codex instance and an armed local probe")
        self.before = time.time_ns()//100 + 116444736000000000
        no_redirect(self.pending)
        no_redirect(self.report)
        self.report.unlink(missing_ok=True)
        self.pending.write_text(json.dumps({"after":self.before,"expect":digest(thread)}),encoding="ascii")
        self._summary(None)

    def _summary(self, result):
        rows = ["# RecallPin · Windows 客户端重启验证", ""]
        if result is None:
            rows.append("等待下次正常退出并重开客户端。不会自动退出或重启 Codex。")
        else:
            rows.append("已观察到新的客户端进程。下列检查仅使用本机的索引、授权状态和插件事件。")
            rows += ["", "| 验证项 | 结果 |", "| --- | --- |"]
            for name,label in (("server_read","重新读取当前账号索引"),("target_match","同一查询命中原会话"),
                               ("authorized","原会话仍在当前账号授权范围内")):
                rows.append(f"| {label} | {'通过' if result.get(name) else '未通过'} |")
            for event,label in (("ui-capability","客户端声明界面支持"),("entry","原生入口被调用"),
                                ("view-started","搜索框完成握手"),("search-complete","原生面板完成一次非空查询")):
                flag = self.probe.folder / event
                seen = (flag.is_file() and
                        flag.stat().st_mtime_ns//100 + 116444736000000000 >= result["session"])
                rows.append(f"| {label} | {'已观察到' if seen else '尚未观察到'} |")
        rows += ["", "首次点击侧栏的 RecallPin 并搜索后，原生面板事件通常会在 10 秒内更新。"
                 "检查仅在开启后的 24 小时内运行。此报告不记录搜索结果、正文或账号。", ""]
        content = "\n".join(rows)
        if content != self.last:
            tmp = self.summary.with_suffix(".tmp")
            no_redirect(tmp)
            no_redirect(self.summary)
            tmp.write_text(content, encoding="utf-8")
            tmp.replace(self.summary)
            self.last = content

    def observe(self, session):
        if not session or not self.probe.active():
            return
        try:
            if self.report.is_file():
                self._summary(json.loads(self.report.read_text(encoding="ascii")))
                return
            if self.started:
                return
            no_redirect(self.pending)
            data = json.loads(self.pending.read_text(encoding="ascii"))
            if session <= data["after"] or self.report.exists():
                return
            self.started = True
            threading.Thread(target=self._verify,args=(session,data["expect"]),daemon=True).start()
        except (OSError,ValueError,KeyError,TypeError):
            return

    def _verify(self,session,expected):
        result = dict(new_desktop=True, session=session,server_read=False, target_match=False, authorized=False)
        # Wait for the desktop to finish initializing and do one read-only lookup.
        for delay in (8,20):
            time.sleep(delay)
            if not self.probe.active() or not self.pending.is_file() or desktop_session()!=session:
                self.started = False
                return
            try:
                from history import History
                import index
                with tempfile.TemporaryDirectory(dir=self.root,ignore_cleanup_errors=True) as tmp:
                    with History(Path(tmp)) as history:
                        path = self.root/history.account()/"recallpin.sqlite3"
                        no_redirect(path.parent)
                        no_redirect(path)
                        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
                            db.row_factory = sqlite3.Row
                            db.execute("PRAGMA temp_store=MEMORY")
                            matches = index.search(db,"茶叶网页")
                        result["server_read"] = True
                        target = next((r for r in matches if digest(r["id"])==expected),None)
                        result["target_match"] = bool(target)
                        result["authorized"] = bool(target and history.allowed(target["id"]))
                        if result["authorized"]:
                            break
            except Exception:
                continue
        if not self.probe.active() or not self.pending.is_file():
            return
        try:
            with self.report.open("x",encoding="ascii") as f:
                json.dump(result,f)
            self._summary(result)
            self.pending.unlink(missing_ok=True)
        except OSError:
            pass

