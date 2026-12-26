"""All data and the native opener are test doubles. The HTTP listener is real."""
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.request import Request, ProxyHandler, build_opener
from urllib.error import HTTPError

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"plugins/recallpin"))
from engine import Engine
from demo import Demo
from panel import LocalPanel


class EngineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=ROOT/"tests")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.e = Engine(self.root,Demo,idle=2)
        self.addCleanup(self.e.close)

    def result(self,q="茶叶网页"):
        stop = time.monotonic()+5
        while time.monotonic()<stop:
            result = self.e.call("search",{"q":q})
            if not result["busy"]:
                return result["results"][0]
            time.sleep(.02)
        self.fail("Index timeout")

    @patch("os.startfile",create=True)
    def test_only_recent_authorized_uuid(self,open_uri):
        row = self.result()
        self.assertTrue(row["archived"])
        with self.assertRaises(ValueError):
            self.e.call("open",{"id":"file:///D:/invalid"})
        with self.assertRaises(PermissionError):
            self.e.call("open",{"id":"00000000-0000-0000-0000-00000000f001"})
        with patch.object(self.e.source,"allowed",return_value=False):
            with self.assertRaises(PermissionError):
                self.e.call("open",{"id":row["id"]})
        open_uri.assert_not_called()
        self.e.call("open",{"id":row["id"]})
        open_uri.assert_called_once_with("codex://threads/"+row["id"])

    @patch("os.startfile",create=True)
    def test_account_switch_blocks_search_and_open(self,open_uri):
        row = self.result()
        with patch.object(self.e.source,"account",return_value="f"*64):
            with self.assertRaises(PermissionError):
                self.e.call("search",{"q":"茶叶"})
            with self.assertRaises(PermissionError):
                self.e.call("open",{"id":row["id"]})
        open_uri.assert_not_called()

    @patch("os.startfile",create=True)
    def test_idle_shutdown_restart_and_demo(self,open_uri):
        self.e.idle = .2
        self.e.demo = True
        row = self.result()
        self.e.thread.join(2)
        self.assertIsNone(self.e.source)
        self.assertTrue(self.e.call("open",{"id":row["id"]})["demo"])
        self.assertEqual(self.result()["id"],row["id"])
        open_uri.assert_not_called()

    def test_panel_rejects_foreign_origin_host_and_wrong_nonce(self):
        self.e.demo = True
        self.result()
        with LocalPanel(self.e) as panel:
            thread = threading.Thread(target=panel.serve_forever,daemon=True)
            thread.start()
            try:
                browser = build_opener(ProxyHandler({}))
                url = "http://"+panel.host
                with browser.open(url+"/") as r:
                    self.assertIn("frame-ancestors 'none'",r.headers["Content-Security-Policy"])
                    self.assertEqual("no-store",r.headers["Cache-Control"])
                    self.assertNotIn(panel.token.encode(),r.read())
                headers = {"X-RecallPin":panel.token,"Content-Type":"application/json","Origin":url}
                body = json.dumps({"q":"茶叶"}).encode()
                for override in ({"X-RecallPin":"x"},{"Origin":"https://example.invalid"},{"Host":"example.invalid"}):
                    req = Request(url+"/search",data=body,headers={**headers,**override})
                    with self.assertRaises(HTTPError) as ex:
                        browser.open(req)
                    self.assertEqual(403,ex.exception.code)
                    ex.exception.close()
                with browser.open(Request(url+"/search",data=body,headers=headers)) as resp:
                    self.assertEqual(6,len(json.load(resp)["results"]))
            finally:
                panel.shutdown()
                thread.join(2)


if __name__ == "__main__":
    unittest.main()


