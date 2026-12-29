"""One cancellable input thread inside the assistant's own inference worker."""
import ctypes as c
from ctypes import wintypes as w
import time
import threading
from pathlib import Path

from autobattle import DRAFT, decision_round, plan_for, receipt

from vision import (SIZE, SKILLS, View, bar, competitive, countdown, draft_board,
                    draft_slot, medicine, draft_dialog, draft_question, practice_banner,
                    ranked_button, visible_round)

F8, F9 = 0x77, 0x78


class Halt(Exception):
    """A stale snapshot or manual intervention cancelled the pending input."""


class Pilot:
    def __init__(self, root, queue_match=False, *, desktop=None, threaded=True):
        self.root = Path(root) / '.autobattle'
        self.root.mkdir(exist_ok=True)
        self.logfile = self.root / 'sports.log'
        if self.logfile.exists():
            self.logfile.replace(self.root / 'previous.log')
        self.logfile.write_text('', encoding='utf-8')
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.pending = None
        self.sent = {}
        self.confirmed = set()
        self.status = ''
        self.bound = None
        self.paused = False
        self.queue_match = queue_match
        self.started = False
        self.session = None
        self.last_turn = 0
        self.desk = desktop if desktop is not None else Desktop()
        mode = '练习赛匹配' if queue_match == 'practice-match' else '竞技匹配' if queue_match else '手动开局'
        self.note('助手已就绪，等待' + mode)
        self.thread = None
        if threaded:
            self.thread = threading.Thread(target=self.run, daemon=True, name='DeepSeer input')
            self.thread.start()

    def note(self, text):
        # stdout is reserved for the JSON protocol used by the C# assistant.
        with self.lock:
            if text == self.status:
                return
            self.status = text
            try:
                with self.logfile.open('a', encoding='utf-8') as out:
                    out.write(time.strftime('%H:%M:%S ') + text + '\n')
            except OSError:
                pass

    def cancel(self):
        self.pending = None

    def duplicate_group(self, msg):
        # The recorder can repeat the whole 12-pet snapshot while the group
        # is being clicked. Interrupt the group only if its board changed.
        job = self.pending
        if not job or job[0].phase not in DRAFT or msg.get('type') != 'bp_snapshot':
            return False
        plan = job[0]
        bp = msg.get('bp') or {}
        if (msg.get('source') == 'screen' or bp.get('rule_mode') != 'sports'
                or bp.get('partial') or bp.get('missing')
                or bp.get('session_id') != plan.battle or bp.get('phase') != plan.phase):
            return False
        bag = bp.get('opponent_pool' if plan.phase == 'ban' else 'my_bag', [])
        grid = {p.get('slot'): p.get('catch_time') for p in bag}
        picked = set(bp.get('my_bans' if plan.phase == 'ban' else 'my_lineup') or [])
        if plan.phase == 'starter' and bp.get('my_starter'):
            return False
        return (len(grid) == 12 and picked.isdisjoint(plan.ids)
                and all(grid.get(s) == key for s, key in zip(plan.slots, plan.ids)))

    def before(self, msg):
        if not self.duplicate_group(msg):
            self.cancel()

    def pause(self, reason):
        self.paused = True
        self.queue_match = False
        self.cancel()
        self.note('暂停 · ' + reason)

    def close(self):
        self.stop.set()
        self.cancel()
        if self.thread and self.thread != threading.current_thread():
            self.thread.join(timeout=1)

    def observe(self, msg, result, received):
        # Synchronous, small and fail-closed. No Windows calls on the model thread.
        try:
            if self.duplicate_group(msg):
                return
            self.cancel()
            self._observe(msg, result, received)
        except Exception as error:
            self.note('自动操作已跳过 · ' + type(error).__name__)

    def _observe(self, msg, result, received):
        if self.stop.is_set():
            return
        for key, plan in self.sent.copy().items():
            if key not in self.confirmed:
                verdict = receipt(plan, msg)
                if verdict:
                    self.confirmed.add(key)
                    self.note(f'{plan.phase} {plan.server_round or plan.turn} {plan.label} · {verdict}')
        kind = msg.get('type')
        if kind == 'source_lost' or result.get('type') == 'end' or msg.get('battle', {}).get('result'):
            self.note('本局结束或通信中断，托管停止')
            self.stop.set()
            return
        if kind not in ('bp_snapshot', 'battle_snapshot'):
            return
        # Any actual draft or battle rules out starting a second match.
        self.started = True
        self.queue_match = False
        draft = kind == 'bp_snapshot'
        data = msg['bp' if draft else 'battle']
        if data.get('rule_mode') != 'sports' or msg.get('source') == 'screen':
            self.note('模式未确认为竞技，跳过')
            return
        bid = data.get('session_id' if draft else 'battle_id')
        if not bid:
            return
        if self.session is not None:
            was_draft, old_id = self.session
            if bid != old_id or (draft and not was_draft):
                self.note('对局已变化，托管停止')
                self.stop.set()
                return
        self.session = (draft, bid)
        if self.paused:
            return
        if result.get('type') != 'advice':
            self.note(result.get('status', '等待决策'))
            return
        if (not draft and result.get('top') and result['top'][0].get('action_type') == 'pass'):
            turn = decision_round(data['turns'], result['turn'])
            self.note(f'fight {turn} · 模型建议空过，等待结算')
            return
        plan = plan_for(msg, result)
        if not plan:
            self.note('跳过 · 快照、合法动作或槽位不完整')
            return
        if not draft:
            if plan.turn < self.last_turn:
                return
            self.last_turn = plan.turn
        if plan.key in self.sent:
            return
        self.pending = (plan, received)

    def guard(self, job=None):
        if self.stop.is_set() or self.paused:
            raise Halt()
        if self.desk.down(F9):
            self.pause('F9')
            raise Halt()
        if self.bound != self.desk.window():
            self.pause('游戏失焦或尺寸改变')
            raise Halt()
        if job is None:
            if self.started:
                raise Halt()
        elif job is not self.pending or time.perf_counter()-job[1] > 20:
            raise Halt()
        return True

    def claim(self, job):
        self.guard(job)
        plan = job[0]
        if plan.key in self.sent:
            raise Halt()
        self.sent[plan.key] = plan

    def tick(self):
        if self.desk.down(F9):
            self.pause('F9')
            return
        if self.paused:
            if self.desk.down(F8) and self.desk.target():
                self.paused = False
                self.bound = self.desk.target()
                self.note('已恢复，等待下一条建议')
            return
        if not self.bound:
            self.bound = self.desk.target()
            if not self.bound:
                return
        if self.desk.window() != self.bound:
            if self.started:
                self.pause('游戏失焦或尺寸改变')
            else:
                self.bound = None
            return
        if self.queue_match and not self.started:
            if self.desk.queue_once(self.guard, self.note, self.queue_match):
                self.queue_match = False
            return
        job = self.pending
        if not job:
            return
        plan = job[0]
        try:
            self.guard(job)
            if plan.key in self.sent:
                return
            self.note(f'{plan.phase} {plan.server_round or plan.turn} · {plan.label} · 等待面板')
            self.desk.play(plan, lambda: self.guard(job), lambda: self.claim(job), self.note)
        except Halt:
            if job is self.pending and not self.paused:
                self.note('本回合面板未就绪或已超时')
        finally:
            if job is self.pending:
                self.pending = None

    def run(self):
        try:
            while not self.stop.wait(.04):
                try:
                    self.tick()
                except Halt:
                    continue
                except Exception as exc:
                    self.pause(str(exc)[:55] or type(exc).__name__)
        finally:
            self.desk.close()


def pixels(image):
    data = image.load()
    return lambda x, y: data[x, y]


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
        u.SetProcessDPIAware()
        self.view = View()

    def down(self, vk):
        # Also notice a short stop key press between two image captures.
        return bool(self.u.GetAsyncKeyState(vk) & (0x8001 if vk == F9 else 0x8000))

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

    def target(self):
        hwnd, size = self.window()
        return (hwnd, size) if size == ['赛尔号', 'UnityWndClass', *SIZE] else None

    def close(self):
        self.view.close()

    def frame(self, guard):
        guard()
        bound = self.target()
        point = w.POINT()
        if not bound or not self.u.ClientToScreen(bound[0], c.byref(point)):
            raise Halt()
        image = self.view.crop(point.x, point.y)
        guard()
        if self.window() != bound or image.size != SIZE:
            raise Halt()
        return image

    def press(self, bound, xy, guard, claim=None, swipe=False):
        guard()
        u = self.u
        _, point = self.point(*bound, xy)
        if any(self.down(k) for k in (1, 2, 16, 17, 18)) or not u.SetCursorPos(point.x, point.y):
            raise RuntimeError('鼠标或修饰键被占用')
        time.sleep(.045)
        cursor = w.POINT()
        guard()
        if (self.window() != bound or not u.GetCursorPos(c.byref(cursor))
                or (cursor.x, cursor.y) != (point.x, point.y)
                or u.GetAncestor(u.WindowFromPoint(cursor), 2) != bound[0] or self.down(1)):
            raise RuntimeError('鼠标位置改变，操作已取消')
        if claim:
            claim()
        u.mouse_event(2, 0, 0, 0, 0)
        try:
            time.sleep(.075)
            if swipe:
                for i in range(1, 21):
                    guard()
                    _, p = self.point(*bound, (xy[0], xy[1]-min(320, xy[1]-100)*i//20))
                    if not u.SetCursorPos(p.x, p.y):
                        raise Halt()
                    time.sleep(.018)
        finally:
            u.mouse_event(4, 0, 0, 0, 0)

    def tap(self, xy, guard, claim=None, swipe=False):
        guard()
        bound = self.target()
        if not bound:
            raise Halt()
        self.press(bound, xy, guard, claim, swipe)

    def queue_once(self, guard, note, mode):
        practice = mode == 'practice-match'
        name = '练习赛' if practice else '排位'
        detect = practice_banner if practice else ranked_button
        for _ in range(2):
            image = self.frame(guard)
            rgb = pixels(image)
            if not (competitive(rgb) and detect(rgb)):
                note(f'等待{name}匹配按钮，其他模式不点击')
                time.sleep(.28)
                return False
            if _ == 0:
                note(f'已识别{name}，准备单次匹配')
                time.sleep(.85)
        self.tap((1398, 645), guard)
        note(f'已点击{name}匹配，本次不再排队')
        return True

    def wait_panel(self, guard, detect, timeout=18):
        deadline = time.perf_counter() + timeout
        previous = None
        while time.perf_counter() < deadline:
            image = self.frame(guard)
            found = detect(image)
            if found and found == previous:
                return image, found
            previous = found
            time.sleep(.055)
        raise Halt()

    def draft(self, plan, guard, claim, note):
        expected = {'ban': '禁止', 'starter': '首发', 'lineup': '出战'}[plan.phase]

        def ready(image):
            if draft_board(pixels(image)):
                return True
            header = self.view.read(image, (670, 90, 930, 239))
            return expected in ''.join(t for t, _ in header)

        self.wait_panel(guard, ready)
        # Allow the phase transition to finish before selecting a group.
        time.sleep(.24)
        for i, slot in enumerate(plan.slots):
            xy = draft_slot(plan.phase, slot)
            self.tap(xy, guard, claim if i == 0 else None)
            note(f'{plan.phase} 已点击第 {slot} 格')
            time.sleep(.105)
        # Do not click during the opening animation. A click can reach Unity
        # before the button is enabled even if the text is already visible.
        time.sleep(.21)
        clicks = 0
        for i in range(16):
            image = self.frame(guard)
            if not draft_dialog(pixels(image)):
                if clicks:
                    note(f'{plan.phase} 确认框已关闭，等待回执')
                    return
                time.sleep(.11)
                continue
            lines = self.view.read(image, (467, 397, 1133, 508), 2 if i % 2 == 0 else 1)
            question = ''.join(t for t, _ in lines)
            if not draft_question(plan.phase, question):
                time.sleep(.1)
                continue
            if not draft_dialog(pixels(self.frame(guard))):
                return
            if clicks >= 2:
                break
            self.tap((937, 609), guard)
            clicks += 1
            note(f'{plan.phase} 已点击确认，等待回执')
            time.sleep(.39)
        note(f'{plan.phase} 确认框未通过检查，等待回执')

    def read_turn(self, image, guard, *, strict=False):
        for scale in ((4, 3) if strict else (4,)):
            shown = visible_round(self.view.read(image, (737, 74, 860, 112), scale))
            guard()
            if shown:
                return shown
        return None

    def same_round(self, image, plan, guard, note):
        shown = self.read_turn(image, guard, strict=True)
        if not shown or shown != plan.server_round:
            note('当前画面无法确认为建议回合，停止重试')
            return False
        return True

    def ready_turn(self, plan, guard, menu, note):
        # The server can settle a turn several seconds before Unity finishes
        # playing the animation. Never throw away the upcoming turn for this.
        deadline = time.perf_counter() + 18
        waiting = False
        while time.perf_counter() < deadline:
            guard()
            image, panel = self.wait_panel(guard, menu, timeout=deadline-time.perf_counter())
            if not plan.server_round:
                return panel
            shown = self.read_turn(image, guard, strict=waiting)
            if shown == plan.server_round or (shown is None and not waiting):
                return panel
            if shown and shown > plan.server_round:
                note(f'画面第 {shown} 回合，已丢弃第 {plan.server_round} 回合旧建议')
                return None
            if not waiting:
                note(f'动画还在第 {shown} 回合，等待第 {plan.server_round} 回合')
                waiting = True
            time.sleep(.08)
        raise Halt()

    def open_bench(self, plan, panel, guard, note):
        if panel == 'bench':
            return True
        if plan.phase == 'replace':
            self.wait_panel(guard, lambda im: bar(pixels(im)) == 'bench', 3)
            return True
        for attempt in range(2):
            self.tap((1380, 818), guard)
            note('重试打开精灵栏' if attempt else '已点击精灵，等待换宠面板')
            # Never toggle a panel that has already started opening.
            consecutive = 0
            for _ in range(7):
                time.sleep(.065)
                image = self.frame(guard)
                panel = bar(pixels(image))
                consecutive = consecutive + 1 if panel == 'bench' else 0
                if consecutive == 2:
                    return True
            if panel != 'skills' or not self.same_round(image, plan, guard, note):
                return False
        note('精灵栏未打开，未点击头像')
        return False

    def switch_pet(self, plan, guard, claim, note):
        # Only this job may retry. Waiting, a new snapshot, F9 or lost focus
        # invalidates guard(), even in the middle of a press or drag.
        xy = (75 + 219 * (plan.slots[0]-1), 773)
        for attempt, gesture in enumerate(('双击', '上滑', '双击')):
            if attempt:
                time.sleep(.46)
                image = self.frame(guard)
                if bar(pixels(image)) != 'bench':
                    return
                if not self.same_round(image, plan, guard, note):
                    return
                if bar(pixels(self.frame(guard))) != 'bench':
                    return
            guard()
            if gesture == '双击':
                self.tap(xy, guard, claim if attempt == 0 else None)
                time.sleep(.04)
                guard()
                self.tap(xy, guard)
            else:
                self.tap(xy, guard, swipe=True)
            prefix = f'重试 {attempt}/2 · ' if attempt else ''
            note(f'{prefix}已{gesture} {plan.label} 第 {plan.slots[0]} 格头像，等待回执')
        time.sleep(.55)
        if bar(pixels(self.frame(guard))) == 'bench':
            note('换宠重试已达上限，未确认切换，等待新建议')

    def use_item(self, plan, guard, claim, note):
        self.tap((1500, 736), guard)
        note('已点击道具，等待药品栏')
        sent = 0
        previous = None
        for i in range(10):
            time.sleep(.16)
            image = self.frame(guard)
            rgb = pixels(image)
            if not countdown(rgb):
                if sent:
                    return
                continue
            if sent and bar(rgb) in ('skills', 'bench'):
                return
            lines = self.view.read(image, (20, 480, 1330, 875), 2, 188 if i % 2 else None)
            xy = medicine(lines, plan.ids[0])
            if not xy:
                continue
            if sent:
                if max(abs(a-b) for a, b in zip(xy, previous)) > 15:
                    return
                if not self.same_round(image, plan, guard, note):
                    return
            if not countdown(pixels(self.frame(guard))):
                return
            self.tap(xy, guard, claim if not sent else None, swipe=True)
            note(('重试一次 · ' if sent else '') + f'已上滑 {plan.label}，等待回执')
            if sent:
                return
            sent, previous = 1, xy
            time.sleep(.6)
        if not sent:
            note('未定位到唯一的对应药品，未滑动')

    def play(self, plan, guard, claim, note):
        if plan.phase in DRAFT:
            return self.draft(plan, guard, claim, note)

        def menu(image):
            rgb = pixels(image)
            panel = bar(rgb)
            if panel in ('skills', 'bench'):
                return panel
            if panel:
                # Special skill palettes can change the blue background.
                labels = ''.join(t for t, _ in self.view.read(image, (1320, 690, 1578, 862)))
                if '精灵' in labels and '道具' in labels:
                    return 'skills'
            return None

        panel = self.ready_turn(plan, guard, menu, note)
        if not panel:
            return
        if plan.kind == 'switch':
            if self.open_bench(plan, panel, guard, note):
                self.switch_pet(plan, guard, claim, note)
            return
        elif plan.kind == 'skill' and panel == 'skills':
            xy = (SKILLS[plan.slots[0]-1], 794)
            self.tap(xy, guard, claim)
        elif plan.kind == 'item' and panel == 'skills':
            return self.use_item(plan, guard, claim, note)
        else:
            raise Halt()
        note(f'已点击 {plan.label} 第 {plan.slots[0]} 格，等待回执')
