"""Owned Win32 window capture with typed 64-bit GDI handles and cleanup."""
import ctypes
from ctypes import wintypes as W
import os
from PIL import Image


def content_fraction(image):
    import numpy as np
    return float((np.asarray(image.convert('RGB')).max(axis=2)>24).mean())


class BitmapHeader(ctypes.Structure):
    _fields_=[('size',W.DWORD),('width',W.LONG),('height',W.LONG),
              ('planes',W.WORD),('bits',W.WORD),('compression',W.DWORD),
              ('image_size',W.DWORD),('xppm',W.LONG),('yppm',W.LONG),
              ('used',W.DWORD),('important',W.DWORD)]


def capture_window(hwnd, expected_pid):
    u=ctypes.WinDLL('user32',use_last_error=True)
    g=ctypes.WinDLL('gdi32',use_last_error=True)
    for function,args,result in (
        (u.GetWindowThreadProcessId,[W.HWND,ctypes.POINTER(W.DWORD)],W.DWORD),
        (u.GetWindowRect,[W.HWND,ctypes.POINTER(W.RECT)],W.BOOL),
        (u.GetDC,[W.HWND],W.HDC), (u.ReleaseDC,[W.HWND,W.HDC],ctypes.c_int),
        (u.PrintWindow,[W.HWND,W.HDC,W.UINT],W.BOOL),
        (g.CreateCompatibleDC,[W.HDC],W.HDC),
        (g.CreateDIBSection,[W.HDC,ctypes.c_void_p,W.UINT,ctypes.POINTER(ctypes.c_void_p),W.HANDLE,W.DWORD],W.HANDLE),
        (g.SelectObject,[W.HDC,W.HANDLE],W.HANDLE),
        (g.DeleteObject,[W.HANDLE],W.BOOL), (g.DeleteDC,[W.HDC],W.BOOL)):
        function.argtypes=args;function.restype=result
    pid=W.DWORD();u.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
    if pid.value!=expected_pid:
        raise ValueError('Capture window belongs to another process')
    rect=W.RECT()
    if not u.GetWindowRect(hwnd,ctypes.byref(rect)):
        raise ctypes.WinError(ctypes.get_last_error())
    width,height=rect.right-rect.left,rect.bottom-rect.top
    if width<=0 or height<=0:
        raise ValueError('Window has no drawable size')
    dc=mem=bmp=old=None
    try:
        dc=u.GetDC(None);mem=g.CreateCompatibleDC(dc)
        if not dc or not mem:raise ctypes.WinError(ctypes.get_last_error())
        header=BitmapHeader();header.size=ctypes.sizeof(header)
        header.width=width;header.height=-height;header.planes=1;header.bits=32
        address=ctypes.c_void_p()
        bmp=g.CreateDIBSection(dc,ctypes.byref(header),0,ctypes.byref(address),None,0)
        if not bmp or not address.value:raise ctypes.WinError(ctypes.get_last_error())
        old=g.SelectObject(mem,bmp)
        if not u.PrintWindow(hwnd,mem,2):
            raise ctypes.WinError(ctypes.get_last_error())
        data=ctypes.string_at(address,width*height*4)
        return Image.frombytes('RGBA',(width,height),data,'raw','BGRA').convert('RGB')
    finally:
        if old:g.SelectObject(mem,old)
        if bmp:g.DeleteObject(bmp)
        if mem:g.DeleteDC(mem)
        if dc:u.ReleaseDC(None,dc)
