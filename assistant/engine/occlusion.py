"""Read-only Z-order check for the game client. Unknown visibility blocks input."""
import ctypes as c
from ctypes import wintypes as w
from functools import lru_cache
import os
from pathlib import Path


GW_HWNDNEXT = 2
DWMWA_CLOAKED = 14
GWL_EXSTYLE = -20
# GapNotice: NOACTIVATE | LAYERED | TOOLWINDOW | TRANSPARENT | TOPMOST.
NOTICE_FLAGS = 0x08000000 | 0x80000 | 0x80 | 0x20 | 0x8


@lru_cache(maxsize=1)
def _apis():
    # Lazy so tests and the offline simulator can import on non-Windows hosts.
    user = c.WinDLL('user32', use_last_error=True)
    dwm = c.WinDLL('dwmapi', use_last_error=True)
    for name in ('IsWindow', 'IsWindowVisible', 'IsIconic'):
        getattr(user, name).argtypes = [w.HWND]
        getattr(user, name).restype = w.BOOL
    user.GetTopWindow.argtypes = [w.HWND]
    user.GetTopWindow.restype = w.HWND
    user.GetWindow.argtypes = [w.HWND, w.UINT]
    user.GetWindow.restype = w.HWND
    user.GetClientRect.argtypes = user.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
    user.ClientToScreen.argtypes = [w.HWND, c.POINTER(w.POINT)]
    user.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user.GetWindowThreadProcessId.restype = w.DWORD
    user.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
    user.GetWindowLongW.argtypes = [w.HWND, c.c_int]
    user.GetWindowLongW.restype = w.LONG
    dwm.DwmGetWindowAttribute.argtypes = [w.HWND, w.DWORD, c.c_void_p, w.DWORD]
    dwm.DwmGetWindowAttribute.restype = w.LONG
    return user, dwm


def _cloaked(dwm, hwnd):
    flags = w.DWORD()
    if dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, c.byref(flags), c.sizeof(flags)) != 0:
        raise OSError('Cannot verify window visibility')
    return bool(flags.value)


def _own_notice(user, hwnd, rect, origin):
    pid, cls = w.DWORD(), c.create_unicode_buffer(64)
    return (rect == (origin.x + 610, origin.y + 124, origin.x + 990, origin.y + 152)
            and user.GetWindowThreadProcessId(hwnd, c.byref(pid)) and pid.value == os.getpid()
            and user.GetClassNameW(hwnd, cls, len(cls)) and cls.value.upper() == 'STATIC'
            and user.GetWindowLongW(hwnd, GWL_EXSTYLE) & NOTICE_FLAGS == NOTICE_FLAGS)


def _assistant_parent():
    """Only the packaged inference worker may fold its own WinForms host."""
    pid = os.getppid()
    if not pid:
        return None
    kernel = c.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
    kernel.CloseHandle.argtypes = [w.HANDLE]
    proc = kernel.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if proc:
        try:
            buf = c.create_unicode_buffer(32768)
            size = w.DWORD(len(buf))
            expected = Path(__file__).resolve().parents[1] / 'app' / 'SeerAssistant.exe'
            if (kernel.QueryFullProcessImageNameW(proc, 0, buf, c.byref(size))
                    and Path(buf.value).resolve(strict=True) == expected):
                return pid
        finally:
            kernel.CloseHandle(proc)
    return None


def fold_draft_panel(game):
    """Minimize the attached draft window without activating it. Never certify a frame."""
    try:
        user, dwm = _apis()
        user.GetForegroundWindow.restype = w.HWND
        user.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
        user.ShowWindowAsync.argtypes = [w.HWND, c.c_int]
        if not game or user.GetForegroundWindow() != game:
            return False
        parent = _assistant_parent()
        frame = w.RECT()
        if not parent or not user.GetWindowRect(game, c.byref(frame)):
            return False
        panel = user.GetTopWindow(None)
        seen = set()
        while panel and panel != game and panel not in seen and len(seen) < 4096:
            seen.add(panel)
            pid = w.DWORD()
            if (user.GetWindowThreadProcessId(panel, c.byref(pid)) and pid.value == parent
                    and user.IsWindowVisible(panel) and not user.IsIconic(panel)):
                rect = w.RECT()
                cls, title = c.create_unicode_buffer(128), c.create_unicode_buffer(128)
                if (user.GetWindowRect(panel, c.byref(rect))
                        and (rect.left, rect.top, rect.right, rect.bottom)
                        == (frame.right - 313, frame.top, frame.right, frame.top + 216)
                        and user.GetClassNameW(panel, cls, len(cls))
                        and cls.value.startswith('WindowsForms10.Window.')
                        and user.GetWindowTextW(panel, title, len(title))
                        and title.value.startswith('DeepSeer V1.5-')
                        and not _cloaked(dwm, panel)
                        and user.GetForegroundWindow() == game
                        and user.GetWindowThreadProcessId(panel, c.byref(pid)) and pid.value == parent):
                    return bool(user.ShowWindowAsync(panel, 7))  # SW_SHOWMINNOACTIVE
            panel = user.GetWindow(panel, GW_HWNDNEXT)
    except (OSError, ValueError, RuntimeError):
        pass
    return False


def occluded(hwnd, ignored=None):
    """True unless the top-level client's visible area can be verified.

    Only the known GapNotice handle can qualify for an exception. The caller
    must still recheck focus, geometry and point ownership before input.
    """
    if not hwnd:
        return True
    try:
        user, dwm = _apis()
        if (not user.IsWindow(hwnd) or not user.IsWindowVisible(hwnd)
                or user.IsIconic(hwnd) or _cloaked(dwm, hwnd)):
            return True
        client, origin = w.RECT(), w.POINT()
        if (not user.GetClientRect(hwnd, c.byref(client)) or client.left or client.top
                or client.right <= 0 or client.bottom <= 0
                or not user.ClientToScreen(hwnd, c.byref(origin))):
            return True
        right, bottom = origin.x + client.right, origin.y + client.bottom
        current = user.GetTopWindow(None)
        seen = set()
        # A window may disappear during traversal. Never accept a truncated
        # list, a repeated handle, or a chain that never reaches the game.
        while current and current not in seen and len(seen) < 4096:
            if current == hwnd:
                return not user.IsWindow(hwnd)
            seen.add(current)
            if not user.IsWindow(current):
                return True
            if user.IsWindowVisible(current) and not user.IsIconic(current):
                r = w.RECT()
                if (not user.GetWindowRect(current, c.byref(r))
                        or r.right < r.left or r.bottom < r.top):
                    return True
                if (max(r.left, origin.x) < min(r.right, right)
                        and max(r.top, origin.y) < min(r.bottom, bottom)
                        and not _cloaked(dwm, current)):
                    rect = r.left, r.top, r.right, r.bottom
                    if current != ignored or not _own_notice(user, current, rect, origin):
                        return True
            current = user.GetWindow(current, GW_HWNDNEXT)
    except Exception:
        # This is an input guard. DLL loading, query and conversion failures
        # all have the same safe outcome.
        return True
    return True
