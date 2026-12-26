"""Arm for 24h, inspect or remove the empty, local entrypoint test flags."""
import argparse
import sys
from datetime import datetime
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"plugins"/"recallpin"))
from diagnostic import Probe, EVENTS
from engine import data_dir
from runtime import no_redirect


def run(action):
    probe = Probe(data_dir())
    no_redirect(probe.folder)
    if action in ("arm","off"):
        probe.start.unlink(missing_ok=True)
        for name in ("restart-request.json","restart-result.json","重启验证.md"):
            (probe.folder/name).unlink(missing_ok=True)
        for stage in EVENTS:
            (probe.folder/stage).unlink(missing_ok=True)
    if action=="arm":
        probe.folder.mkdir(exist_ok=True)
        probe.start.touch()
    print("armed" if probe.active() else "off")
    if probe.folder.exists():
        result = probe.folder/"restart-result.json"
        if result.exists():
            print(result.read_text(encoding="ascii"))
        elif (probe.folder/"restart-request.json").exists():
            print("Awaiting a new desktop session" if probe.active() else "Desktop check expired")
        for event in sorted(EVENTS):
            p = probe.folder/event
            if p.is_file():
                print(event,datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=["arm","status","off"])
    run(p.parse_args().action)

