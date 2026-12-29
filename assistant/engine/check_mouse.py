"""Offline by default. --hover probes the lobby without pressing any buttons."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import time

from controller import Desktop, F9, Halt, WindowInput


def cursor(u):
    p = w.POINT()
    if not u.GetCursorPos(c.byref(p)):
        raise c.WinError(c.get_last_error())
    return p.x, p.y


def hover_test(desk):
    # Unity may ignore the point in a message. Test only a blank part of
    # the bottom menu. Compare with the blue bar before drawing any inference.
    bound = desk.target()
    start = cursor(desk.u)
    u = desk.u
    u.ChildWindowFromPointEx.argtypes = [w.HWND, w.POINT, w.UINT]
    u.ChildWindowFromPointEx.restype = w.HWND
    u.SendMessageTimeoutW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM,
                                       w.UINT, w.UINT, c.POINTER(c.c_size_t)]
    u.SendMessageTimeoutW.restype = w.LPARAM

    def check():
        if (not bound or desk.target() != bound or cursor(u) != start
                or any(desk.down(k) for k in (F9, 1, 2))):
            raise Halt('Focus changed or manual input detected')

    def plain(im):
        r, g, b = im.crop((1354, 847, 1396, 870)).getextrema()
        return r[0] > 35 and r[1] < 100 and g[1] < 122 and b[0] > 126

    for _ in range(2):
        im = desk.frame(check)
        menu = ''.join(t for t, _ in desk.view.read(im, (732, 828, 1369, 890)))
        if not plain(im) or not all(s in menu for s in ('战队', '基地')):
            raise Halt('Lobby menu not verified')
        time.sleep(.08)
    hwnd, size = bound
    controls = [u.ChildWindowFromPointEx(hwnd, w.POINT(x, 820), 7) for x in (820, 941, 1050, 1183)]
    print('Child HWNDs for menu tabs:', sum(h not in (None, hwnd) for h in controls))
    point = WindowInput.point(size, (1363, 851))
    for mode in ('post', 'send'):
        frames = []
        for _ in range(8):
            check()
            if mode == 'post':
                desk.input.send(hwnd, WindowInput.MOVE, 0, point)
            elif not u.SendMessageTimeoutW(hwnd, WindowInput.MOVE, 0, point, 3, 120,
                                           c.byref(c.c_size_t())):
                raise c.WinError(c.get_last_error())
            time.sleep(.022)
            frames.append(not plain(desk.frame(check)))
        print(mode, 'changed frames at target:', sum(frames), '/', len(frames))
    print('System cursor unchanged:', cursor(u) == start)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hover', action='store_true', help='Test only WM_MOUSEMOVE on the lobby bar')
    if parser.parse_args().hover:
        d = Desktop()
        try:
            hover_test(d)
        except Halt as reason:
            raise SystemExit(str(reason) or 'Menu check stopped')
        finally:
            d.close()
        return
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
