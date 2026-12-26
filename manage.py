"""Install and remove a user-owned local marketplace through the official CLI."""
from contextlib import closing
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/"plugins/recallpin"))
from runtime import cli, HIDDEN, no_redirect, protect

MARKET = "recallpin-local"
PLUGIN = "recallpin@" + MARKET


def dependencies():
    if sys.platform != "win32" or sys.version_info < (3,14):
        raise RuntimeError("Use Windows and Python 3.14+ available as python on PATH.")
    requirement = "Python must include SQLite 3.43+ with FTS5."
    try:
        import sqlite3
    except ImportError:
        raise RuntimeError(requirement) from None
    if sqlite3.sqlite_version_info < (3,43):
        raise RuntimeError(requirement)
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE VIRTUAL TABLE test USING fts5(t,content='',contentless_delete=1)")
    except sqlite3.Error:
        raise RuntimeError(requirement) from None


def check_cache():
    from engine import data_path
    try:
        folder = data_path()
        no_redirect(folder)
        # Test a disposable subdirectory, never re-ACL an existing user's index.
        parent = folder if folder.exists() else folder.parent
        parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="preflight-", dir=parent) as probe:
            protect(Path(probe))
            with tempfile.NamedTemporaryFile(dir=probe) as f:
                f.write(b"ok")
                f.flush()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        raise RuntimeError(
            "Cannot create a private cache. Check D:\\RecallPinData or set "
            "RECALLPIN_DATA_HOME to a writable, non-synced local NTFS folder "
            "using an absolute path. Restart Codex after changing this setting."
        ) from None


def disable_optional_panel():
    from engine import data_path
    try:
        data_path()
    except (OSError, ValueError, RuntimeError):
        print("Warning: cache drive unavailable. Optional panel cleanup skipped. "
              "Restore the original drive and settings, then run Disable-Panel.cmd.",
              file=sys.stderr)
        return
    from install_panel import disable
    disable()  # Do not suppress shortcut or ownership validation failures.


def next_steps():
    try:
        print("在 Codex 选择 插件 → 已安装 → RecallPin → 固定到侧栏。以后点击 RecallPin 即可，无需运行 CMD。")
    except UnicodeEncodeError:
        print("In Codex, choose Plugins > Installed > RecallPin > Pin to sidebar. "
              "Use the sidebar for daily searches. No CMD needed.")


def run(*args):
    exe = cli()
    if not exe:
        raise RuntimeError("Codex CLI was not found. Open the Windows Codex app first.")
    p = subprocess.run([exe,"plugin",*args,"--json"],capture_output=True,timeout=40,
                       creationflags=HIDDEN,cwd=ROOT)
    if p.returncode:
        raise RuntimeError("Codex plugin command failed. Check marketplace settings and permissions.")
    return json.loads(p.stdout)


def manage(action):
    if action == "install":
        dependencies()
    sources = run("marketplace","list")["marketplaces"]
    existing = next((x for x in sources if x["name"]==MARKET),None)
    if existing and Path(str(existing["root"]).removeprefix("\\\\?\\")).resolve() != ROOT:
        raise RuntimeError("A different copy is registered. Use Uninstall.cmd in its original folder first.")
    if action == "uninstall":
        disable_optional_panel()
    if action == "install":
        check_cache()
        if not existing:
            run("marketplace","add",str(ROOT))
        else:
            # An active Windows stdio worker may hold its working directory.
            # Do not ask the CLI to detach a cache already at this version.
            manifest = ROOT / "plugins/recallpin/.codex-plugin/plugin.json"
            version = json.loads(manifest.read_text(encoding="utf-8"))["version"]
            current = run("list","--marketplace",MARKET)["installed"]
            if any(p["pluginId"]==PLUGIN and p.get("version")==version and
                   p.get("enabled") and p.get("installed") for p in current):
                print("RecallPin is already installed and enabled.")
                next_steps()
                return
        run("add",PLUGIN)
        state = run("list","--marketplace",MARKET)["installed"]
        if not any(p["pluginId"]==PLUGIN and p["installed"] and p["enabled"] for p in state):
            raise RuntimeError("The host has not enabled this plugin.")
        print("RecallPin installed.")
        next_steps()
    elif existing:
        state = run("list","--marketplace",MARKET)["installed"]
        if any(p["pluginId"]==PLUGIN for p in state):
            run("remove",PLUGIN)
        run("marketplace","remove",MARKET)
        print("RecallPin removed. Your threads and local index are unchanged.")
    else:
        print("No RecallPin marketplace registered.")


if __name__=="__main__":
    if len(sys.argv)!=2 or sys.argv[1] not in ("install","uninstall"):
        raise SystemExit("Usage: python -B manage.py install|uninstall")
    try:
        manage(sys.argv[1])
    except RuntimeError as exc:
        raise SystemExit(str(exc))
    except (OSError,ValueError,KeyError,ImportError,subprocess.SubprocessError):
        raise SystemExit("Check Codex CLI, Python, SQLite FTS5 and local plugin permissions.")

