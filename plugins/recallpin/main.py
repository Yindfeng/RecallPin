"""Run as a stdio MCP plugin, or serve the same UI to a Codex browser panel."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import sqlite3
import tempfile

from engine import Engine


def main():
    parser = argparse.ArgumentParser(description="RecallPin")
    parser.add_argument("--panel",action="store_true",help="Use Codex built-in browser")
    parser.add_argument("--demo",action="store_true",help="Use synthetic conversations only")
    parser.add_argument("--theme",choices=["light","dark"],help="Only for demo screenshots")
    args = parser.parse_args()
    if sqlite3.sqlite_version_info < (3,43,0):
        parser.error("SQLite 3.43+ with FTS5 is required")
    with ExitStack() as cleanup:
        if args.demo:
            from demo import Demo
            from engine import data_dir
            base = data_dir() / 'demo'
            base.mkdir(parents=True,exist_ok=True)
            temp = cleanup.enter_context(tempfile.TemporaryDirectory(dir=base))
            engine = Engine(root=Path(temp),source=Demo,demo=True)
        else:
            engine = Engine()
        cleanup.callback(engine.close)
        if args.panel:
            from panel import LocalPanel
            server = cleanup.enter_context(LocalPanel(engine,args.theme))
            print("RecallPin | Open this private link in Codex (Ctrl+T). Expires after 15 min idle.")
            print(server.url, flush=True)
            try:
                server.run()
            except KeyboardInterrupt:
                pass
        else:
            from mcp import serve
            from diagnostic import opt_in
            serve(engine, None if args.demo else opt_in())


if __name__ == "__main__":
    main()


