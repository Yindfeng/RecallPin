"""RecallPin's local MCP adapter. Only the embedded app receives search results."""

import json
import sys
import uuid
from pathlib import Path
from urllib.parse import quote

VERSION = "0.2.2"
URI = "ui://recallpin/search-v3.html"
MIME = "text/html;profile=mcp-app"
PANEL = Path(__file__).with_name("panel.html")
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
RESOURCE = {"name": "RecallPin", "uri": URI, "mimeType": MIME}
ENTRIES = [{"type": "thread"}, {"type": "global"}]


def _icon(theme, ink):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
           f'fill="none" stroke="{ink}" stroke-width="1.9" stroke-linecap="round" '
           'stroke-linejoin="round"><circle cx="10" cy="10" r="7.5"/>'
           '<path d="m15.5 15.5 5 5M7.6 3.1v9l2.5-1.8 2.5 1.8v-9"/></svg>')
    return {"src":"data:image/svg+xml,"+quote(svg,safe=""),"mimeType":"image/svg+xml",
            "sizes":["any"],"theme":theme}


ICONS = [_icon("light", "#27272a"), _icon("dark", "#f4f4f5")]


def _tool(name, title, properties, *, entry=False, opens=False):
    meta = {"ui": {"visibility": ["app"]}}
    if entry:
        meta["ui"]["resourceUri"] = URI
        # Support both the OpenAI extension and the MCP Apps entrypoint draft.
        meta["ui"]["entrypoints"] = ENTRIES
        meta["openai/ui"] = {"entrypoints": ENTRIES}
    return {
        "name": name, "title": title, "description": title,
        **({"icons": ICONS} if entry else {}),
        "inputSchema": {"type": "object", "properties": properties,
                        "required": list(properties), "additionalProperties": False},
        "annotations": {"readOnlyHint": not opens, "destructiveHint": False,
                        "idempotentHint": not opens, "openWorldHint": False},
        "_meta": meta,
    }


TOOLS = [
    _tool("recallpin", "RecallPin", {}, entry=True),
    _tool("recallpin_search", "搜索本地对话", {"q": {"type": "string", "maxLength": 256}}),
    _tool("recallpin_open", "在 Codex 中打开原对话",
          {"id": {"type": "string", "format": "uuid"}}, opens=True),
]

# No browser storage, network requests, sampling, messages or model context.
# Bind to the actual parent and pin its origin during the UI handshake. A
# sandbox may have an opaque ("null") origin, which requires targetOrigin "*".
BRIDGE = r"""<script>
(() => {
  "use strict";
  const host = window.parent;
  const protocolVersion = "2026-01-26";
  const pending = new Map();
  let origin = null, connected = false;
  const failure = () => new Error("RecallPin 暂时无法连接");
  const send = message => host.postMessage(
    {jsonrpc: "2.0", ...message}, origin && origin !== "null" ? origin : "*"
  );
  function request(method, params) {
    return new Promise((resolve, reject) => {
      if (host === window || pending.size >= 32) return reject(failure());
      const id = Array.from(crypto.getRandomValues(new Uint32Array(4))).join("-");
      const timer = setTimeout(() => {
        pending.delete(id);
        reject(failure());
      }, method === "ui/initialize" ? 10000 : 60000);
      pending.set(id, {resolve, reject, timer});
      try { send({id, method, params}); }
      catch {
        pending.delete(id);
        clearTimeout(timer);
        reject(failure());
      }
    });
  }
  function theme(context) {
    const value = context?.theme;
    const root = document.documentElement;
    if (value === "dark" || value === "light") {
      root.dataset.theme = value;
      root.style.colorScheme = value;
    }
    const colors = context?.styles?.variables;
    if (!colors) return;
    for (const key of ["--color-background-primary", "--color-text-primary",
                       "--color-text-secondary", "--color-border-secondary"]) {
      const color = colors[key];
      if (typeof color === "string" && CSS.supports("color", color)) {
        root.style.setProperty(key, color);
      } else root.style.removeProperty(key);
    }
  }
  window.addEventListener("message", event => {
    if (host === window || event.source !== host ||
        (origin !== null && origin !== event.origin)) return;
    const msg = event.data;
    if (!msg || msg.jsonrpc !== "2.0") return;
    if (msg.method) {
      if (!connected) return;
      if (msg.method === "ui/notifications/host-context-changed") theme(msg.params);
      if (msg.method === "ui/resource-teardown" && msg.id != null) {
        connected = false;
        for (const p of pending.values()) {
          clearTimeout(p.timer);
          p.reject(failure());
        }
        pending.clear();
        send({id: msg.id, result: {}});
      }
      return;
    }
    const p = pending.get(msg.id);
    if (!p) return;
    pending.delete(msg.id);
    clearTimeout(p.timer);
    if (msg.error || !msg.result || msg.result.isError) return p.reject(failure());
    if (origin === null) origin = event.origin;
    p.resolve(msg.result);
  });
  const ready = request("ui/initialize", {
    protocolVersion,
    appInfo: {name: "recallpin", version: "0.2.2"},
    appCapabilities: {availableDisplayModes: ["inline", "fullscreen"]}
  }).then(info => {
    if (info.protocolVersion !== protocolVersion || !info.hostInfo?.name ||
        !info.hostCapabilities?.serverTools) return false;
    theme(info.hostContext);
    send({method: "ui/notifications/initialized", params: {}});
    connected = true;
    return true;
  }).catch(() => false);
  window.recallpin = async (method, params) => {
    if ((method !== "search" && method !== "open") || !(await ready) || !connected)
      throw failure();
    const response = await request("tools/call", {
      name: "recallpin_" + method, arguments: params
    });
    const payload = response._meta?.["recallpin/result"];
    if (!payload || typeof payload !== "object") throw failure();
    return payload;
  };
})();
</script>"""


def _resource():
    template = PANEL.read_text(encoding="utf-8")
    if template.count("<!-- BRIDGE -->") != 1:
        raise RuntimeError("Missing RecallPin bridge")
    return {
        **RESOURCE, "text": template.replace("<!-- BRIDGE -->", BRIDGE),
        "_meta": {"ui": {"prefersBorder": False, "csp": {
            "connectDomains": [], "resourceDomains": [], "frameDomains": [],
        }}},
    }


def _call(engine, params):
    name = params.get("name")
    args = params.get("arguments", {})
    if not isinstance(args, dict):
        raise ValueError
    if name == "recallpin" and not args:
        return {"content": []}
    if name == "recallpin_search" and args.keys() == {"q"}:
        if not isinstance(args["q"], str) or len(args["q"]) > 256:
            raise ValueError
        method = "search"
    elif name == "recallpin_open" and args.keys() == {"id"}:
        if not isinstance(args["id"], str) or str(uuid.UUID(args["id"])) != args["id"].lower():
            raise ValueError
        method = "open"
    else:
        raise ValueError
    try:
        payload = engine.call(method, args)
        return {"content": [], "_meta": {"recallpin/result": payload}}
    except Exception:
        # Never forward exceptions containing local paths, SQL or user text.
        return {"content": [], "isError": True}


def _error(rid, code, message):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": message}}


def _reply(engine, req):
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0":
        return _error(None, -32600, "Invalid request")
    if "id" not in req:  # Notifications must never invoke the engine.
        return None
    rid = req["id"]
    method = req.get("method")
    if type(rid) not in (str, int) or not isinstance(method, str):
        return _error(None, -32600, "Invalid request")
    params = req.get("params", {})
    if not isinstance(params, dict):
        return _error(rid, -32602, "Invalid params")
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {
            "protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
            "serverInfo": {"name": "recallpin", "title": "RecallPin", "icons": ICONS, "version": VERSION},
            "capabilities": {"tools": {}, "resources": {}},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "resources/list":
        result = {"resources": [RESOURCE]}
    elif method == "resources/templates/list":
        result = {"resourceTemplates": []}
    elif method == "resources/read":
        if params.get("uri") != URI:
            return _error(rid, -32002, "Resource not found")
        result = {"contents": [_resource()]}
    elif method == "tools/call":
        try:
            result = _call(engine, params)
        except ValueError:
            return _error(rid, -32602, "Invalid tool or arguments")
    else:
        return _error(rid, -32601, "Method not found")
    return {"jsonrpc": "2.0", "id": rid, "result": result}


def serve(engine, probe=None):
    """Process newline-delimited JSON-RPC on stdio until the client disconnects."""
    for line in sys.stdin.buffer:
        try:
            request = json.loads(line)
        except (ValueError, RecursionError):
            reply = _error(None, -32700, "Parse error")
        else:
            try:
                reply = _reply(engine, request)
                if probe is not None:
                    try:
                        probe.observe(request,reply)
                    except Exception:
                        pass  # An optional installation check must never impair search.
            except Exception:
                reply = _error(request.get("id") if isinstance(request, dict) else None,
                               -32603, "Internal error")
        if reply is None:
            continue
        try:
            data = json.dumps(reply, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError, RecursionError):
            data = json.dumps(_error(reply["id"], -32603, "Internal error"))
        try:
            sys.stdout.buffer.write(data.encode("ascii") + b"\n")
            sys.stdout.buffer.flush()
        except BrokenPipeError:
            break
