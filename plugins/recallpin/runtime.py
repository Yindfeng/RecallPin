"""Locate the installed CLI and keep RecallPin's own cache on a private local volume."""
import ctypes
import functools
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

SYSTEM32 = Path(os.getenv("SystemRoot", "C:/Windows")) / "System32"
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@functools.lru_cache
def cli():
    if os.name != "nt":
        return shutil.which("codex")
    path = os.getenv("CODEX_APP_RUNTIME_CLI_PATH")
    if path and Path(path).is_absolute() and Path(path).is_file():
        return path
    # The desktop app adds its CLI to its own environment, but a terminal
    # opened outside the app often doesn't inherit that PATH.
    search_path = os.pathsep.join(p for p in os.get_exec_path() if Path(p).is_absolute())
    if path := shutil.which("codex.exe",path=search_path):
        return path
    script = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
              "(Get-AppxPackage -Name OpenAI.Codex | Select-Object -First 1).InstallLocation")
    result = subprocess.run([SYSTEM32/"WindowsPowerShell/v1.0/powershell.exe",
                             "-NoProfile","-NonInteractive","-Command",script],
                            capture_output=True,timeout=10,creationflags=HIDDEN)
    folder = Path(result.stdout.decode("utf-8-sig").strip())
    exe = folder / "app/resources/codex.exe"
    return str(exe) if folder.is_absolute() and exe.is_file() else None


def local_volume(path):
    path = Path(path)
    if os.name == "nt":
        # Reject UNC and mapped network drives before touching them.
        if not re.fullmatch("[a-zA-Z]:",path.drive) or not path.is_absolute():
            raise ValueError("需要本地磁盘")
        if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(path.anchor)) != 3:
            raise ValueError("需要本地固定磁盘")
    return path


def no_redirect(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("缓存目录不允许链接")


@functools.lru_cache
def protect(folder):
    """Limit the generated per-profile directory only, never its parent or Codex home."""
    no_redirect(folder)
    folder.mkdir(parents=True,exist_ok=True)
    if os.name != "nt":
        return
    who = subprocess.run([SYSTEM32/"whoami.exe","/user","/fo","csv","/nh"],
                         creationflags=HIDDEN, capture_output=True, check=True, timeout=5)
    sid = re.search(rb'S-1-[0-9-]+',who.stdout)
    if not sid:
        raise PermissionError
    subprocess.run([SYSTEM32/"icacls.exe",folder,"/inheritance:r","/grant:r",
                    "*"+sid[0].decode("ascii")+":(OI)(CI)F","*S-1-5-18:(OI)(CI)F"],
                   creationflags=HIDDEN,capture_output=True,check=True,timeout=8)

