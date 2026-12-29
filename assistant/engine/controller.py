"""One cancellable input thread inside the assistant's own inference worker."""
import ctypes as c
from ctypes import wintypes as w
import json
import time
import threading
from pathlib import Path

from autobattle import DRAFT, plan_for, receipt

SIZE = (1600, 900)
F8, F9 = 0x77, 0x78


class Halt(Exception):
    """A stale snapshot or manual intervention cancelled the pending input."""


class Pilot:
    def __init__(self, root, queue_match=False, *, desktop=None, threaded=True):
        self.root = Path(root) / '.autobattle'
        self.root.mkdir(exist_ok=True)
        self.logfile = self.root / 'sports.log'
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
        self.note('助手已就绪，等待竞技匹配' if queue_match else '助手已就绪，等待竞技对局')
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
        self.cancel()
        try:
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
                    self.note(f'{plan.phase} {plan.turn} {plan.label} · {verdict}')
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
            if (draft or not was_draft) and self.session != (draft, bid):
                self.note('对局已变化，托管停止')
                self.stop.set()
                return
        self.session = (draft, bid)
        if self.paused:
            return
        if result.get('type') != 'advice':
            self.note(result.get('status', '等待决策'))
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
            if self.desk.queue_once(self.guard, self.note):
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
            self.note(f'{plan.phase} {plan.turn} · {plan.label} · 等待面板')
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
