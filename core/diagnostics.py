"""Owned-process measurements and deterministic report validation; no user content."""
import ctypes
import ctypes.wintypes as wt
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import statistics
import sys
import time


class MemoryCounters(ctypes.Structure):
    _fields_ = [('cb', wt.DWORD), ('faults', wt.DWORD)] + [
        (n, ctypes.c_size_t) for n in ['peak_working', 'working', 'peak_paged', 'paged',
                                     'peak_nonpaged', 'nonpaged', 'pagefile', 'peak_pagefile', 'private']]


class ProcessEntry(ctypes.Structure):
    _fields_ = [('size', wt.DWORD), ('usage', wt.DWORD), ('pid', wt.DWORD),
                ('heap', ctypes.c_size_t), ('module', wt.DWORD), ('threads', wt.DWORD),
                ('parent', wt.DWORD), ('priority', wt.LONG), ('flags', wt.DWORD),
                ('exe', wt.WCHAR*260)]


class ProcessMetrics:
    def __init__(self):
        if sys.platform != 'win32':
            raise RuntimeError('Process measurements require Windows; no fabricated fallback readings.')
        self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        self.ps = ctypes.WinDLL('psapi', use_last_error=True)
        self.u = ctypes.WinDLL('user32', use_last_error=True)
        self.k.GetCurrentProcess.restype = wt.HANDLE
        self.handle = self.k.GetCurrentProcess()
        self.k.GetProcessTimes.argtypes = [wt.HANDLE]+[ctypes.POINTER(ctypes.c_uint64)]*4
        self.k.GetProcessHandleCount.argtypes = [wt.HANDLE, ctypes.POINTER(wt.DWORD)]
        self.ps.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(MemoryCounters), wt.DWORD]
        self.k.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
        self.k.CreateToolhelp32Snapshot.restype = wt.HANDLE
        self.k.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(ProcessEntry)]
        self.k.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(ProcessEntry)]
        self.k.CloseHandle.argtypes = [wt.HANDLE]
        self.u.GetGuiResources.argtypes = [wt.HANDLE, wt.DWORD]
        self.u.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
        self.previous = None

    def sample(self, hwnd=None):
        times = [ctypes.c_uint64() for _ in range(4)]
        if not self.k.GetProcessTimes(self.handle, *[ctypes.byref(t) for t in times]):
            raise ctypes.WinError(ctypes.get_last_error())
        cpu = (times[2].value+times[3].value)/1e4
        wall = time.monotonic()
        rate = None if self.previous is None else (cpu-self.previous[0])/(wall-self.previous[1])
        self.previous = cpu, wall
        mem = MemoryCounters()
        mem.cb = ctypes.sizeof(mem)
        handles = wt.DWORD()
        if not self.ps.GetProcessMemoryInfo(self.handle, ctypes.byref(mem), mem.cb):
            raise ctypes.WinError(ctypes.get_last_error())
        if not self.k.GetProcessHandleCount(self.handle, ctypes.byref(handles)):
            raise ctypes.WinError(ctypes.get_last_error())
        snap = self.k.CreateToolhelp32Snapshot(2, 0)
        if snap == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        threads = None
        try:
            entry = ProcessEntry()
            entry.size = ctypes.sizeof(entry)
            ok = self.k.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                if entry.pid == os.getpid():
                    threads = int(entry.threads)
                    break
                ok = self.k.Process32NextW(snap, ctypes.byref(entry))
        finally:
            self.k.CloseHandle(snap)
        if not threads:
            raise RuntimeError('Could not identify the measured process thread count')
        window_pid = None
        if hwnd is not None:
            owner = wt.DWORD()
            if not self.u.GetWindowThreadProcessId(int(hwnd), ctypes.byref(owner)):
                raise ctypes.WinError(ctypes.get_last_error())
            window_pid = owner.value
            if window_pid != os.getpid():
                raise RuntimeError('Measured window belongs to another process')
        return dict(pid=os.getpid(), window_pid=window_pid, monotonic=wall,
                    cpu_ms_per_s=rate, cpu_total_ms=cpu, working_mb=mem.working/(1<<20),
                    private_mb=mem.private/(1<<20), threads=threads, handles=handles.value,
                    user_objects=self.u.GetGuiResources(self.handle, 0),
                    gdi_objects=self.u.GetGuiResources(self.handle, 1))


def inventory_digest(rig_dir):
    digest = hashlib.sha256()
    count = 0
    for p in sorted(Path(rig_dir).glob('seq/*/*')):
        if p.suffix.lower() not in ('.png', '.json'):
            continue
        digest.update(str(p.relative_to(rig_dir)).encode('utf-8'))
        digest.update(p.read_bytes())
        count += 1
    return dict(sha256=digest.hexdigest(), files=count)


def summarize(rows, required_duration=None):
    if any(r.get('kind') == 'error' for r in rows):
        raise ValueError('Measurement contains an error; partial evidence cannot pass')
    data = [r for r in rows if r.get('kind') == 'sample' and r.get('phase') == 'stable']
    if len(data) < 2:
        raise ValueError('Not enough stable samples')
    pids = {r['pid'] for r in data}
    if len(pids) != 1 or any(r.get('window_pid') != r['pid'] for r in data):
        raise ValueError('Wrong process/window ownership in evidence')
    duration = data[-1]['stable_seconds']
    if required_duration is not None and duration < required_duration:
        raise ValueError('Sampling ended before the required duration')
    for r in data:
        if r['threads'] <= 0 or any(not math.isfinite(r[k]) for k in ('private_mb', 'working_mb')):
            raise ValueError('Invalid process reading')
        if r.get('scenario')=='hidden' and r.get('visible') is True:
            raise ValueError('Hidden scenario contains a visible window')
        if r.get('scenario')=='sleep' and r.get('sleeping') is False:
            raise ValueError('Sleep scenario is not sleeping')
        if r.get('scenario')=='typing' and 'action_name' in r and r['action_name']!='typing_still':
            raise ValueError('Typing scenario is not playing its typing sequence')
    width = min(300, duration/3)
    first = [r for r in data if r['stable_seconds'] <= width]
    last = [r for r in data if r['stable_seconds'] >= duration-width]
    if data[0].get('scenario')=='resize':
        first=[r for r in data if r.get('resize_stage')=='before']
        last=[r for r in data if r.get('resize_stage')=='after']
        if (len(first)<2 or len(last)<2 or
            any(r.get('resize_operations')!=20 for r in last) or
            {r.get('actual_height') for r in first+last}!={data[0].get('actual_height')}):
            raise ValueError('Resize recovery needs before/after evidence at the same height and twenty operations')
    deltas = {k: statistics.median(r[k] for r in last)-statistics.median(r[k] for r in first)
              for k in ('working_mb', 'private_mb', 'handles')}
    cpu = [r['cpu_ms_per_s'] for r in data if r['cpu_ms_per_s'] is not None]
    cpu_average = (data[-1]['cpu_total_ms']-data[0]['cpu_total_ms']) / (
        data[-1]['monotonic']-data[0]['monotonic'])
    return dict(pid=next(iter(pids)), samples=len(data), stable_seconds=duration,
                cpu_ms_per_s_median=statistics.median(cpu) if cpu else None,
                cpu_ms_per_s_average=cpu_average,
                first_to_last_median_delta=deltas,
                memory_alert=any(deltas[k] > 10 for k in ('working_mb', 'private_mb')),
                environment=dict(platform=platform.platform(), python=sys.version))


def write_report(output, required_duration=None):
    output = Path(output)
    rows = [json.loads(line) for line in output.read_text(encoding='utf-8').splitlines() if line]
    report = summarize(rows, required_duration)
    report['metadata'] = next((r for r in rows if r.get('kind') == 'metadata'), {})
    output.with_suffix('.summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    samples = [r for r in rows if r.get('kind') == 'sample']
    with output.with_suffix('.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=sorted(set().union(*(r.keys() for r in samples))))
        writer.writeheader()
        writer.writerows(samples)
    output.with_suffix('.summary.md').write_text(
        '# Process performance evidence\n\n'+
        f"PID: {report['pid']}; stable samples: {report['samples']}; seconds: {report['stable_seconds']:.1f}\n\n"+
        f"CPU median: {report['cpu_ms_per_s_median']} ms/s\n\n"+
        f"Median deltas: {report['first_to_last_median_delta']}\n\n"+
        f"10 MiB memory alert: {report['memory_alert']} (measurement, not a leak diagnosis)\n",
        encoding='utf-8')
    return report
