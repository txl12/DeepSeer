"""Local Windows self-test. Does not attach to a game or move the cursor."""
import ctypes as c
from ctypes import wintypes as w
from controller import WindowInput


def cursor(u):
    p = w.POINT()
    if not u.GetCursorPos(c.byref(p)):
        raise c.WinError(c.get_last_error())
    return p.x, p.y


def main():
    u = c.WinDLL('user32', use_last_error=True)
    u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                                  c.c_int, c.c_int, c.c_int, c.c_int,
                                  w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p]
    u.CreateWindowExW.restype = w.HWND
    u.DestroyWindow.argtypes = [w.HWND]
    u.PeekMessageW.argtypes = [c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]
    # HWND_MESSAGE keeps our test endpoint off the desktop.
    hwnd = u.CreateWindowExW(0, 'STATIC', 'DeepSeer input test', 0, 0, 0,
                             1600, 900, w.HWND(-3), None, None, None)
    if not hwnd:
        raise c.WinError(c.get_last_error())
    try:
        device = WindowInput(u)
        start = cursor(u)
        for xy, drag in [((75, 773), False), ((75, 773), False), ((340, 765), True)]:
            device.press((hwnd, (1600, 900)), xy, lambda: None, swipe=drag)
        received = []
        msg = w.MSG()
        while u.PeekMessageW(c.byref(msg), hwnd, device.MOVE, device.UP, 1):
            if msg.hWnd != hwnd:
                raise RuntimeError('unexpected destination')
            received.append((msg.message, msg.wParam, msg.lParam & 65535, msg.lParam >> 16))
        click = [(device.MOVE, 0, 75, 773), (device.DOWN, 1, 75, 773), (device.UP, 0, 75, 773)]
        expected = click * 2 + [(device.MOVE, 0, 340, 765), (device.DOWN, 1, 340, 765)]
        expected.extend((device.MOVE, 1, 340, 765 - 16*i) for i in range(1, 21))
        expected.append((device.UP, 0, 340, 445))
        if received != expected:
            raise RuntimeError(f'Unexpected message sequence ({len(received)} events)')
        print('HWND received double click and swipe, messages:', len(received))
        print('System cursor unchanged:', cursor(u) == start)
    finally:
        u.DestroyWindow(hwnd)


if __name__ == '__main__':
    main()
