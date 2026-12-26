"""Run with python -B tests/verify_restart.py on D: in Windows.

One isolated CLI install, three fresh App Server processes, three installed
stdio demo processes. This does not launch or restart the desktop application.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "plugins/recallpin"))
from runtime import HIDDEN, cli, local_volume, no_redirect

MARKET = "recallpin-local"
PLUGIN = "recallpin@" + MARKET
CLIENT = {"name": "recallpin_restart_test", "version": "1.0.0"}
MIME = "text/html;profile=mcp-app"
UI = {"extensions": {"io.modelcontextprotocol/ui": {"mimeTypes": [MIME]}}}


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def isolated(base):
    home = base / "codex"
    home.mkdir()
    # Do not inherit credentials, the real Codex home or any running thread IDs.
    keys = {"SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "PATH", "PATHEXT", "COMSPEC",
            "PROCESSOR_ARCHITECTURE"}
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    for key in ("TEMP", "TMP", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA"):
        env[key] = str(base)
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        env[key] = "http://127.0.0.1:0"
    env.update(CODEX_HOME=str(home), RECALLPIN_DATA_HOME=str(base / "demo-data"))
    return home, env


@contextmanager
def rpc(command, cwd, env):
    """Real stdio. EOF and a clean child exit are part of each check."""
    p = subprocess.Popen(command, cwd=cwd, env=env, creationflags=HIDDEN,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL)
    deadline = threading.Timer(45, p.kill)
    deadline.daemon = True
    deadline.start()
    serial = 0

    def call(method, params=None, *, notify=False):
        nonlocal serial
        serial += 1
        msg = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notify:
            msg["id"] = serial
        p.stdin.write(json.dumps(msg).encode() + b"\n")
        p.stdin.flush()
        if notify:
            return
        while True:
            line = p.stdout.readline(4 * 1024 * 1024)
            check(line.endswith(b"\n"), f"{method} truncated or timed out")
            reply = json.loads(line)
            if reply.get("id") != serial:
                continue
            check("result" in reply and not reply["result"].get("isError"), f"{method} failed")
            return reply["result"]

    try:
        yield call, p.pid
        p.stdin.close()
        check(p.wait(timeout=10) == 0, "Unclean stdio shutdown")
    finally:
        deadline.cancel()
        if p.poll() is None:
            p.kill()
            p.wait(timeout=5)
        p.stdout.close()
        p.stdin.close()


def inspect_tools(tools):
    tools = {t["name"]: t for t in tools}
    check(set(tools) == {"recallpin", "recallpin_open", "recallpin_search"}, "Tools mismatch")
    for tool in tools.values():
        check(tool["_meta"]["ui"]["visibility"] == ["app"], "Tool exposed outside app")
    app = tools["recallpin"]
    check(app.get("title") == "RecallPin" and not app["inputSchema"].get("required"),
          "Sidebar title changed or opening requires arguments")
    meta = app["_meta"]
    for key in ("openai/ui", "ui"):
        kinds = sorted(e["type"] for e in meta[key]["entrypoints"])
        check(kinds == ["global", "thread"], f"{key} entrypoint mismatch")
    uri = meta["ui"]["resourceUri"]
    check(uri.startswith("ui://"), "Expected an MCP App URI")
    return uri


def inspect_resource(response, uri):
    item, = response["contents"]
    check(item["uri"] == uri and item["mimeType"] == MIME, "Unexpected resource")
    html = item["text"]
    check(re.search(r'<input\b[^>]*\bid="query"', html) and "ui/initialize" in html
          and "<!-- BRIDGE -->" not in html, "Missing search box or MCP bridge")
    return html


def app_server(exe, base, home, env):
    command = [exe, "app-server", "--stdio", "--log-dir", str(base / "logs"),
               "--disable", "system_proxy_fallback", "--disable", "respect_system_proxy",
               "--disable", "apps", "--disable", "remote_plugin",
               "-c", "analytics.enabled=false", "-c", "check_for_update_on_startup=false"]
    with rpc(command, base, env) as (call, pid):
        init = call("initialize", {"clientInfo": CLIENT, "capabilities": {
            **UI, "experimentalApi": True, "explicitGatewayOauth": True}})
        check(Path(init["codexHome"]).resolve() == home, "Wrong Codex home")
        call("initialized", notify=True)
        page = call("mcpServerStatus/list", {"detail": "full"})
        server, = [s for s in page["data"] if s.get("pluginId") == PLUGIN]
        check(not server.get("toolsError") and not server.get("httpUrl"), "Not local stdio")
        uri = inspect_tools(server["tools"].values())
        response = call("mcpServer/resource/read", {"server": server["name"], "uri": uri})
        html = inspect_resource(response, uri)
    return pid, uri, html


def demo(installed, version, env, expected_uri, expected_html):
    command = [sys.executable, "-B", "-E", "-s", "./main.py", "--demo"]
    with rpc(command, installed, env) as (call, pid):
        init = call("initialize", {"clientInfo": CLIENT, "capabilities": UI,
                                  "protocolVersion": "2025-11-25"})
        check(init["serverInfo"]["version"] == version, "Wrong installed version")
        call("notifications/initialized", notify=True)
        uri = inspect_tools(call("tools/list")["tools"])
        check(uri == expected_uri, "App Server and demo resource URIs differ")
        html = inspect_resource(call("resources/read", {"uri": uri}), uri)
        check(html == expected_html, "App Server and demo HTML differ")
        entry = call("tools/call", {"name": "recallpin", "arguments": {}})
        check(entry["content"] == [], "Unexpected entrypoint output")
        until = time.monotonic() + 12
        while True:
            reply = call("tools/call", {"name": "recallpin_search", "arguments": {"q": "茶叶网页"}})
            check(reply["content"] == [] and "structuredContent" not in reply,
                  "Results leaked outside app-only metadata")
            result = reply["_meta"]["recallpin/result"]
            if not result["busy"]:
                break
            check(time.monotonic() < until, "Demo indexing timed out")
            time.sleep(.05)
        rows = result["results"]
        ids = [uuid.UUID(row["id"]).int for row in rows]
        check(sorted(ids) == [1, 2, 3, 4, 5], "Wrong demo matches or duplicate IDs")
        check(any(r["archived"] for r in rows), "Missing archived example")
    return pid, len(rows)


def verify(base, exe):
    home, env = isolated(base)

    def plugin(*args):
        result = subprocess.run([exe, "plugin", *args, "--json"], env=env, cwd=base,
                                creationflags=HIDDEN, capture_output=True, timeout=40)
        check(result.returncode == 0, f"CLI plugin {args[0]} failed")
        return json.loads(result.stdout)

    def installed():
        return [p for p in plugin("list", "--marketplace", MARKET)["installed"]
                if p["pluginId"] == PLUGIN and p["installed"]]

    def registered():
        return any(m["name"] == MARKET for m in plugin("marketplace", "list")["marketplaces"])

    check(not registered(), "Test marketplace already exists")
    reg = plugin("marketplace", "add", str(ROOT))
    check(reg["marketplaceName"] == MARKET and not reg["alreadyAdded"], "Registration failed")
    try:
        added = plugin("add", PLUGIN)
        folder = Path(added["installedPath"].removeprefix("\\\\?\\")).resolve()
        check(folder.is_relative_to(home) and (folder / "main.py").is_file(),
              "Install is not inside the isolated Codex home")
        state, = installed()
        check(state["enabled"] and state["version"] == added["version"], "Plugin not enabled")
        original = None
        for n in range(1, 4):
            active, = installed()
            check(active["enabled"] and active["version"] == state["version"],
                  "Plugin registration changed between launches")
            app_pid, uri, html = app_server(exe, base, home, env)
            if original is None:
                original = (uri, html)
            check((uri, html) == original, "Search UI changed across launches")
            demo_pid, matches = demo(folder, added["version"], env, uri, html)
            print(json.dumps(dict(round=n, version=added["version"], app_server_pid=app_pid,
                                  demo_pid=demo_pid, entrypoints=["global", "thread"], uri=uri,
                                  search_box=True, demo_matches=matches, clean_exit=True)), flush=True)
    finally:
        if installed():
            plugin("remove", PLUGIN)
        check(not installed(), "Plugin removal failed")
        plugin("marketplace", "remove", MARKET)
        check(not registered(), "Marketplace removal failed")


if __name__ == "__main__":
    check(os.name == "nt" and ROOT.drive.upper() == "D:", "Run on a local Windows D: drive")
    exe = cli()
    check(exe, "Codex CLI unavailable")
    lab = local_volume(ROOT / ".lab")
    no_redirect(lab)
    lab.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="restart-", dir=lab) as scratch:
        verify(Path(scratch), exe)
    check(not Path(scratch).exists(), "Temporary directory remains")
    print("PASS: 3 App Server launches, 3 synthetic MCP searches, CLI uninstall and cleanup.")
