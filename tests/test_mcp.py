"""Protocol tests with fake user data and a simulated MCP Apps host only."""

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


PLUGIN = Path(__file__).resolve().parents[1] / "plugins" / "recallpin"
spec = importlib.util.spec_from_file_location("recallpin_mcp", PLUGIN / "mcp.py")
mcp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mcp)


class FakeEngine:
    def __init__(self):
        self.calls = []

    def call(self, method, args):
        self.calls.append((method, args))
        if args.get("q") == "fail":
            raise RuntimeError("private error")
        if method == "open":
            return {"ok": True}
        return {"busy":False, "results": [{"title": "private result", "snippet": args["q"]}]}


def request(method, params=None, i=1):
    return {"jsonrpc": "2.0", "method": method, "id": i, "params": params or {}}


class MCPTest(unittest.TestCase):
    def setUp(self):
        self.engine = FakeEngine()

    def call(self, tool, args):
        return mcp._reply(self.engine, request("tools/call", {"name": tool, "arguments": args}))

    def test_local_diagnostic_is_opt_in_and_payload_free(self):
        spec = importlib.util.spec_from_file_location("test_probe", PLUGIN/"diagnostic.py")
        diagnostic = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(diagnostic)
        with tempfile.TemporaryDirectory(dir=PLUGIN.parents[1]/"tests") as folder:
            probe = diagnostic.Probe(Path(folder))
            probe.mark("initialized")
            self.assertFalse(probe.folder.exists())
            probe.folder.mkdir()
            probe.start.touch()
            probe.observe(request("initialize", {"capabilities":{"extensions":{
                "io.modelcontextprotocol/ui":{"mimeTypes":[mcp.MIME]}}}}), {"result":{}})
            probe.observe(request("tools/call",{"name":"recallpin_search",
                          "arguments":{"q":"private sample"}}),
                          self.call("recallpin_search",{"q":"private sample"}))
            probe.mark("private sample")
            self.assertEqual({p.name for p in probe.folder.iterdir()},
                             {"enabled","initialized","ui-capability","search-complete"})
            self.assertTrue(all(p.stat().st_size == 0 for p in probe.folder.iterdir()))

    def test_registration_and_resource(self):
        manifest = json.loads((PLUGIN / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["name"], "recallpin")
        self.assertEqual(manifest["interface"]["displayName"], "RecallPin")
        self.assertEqual(manifest["version"], mcp.VERSION)
        tools = mcp._reply(self.engine, request("tools/list"))["result"]["tools"]
        self.assertEqual([t["name"] for t in tools],
                         ["recallpin", "recallpin_search", "recallpin_open"])
        for tool in tools:
            self.assertEqual(tool["_meta"]["ui"]["visibility"], ["app"])
        meta = tools[0]["_meta"]
        self.assertEqual(tools[0]["title"], "RecallPin")
        self.assertEqual({icon["theme"] for icon in tools[0]["icons"]}, {"light","dark"})
        self.assertEqual(meta["ui"]["entrypoints"], meta["openai/ui"]["entrypoints"])
        self.assertEqual({p["type"] for p in meta["openai/ui"]["entrypoints"]},
                         {"thread", "global"})
        self.assertEqual(self.call("recallpin", {})["result"], {"content": []})
        read = request("resources/read", {"uri": meta["ui"]["resourceUri"]})
        resource, = mcp._reply(self.engine, read)["result"]["contents"]
        self.assertEqual(resource["name"], "RecallPin")
        self.assertIn("<title>RecallPin</title>", resource["text"])
        self.assertIn('appInfo: {name: "recallpin", version: "' + mcp.VERSION + '"}', resource["text"])
        self.assertEqual(resource["mimeType"], "text/html;profile=mcp-app")
        self.assertNotIn("<!-- BRIDGE -->", resource["text"])
        self.assertIn(mcp.BRIDGE, resource["text"])
        for denied in ("ui/message", "ui/update-model-context", "fetch(", "localStorage"):
            self.assertNotIn(denied, resource["text"])
        read["params"]["uri"] = "file:///other"
        self.assertEqual(mcp._reply(self.engine, read)["error"]["code"], -32002)
        self.assertFalse(self.engine.calls)

    def test_private_tool_results_and_errors(self):
        q = "中文 test"
        response = self.call("recallpin_search", {"q": q})["result"]
        private = response.pop("_meta")["recallpin/result"]
        self.assertEqual(private["results"][0]["snippet"], q)
        self.assertEqual(response, {"content": []})
        self.assertIn("_meta", self.call("recallpin_search", {"q": ""})["result"])
        failure = self.call("recallpin_search", {"q": "fail"})["result"]
        self.assertEqual(failure, {"content": [], "isError": True})
        uid = "12345678-1234-4567-8123-123456789abc"
        self.call("recallpin_open", {"id": uid})
        self.assertEqual(self.engine.calls[-1], ("open", {"id": uid}))

    def test_invalid_inputs_are_never_forwarded(self):
        for tool, args in (
            ("recallpin_search", {"q": "a" * 257}),
            ("recallpin_search", {"q": 1}),
            ("recallpin_search", {"q": "text", "path": "x"}),
            ("recallpin_open", {"id": "codex://threads/new"}),
            ("recallpin_open", []), ("recallpin", {"q": "text"}), ("other", {}),
        ):
            self.assertEqual(self.call(tool, args)["error"]["code"], -32602)
        self.assertFalse(self.engine.calls)

    def test_real_stdio_framing(self):
        frames = [
            request("initialize", {"protocolVersion": "2025-11-25"}),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "method": "tools/call",
             "params": {"name": "recallpin_search", "arguments": {"q": "ignored"}}},
            request("tools/call", {"name": "recallpin_search", "arguments": {"q": "茶"}}, 2),
            request("ping", i="last"),
        ]
        wire = b"{bad\n" + b"".join((json.dumps(r, ensure_ascii=False) + "\n").encode()
                                      for r in frames)
        code = ("import mcp\nclass Test:\n"
                " def call(self, method, args): return {'test': args['q']}\n"
                "mcp.serve(Test())")
        run = subprocess.run([sys.executable, "-B", "-E", "-s", "-c", code], cwd=PLUGIN,
                             input=wire, capture_output=True, timeout=10, check=True)
        self.assertEqual(run.stderr, b"")
        err, init, data, ping = map(json.loads, run.stdout.splitlines())
        self.assertEqual(err["error"]["code"], -32700)
        self.assertEqual(init["result"]["protocolVersion"], "2025-11-25")
        self.assertEqual(init["result"]["serverInfo"]["name"], "recallpin")
        self.assertEqual(init["result"]["serverInfo"]["title"], "RecallPin")
        self.assertEqual(init["result"]["serverInfo"]["version"], mcp.VERSION)
        self.assertEqual(data["result"]["_meta"]["recallpin/result"], {"test": "茶"})
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": "last", "result": {}})

    @unittest.skipUnless(shutil.which("node"), "Node.js needed only for the mock browser test")
    def test_ui_bridge_in_mock_host(self):
        script = r"""
const assert = require("node:assert/strict");
const vm = require("node:vm");
const sent = [];
let receive;
const root = {dataset: {}, style: {}};
const parent = {postMessage: (data, origin) => sent.push({data, origin})};
const window = {parent, addEventListener: (name, fn) => { receive = fn; }};
const host = "https://host.example";
const deliver = (data, source = parent, origin = host) =>
  receive({data: {jsonrpc: "2.0", ...data}, source, origin});
const tick = () => new Promise(resolve => setImmediate(resolve));
vm.runInNewContext(require("node:fs").readFileSync(0, "utf8"), {
    window, document: {documentElement: root}, crypto: require("node:crypto").webcrypto,
    setTimeout, clearTimeout
});
(async () => {
  const {data: init} = sent.shift();
  assert.equal(init.method, "ui/initialize");
  const result = {hostInfo: {name:"mock", version:"1"}, protocolVersion: "2026-01-26",
                  hostContext: {theme:"dark"}, hostCapabilities: {serverTools:{}}};
  const reading = window.recallpin("search", {q:"fixture"});
  deliver({id:init.id, result}, {});
  await tick();
  assert.equal(sent.length, 0);
  deliver({id:init.id, result});
  await tick();
  assert.equal(root.dataset.theme, "dark");
  assert.equal(sent.shift().data.method, "ui/notifications/initialized");
  const {data: call, origin} = sent.shift();
  assert.equal(origin, host);
  assert.equal(call.method, "tools/call");
  assert.equal(call.params.name, "recallpin_search");
  assert.equal(call.params.arguments.q, "fixture");
  deliver({id:call.id, error:{}}, parent, "https://elsewhere.example");
  deliver({id:call.id, result:{content:[], _meta:{"recallpin/result":{busy:true}}}});
  assert.equal((await reading).busy, true);
  deliver({method:"ui/notifications/host-context-changed", params:{theme:"light"}});
  assert.equal(root.dataset.theme, "light");
  await assert.rejects(window.recallpin("irrelevant", {}));
  const opening = window.recallpin("open", {id:"fixture"});
  await tick();
  const second = sent.shift().data;
  assert.equal(second.params.name, "recallpin_open");
  deliver({id:second.id, result:{content:[], isError:true}});
  await assert.rejects(opening);
  deliver({method:"ui/resource-teardown", id:77});
  assert.equal(sent.shift().data.id, 77);
  await assert.rejects(window.recallpin("search", {q:""}));
  assert.equal(sent.length, 0);
})().catch(error => {console.error(error); process.exit(1);});
"""
        js = mcp.BRIDGE.removeprefix("<script>").removesuffix("</script>")
        run = subprocess.run(["node", "-e", script], input=js.encode(), capture_output=True,
                             timeout=10)
        self.assertEqual(run.returncode, 0, run.stderr.decode(errors="replace"))


if __name__ == "__main__":
    unittest.main()
