"""Synthetic history store and in-memory App Server. Never opens the user's profile."""
import datetime as dt
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins" / "recallpin"))
from history import AccountChanged, History, HistoryError, _visible, zstd


class FakeHistory(History):
    def __init__(self, root):
        super().__init__(root / "work")
        self.home = root / "profile"
        self.home.mkdir()
        self.auth = self.home / "auth.json"
        self.auth.write_bytes(b"not valid JSON; reader must only stat this")
        self._stamp = self._auth_stamp()
        self.roots = [root / "moved" / name for name in ("sessions", "archived_sessions")]
        for folder in self.roots:
            folder.mkdir(parents=True)
        self.auth_method = "chatgpt"
        self.threads = [[], []]
        self.calls = []
        self.items = []

    def add(self, *, archived=False, scoped=True, user="u", account="w", compressed=False,
            legacy=False, location=None):
        tid = str(uuid.uuid4())
        path = (location or self.roots[archived]) / f"rollout-{tid}.jsonl"
        row = dict(id=tid, path=str(path), source="vscode", projectId="p1", cwd=str(self.home),
                   name="同名", preview="must not appear", historyMode="legacy" if legacy else "paginated",
                   createdAt=int(dt.datetime(2026, 12, 12, 13).timestamp()), updatedAt=10)
        if os.name == "nt":
            row["path"] = "\\\\?\\" + row["path"]
        self.threads[archived].append(row)
        meta = dict(id=tid, creator_user_id=user, creator_account_id=account)
        if scoped:
            meta["account_scoped"] = True
        header = (json.dumps(dict(type="session_meta", payload=meta)) + "\n").encode()
        if compressed:
            Path(str(path) + ".zst").write_bytes(zstd.compress(header))
        else:
            path.write_bytes(header)
        return row

    def _call(self, method, params):
        self.calls.append((method, params))
        if method == "getAuthStatus":
            return {"authMethod": self.auth_method}
        if method == "thread/list":
            data = self.threads[params["archived"]]
            if "includedThreadIds" in params:
                data = [t for t in data if t["id"] in params["includedThreadIds"]]
        elif method == "project/list":
            data = [{"id": "p1", "name": "茶园"}]
        elif method == "thread/items/list":
            data = [{"item": i} for i in self.items]
        elif method == "thread/turns/list":
            data = [{"items": self.items}]
        else:
            raise AssertionError(f"Unexpected RPC {method}")
        # Force multiple pages even for small examples.
        i = int(params.get("cursor", 0))
        return dict(data=data[i:i+1], nextCursor=str(i+1) if i+1 < len(data) else None)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent)
        self.addCleanup(temp.cleanup)
        self.h = FakeHistory(Path(temp.name).resolve())

    def test_migration_archive_same_title_and_metadata(self):
        h = self.h
        first = h.add()
        second = h.add(archived=True)
        h.threads[False].append(first)
        rows = h.catalog()
        self.assertEqual([first["id"], second["id"]], [r["id"] for r in rows])
        self.assertEqual([False, True], [r["archived"] for r in rows])
        for r in rows:
            self.assertEqual((r["title"], r["project"], r["date"]), ("同名", "茶园", "2026-12-12"))
            self.assertNotIn("path", r)
            self.assertTrue(h.allowed(r["id"]))
        self.assertEqual(rows, h.catalog())
        with Path(first["path"]).open("ab") as f:
            f.write(b"{}\n")
        self.assertNotEqual(h.catalog()[0]["version"], rows[0]["version"])
        h.threads[True].clear()
        self.assertFalse(h.allowed(second["id"]))
        self.assertFalse(h.allowed("../../escape"))
        self.assertEqual(1, len(h.catalog()))
        for method, params in h.calls:
            if method == "thread/list":
                self.assertTrue(params["currentAccountOnly"])
                self.assertTrue(params["useStateDbOnly"])
            elif method == "getAuthStatus":
                self.assertEqual(params, {"includeToken": False, "refreshToken": False})

    @unittest.skipUnless(zstd, "compressed Codex history requires Python 3.14+")
    def test_compressed_archive_and_corruption(self):
        h = self.h
        h.add(compressed=True)
        archived = h.add(compressed=True, archived=True)
        self.assertEqual(len(h.catalog()), 2)
        self.assertTrue(h.allowed(archived["id"]))
        Path(archived["path"] + ".zst").write_bytes(b"damaged")
        self.assertFalse(h.allowed(archived["id"]))
        self.assertEqual(len(h.catalog()), 1)
        self.assertEqual(h.skipped, 1)

    def test_scope_and_legacy_headers(self):
        h = self.h
        old = h.add(scoped=False, legacy=True)
        with self.assertRaises(AccountChanged):
            h.account()
        h.add()
        h.add(scoped=False, user=None)
        h.add(scoped=False, account=None)
        cross = h.add(scoped=False, user="different")
        h.add(scoped=False, account="different")
        h.add(location=h.home)
        h.add()["parentThreadId"] = old["id"]
        self.assertRegex(h.account(), r"^[a-f0-9]{64}$")
        self.assertEqual(len(h.catalog()), 2)
        self.assertFalse(h.allowed(cross["id"]))
        with self.assertRaises(HistoryError):
            list(h.messages({"id": cross["id"], "version": "forged"}))
        h.items = [{"type": "agentMessage", "text": "旧版回话"}]
        self.assertEqual(list(h.messages(h.catalog()[0])), ["旧版回话"])
        self.assertTrue(any(m == "thread/turns/list" and p["itemsView"] == "full"
                            for m, p in h.calls))

    def test_changed_login_logout_and_anchor_rotation(self):
        h = self.h
        first = h.add()
        second = h.add(archived=True)
        key = h.account()
        h.threads[False].remove(first)
        self.assertEqual(key, h.account())
        h.threads[True].remove(second)
        h.add(account="other")
        with self.assertRaises(AccountChanged):
            h.account()
        h.auth_method = "apiKey"
        self.assertFalse(h.allowed(second["id"]))
        with self.assertRaises(AccountChanged):
            h.catalog()
        h.auth_method = "chatgpt"
        h.add()
        h.auth.write_bytes(b"replaced")
        with self.assertRaises(AccountChanged):
            h.account()
        h.auth.unlink()
        self.assertFalse(h.allowed(first["id"]))

    def test_all_visible_messages_without_hidden_data(self):
        h = self.h
        h.add()
        h.items = [
            {"type": "userMessage", "content": [
                {"type": "localImage", "path": "file"},
                {"type": "text", "text": "<environment_context>hidden</environment_context>"},
                {"type": "text", "text": "茶叶"}]},
            {"type": "userMessage", "content": [{"type": "text", "text": "网页"}]},
            {"type": "agentMessage", "text": "回答", "memoryCitation": {"text": "hidden"}},
            {"type": "agentMessage", "text": "hidden", "moderation": {"moderated": True}},
            {"type": "agentMessage", "text": "hidden", "moderation": {"display": {"mode": "hide"}}},
        ]
        for kind in ("system", "tool", "commandExecution", "mcpToolCall", "reasoning", "image"):
            h.items.append({"type": kind, "text": "hidden"})
        self.assertEqual(list(h.messages(h.catalog()[0])), ["茶叶", "网页", "回答"])
        for method, params in h.calls:
            if method == "thread/items/list":
                self.assertTrue(params["deferImages"])
                self.assertTrue(all(params["deferOutput"].values()))
        for tag in ("system", "developer", "reasoning", "attachment", "tool_output"):
            self.assertEqual([], list(_visible({"type": "agentMessage", "text": f"<{tag}>hidden"})))

    def test_invalid_pagination_is_not_a_deletion(self):
        h = self.h
        h._call = lambda *_: dict(data=[], nextCursor="repeated")
        with self.assertRaises(HistoryError):
            list(h._pages("thread/list"))
        h._call = lambda *_: dict(data=[])
        with self.assertRaises(HistoryError):
            list(h._pages("thread/list"))


if __name__ == "__main__":
    unittest.main()
