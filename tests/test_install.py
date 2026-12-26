"""Isolated installer checks. No real CLI, user environment, ACLs or cache writes."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import MagicMock, call, patch

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(ROOT), *sys.path]):
    import manage
    import engine
    import install_panel


class InstallTest(unittest.TestCase):
    def setUp(self):
        self.out, self.err = StringIO(), StringIO()
        self.enterContext(redirect_stdout(self.out))
        self.platform = self.enterContext(patch.object(manage, "sys", platform="win32",
                                                        version_info=(3, 14), stderr=self.err))
        self.enterContext(patch.object(sqlite3, "sqlite_version_info", (3, 43)))
        self.db = self.enterContext(patch.object(sqlite3, "connect"))
        self.run = self.enterContext(patch.object(manage, "run", side_effect=self.cli))
        self.disable = self.enterContext(patch.object(install_panel, "disable"))
        self.folder = MagicMock()
        self.folder.exists.return_value = True
        self.path = self.enterContext(patch.object(engine, "data_path", return_value=self.folder))
        self.enterContext(patch.object(manage, "no_redirect"))
        self.secure = self.enterContext(patch.object(manage, "protect"))
        self.temp = self.enterContext(patch.object(manage.tempfile, "TemporaryDirectory"))
        self.temp.return_value.__enter__.return_value = "synthetic-probe"
        self.file = self.enterContext(patch.object(manage.tempfile, "NamedTemporaryFile"))
        self.sources = []
        manifest = ROOT / "plugins/recallpin/.codex-plugin/plugin.json"
        self.plugin = dict(pluginId=manage.PLUGIN, installed=True, enabled=True,
                           version=json.loads(manifest.read_text(encoding="utf-8"))["version"])

    def cli(self, *args):
        if args == ("marketplace", "list"):
            return {"marketplaces": self.sources}
        if args == ("list", "--marketplace", manage.MARKET):
            return {"installed": [self.plugin]}
        return {}

    def register(self, path=ROOT):
        self.sources.append(dict(name=manage.MARKET, root=str(path)))

    def test_first_install_and_reinstall(self):
        self.folder.exists.return_value = False
        manage.manage("install")
        self.run.assert_has_calls([call("marketplace", "add", str(ROOT)), call("add", manage.PLUGIN)])
        self.assertIs(self.temp.call_args.kwargs["dir"], self.folder.parent)
        self.secure.assert_called_once_with(Path("synthetic-probe"))
        self.file.return_value.__enter__.return_value.flush.assert_called_once()
        self.register()
        self.run.reset_mock()
        self.folder.exists.return_value = True
        manage.manage("install")
        self.assertIs(self.temp.call_args.kwargs["dir"], self.folder)
        self.assertEqual(self.run.call_args_list, [call("marketplace", "list"),
                                                  call("list", "--marketplace", manage.MARKET)])
        self.assertEqual(self.out.getvalue().count("插件 → 已安装 → RecallPin → 固定到侧栏"), 2)
        self.assertEqual(self.out.getvalue().count("无需运行 CMD"), 2)
        self.disable.assert_not_called()

    def test_missing_drive_or_failed_writes_never_register(self):
        for target, failure in ((self.path, RuntimeError("private path")),
                                (self.path, ValueError("private path")),
                                (self.secure, PermissionError("private path")),
                                (self.file, OSError("private path"))):
            with self.subTest(reason=type(failure).__name__):
                target.side_effect = failure
                self.run.reset_mock()
                with self.assertRaisesRegex(RuntimeError, "RECALLPIN_DATA_HOME") as exc:
                    manage.manage("install")
                self.assertNotIn("private path", str(exc.exception))
                self.run.assert_called_once_with("marketplace", "list")
                self.assertEqual(self.out.getvalue(), "")
                target.side_effect = None

    def test_dependencies_before_cli(self):
        self.platform.version_info = (3, 13)
        with self.assertRaisesRegex(RuntimeError, "Python 3.14"):
            manage.manage("install")
        self.platform.version_info = (3, 14)
        with patch.object(sqlite3, "sqlite_version_info", (3, 42)):
            with self.assertRaisesRegex(RuntimeError, "SQLite 3.43"):
                manage.manage("install")
        self.db.return_value.execute.side_effect = sqlite3.OperationalError("FTS unavailable")
        with self.assertRaisesRegex(RuntimeError, "FTS5"):
            manage.manage("install")
        self.db.return_value.close.assert_called_once()
        self.path.assert_not_called()
        self.run.assert_not_called()

    def test_uninstall_missing_drive_skips_panel_only(self):
        self.register()
        self.path.side_effect = RuntimeError("missing private folder")
        manage.manage("uninstall")
        self.disable.assert_not_called()
        self.run.assert_has_calls([call("remove", manage.PLUGIN),
                                   call("marketplace", "remove", manage.MARKET)])
        self.assertIn("Disable-Panel.cmd", self.err.getvalue())
        self.assertNotIn("private folder", self.err.getvalue())

    def test_foreign_marketplace_and_unrecognized_shortcut(self):
        self.register(ROOT.parent)
        with self.assertRaisesRegex(RuntimeError, "different copy"):
            manage.manage("uninstall")
        self.disable.assert_not_called()
        self.run.assert_called_once_with("marketplace", "list")
        self.sources.clear()
        self.register()
        self.run.reset_mock()
        self.disable.side_effect = RuntimeError("unrecognized shortcut")
        with self.assertRaisesRegex(RuntimeError, "unrecognized shortcut"):
            manage.manage("uninstall")
        self.run.assert_called_once_with("marketplace", "list")


if __name__ == "__main__":
    unittest.main()
