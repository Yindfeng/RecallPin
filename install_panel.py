"""Opt-in Windows Startup shortcut for the reusable Codex browser panel."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

PLUGIN = Path(__file__).resolve().parent / "plugins/recallpin"
sys.path.insert(0,str(PLUGIN))
from engine import data_dir, data_path
from runtime import HIDDEN, SYSTEM32, no_redirect

FILES = ("panel.py","panel.html","desktop_peer.py","engine.py","index.py","clean.py",
         "restart_check.py","diagnostic.py",
         "runtime.py","history.py","resident.py")
SHORTCUT = r"""
$ErrorActionPreference = 'Stop'
$startup = [Environment]::GetFolderPath('Startup')
if (-not $startup) { throw 'Startup folder unavailable' }
$item = Join-Path $startup 'RecallPin.lnk'
$wsh = New-Object -ComObject WScript.Shell
$lnk = $wsh.CreateShortcut($item)
$arguments = '-B -E -s "' + $env:RP_HELPER + '"'
$exists = Test-Path -LiteralPath $item
if ($exists -and ($lnk.Arguments -ne $arguments -or $lnk.Description -ne 'RecallPin local Codex panel')) {
    throw 'Unrecognized shortcut. Nothing changed.'
}
if ($env:RP_ACTION -eq 'remove') {
    if ($exists) { Remove-Item -LiteralPath $item }
} elseif ($env:RP_ACTION -eq 'install') {
    $lnk.TargetPath = $env:RP_PYTHON
    $lnk.Arguments = $arguments
    $lnk.WorkingDirectory = Split-Path -LiteralPath $env:RP_HELPER
    $lnk.Description = 'RecallPin local Codex panel'
    $lnk.Save()
    $saved = $wsh.CreateShortcut($item)
    if ($saved.TargetPath -ne $env:RP_PYTHON -or $saved.Arguments -ne $arguments) {throw 'Shortcut check failed'}
}
if (Test-Path -LiteralPath $item) { 'enabled' } else { 'disabled' }
"""


def shortcut(folder, action):
    env = dict(os.environ, RP_ACTION=action, RP_HELPER=str(folder/"panel-runtime/resident.py"),
               RP_PYTHON=str(Path(sys.executable).with_name("pythonw.exe")))
    run = subprocess.run([SYSTEM32/"WindowsPowerShell/v1.0/powershell.exe",
                          "-NoProfile","-NonInteractive","-Command",SHORTCUT],
                         env=env,creationflags=HIDDEN,capture_output=True,timeout=20)
    if run.returncode:
        raise RuntimeError("Could not validate the current user's RecallPin shortcut.")
    return run.stdout.strip()==b"enabled"


def stop(folder):
    signal = folder/"panel.stop"
    status = folder/"panel.state"
    no_redirect(signal)
    no_redirect(status)
    signal.touch()
    for _ in range(100):
        if not status.exists():
            return
        time.sleep(.1)
    # A crash can leave a stale status file. Never terminate a process by PID.
    raise RuntimeError("Panel did not acknowledge stop. Check panel.state before trying again.")


def disable():
    folder = data_path()
    no_redirect(folder)
    if not folder.exists():
        return
    code = folder/"panel-runtime"
    no_redirect(code)
    if not code.exists():
        return
    shortcut(folder,"remove")
    stop(folder)
    for filename in FILES:
        (code/filename).unlink(missing_ok=True)
    for name in ("panel.stop","panel.json"):
        (folder/name).unlink(missing_ok=True)
    if not any(code.iterdir()):
        code.rmdir()
    print("RecallPin Startup disabled. Index and conversation history preserved.")


def enable(*, here=False):
    if os.name!="nt" or sys.version_info<(3,14):
        raise RuntimeError("Windows and Python 3.14+ required.")
    python = Path(sys.executable).with_name("pythonw.exe")
    if not python.exists():
        raise RuntimeError("pythonw.exe was not found.")
    folder = data_dir()
    code = folder/"panel-runtime"
    no_redirect(code)
    if code.exists() and not (code/"resident.py").is_file():
        raise RuntimeError("Unexpected existing runtime directory")
    shortcut(folder,"status")
    stop(folder)
    code.mkdir(exist_ok=True)
    for name in FILES:
        no_redirect(PLUGIN/name)
        no_redirect(code/name)
        shutil.copyfile(PLUGIN/name,code/name)
    if here:
        # Explicitly bound by the installer to the conversation that hosts
        # the panel. Keep only a local digest, never the ID or conversation.
        from resident import output, settings
        config = folder/"panel.json"
        values = settings(config)
        thread = str(uuid.UUID(os.environ["CODEX_THREAD_ID"]))
        values["panel_thread"] = hashlib.sha256(thread.encode()).hexdigest()
        output(config,values)
    (folder/"panel.stop").unlink(missing_ok=True)
    proc = subprocess.Popen([python,"-B","-E","-s",code/"resident.py"],cwd=code,
                            creationflags=HIDDEN, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    for _ in range(100):
        time.sleep(.1)
        if proc.poll() is not None:
            break
        if (folder/"panel.state").exists():
            state = json.loads((folder/"panel.state").read_text(encoding="ascii"))
            if state["pid"]==proc.pid:
                if not shortcut(folder,"install"):
                    stop(folder)
                    raise RuntimeError("Shortcut not registered")
                print("RecallPin Startup enabled for this Windows user.")
                print("http://127.0.0.1:%d/" % state["port"])
                return
    raise RuntimeError("Local listener could not start. Check port availability and directory permissions.")


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action",choices=("enable","disable","status"))
    parser.add_argument("--here",action="store_true",help="Deprioritize the hosting Codex conversation")
    args = parser.parse_args()
    if args.action=="enable":
        enable(here=args.here)
    elif args.action=="disable":
        disable()
    else:
        root=data_path()
        print("enabled" if shortcut(root,"status") else "disabled")
        if (root/"panel.state").exists():
            info=json.loads((root/"panel.state").read_text(encoding="ascii"))
            print("http://127.0.0.1:%d/" % info["port"])

