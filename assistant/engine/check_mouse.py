"""Offline by default. Only --menu uses the physical mouse."""
import argparse
from collections import Counter
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import re
import time

from controller import Desktop, F9, Halt, WindowInput
from client_scale import supported
from vision import SIZE


class WindowProbe:
    """Observe the foreground or background game without sending it messages."""
    def __init__(self):
        u = self.u = c.WinDLL('user32', use_last_error=True)
        u.SetProcessDPIAware()
        u.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
        u.FindWindowExW.restype = u.GetForegroundWindow.restype = w.HWND
        u.IsIconic.argtypes = u.IsHungAppWindow.argtypes = [w.HWND]
        u.GetClientRect.argtypes = [w.HWND, c.POINTER(w.RECT)]

    def status(self):
        u = self.u
        hwnd = u.FindWindowExW(None, None, 'UnityWndClass', '赛尔号')
        if not hwnd:
            return '未找到赛尔号窗口'
        if u.FindWindowExW(None, hwnd, 'UnityWndClass', '赛尔号'):
            return '存在多个赛尔号窗口，无法唯一确定目标'
        rect = w.RECT()
        if not u.GetClientRect(hwnd, c.byref(rect)):
            return '无法读取游戏客户区'
        size = rect.right, rect.bottom
        state = '前台' if u.GetForegroundWindow() == hwnd else '后台'
        if u.IsIconic(hwnd):
            state = '已最小化'
        match = '尺寸匹配' if supported(size) else '尺寸不匹配'
        health = '系统标记无响应' if u.IsHungAppWindow(hwnd) else '系统未标记无响应'
        return f'句柄 0x{hwnd:X} · {state} · 客户区 {size[0]}×{size[1]} · {match} · {health}'


VERDICTS = {
    '选择及执行一致': '选择及执行核实',
    '执行一致（无选择回执）': '仅执行核实',
    '选人回执一致': '选人核实',
    '出战六只及顺序一致': '阵容核实',
    '补位已上场': '补位核实',
    '选择一致，未按建议结算': '仅选择相符',
    '选人回执不同': '选人不符',
    '出战名单或顺序不同': '阵容不符',
    '补位回执不同': '补位不符',
    '选择回执不同': '选择不符',
    '结算动作不同': '执行不符',
}


def classify(line):
    # Only actual Pilot receipt lines can count as confirmations. Never copy
    # a player, pet name or other arbitrary log text into the diagnostic.
    if re.match(r'^\d\d:\d\d:\d\d (?:fight|replace|ban|starter|lineup) \d+ ', line):
        verdict = line.rpartition(' · ')[2]
        if verdict in VERDICTS:
            return VERDICTS[verdict]
        if '回执缺失' in verdict:
            return '回执缺失'
    for label, phrases in (
        ('阻止误点', ('已阻止误点', '已取消自动匹配')),
        ('需手动', ('请手动操作', '无法确认上滑')),
        ('回合不同步', ('等待同步', '已丢弃第', '回合数据倒退')),
        ('未确认', ('未确认切换', '超时', '精灵栏未打开', '停止重试')),
        ('发送记录', ('已点击', '已双击', '已上滑')),
        ('托管停止', ('托管停止',)),
        ('暂停', ('暂停 · ',)),
        ('等待', ('等待',)),
    ):
        if any(phrase in line for phrase in phrases):
            return label
    return '其他'


class ReceiptLog:
    """Follow complete lines only. A replaced or truncated log starts a new baseline."""
    def __init__(self, folder):
        self.folder = folder
        self.identity = None
        self.offset = 0
        self.new = Counter()

    def summary(self):
        """Count communication evidence separately from clicks, never infer a hit rate."""
        events = self.new
        confirmed = sum(events[name] for name in ('选择及执行核实', '仅执行核实', '补位核实',
                                                  '选人核实', '阵容核实'))
        different = sum(events[name] for name in ('选择不符', '执行不符', '补位不符', '选人不符', '阵容不符'))
        issues = []
        if different:
            issues.append(f'回执不符 {different}')
        for name in ('回执缺失', '仅选择相符', '阻止误点', '回合不同步', '未确认', '需手动', '暂停'):
            if events[name]:
                issues.append(f'{name} {events[name]}')
        if not confirmed and not issues:
            if events['发送记录']:
                return '只看到新增发送记录，尚无执行回执'
            return '没有新增操作回执，无法判断游戏是否执行'
        return ' · '.join([f'新增相符回执 {confirmed}', *issues])

    def poll(self):
        path = self.folder / 'sports.log'
        if not path.is_file():
            path = self.folder / 'previous.log'
        try:
            with path.open('rb') as stream:
                info = os.fstat(stream.fileno())
                key = path.name, info.st_ino
                fresh = key != self.identity or info.st_size < self.offset
                pos = 0 if fresh else self.offset
                stream.seek(pos)
                data = stream.read()
        except OSError:
            if self.identity == ():
                return None
            self.identity = ()
            return '暂无可读托管日志'
        data = data[:data.rfind(b'\n') + 1]
        self.identity, self.offset = key, pos + len(data)
        if not fresh and not data:
            return None
        events = [classify(s) for s in data.decode('utf-8-sig', errors='replace').splitlines() if s]
        if not fresh and path.name == 'sports.log':
            self.new.update(events)
        prefix = '已有记录' if fresh else '监听期间新增'
        counts = '，'.join(f'{name} {count}' for name, count in Counter(events).items())
        last = ' · 末条为' + events[-1] if events else ''
        return f'{path.name} · {prefix} {len(events)} 条 · {counts}{last}'.rstrip(' ·')


def watch(seconds, package):
    probe = WindowProbe()
    log = ReceiptLog(package / '.autobattle')
    deadline = time.monotonic() + seconds
    previous = None
    print('只读监听。响应标记仅反映窗口状态，发送记录不代表执行成功。', flush=True)
    while True:
        status = probe.status()
        if status != previous:
            print(time.strftime('%H:%M:%S'), status, flush=True)
            previous = status
        change = log.poll()
        if change:
            print(time.strftime('%H:%M:%S'), change, flush=True)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(.5, remaining))
    print(f'只读监听结束，共 {seconds} 秒 · {log.summary()}')


def cursor(u):
    p = w.POINT()
    if not u.GetCursorPos(c.byref(p)):
        raise c.WinError(c.get_last_error())
    return p.x, p.y


# Both probes are on blank ends of the bottom menu. Never infer support
# from an acknowledgement alone: the game must also render at the target.
PROBES = ((730, 851), (1363, 851))
HIT_TEST, GET_DIALOG_CODE, HOVER = 0x84, 0x87, 0x2A1


def hover_test(desk):
    bound = desk.target()
    if not bound or tuple(bound[1][-2:]) != SIZE:
        raise Halt('A single foreground 1600x900 client is required')
    hwnd, size = bound
    u = desk.u
    u.ChildWindowFromPointEx.argtypes = [w.HWND, w.POINT, w.UINT]
    u.ChildWindowFromPointEx.restype = w.HWND
    u.SendMessageTimeoutW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM,
                                       w.UINT, w.UINT, c.POINTER(c.c_size_t)]
    u.SendMessageTimeoutW.restype = w.LPARAM

    def origin():
        pt = w.POINT()
        if not u.ClientToScreen(hwnd, c.byref(pt)):
            raise Halt('No client origin')
        return pt.x, pt.y

    start, anchor = cursor(u), origin()

    def check():
        if desk.target() != bound:
            raise Halt('Game lost focus or window changed')
        if origin() != anchor:
            raise Halt('Client position changed')
        if cursor(u) != start:
            raise Halt('Physical cursor position changed')
        if any(desk.down(k) for k in (F9, 1, 2, 16, 17, 18)):
            raise Halt('F9 or manual input detected')

    def query(message, point):
        check()
        reply = c.c_size_t()
        if not u.SendMessageTimeoutW(hwnd, message, 0, point, 3, 120, c.byref(reply)):
            raise Halt('No window reply')
        return reply.value

    def plain(im, xy):
        x, y = xy
        r, g, b = im.crop((x-9, y-4, x+30, y+19)).getextrema()
        return r[0] > 35 and r[1] < 100 and g[1] < 122 and b[0] > 126

    def lobby():
        im = desk.frame(check)
        menu = ''.join(t for t, _ in desk.view.read(im, (732, 828, 1369, 890)))
        if not all(s in menu for s in ('战队', '基地')):
            raise Halt('Lobby menu not verified')
        return im

    for _ in range(2):
        baseline = lobby()
        if not all(plain(baseline, xy) for xy in PROBES):
            raise Halt('Probe areas obscured')
        time.sleep(.08)
    controls = [u.ChildWindowFromPointEx(hwnd, w.POINT(x, 820), 7) for x in (820, 941, 1050, 1183)]
    print('Child HWNDs for menu tabs:', sum(h not in (None, hwnd) for h in controls))
    for x, y in PROBES:
        sx, sy = anchor[0] + x, anchor[1] + y
        pos = (sx & 0xffff) | ((sy & 0xffff) << 16)
        if u.WindowFromPoint(w.POINT(sx, sy)) != hwnd or query(HIT_TEST, pos) != 1:
            raise Halt('Probe point is not in the game client')
    print('Client hit tests: 2/2. Dialog requests arrow keys:', bool(query(GET_DIALOG_CODE, 0) & 1))
    results = {}
    for mode in ('post', 'send', 'hover'):
        lobby()
        changed = [0, 0]
        for i in range(12):
            which = i // 6
            xy = PROBES[which]
            point = WindowInput.point(size, xy)
            check()
            if mode == 'post':
                desk.input.send(hwnd, WindowInput.MOVE, 0, point)
            else:
                query(WindowInput.MOVE, point)
                if mode == 'hover':
                    query(HOVER, point)
            time.sleep(.022)
            frame = desk.frame(check)
            if not plain(frame, xy) and plain(frame, PROBES[1-which]):
                changed[which] += 1
        results[mode] = tuple(changed)
        print(mode, 'target-only changes in 6 frames per side:', *changed)
    lobby()
    check()
    print('Window and system cursor positions unchanged. No button or key messages sent.')
    return results


def lobby_visible(desk, im):
    labels = desk.view.read(im, (732, 828, 1369, 890))
    names = dict(labels)
    return (all(name in names for name in ('精灵', '图鉴', '物品', '战队', '基地'))
            and abs(names['图鉴'][0] - 940) <= 10 and abs(names['图鉴'][1] - 858) <= 8)


def atlas_visible(desk, im):
    if not all(min(im.getpixel(p)) > 180 for p in [(102, 32), (115, 21), (115, 43)]):
        return False
    return all(term in ''.join(t for t, _ in desk.view.read(im, rect))
               for term, rect in [('图鉴', (1220, 23, 1500, 102)),
                                  ('图鉴等级', (1411, 708, 1589, 780))])


def menu_test(desk, action):
    # Explicitly limited to the two sides of the illustrated atlas menu.
    # A separate invocation is required for each transition.
    source, target, xy = {
        'atlas': (lobby_visible, atlas_visible, (939, 820)),
        'back': (atlas_visible, lobby_visible, (108, 32)),
    }[action]
    bound = desk.target()
    start = desk.mouse.pointer()

    def check():
        if not bound or desk.target() != bound or desk.down(F9):
            raise Halt('Game unavailable, focus changed or F9 pressed')

    for _ in range(2):
        if not source(desk, desk.frame(check)):
            raise Halt('Expected menu not verified')
        time.sleep(.07)
    if desk.mouse.pointer() != start or desk.mouse.busy(False):
        raise Halt('Manual input detected before click')
    desk.tap(xy, check)
    print('Cursor restored:', desk.mouse.pointer() == start)
    for _ in range(10):
        time.sleep(.18)
        if target(desk, desk.frame(check)):
            print('Menu transition verified:', action)
            return
    raise Halt('No destination confirmation. No retry.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--hover', action='store_true', help='Check two fixed lobby regions without clicking or pressing keys')
    modes.add_argument('--menu', choices=('atlas', 'back'), help='Physically click the verified atlas or back button once')
    modes.add_argument('--watch', type=int, nargs='?', const=10, metavar='SECONDS',
                       help='Read window status and receipt summaries for 1-300 seconds (default 10)')
    parser.add_argument('--package', type=Path, help='Read .autobattle logs from this package with --watch')
    args = parser.parse_args()
    if args.watch is not None:
        if not 1 <= args.watch <= 300:
            parser.error('--watch requires 1-300 seconds')
        return watch(args.watch, args.package or Path(__file__).resolve().parents[1])
    if args.package:
        parser.error('--package requires --watch')
    if args.hover or args.menu:
        d = Desktop(mouse=True) if args.menu else Desktop()
        try:
            if args.menu:
                menu_test(d, args.menu)
            else:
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
