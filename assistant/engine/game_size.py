"""Resize one verified Seer client once. Use width 1600 to restore 1600x900."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import sys
import time

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from game_topmost import game
from occlusion import _apis

WIDTHS = (1280, 1360, 1440, 1536, 1600)
FLAGS = 0x0002 | 0x0004 | 0x0010 | 0x0200  # NOMOVE | NOZORDER | NOACTIVATE | NOOWNERZORDER


def measure(user, hwnd):
    if user.IsIconic(hwnd) or user.IsZoomed(hwnd) or user.IsHungAppWindow(hwnd):
        raise RuntimeError('Expected a responsive window in normal state')
    outer, client = w.RECT(), w.RECT()
    if not (user.GetWindowRect(hwnd, c.byref(outer)) and user.GetClientRect(hwnd, c.byref(client))):
        raise OSError('Cannot read window geometry')
    size = client.right - client.left, client.bottom - client.top
    border = outer.right - outer.left - size[0], outer.bottom - outer.top - size[1]
    if min(size) <= 0 or min(border) < 0:
        raise RuntimeError('Invalid window geometry')
    return size, border, (outer.left, outer.top), bool(user.GetWindowLongW(hwnd, -20) & 8)


def resize(user, kernel, width, hwnd, pid):
    if type(width) is not int or width not in WIDTHS:
        raise ValueError('Unsupported client width')
    target = width, width * 9 // 16

    def verify():
        if game(user, kernel) != (hwnd, pid):
            raise RuntimeError('Game window changed')

    verify()
    before, border, origin, pinned = measure(user, hwnd)
    if before != target:
        verify()
        if not user.SetWindowPos(hwnd, None, 0, 0, width + border[0], target[1] + border[1], FLAGS):
            raise OSError('Resize failed')
        time.sleep(.3)  # Let the client apply its own size constraints.
    verify()
    actual, _, position, topmost = measure(user, hwnd)
    verify()
    if actual != target or position != origin or topmost != pinned:
        raise RuntimeError(f'Unexpected client {actual}, position {position}, topmost {topmost}')
    return before, actual, position, topmost


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('width', type=int, choices=WIDTHS)
    parser.add_argument('--hwnd', type=int, required=True)
    parser.add_argument('--pid', type=int, required=True)
    args = parser.parse_args()
    user, _ = _apis()
    user.SetProcessDPIAware()
    user.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
    user.FindWindowExW.restype = w.HWND
    user.IsZoomed.argtypes = user.IsHungAppWindow.argtypes = [w.HWND]
    user.SetWindowPos.argtypes = [w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT]
    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
    old, actual, position, topmost = resize(user, kernel, args.width, args.hwnd, args.pid)
    print('Seer.exe', args.pid, 'HWND', args.hwnd, 'client', old, '->', actual,
          'position', position, 'topmost', topmost)


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError, ValueError) as exc:
        sys.exit(str(exc))
