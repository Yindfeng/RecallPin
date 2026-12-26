"""Offline lifecycle tests. No desktop restart, startup writes or real conversations."""
import hashlib
import http.client
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"plugins/recallpin"))
from demo import Demo
from engine import Engine
from panel import LocalPanel
from desktop_peer import is_codex_peer
from resident import settings, output
from restart_check import Check


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory(dir=ROOT/"tests")
        self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)

    def test_holding_thread_is_last_but_searchable(self):
        account=Demo(None)
        tid=account.rows[1]["id"]
        e=Engine(self.root,Demo,demo=True,panel_thread=hashlib.sha256(tid.encode()).hexdigest())
        self.addCleanup(e.close)
        for _ in range(100):
            result=e.call("search",{"q":"茶叶网页"})
            if not result["busy"]:
                break
            time.sleep(.02)
        self.assertFalse(result["busy"])
        self.assertEqual(len(result["results"]),5)
        self.assertEqual(result["results"][-1]["id"],tid)
        self.assertEqual(e.call("search",{"q":"移动端商品详情"})["results"][0]["id"],tid)

    def test_stable_address_is_private(self):
        engine=Engine(self.root,Demo,demo=True)
        self.addCleanup(engine.close)
        with self.assertRaises(ValueError):
            LocalPanel(engine,token="not-allowed")
        with LocalPanel(engine, guard=lambda conn:False) as s:
            self.assertNotIn(s.token,s.url)
            self.assertNotIn("#",s.url)
            th=threading.Thread(target=s.serve_forever,daemon=True)
            th.start()
            def call(method="GET",path="/",body=None,**extra):
                conn=http.client.HTTPConnection("127.0.0.1",s.server_port,timeout=3)
                try:
                    conn.request(method,path,body,headers=extra)
                    resp=conn.getresponse()
                    return resp.status,resp.read()
                finally:
                    conn.close()
            try:
                hdr={"Sec-Fetch-Dest":"document","Sec-Fetch-Mode":"navigate"}
                post={"Content-Type":"application/json","X-RecallPin":s.token,"Origin":"http://"+s.host}
                self.assertEqual(call(**hdr)[0],403)
                self.assertEqual(call("POST","/search",'{"q":"X"}',**post)[0],403)
                s.guard=lambda conn:True
                self.assertEqual(call()[0],403)
                self.assertEqual(call(**{**hdr,"Sec-Fetch-Dest":"iframe"})[0],403)
                status,html=call(**hdr)
                self.assertEqual(status,200)
                self.assertIn(s.token.encode(),html)
                self.assertEqual(call("POST","/search",'{"q":"X"}',**post)[0],200)
                self.assertEqual(call("POST","/search",'{"q":"X"}',**{**post,"Origin":"http://elsewhere.invalid"})[0],403)
            finally:
                s.shutdown()
                th.join(2)

    def test_non_codex_process_is_denied(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1",0))
            listener.listen(1)
            with socket.create_connection(listener.getsockname()) as sender:
                receiver,_ = listener.accept()
                with receiver:
                    self.assertFalse(is_codex_peer(receiver))

    def test_settings_keep_address_and_reject_invalid_port(self):
        path=self.root/"panel.json"
        cfg=settings(path)
        cfg["port"]=12345
        output(path,cfg)
        self.assertEqual(settings(path),cfg)
        cfg["port"]=70000
        output(path,cfg)
        with self.assertRaises(ValueError):
            settings(path)

    def test_restart_check_requires_a_later_session(self):
        check=Check(self.root)
        check.probe.folder.mkdir()
        check.probe.start.touch()
        with patch("restart_check.desktop_session",return_value=100):
            check.arm("sample-thread")
        self.assertNotIn('sample-thread',check.pending.read_text())
        self.assertFalse(check.report.exists())
        with patch("restart_check.threading.Thread") as thread:
            check.observe(0)
            check.observe(check.before)
            thread.assert_not_called()
            check.observe(check.before+1)
            check.observe(check.before+2)
            thread.return_value.start.assert_called_once()
        self.assertFalse(check.report.exists())


if __name__=="__main__":
    unittest.main()

