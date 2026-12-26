"""Build from a fixed allowlist. Never traverse private data, logs, or local settings."""
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parent
PLUGIN = ROOT / "plugins/recallpin"
VERSION = json.loads((PLUGIN/".codex-plugin/plugin.json").read_text(encoding="utf-8"))["version"]
FILES = [
    "README.md", "manage.py", "Install.cmd", "Uninstall.cmd", "Open-Panel.cmd", "package.py",
    "install_panel.py","Enable-Panel.cmd","Disable-Panel.cmd",
    ".gitignore", ".agents/plugins/marketplace.json",
    "docs/usage.md", "docs/verification.md", "docs/light.jpg", "docs/dark.jpg",
    "tests/test_engine.py", "tests/test_history.py", "tests/test_index.py", "tests/test_mcp.py",
    "tests/probe_desktop.py", "tests/verify_restart.py", "tests/test_panel.py", "tests/test_install.py",
]
FILES += ["plugins/recallpin/"+name for name in [
    ".codex-plugin/plugin.json", ".mcp.json", "clean.py", "demo.py", "engine.py",
    "history.py", "index.py", "main.py", "mcp.py", "panel.html", "panel.py", "runtime.py", "diagnostic.py",
    "resident.py","desktop_peer.py","restart_check.py",
]]


def build():
    out = ROOT/"dist"/f"RecallPin-{VERSION}-Windows.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(out,"w",ZIP_DEFLATED,compresslevel=9) as z:
        for name in FILES:
            path = ROOT/name
            if path.resolve() != path or not path.is_file():
                raise ValueError(name)
            if name=="README.md":
                # The offline ZIP includes installation and privacy text, never remote CTAs or video.
                raw = path.read_text(encoding="utf-8")
                guide = raw[raw.index("## Find a conversation"):] if "## Find a conversation" in raw else raw
                if not guide.startswith("# RecallPin"):
                    guide = "# RecallPin\n\nLocal conversation search for Windows Codex.\n\n" + guide
                z.writestr("RecallPin/README.md", guide)
            else:
                z.write(path,"RecallPin/"+name)
    with ZipFile(out) as z:
        assert z.testzip() is None
        assert len(set(z.namelist())) == len(FILES)
    digest = hashlib.sha256(out.read_bytes()).hexdigest()
    out.with_suffix(".sha256").write_text(f"{digest}  {out.name}\n",encoding="ascii")
    print(out.name, len(FILES), out.stat().st_size, digest)


if __name__=="__main__":
    build()

