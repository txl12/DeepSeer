"""One-shot game window preference. Does not activate, move, resize or send input."""
import argparse
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import sys

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from occlusion import _apis, occluded

FLAGS = 0x0001 | 0x0002 | 0x0010 | 0x0200  # NOSIZE | NOMOVE | NOACTIVATE | NOOWNERZORDER


def game(user, kernel):
    hwnd = user.FindWindowExW(None, None, 'UnityWndClass', '赛尔号')
    pid = w.DWORD()
    if (not hwnd or user.FindWindowExW(None, hwnd, 'UnityWndClass', '赛尔号')
            or not user.IsWindowVisible(hwnd)
            or not user.GetWindowThreadProcessId(hwnd, c.byref(pid))):
        raise RuntimeError('Cannot identify one game window')
    process = kernel.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION
    if not process:
        raise OSError('Cannot verify game process')
    try:
        path = c.create_unicode_buffer(32768)
        size = w.DWORD(len(path))
        if (not kernel.QueryFullProcessImageNameW(process, 0, path, c.byref(size))
                or Path(path.value).name.lower() != 'seer.exe'):
            raise RuntimeError('Unexpected game executable')
    finally:
        kernel.CloseHandle(process)
    return hwnd, pid.value


def apply(user, kernel, mode, hwnd=None, pid=None):
    if mode not in ('status', 'on', 'off'):
        raise ValueError('Invalid window mode')
    window, owner = game(user, kernel)
    if (hwnd is not None and hwnd != window) or (pid is not None and pid != owner):
        raise RuntimeError('Game window changed')

    def pinned():
        return bool(user.GetWindowLongW(window, -20) & 8)

    if mode in ('on', 'off') and pinned() != (mode == 'on'):
        if game(user, kernel) != (window, owner):
            raise RuntimeError('Game window changed')
        if not user.SetWindowPos(window, -1 if mode == 'on' else -2, 0, 0, 0, 0, FLAGS):
            raise OSError('Could not change window order')
    if game(user, kernel) != (window, owner) or (mode != 'status' and pinned() != (mode == 'on')):
        raise RuntimeError('Window state unverified')
    return window, owner, pinned()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=('status', 'on', 'off'))
    parser.add_argument('--hwnd', type=int)
    parser.add_argument('--pid', type=int)
    args = parser.parse_args()
    user, _ = _apis()
    user.SetProcessDPIAware()
    user.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
    user.FindWindowExW.restype = user.GetForegroundWindow.restype = w.HWND
    user.SetWindowPos.argtypes = [w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT]
    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.CloseHandle.argtypes = [w.HANDLE]
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
    hwnd, pid, topmost = apply(user, kernel, args.mode, args.hwnd, args.pid)
    print('Seer.exe', pid, 'HWND', hwnd, 'topmost', topmost,
          'foreground', user.GetForegroundWindow() == hwnd, 'covered or unknown', occluded(hwnd))


if __name__ == '__main__':
    try:
        main()
    except (OSError, RuntimeError) as exc:
        sys.exit(str(exc))
