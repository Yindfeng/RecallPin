"""Optional built-in browser transport. No public listener, URL queries or access log."""
import hmac
import json
import secrets
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BRIDGE = """<script>
(() => {
  const token = location.hash.slice(1);
  window.recallpin = async (method, params) => {
    const res = await fetch('/'+method, {
      method: 'POST', body: JSON.stringify(params), cache:'no-store',
      credentials: 'omit', redirect: 'error', referrerPolicy: 'no-referrer',
      headers: {'Content-Type':'application/json', 'X-RecallPin':token}
    });
    if (!res.ok) throw new Error();
    return await res.json();
  };
})();
</script>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def _reply(self,status,body=b"",mime="application/json",nonce=""):
        self.send_response(status)
        self.send_header("Content-Type",mime+"; charset=utf-8")
        self.send_header("Content-Length",str(len(body)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Cross-Origin-Resource-Policy","same-origin")
        self.send_header("Content-Security-Policy",
             f"default-src 'none'; script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; "
             "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/" or self.headers.get("Host") != self.server.host:
            return self._reply(404)
        if self.server.guard is not None:
            if (self.headers.get("Sec-Fetch-Dest") != "document" or
                    self.headers.get("Sec-Fetch-Mode") != "navigate" or
                    not self.server.guard(self.connection)):
                return self._reply(403,"请在 Codex 内置浏览器中打开 RecallPin。".encode(),"text/plain")
        nonce = secrets.token_hex(16)
        html = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
        # Only the validated local app receives the per-installation nonce.
        # The permanent URL and browser history never contain it.
        bridge = BRIDGE
        if self.server.guard is not None:
            bridge = bridge.replace("location.hash.slice(1)",json.dumps(self.server.token))
        html = html.replace("<!-- BRIDGE -->",bridge)
        if self.server.theme:
            html = html.replace('<html lang="zh-CN">',f'<html lang="zh-CN" data-theme="{self.server.theme}">')
        for tag in ("script","style"):
            html = html.replace("<"+tag+">",f'<{tag} nonce="{nonce}">')
        self._reply(200,html.encode(),"text/html",nonce)

    def do_POST(self):
        if (self.path not in ("/search","/open") or self.headers.get("Host") != self.server.host
                or self.headers.get("Origin") != "http://"+self.server.host
                or self.headers.get("Content-Type") != "application/json"
                or not hmac.compare_digest(self.headers.get("X-RecallPin","").encode(), self.server.token.encode())
                or "Transfer-Encoding" in self.headers
                or (self.server.guard is not None and not self.server.guard(self.connection))):
            return self._reply(403)
        try:
            length = int(self.headers["Content-Length"])
            if not 0 < length <= 2048:
                return self._reply(413)
            params = json.loads(self.rfile.read(length))
            if not isinstance(params,dict) or set(params) != ({"q"} if self.path=="/search" else {"id"}):
                return self._reply(400)
            self.server.last = time.monotonic()
            result = self.server.engine.call(self.path[1:],params)
            data = json.dumps(result,ensure_ascii=False).encode()
        except (TypeError,ValueError,KeyError,RecursionError):
            return self._reply(400)
        except Exception:
            return self._reply(503)
        self._reply(200,data)


class LocalPanel(ThreadingHTTPServer):
    allow_reuse_address = False
    def __init__(self,engine,theme=None,*,guard=None,port=0,token=None):
        if guard is None and (port or token is not None):
            raise ValueError("Persistent addresses require a peer guard")
        self.guard = guard
        self.engine = engine
        self.theme = theme if engine.demo and theme in ("dark","light") else None
        self.token = token or secrets.token_urlsafe(32)
        self.last = time.monotonic()
        super().__init__(("127.0.0.1",port), Handler)
        self.host = f"127.0.0.1:{self.server_port}"
        self.url = f"http://{self.host}/" + ("" if guard else "#"+self.token)
        self.timeout = 1

    def server_bind(self):
        if hasattr(socket,"SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)

        super().server_bind()

    def get_request(self):
        conn,addr = super().get_request()
        conn.settimeout(4)
        return conn,addr

    def handle_error(self, request, client_address):
        pass

    def run(self):
        # Idle listener expires even if the terminal is left open.
        while time.monotonic()-self.last < 900:
            self.handle_request()


