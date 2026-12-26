"""Windows-only loopback client and Store app identity checks.

The same browser network process can serve multiple origins. Keep the HTTP
Host, Origin, request token and framing checks in the handler as well.
"""
import ctypes as c
from ctypes import wintypes as w
from functools import lru_cache
import os
import socket
import struct


_FAMILY = "OpenAI.Codex_2p2nqsd0c76g0"
_IMAGE = "ChatGPT.exe"
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TOKEN_QUERY = 8
_TOKEN_USER = 1
_TH32CS_SNAPPROCESS = 2
_TCP_TABLE_OWNER_PID_CONNECTIONS = 4
_ESTABLISHED = 5
_INSUFFICIENT_BUFFER = 122
_ROW = struct.Struct("<6I")  # MIB_TCPROW_OWNER_PID


class _ProcessEntry(c.Structure):
    _fields_ = [
        ("size", w.DWORD), ("usage", w.DWORD), ("pid", w.DWORD),
        ("heap", c.c_size_t), ("module", w.DWORD), ("threads", w.DWORD),
        ("parent", w.DWORD), ("priority", w.LONG), ("flags", w.DWORD),
        ("name", w.WCHAR * 260),
    ]


def _bind(library, name, result, *arguments):
    fn = getattr(library, name)
    fn.restype = result
    fn.argtypes = arguments
    return fn


_available = False
if os.name == "nt":
    try:
        # Load the OS libraries from System32 only.
        _kernel = c.WinDLL("kernel32.dll", winmode=0x800)
        _security = c.WinDLL("advapi32.dll", winmode=0x800)
        _ip = c.WinDLL("iphlpapi.dll", winmode=0x800)
        _close = _bind(_kernel, "CloseHandle", w.BOOL, w.HANDLE)
        _self = _bind(_kernel, "GetCurrentProcess", w.HANDLE)
        _open = _bind(_kernel, "OpenProcess", w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
        _family = _bind(_kernel, "GetPackageFamilyName", w.LONG, w.HANDLE, w.LPDWORD, w.LPWSTR)
        _full = _bind(_kernel, "GetPackageFullName", w.LONG, w.HANDLE, w.LPDWORD, w.LPWSTR)
        _folder = _bind(_kernel, "GetPackagePathByFullName", w.LONG, w.LPCWSTR, w.LPDWORD, w.LPWSTR)
        _image = _bind(_kernel, "QueryFullProcessImageNameW", w.BOOL,
                       w.HANDLE, w.DWORD, w.LPWSTR, w.LPDWORD)
        _times = _bind(_kernel, "GetProcessTimes", w.BOOL, w.HANDLE, *([w.LPFILETIME] * 4))
        _snapshot = _bind(_kernel, "CreateToolhelp32Snapshot", w.HANDLE, w.DWORD, w.DWORD)
        _first = _bind(_kernel, "Process32FirstW", w.BOOL, w.HANDLE, c.POINTER(_ProcessEntry))
        _next = _bind(_kernel, "Process32NextW", w.BOOL, w.HANDLE, c.POINTER(_ProcessEntry))
        _token = _bind(_security, "OpenProcessToken", w.BOOL, w.HANDLE, w.DWORD, w.PHANDLE)
        _info = _bind(_security, "GetTokenInformation", w.BOOL,
                      w.HANDLE, c.c_int, w.LPVOID, w.DWORD, w.LPDWORD)
        _sid_length = _bind(_security, "GetLengthSid", w.DWORD, w.LPVOID)
        _tcp = _bind(_ip, "GetExtendedTcpTable", w.DWORD, w.LPVOID, w.LPDWORD,
                     w.BOOL, w.ULONG, c.c_int, w.ULONG)
        _available = True
    except (OSError, AttributeError):
        pass


def _sid(process):
    token = w.HANDLE()
    if not _token(process, _TOKEN_QUERY, c.byref(token)):
        return None
    try:
        # TOKEN_USER starts with a PSID. A Windows SID is at most 68 bytes.
        data = c.create_string_buffer(256)
        used = w.DWORD()
        if _info(token, _TOKEN_USER, data, len(data), c.byref(used)):
            ptr = c.c_void_p.from_buffer(data).value
            if ptr and 0 < (length := _sid_length(ptr)) <= 68:
                return c.string_at(ptr, length)
    finally:
        _close(token)


@lru_cache(maxsize=1)
def _own_sid():
    return _sid(_self())


def _package_value(fn, arg):
    n = w.DWORD(1024)
    buf = c.create_unicode_buffer(n.value)
    if fn(arg, c.byref(n), buf) == 0:
        return buf.value
    return None


def _trusted(process):
    if _package_value(_family, process) != _FAMILY:
        return False
    # A subprocess may inherit the package identity. Check the registered
    # package image too, including Chromium's separate network process.
    full = _package_value(_full, process)
    folder = full and _package_value(_folder, full)
    n = w.DWORD(1024)
    buf = c.create_unicode_buffer(n.value)
    if not folder or not _image(process, 0, buf, c.byref(n)):
        return False
    expected = os.path.join(folder, "app", _IMAGE)
    if os.path.normcase(buf.value) != os.path.normcase(expected):
        return False
    sid = _own_sid()
    return bool(sid) and _sid(process) == sid


def _owner(client, server):
    # The caller's socket is the reverse of the accepted connection. Compare
    # both addresses and ports, never just a process name or a listener port.
    ip = int.from_bytes(socket.inet_aton("127.0.0.1"), "little")
    local, remote = socket.htons(client), socket.htons(server)
    size = w.DWORD(16384)
    for _ in range(4):
        if not 4 <= size.value <= 16 * 1024 * 1024:
            return 0
        data = c.create_string_buffer(size.value)
        rc = _tcp(data, c.byref(size), False, socket.AF_INET, _TCP_TABLE_OWNER_PID_CONNECTIONS, 0)
        if rc == _INSUFFICIENT_BUFFER:
            continue
        if rc:
            return 0
        count, = struct.unpack_from("<I", data)
        end = 4 + count * _ROW.size
        if end > len(data):
            return 0
        for state, src, sport, dst, dport, pid in _ROW.iter_unpack(memoryview(data)[4:end]):
            if (state == _ESTABLISHED and src == dst == ip
                    and sport & 0xffff == local and dport & 0xffff == remote):
                return pid
        break
    return 0


def is_codex_peer(connection: socket.socket) -> bool:
    """Authorize only the installed Codex app running under this Windows SID."""
    if not _available:
        return False
    try:
        if connection.family != socket.AF_INET or connection.type != socket.SOCK_STREAM:
            return False
        client, server = connection.getpeername(), connection.getsockname()
        if client[0] != "127.0.0.1" or server[0] != "127.0.0.1" or client == server:
            return False
        pid = _owner(client[1], server[1])
        process = pid and _open(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return False
        try:
            # Keep the process handle while confirming the live association.
            return (_trusted(process) and _owner(client[1], server[1]) == pid
                    and connection.getpeername() == client and connection.getsockname() == server)
        finally:
            _close(process)
    except (OSError, ValueError, TypeError, AttributeError, c.ArgumentError, struct.error):
        return False


def desktop_session() -> int:
    """Earliest creation FILETIME of the user's package GUI processes, or zero."""
    if not _available:
        return 0
    snapshot = _snapshot(_TH32CS_SNAPPROCESS, 0)
    if not snapshot or snapshot == w.HANDLE(-1).value:
        return 0
    try:
        entry = _ProcessEntry()
        entry.size = c.sizeof(entry)
        earliest = 0
        ok = _first(snapshot, c.byref(entry))
        while ok:
            if entry.name.casefold() == _IMAGE.casefold():
                process = _open(_PROCESS_QUERY_LIMITED_INFORMATION, False, entry.pid)
                if process:
                    try:
                        times = [w.FILETIME() for _ in range(4)]
                        if _trusted(process) and _times(process, *map(c.byref, times)):
                            started = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
                            if started and (not earliest or started < earliest):
                                earliest = started
                    finally:
                        _close(process)
            ok = _next(snapshot, c.byref(entry))
        return earliest
    except (OSError, ValueError, TypeError, c.ArgumentError):
        return 0
    finally:
        _close(snapshot)
