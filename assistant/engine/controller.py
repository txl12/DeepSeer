"""Run with a separate Windows Python process. No interaction until explicitly armed."""
import argparse
import ctypes as c
from ctypes import wintypes as w
import json
import subprocess
import sys
import time

from autobattle import HOME, EVENT

PROFILE = HOME / 'buttons.json'
MAX_AGE = 4.0
PANEL_TIMEOUT = 20.0


def seer_buttons():
    """Client coordinates for the 1600 x 900 NewSeer layout only."""
    buttons = {}
    for phase, left in [('ban', 955), ('starter', 163), ('lineup', 163)]:
        for i in range(12):
            xy = [left + 159 * (i % 4), 320 + 185 * (i // 4)]
            buttons[f'{phase}:{i+1}'] = [dict(xy=xy, panel='draft')]
    for i, x in enumerate((384, 642, 900, 1158, 132), 1):
        buttons[f'slot:{i}'] = [dict(xy=[x, 794], panel='skills')]
    for i in range(6):
        pick = dict(xy=[130 + 219 * i, 788], panel='bench')
        buttons[f'replace-bench:{i+1}'] = [pick]
        buttons[f'fight-bench:{i+1}'] = [dict(xy=[1380, 818], panel='skills'), pick]
    return buttons


def panel_matches(panel, rgb):
    # Require several independent landmarks. Animations, overlays and disabled
    # battle menus should not receive a click while the HUD is transitioning.
    def blue(x, y):
        r, g, b = rgb(x, y)
        return b > 155 and b - r > 65 and g > r + 25

    if panel == 'draft':
        def frame(x, y):
            r, g, b = rgb(x, y)
            return b > 140 and b - r > 55 and b > g
        return all(sum(any(frame(x, y) for y in range(411, 416))
                       for x in row) >= 2 for row in ((130, 300, 460, 620), (924, 1080, 1250, 1400)))
    # During the previous turn's animation even the disabled bar is blue.
    # Wait for white digits inside the central dark countdown disk.
    if sum(max(rgb(x, 292)) < 170 for x in (752, 760, 840, 848)) < 3:
        return False
    if sum(min(rgb(x, y)) > 218 for y in (264, 278, 292, 308, 320)
           for x in (780, 790, 800, 810, 820)) < 2:
        return False
    skill_bar = sum(blue(x, 770) for x in (315, 573, 831, 1089)) >= 3
    if panel == 'skills':
        return skill_bar
    if panel == 'bench':
        return (not skill_bar and sum(max(rgb(x, 840)) < 115
                for x in (55, 274, 493, 712, 931, 1150)) >= 5
                and sum(max(rgb(x, 770)) > 120 for x in (66, 285, 504, 723, 942, 1161)) >= 3)
    return False


class Desktop:
    def __init__(self):
        u = self.u = c.WinDLL('user32', use_last_error=True)
        u.GetForegroundWindow.restype = w.HWND
        u.WindowFromPoint.argtypes = [w.POINT]
        u.WindowFromPoint.restype = w.HWND
        u.GetAncestor.argtypes = [w.HWND, w.UINT]
        u.GetAncestor.restype = w.HWND
        u.GetWindowTextW.argtypes = u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
        u.GetClientRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
        u.ClientToScreen.argtypes = u.ScreenToClient.argtypes = [w.HWND, c.POINTER(w.POINT)]
        u.GetDC.argtypes = [w.HWND]
        u.GetDC.restype = w.HDC
        u.ReleaseDC.argtypes = [w.HWND, w.HDC]
        self.pixel = c.windll.gdi32.GetPixel
        self.pixel.argtypes = [w.HDC, c.c_int, c.c_int]
        u.SetProcessDPIAware()

    def down(self, vk):
        return bool(self.u.GetAsyncKeyState(vk) & 0x8000)

    def window(self):
        u = self.u
        hwnd = u.GetForegroundWindow()
        title, cls, rect = c.create_unicode_buffer(1024), c.create_unicode_buffer(256), w.RECT()
        if not (hwnd and u.GetWindowTextW(hwnd, title, len(title))
                and u.GetClassNameW(hwnd, cls, len(cls)) and u.GetClientRect(hwnd, c.byref(rect))):
            return None, None
        return hwnd, [title.value, cls.value, rect.right, rect.bottom]

    def point(self, hwnd, size, xy=None):
        u, p = self.u, w.POINT()
        if xy is None:
            if not u.GetCursorPos(c.byref(p)) or not u.ScreenToClient(hwnd, c.byref(p)):
                raise RuntimeError('不能读取鼠标坐标')
        else:
            p.x, p.y = xy
        if not (0 <= p.x < size[-2] and 0 <= p.y < size[-1]):
            raise RuntimeError('坐标超出游戏窗口')
        client = [p.x, p.y]
        if (not u.ClientToScreen(hwnd, c.byref(p))
                or u.GetAncestor(u.WindowFromPoint(p), 2) != hwnd):
            raise RuntimeError('目标被遮挡')
        return client, p

    def color(self, point):
        dc = self.u.GetDC(None)
        try:
            rgb = self.pixel(dc, point.x, point.y)
            if rgb < 0:
                raise RuntimeError('无法检查按钮颜色')
            return [(rgb >> shift) & 255 for shift in (0, 8, 16)]
        finally:
            self.u.ReleaseDC(None, dc)

    def click(self, hwnd, size, step, valid):
        if 'panel' in step:
            def rgb(x, y):
                return self.color(self.point(hwnd, size, [x, y])[1])
            print('等待面板', step['panel'])
            while True:
                if not valid():
                    raise RuntimeError('等待面板时停止或建议已失效')
                if panel_matches(step['panel'], rgb):
                    time.sleep(.08)
                    if valid() and panel_matches(step['panel'], rgb):
                        break
                time.sleep(.06)
        _, p = self.point(hwnd, size, step['xy'])
        if step.get('guard'):
            xy, expected = step['guard']
            actual = self.color(self.point(hwnd, size, xy)[1])
            if any(abs(a - b) > 18 for a, b in zip(expected, actual)):
                raise RuntimeError('界面颜色变化')
        if any(self.down(k) for k in (1, 2, 16, 17, 18)) or not self.u.SetCursorPos(p.x, p.y):
            raise RuntimeError('鼠标或修饰键被占用')
        cursor = w.POINT()
        if (not valid() or self.window() != (hwnd, size) or not self.u.GetCursorPos(c.byref(cursor))
                or (cursor.x, cursor.y) != (p.x, p.y)
                or self.u.GetAncestor(self.u.WindowFromPoint(cursor), 2) != hwnd):
            raise RuntimeError('操作已取消')
        self.u.mouse_event(2, 0, 0, 0, 0)
        try:
            time.sleep(.065)
        finally:
            self.u.mouse_event(4, 0, 0, 0, 0)
        print('已点击', step['xy'])


def record(desktop, profile, key):
    print('切到游戏。F5 可取一个稳定颜色作下一步校验，F6 记下点击位置，F7 保存，F9 放弃。')
    steps, guard = [], None
    while True:
        time.sleep(.03)
        if desktop.down(0x78):
            return
        if desktop.down(0x76) and steps:
            profile['buttons'][key] = steps
            temp = PROFILE.with_suffix('.tmp')
            temp.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(PROFILE)
            print('已保存', key, len(steps), '步')
            return
        vk = next((v for v in (0x74, 0x75) if desktop.down(v)), None)
        if not vk:
            continue
        hwnd, size = desktop.window()
        if not hwnd or size != profile.setdefault('window', size):
            raise RuntimeError('窗口与原配置不一致')
        xy, point = desktop.point(hwnd, size)
        if vk == 0x74:
            guard = [xy, desktop.color(point)]
            print('颜色检查点', xy)
        else:
            steps.append(dict(xy=xy, guard=guard))
            guard = None
            print('第', len(steps), '步', xy)
        while desktop.down(vk):
            time.sleep(.02)


def latest():
    try:
        return json.loads(EVENT.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def execute(event, profile, desktop, hwnd, seen, valid):
    plan = event['plan']
    token = tuple(plan['token'])
    if token in seen:
        return
    buttons = profile['buttons']
    if plan.get('batch'):
        steps = [s for k in plan['batch'] for s in buttons[k]] if all(
            k in buttons for k in plan['batch']) else None
    else:
        steps = next((buttons[k] for k in plan['keys'] if k in buttons), None)
    if not steps:
        raise RuntimeError('未录制该动作')
    seen.add(token)  # Even a partially executed sequence must never restart.
    for step in steps:
        deadline = time.perf_counter() + .35
        while time.perf_counter() < deadline:
            if not valid():
                raise RuntimeError('已停止或建议失效')
            time.sleep(.02)
        desktop.click(hwnd, profile['window'], step, valid)
    return True


def same_session(previous, current):
    # Draft session_id and battle_id can differ. Only allow that transition once.
    if previous is None or previous == current:
        return True
    return previous[0] == current[0] and previous[1] == 'draft' and current[1] == 'battle'


def still_valid(desktop, target, event, timeout=MAX_AGE):
    return (not desktop.down(0x78) and desktop.window() == target
            and 0 <= time.perf_counter() - event['at'] <= timeout and latest() == event)


def run(desktop, profile, live, auto=False):
    seen = set()
    hwnd = previous = session = None
    armed = time.perf_counter()
    held = desktop.down(0x77)
    if auto:
        print('单局托管待命：赛尔号前台收到新建议时自动启用。F9 取消，F8 重新启用。')
    else:
        print('仅预览' if not live else '切到目标游戏窗口按 F8 启用，F9 停止。只执行启用后收到的新建议。')
    while True:
        time.sleep(.03)
        pressed = desktop.down(0x77)
        if desktop.down(0x78) or (hwnd and desktop.window() != (hwnd, profile['window'])):
            if hwnd or auto:
                print('已暂停')
            auto = False
            hwnd = None
        elif live and not hwnd and pressed and not held:
            target, size = desktop.window()
            if profile.get('preset') and target and size[0] == '赛尔号' and size[2:] == [1600, 900]:
                profile['window'] = size
            if target and size == profile.get('window'):
                auto = False
                hwnd, armed = target, time.perf_counter()
                session = None
                print('已启用')
            else:
                print('窗口标题、类型或尺寸不匹配')
        held = pressed
        event = latest()
        if event == previous:
            continue
        previous = event
        if event.get('end') and event['at'] >= armed:
            auto = False
            hwnd = None
            print('对局结束或数据中断，已停止')
        plan = event.get('plan')
        if profile.get('preset') and event.get('alternative'):
            plan = event['alternative']
            print('预设不使用道具或空过，采用模型备选')
        elif profile.get('preset') and plan and plan['keys'][0].split(':')[0] in ('item', 'pass'):
            plan = None
        if not plan and event.get('reason'):
            print('跳过', event['reason'])
        if not plan or event['at'] < armed:
            continue
        if auto:
            target, size = desktop.window()
            if not target or size[0] != '赛尔号' or size[2:] != [1600, 900]:
                print('跳过：请保持赛尔号在前台，游戏内容区需为 1600×900')
                continue
            profile['window'] = size
            hwnd, auto = target, False
            print('已自动启用本局，按 F9 停止')
        if plan.get('network_gap'):
            print('网络曾缺段，当前双方状态、队伍与合法动作已核对，建议可能受影响')
        print(plan['token'][1:], plan['label'], plan.get('batch') or plan['keys'], flush=True)
        if not hwnd:
            continue
        bid, phase, _ = plan['token']
        current = (event['worker'], 'battle' if phase in ('fight', 'replace') else 'draft', bid)
        if not same_session(session, current):
            hwnd = None
            print('已切换对局或推理进程，托管停止')
            continue
        session = current

        def valid():
            timeout = PANEL_TIMEOUT if profile.get('preset') and current[1] == 'battle' else MAX_AGE
            return still_valid(desktop, (hwnd, profile['window']), event, timeout)
        try:
            if execute(dict(event, plan=plan), profile, desktop, hwnd, seen, valid):
                print('已发送点击，等待游戏结算')
        except RuntimeError as error:
            hwnd = None
            print('已暂停', error)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--auto-once', action='store_true', help='预设模式在前台新建议到来时自动启用一局')
    parser.add_argument('--start-assistant', action='store_true', help='先准备控制器，再打开同目录助手')
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--record', metavar='KEY')
    mode.add_argument('--live', action='store_true')
    mode.add_argument('--seer1600', action='store_true', help='使用赛尔号 1600×900 预设，仍需 F8')
    args = parser.parse_args()
    if args.auto_once and not args.seer1600:
        parser.error('--auto-once 仅适用于 --seer1600')
    HOME.mkdir(exist_ok=True)
    desktop = Desktop()
    profile = json.loads(PROFILE.read_text(encoding='utf-8')) if PROFILE.exists() else {'buttons': {}}
    if args.record:
        return record(desktop, profile, args.record)
    if args.seer1600:
        profile = dict(preset=True, buttons=seer_buttons())
    if args.live and not profile['buttons']:
        parser.error('请先用 --record 录制动作')
    lock = HOME / 'listening'
    try:
        lock.touch(exist_ok=False)
    except FileExistsError:
        parser.error('已有控制器，若上次异常退出请先确认已关闭并删除 .autobattle/listening')
    try:
        if args.start_assistant:
            root = HOME.parent
            subprocess.Popen([str(root / 'app' / 'SeerAssistant.exe')], cwd=root)
        run(desktop, profile, args.live or args.seer1600, args.auto_once)
    finally:
        lock.unlink(missing_ok=True)
        EVENT.unlink(missing_ok=True)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
    sys.stderr.reconfigure(encoding='utf-8')
    try:
        main()
    except KeyboardInterrupt:
        pass
