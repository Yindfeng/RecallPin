"""Short opt-in entrypoint smoke check. Never log messages or tool inputs."""
from pathlib import Path
import time

EVENTS = frozenset(("initialized", "ui-capability", "tool-list", "entry", "view-read",
                    "view-started", "search-complete", "open-dispatched"))
DURATION = 24 * 3600


class Probe:
    def __init__(self, root: Path):
        self.folder = root / "entry-test"
        self.start = self.folder / "enabled"
        self.reported = set()

    def active(self):
        try:
            return 0 <= time.time() - self.start.stat().st_mtime < DURATION
        except OSError:
            return False

    def mark(self, event):
        if event not in EVENTS or event in self.reported or not self.active():
            return
        try:
            # Fixed, empty flags only. Keep at most one per stage.
            path = self.folder / event
            if not path.is_symlink():
                path.touch()
                self.reported.add(event)
        except OSError:
            pass

    def observe(self, request, reply):
        if not reply or not isinstance(reply.get("result"), dict):
            return
        result = reply["result"]
        if result.get("isError"):
            return
        method, params = request.get("method"), request.get("params", {})
        if method == "initialize":
            self.mark("initialized")
            caps = params.get("capabilities") or {}
            for key in ("extensions", "experimental"):
                ui = (caps.get(key) or {}).get("io.modelcontextprotocol/ui") or {}
                if "text/html;profile=mcp-app" in (ui.get("mimeTypes") or ()):
                    self.mark("ui-capability")
        elif method == "tools/list":
            self.mark("tool-list")
        elif method == "resources/read":
            self.mark("view-read")
        elif method == "tools/call":
            tool = params.get("name")
            if tool == "recallpin":
                self.mark("entry")
            elif tool == "recallpin_search":
                if not params.get("arguments", {}).get("q"):
                    self.mark("view-started")
                elif not result.get("_meta", {}).get("recallpin/result", {}).get("busy",True):
                    self.mark("search-complete")
            elif tool == "recallpin_open":
                self.mark("open-dispatched")


def opt_in():
    try:
        from engine import data_path
        from runtime import no_redirect
        root = data_path()
        no_redirect(root)
        probe = Probe(root)
        no_redirect(probe.folder)
        no_redirect(probe.start)
        if probe.active():
            return probe
    except Exception:
        pass
    return None

