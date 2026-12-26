"""Temporary SQLite databases and a synthetic source. Never reads Codex history."""
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from uuid import UUID


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins" / "recallpin"))
try:
    import index
    from clean import clean
finally:
    sys.path.pop(0)


def row(key, *messages, project="青岩", date="2024-02-09", archived=False):
    return dict(id=str(UUID(int=key)), title="整理商品信息", project=project,
                date=date, archived=archived, version="1", messages=messages)


class Source:
    def __init__(self, *rows):
        self.rows = list(rows)
        self.reads = []

    def catalog(self):
        return iter(self.rows)

    def messages(self, item):
        self.reads.append(item["id"])
        return iter(item["messages"])


class SearchTests(unittest.TestCase):
    def setUp(self):
        base = ROOT / ".lab"
        base.mkdir(exist_ok=True)
        folder = tempfile.TemporaryDirectory(dir=base, prefix="test-index-")
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "索引 测试" / "search.sqlite3"
        self.db = index.prepare(self.path)
        self.addCleanup(self.db.close)

    def ids(self, q):
        return [r["id"] for r in index.search(self.db, q)]

    def test_two_character_terms_across_turns(self):
        target = row(1, "茶叶分类。", "网页排版。")
        unrelated = row(2, "茶铺", "叶片", "网页排版。")
        index.refresh(self.db, Source(target, unrelated))
        self.assertEqual(self.ids("茶叶"), [target["id"]])
        self.assertEqual(self.ids("茶叶 网页"), [target["id"]])
        result, = index.search(self.db, "茶叶网页")
        self.assertEqual(result["id"], target["id"])
        self.assertCountEqual(result["highlights"], ["茶叶", "网页"])
        self.assertIn("茶叶", result["snippet"])
        self.assertIn("网页", result["snippet"])

    def test_english_case_partial_typo_and_bilingual(self):
        target = row(1, "Roasting instructions", "调整焙火时长。")
        other = row(2, "Roasting instructions", "修改字号。")
        index.refresh(self.db, Source(target, other))
        self.assertCountEqual(self.ids("oAST"), [target["id"], other["id"]])
        for query in ("焙火ROASTING", "焙火 Ｒｏａｓｔｉｎｇ", "roastnig 焙火", "焙火 roastng"):
            with self.subTest(query=query):
                self.assertEqual(self.ids(query), [target["id"]])
        self.assertEqual(self.ids("焙火 camping"), [])

    def test_repeated_questions_same_title_distinct_ids(self):
        a = row(1, "滤杯规格", "滤杯规格", "再次确认滤杯规格")
        b = row(2, "滤杯规格", project="白石", archived=True)
        source = Source(a, a.copy(), b)
        self.assertEqual(index.refresh(self.db, source), (2, 0))
        self.assertCountEqual(source.reads, [a["id"], b["id"]])
        for query in ("商品信息", "滤杯"):
            self.assertCountEqual(self.ids(query), [a["id"], b["id"]])
        archived, = index.search(self.db, "白石")
        self.assertIs(archived["archived"], True)
        self.assertEqual(archived["id"], b["id"])
        self.assertEqual(set(archived), {"id", "title", "project", "date",
                                        "archived", "highlights", "snippet"})

    def test_project_and_date_formats(self):
        a = row(1, "草稿")
        b = row(2, "草稿", date="2024-02-10")
        c = row(3, "草稿", project="东山")
        index.refresh(self.db, Source(a, b, c))
        for date in ("2024-02-09", "2024年2月9日", "2024/2/9", "2024.2.9"):
            with self.subTest(date=date):
                self.assertEqual(self.ids(f"青岩 {date}"), [a["id"]])
        self.assertCountEqual(self.ids("青岩 2024年2月"), [a["id"], b["id"]])
        self.assertEqual(self.ids("青岩 2024-03"), [])
        self.assertEqual(self.ids("   "), [])
        self.assertEqual(self.ids('() * " ;'), [])

    def test_update_delete_add_and_archive_without_reindexing_unchanged_rows(self):
        a, b = row(1, "红豆"), row(2, "绿豆")
        source = Source(a, b)
        index.refresh(self.db, source)
        source.reads.clear()
        self.assertEqual(index.refresh(self.db, source), (0, 0))
        a.update(archived=True, title="春季菜单", project="山北")
        self.assertEqual(index.refresh(self.db, source), (1, 0))
        self.assertFalse(source.reads)
        self.assertTrue(index.search(self.db, "山北 红豆 菜单")[0]["archived"])
        self.assertEqual(self.ids("商品"), [b["id"]])
        b.update(version="2", messages=["桂花"])
        self.assertEqual(index.refresh(self.db, source), (1, 0))
        self.assertEqual(source.reads, [b["id"]])
        self.assertEqual(self.ids("绿豆"), [])
        self.assertEqual(self.ids("桂花"), [b["id"]])
        c = row(3, "莲子")
        source.rows = [b, c]
        self.assertEqual(index.refresh(self.db, source), (1, 1))
        self.assertEqual(source.reads, [b["id"], c["id"]])
        self.assertEqual(self.ids("红豆"), [])
        self.assertEqual(self.ids("莲子"), [c["id"]])
        with closing(index.prepare(self.path)) as reopened:
            self.assertEqual(index.refresh(reopened, source), (0, 0))
            self.assertEqual(index.search(reopened, "菜单"), [])

    def test_failed_catalog_does_not_purge_index(self):
        source = Source(row(1, "雨水"), row(2, "谷雨"))
        index.refresh(self.db, source)

        def interrupted():
            yield source.rows[0]
            raise OSError("simulated catalog failure")

        source.catalog = interrupted
        with self.assertRaises(OSError):
            index.refresh(self.db, source)
        self.assertEqual(self.ids("谷雨"), [source.rows[1]["id"]])

    def test_corrupt_or_outdated_database_can_be_rebuilt(self):
        source = Source(row(1, "月桂"))
        self.db.close()
        self.path.write_bytes(b"not a SQLite database" * 32)
        with closing(index.prepare(self.path)) as db:
            self.assertEqual(index.refresh(db, source), (1, 0))
            self.assertEqual(index.search(db, "月桂")[0]["id"], source.rows[0]["id"])
            db.execute("PRAGMA user_version=9999")
        with closing(index.prepare(self.path)) as db:
            self.assertEqual(index.search(db, "月桂"), [])
            self.assertEqual(index.refresh(db, source), (1, 0))

    def test_missing_fts_table_or_wrong_rowid(self):
        source = Source(row(1, "月桂"))
        index.refresh(self.db, source)
        self.db.close()
        for fault in ("missing table", "same count but mismatched rowid"):
            with self.subTest(fault=fault):
                with closing(index.prepare(self.path)) as db:
                    if fault == "missing table":
                        db.execute("DROP TABLE hits")
                    else:
                        db.execute("UPDATE docs SET rowid = rowid + 10")
                    db.commit()
                with closing(index.prepare(self.path)) as db:
                    index.refresh(db, source)
                    result, = index.search(db, "月桂")
                    self.assertEqual(result["id"], source.rows[0]["id"])

    def test_redaction_precedes_storage_and_search(self):
        a = row(1, "可见正文\npassword=FakePasswordOnly",
                "<tool_output>隐藏输出</tool_output><reasoning>内部推理</reasoning>",
                "<attachment name='example'>附件文本</attachment>",
                "<system>系统内容</system><developer>指令内容</developer>",
                "-----BEGIN PRIVATE KEY-----\nDummyCharacters\n-----END PRIVATE KEY-----",
                "密钥为示例凭据", "data:image/png;base64,QUJDREVGRw==",
                project="北山 sk-fakeexample1234")
        a["title"] = "可见标题 Authorization: Bearer DummyAuthorization"
        index.refresh(self.db, Source(a))
        self.assertEqual(self.ids("可见正文 可见标题 北山"), [a["id"]])
        stored = " ".join(self.db.execute("SELECT title,project,body FROM docs").fetchone())
        for hidden in ("FakePasswordOnly", "隐藏输出", "内部推理", "附件文本", "系统内容",
                       "指令内容", "DummyCharacters", "示例凭据", "QUJDREVGRw",
                       "fakeexample1234", "DummyAuthorization"):
            with self.subTest(hidden=hidden):
                self.assertNotIn(hidden, stored)
                self.assertEqual(self.ids(hidden), [])

    def test_redact_credentials_touching_chinese_text(self):
        for sample, secret in (("我的token=sampleonly", "sampleonly"),
                               ("EXAMPLE_API_KEY=DummyValue","DummyValue"),
                               ("测试sk-DEMO12345678用于示例", "DEMO12345678"),
                               ("示例ghp_TESTTOKEN1234结束", "TESTTOKEN1234")):
            with self.subTest(sample=sample):
                self.assertNotIn(secret, clean(sample))


if __name__ == "__main__":
    unittest.main()
