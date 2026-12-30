"""Small Windows control surface. Uses the worker's process, no control files or ports."""
import ctypes as c
from ctypes import wintypes as w
import os
import sys
import threading

PLAY, NEXT, PAUSE = 101, 102, 103
HEADER, LINE1, LINE2, LINE3, STATUS, HELP = range(201, 207)
PANEL_TITLE = 'DeepSeer   ·   对战控制'


def side_layout(work, game, border, scale=1):
    """Fit the nine controls into a free column without moving the game."""
    left, top, right, bottom = work
    x, y, end, base = game
    if not (left <= x < end <= right and top <= y < base <= bottom):
        return None
    px = lambda v: round(v * scale)
    gap = px(4)
    width = min(px(300), max(x - left, right - end) - 2*gap)
    height = px(456) + border[1]
    if width - border[0] < px(218) or height + gap*2 > bottom - top:
        return None
    start = left + gap if x - left >= right - end else right - gap - width
    controls = {
        HEADER: (8, 26), PLAY: (37, 26), NEXT: (65, 26), PAUSE: (96, 31),
        LINE1: (140, 45), LINE2: (189, 80), LINE3: (274, 47),
        STATUS: (326, 67), HELP: (400, 48),
    }
    return ((start, top + gap, width, height),
            {key: (gap, px(row), width - border[0] - 2*gap, px(h))
             for key, (row, h) in controls.items()})


def dock_if_covering(u, game):
    """Called on the input thread after a blocked frame, including after reload."""
    u.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
    u.FindWindowExW.restype = w.HWND
    panel = u.FindWindowExW(None, None, None, PANEL_TITLE)
    if not panel or not u.IsWindowVisible(panel) or u.IsIconic(panel):
        return False
    u.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    u.GetWindowThreadProcessId.restype = w.DWORD
    u.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
    u.GetDlgItem.argtypes = [w.HWND, c.c_int]
    u.GetDlgItem.restype = w.HWND
    u.SetWindowPos.argtypes = [w.HWND, w.HWND, *([c.c_int]*4), w.UINT]
    pid, cls = w.DWORD(), c.create_unicode_buffer(96)
    tid = u.GetWindowThreadProcessId(panel, c.byref(pid))
    if (not tid or pid.value != os.getpid() or not u.GetClassNameW(panel, cls, len(cls))
            or cls.value != 'DeepSeerPanel' + str(tid)):
        return False
    win, area, client, work = w.RECT(), w.RECT(), w.RECT(), w.RECT()
    p = w.POINT()
    if not (u.GetWindowRect(panel, c.byref(win)) and u.GetClientRect(panel, c.byref(area))
            and u.GetClientRect(game, c.byref(client)) and u.ClientToScreen(game, c.byref(p))
            and u.SystemParametersInfoW(48, 0, c.byref(work), 0)):
        return False
    if (win.right <= p.x or win.left >= p.x+client.right
            or win.bottom <= p.y or win.top >= p.y+client.bottom):
        return False
    border = win.right-win.left-area.right, win.bottom-win.top-area.bottom
    scale = u.GetDpiForSystem()/96 if hasattr(u, 'GetDpiForSystem') else 1
    layout = side_layout((work.left, work.top, work.right, work.bottom),
                         (p.x, p.y, p.x+client.right, p.y+client.bottom), border, scale)
    if not layout:
        return False
    outer, positions = layout
    children = {key: u.GetDlgItem(panel, key) for key in positions}
    if not all(children.values()) or u.GetForegroundWindow() != game:
        return False
    # No activation, no change of Z-order, no button messages. Move the
    # panel last so an interrupted reflow stays covered and input stays off.
    for handle, bounds in [(children[key], rect) for key, rect in positions.items()] + [(panel, outer)]:
        if (u.GetWindowThreadProcessId(handle, c.byref(pid)) != tid or pid.value != os.getpid()
                or not u.SetWindowPos(handle, None, *bounds, 0x0014)):
            return False
    return True


def lines(pilot):
    """Read-only. No UI calls on the inference or mouse threads."""
    if pilot.stop.is_set():
        return ('已停止 · 请重启面板', '', '', '', pilot.status)
    state = ('等待原游戏窗口' if pilot.focus_suspended else '已暂停') if pilot.paused else (
        '自动出招' if pilot.auto_play else '仅看建议')
    if not pilot.paused and pilot.mouse_wait:
        state = '等待鼠标空闲'
    if not pilot.paused and pilot.auto_next:
        state += ' · 自动续局'
    sync = pilot.sync
    first, skills, action = pilot.info
    if sync.data:
        state += f'   /   第 {sync.data} 回合'
    if sync.gap:
        action = '已拦截旧建议'
    return state, first, skills, action, sync.gap or pilot.status


def show(pilot, *, preview=False, timeout_ms=0):
    """Run a dedicated Windows message loop. A checkbox never sends a game input."""
    u = c.WinDLL('user32', use_last_error=True)
    g = c.WinDLL('gdi32', use_last_error=True)
    k = c.WinDLL('kernel32', use_last_error=True)
    hwnd, ptr, string, integer = w.HWND, c.c_void_p, w.LPCWSTR, c.c_int
    result = c.c_ssize_t
    events = (hwnd, w.UINT, w.WPARAM, w.LPARAM)
    callback = c.WINFUNCTYPE(result, *events)

    class WindowClass(c.Structure):
        _fields_ = [('style', w.UINT), ('proc', callback), ('extra', integer),
                    ('window_extra', integer), ('module', ptr), ('icon', ptr),
                    ('cursor', ptr), ('background', ptr), ('menu', string), ('name', string)]

    def api(library, name, returns, *args):
        fn = getattr(library, name)
        fn.restype, fn.argtypes = returns, list(args)
        return fn

    def require(value):
        if not value:
            raise c.WinError(c.get_last_error())
        return value

    create = api(u, 'CreateWindowExW', hwnd, w.DWORD, string, string, w.DWORD,
                 integer, integer, integer, integer, hwnd, ptr, ptr, ptr)
    default = api(u, 'DefWindowProcW', result, *events)
    send = api(u, 'SendMessageW', result, *events)
    destroy = api(u, 'DestroyWindow', w.BOOL, hwnd)
    enable = api(u, 'EnableWindow', w.BOOL, hwnd, w.BOOL)
    set_text = api(u, 'SetWindowTextW', w.BOOL, hwnd, string)
    set_color = api(g, 'SetTextColor', w.DWORD, ptr, w.DWORD)
    set_bg = api(g, 'SetBkColor', w.DWORD, ptr, w.DWORD)
    delete = api(g, 'DeleteObject', w.BOOL, ptr)
    module = api(k, 'GetModuleHandleW', ptr, string)(None)
    brush = api(g, 'GetStockObject', ptr, integer)(0)  # WHITE_BRUSH
    make_font = api(g, 'CreateFontW', ptr, *([integer]*5 + [w.DWORD]*8 + [string]))
    scale = api(u, 'GetDpiForSystem', w.UINT)() / 96 if hasattr(u, 'GetDpiForSystem') else 1
    px = lambda x: round(x * scale)
    fonts, controls, previous = [], {}, {}
    failures = []

    def render():
        for ident, text in zip((HEADER, LINE1, LINE2, LINE3, STATUS), lines(pilot)):
            if previous.get(ident) != text:
                set_text(controls[ident], text)
                previous[ident] = text
        stopped = pilot.stop.is_set()
        for ident, checked in ((PLAY, pilot.auto_play), (NEXT, pilot.auto_next)):
            checked = int(checked and not stopped)
            if send(controls[ident], 0xF0, 0, 0) != checked:
                send(controls[ident], 0xF1, checked, 0)  # BM_SETCHECK
            enable(controls[ident], not stopped)
        enable(controls[PAUSE], not stopped and (preview or not pilot.paused or pilot.focus_suspended))

    @callback
    def proc(window, message, arg, param):
        try:
            if message == 0x21:  # WM_MOUSEACTIVATE: keep the game focused.
                return 3
            if message == 0x138:  # WM_CTLCOLORSTATIC
                color = 0x52680B if param in (controls.get(HEADER), controls.get(LINE3)) else 0x42342A
                set_color(arg, color)
                set_bg(arg, 0xFFFFFF)
                return brush
            if message == 0x111 and param:  # WM_COMMAND / BN_CLICKED
                ident = arg & 0xffff
                if arg >> 16 or controls.get(ident) != param:
                    return 0
                if ident == PAUSE:
                    pilot.pause('面板')
                elif ident in (PLAY, NEXT):
                    on = send(param, 0xF0, 0, 0) == 1
                    pilot.configure(**({'play': on} if ident == PLAY else {'next_game': on}))
                render()
                return 0
            if message == 0x113:  # WM_TIMER
                if arg == 2:
                    destroy(window)
                else:
                    render()
                return 0
            if message == 0x10:  # WM_CLOSE
                if not preview:
                    pilot.stop.set()
                    pilot.cancel()
                destroy(window)
                return 0
            if message == 2:  # WM_DESTROY
                u.PostQuitMessage(0)
                return 0
            return default(window, message, arg, param)
        except Exception as exc:
            failures.append(exc)
            pilot.stop.set()
            u.PostQuitMessage(1)
            return 0

    name = 'DeepSeerPanel' + str(threading.get_ident())
    cursor = api(u, 'LoadCursorW', ptr, ptr, ptr)(None, 32512)
    wc = WindowClass(0, proc, 0, 0, module, None, cursor, brush, None, name)
    require(api(u, 'RegisterClassW', w.ATOM, ptr)(c.byref(wc)))
    window = None
    try:
        for size, weight in [(14, 400), (16, 600), (13, 400)]:
            fonts.append(require(make_font(-px(size), 0, 0, 0, weight, 0, 0, 0, 1, 0, 0, 5, 0,
                                           'Microsoft YaHei UI')))
        # TOOLWINDOW | TOPMOST | NOACTIVATE. Native caption can be dragged.
        style, ex = 0x80C80000, 0x08000088
        rect = w.RECT(0, 0, px(372), px(284))
        require(api(u, 'AdjustWindowRectEx', w.BOOL, ptr, w.DWORD, w.BOOL, w.DWORD)(
            c.byref(rect), style, False, ex))
        title = 'DeepSeer   ·   离线预览（模拟数据）' if preview else PANEL_TITLE
        window = require(create(ex, name, title, style, px(12), px(12),
                                rect.right-rect.left, rect.bottom-rect.top, None, None, module, None))

        def add(ident, x, y, width, height, text='', font=0, button=False):
            flags = (3 if ident in (PLAY, NEXT) else 0) if button else 0x80  # SS_NOPREFIX
            item = require(create(0, 'BUTTON' if button else 'STATIC', text, 0x50000000 | flags,
                                  px(x), px(y), px(width), px(height), window, ident, module, None))
            controls[ident] = item
            send(item, 0x30, fonts[font], 1)

        add(HEADER, 14, 10, 345, 25, font=1)
        add(PLAY, 14, 40, 260, 25, '自动出招（含选人、换宠、用药）', button=True)
        add(NEXT, 14, 67, 260, 25, '自动下一局（仅练习赛）', button=True)
        add(PAUSE, 277, 44, 80, 38, '暂停 / 继续' if preview else '暂停 F9', 2, True)
        add(LINE1, 14, 102, 347, 23)
        add(LINE2, 14, 129, 347, 42, font=2)
        add(LINE3, 14, 173, 347, 23)
        add(STATUS, 14, 201, 345, 42, font=2)
        add(HELP, 14, 249, 345, 24, '演示开关，不连接游戏，关闭即可退出' if preview
            else '首局手动开始  ·  F8 恢复  ·  关闭面板停止托管', 2)
        render()
        timer = api(u, 'SetTimer', c.c_size_t, hwnd, c.c_size_t, w.UINT, ptr)
        require(timer(window, 1, 220, None))
        if timeout_ms:
            require(timer(window, 2, timeout_ms, None))
        api(u, 'ShowWindow', w.BOOL, hwnd, integer)(window, 4)
        msg = w.MSG()
        while True:
            code = u.GetMessageW(c.byref(msg), None, 0, 0)
            if code == -1:
                raise c.WinError(c.get_last_error())
            if not code:
                break
            u.TranslateMessage(c.byref(msg))
            u.DispatchMessageW(c.byref(msg))
        if failures:
            raise failures[0]
    finally:
        if window and api(u, 'IsWindow', w.BOOL, hwnd)(window):
            destroy(window)
        for font in fonts:
            delete(font)
        api(u, 'UnregisterClassW', w.BOOL, string, ptr)(name, module)


class Preview:
    """Standalone mock. Never imports the controller or binds to a game."""
    def __init__(self):
        from types import SimpleNamespace
        self.stop = threading.Event()
        self.paused = self.auto_play = self.auto_next = self.focus_suspended = self.mouse_wait = False
        self.sync = SimpleNamespace(data=3, gap='')
        self.info = ('我方 星羽 420/650   对方 岩甲 380/700',
                     '1 风刃 PP8   2 迅击 PP4   3 星芒 PP2\n4 守护 PP5   5 回响 PP0',
                     '技能3格 星芒  合法动作均唯一')
        self.status = '离线示例，勾选开关只改变预览状态'

    def configure(self, play=None, next_game=None):
        if play is not None:
            self.auto_play = play
        if next_game is not None:
            self.auto_next = next_game

    def pause(self, reason):
        self.paused = not self.paused


if __name__ == '__main__' and sys.argv[1:] == ['--preview']:
    show(Preview(), preview=True)
