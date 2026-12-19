"""Terminate only a launched process and its descendant tree, without shell credentials."""
import ctypes
import ctypes.wintypes as wt
import sys


def owned_process_ids(root_pid):
    """Read-only descendant snapshot, including modern frozen launchers."""
    if sys.platform!='win32':return {root_pid}
    k=ctypes.WinDLL('kernel32',use_last_error=True)
    class Entry(ctypes.Structure):
        _fields_=[('size',wt.DWORD),('usage',wt.DWORD),('pid',wt.DWORD),
                  ('heap',ctypes.c_size_t),('module',wt.DWORD),('threads',wt.DWORD),
                  ('parent',wt.DWORD),('priority',wt.LONG),('flags',wt.DWORD),('exe',wt.WCHAR*260)]
    k.CreateToolhelp32Snapshot.argtypes=[wt.DWORD,wt.DWORD];k.CreateToolhelp32Snapshot.restype=wt.HANDLE
    k.Process32FirstW.argtypes=[wt.HANDLE,ctypes.POINTER(Entry)]
    k.Process32NextW.argtypes=[wt.HANDLE,ctypes.POINTER(Entry)]
    k.CloseHandle.argtypes=[wt.HANDLE]
    snapshot=k.CreateToolhelp32Snapshot(2,0)
    if snapshot==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    parents={}
    try:
        entry=Entry();entry.size=ctypes.sizeof(entry);more=k.Process32FirstW(snapshot,ctypes.byref(entry))
        while more:
            parents[int(entry.pid)]=int(entry.parent);more=k.Process32NextW(snapshot,ctypes.byref(entry))
    finally:k.CloseHandle(snapshot)
    owned=[root_pid]
    for parent in owned:
        owned.extend(pid for pid,ppid in parents.items() if ppid==parent and pid not in owned)
    return set(owned)


def terminate_owned_tree(proc):
    if sys.platform != 'win32':
        proc.kill()
        proc.wait(timeout=15)
        return
    k = ctypes.WinDLL('kernel32', use_last_error=True)
    class Entry(ctypes.Structure):
        _fields_ = [('size', wt.DWORD), ('usage', wt.DWORD), ('pid', wt.DWORD),
                    ('heap', ctypes.c_size_t), ('module', wt.DWORD), ('threads', wt.DWORD),
                    ('parent', wt.DWORD), ('priority', wt.LONG), ('flags', wt.DWORD),
                    ('exe', wt.WCHAR * 260)]
    k.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    k.CreateToolhelp32Snapshot.restype = wt.HANDLE
    k.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(Entry)]
    k.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(Entry)]
    k.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    k.OpenProcess.restype = wt.HANDLE
    k.TerminateProcess.argtypes = [wt.HANDLE, wt.UINT]
    k.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
    k.CloseHandle.argtypes = [wt.HANDLE]
    snapshot = k.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    parents = {}
    try:
        entry = Entry()
        entry.size = ctypes.sizeof(entry)
        more = k.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            parents[int(entry.pid)] = int(entry.parent)
            more = k.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        k.CloseHandle(snapshot)
    owned = [proc.pid]
    for parent in owned:
        owned.extend(pid for pid, ppid in parents.items() if ppid == parent and pid not in owned)
    for pid in reversed(owned[1:]):
        handle = k.OpenProcess(0x100001, False, pid)  # SYNCHRONIZE | PROCESS_TERMINATE
        if not handle:
            continue  # Child may have already exited; root handle remains owned.
        try:
            if not k.TerminateProcess(handle, 124):
                raise ctypes.WinError(ctypes.get_last_error())
            k.WaitForSingleObject(handle, 5000)
        finally:
            k.CloseHandle(handle)
    if proc.poll() is None:
        proc.kill()
    proc.wait(timeout=15)
