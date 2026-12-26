"""Per-user panel helper. No hooks, tray icon, chat automation or app control."""
import json
import os
from pathlib import Path
import re
import secrets
import time

from desktop_peer import is_codex_peer, desktop_session
from engine import Engine, data_dir
from panel import LocalPanel
from runtime import no_redirect
from restart_check import Check

BASE = Path(__file__).resolve().parent


def settings(path):
    no_redirect(path)
    if not path.exists():
        return {"port":0,"token":secrets.token_urlsafe(32)}
    conf = json.loads(path.read_text(encoding="ascii"))
    if (type(conf.get("port")) != int or not (conf["port"]==0 or 1024 <= conf["port"] < 65536) or
            not re.fullmatch("[A-Za-z0-9_-]{43}",conf.get("token",""))):
        raise ValueError
    return conf


def output(path, state):
    tmp = path.with_suffix(".writing")
    no_redirect(path)
    no_redirect(tmp)
    tmp.write_text(json.dumps(state),encoding="ascii")
    os.replace(tmp,path)


def run():
    # The installer places these files inside the private D: cache. The
    # shortcut loads only this copy, never loose files in a shared project.
    folder = BASE.parent
    if BASE.name != "panel-runtime" or folder != data_dir():
        raise ValueError
    stop = folder/"panel.stop"
    status = folder/"panel.state"
    config = folder/"panel.json"
    config_data = settings(config)
    def make_engine():
        return Engine(idle=35, panel_thread=config_data.get("panel_thread"))
    engine = make_engine()
    check_restart = Check(folder)
    using = False
    try:
        with LocalPanel(engine,guard=is_codex_peer,port=config_data["port"],
                        token=config_data["token"]) as server:
            if not config_data["port"]:
                config_data["port"] = server.server_port
                output(config,config_data)
            session = desktop_session()
            check_restart.observe(session)
            output(status,{"pid":os.getpid(),"port":server.server_port,"desktop":session})
            using = True
            check = time.monotonic()+10
            while not stop.exists():
                server.handle_request()
                if time.monotonic()<check:
                    continue
                check = time.monotonic()+10
                current = desktop_session()
                check_restart.observe(current)
                if current != session:
                    if session:
                        engine.close()
                        engine = server.engine = make_engine()
                    session = current
                    output(status,{"pid":os.getpid(),"port":server.server_port,"desktop":session})
                # No periodic history sync. The port is reserved between app
                # sessions and only authenticated desktop peers can use it.
    finally:
        engine.close()
        if using:
            status.unlink(missing_ok=True)


if __name__=="__main__":
    run()

