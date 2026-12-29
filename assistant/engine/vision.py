"""Local Chinese OCR and guarded input for the foreground Seer client."""
import asyncio
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import sys
import time
import unicodedata
import re
import subprocess
import json
import sqlite3
import os
import argparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.vision'))
from PIL import ImageGrab, ImageOps
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
from winrt.windows.storage.streams import DataWriter

from controller import Desktop, HOME, EVENT, latest, seer_buttons, same_session


def countdown(image):
    # Only visible while the game is accepting a decision.
    rgb = image.getpixel
    dark = sum(max(rgb((x, 292))) < 170 for x in (752,760,840,848))
    white = sum(min(rgb((x,y))) > 216 for y in range(261,326,5) for x in range(776,826,5))
    return dark >= 3 and 4 <= white <= 100


def match_name(expected, text):
    expected, text = normalize(expected), normalize(text)
    return len(expected) >= 2 and (expected == text or
        (len(text) >= 4 and expected.endswith(text)))


def normalize(text):
    return ''.join(ch for ch in unicodedata.normalize('NFKC', text) if ch.isalnum())


class Vision(Desktop):
    def __init__(self):
        super().__init__()
        self.ocr = OcrEngine.try_create_from_language(Language('zh-Hans-CN'))
        if not self.ocr:
            raise RuntimeError('请安装 Windows 简体中文 OCR')
        self.loop = asyncio.new_event_loop()
        self.bound = None
        self.buttons = seer_buttons()
        self.names = {}
        self.sent = False

    def load_names(self):
        release = (ROOT/'active').read_text(encoding='utf-8-sig').strip()
        db = ROOT/release/'engine/scripts/data/processed/seer_unity.sqlite'
        with sqlite3.connect(db.as_uri()+'?mode=ro', uri=True) as connection:
            self.names = dict(connection.execute('SELECT id,name FROM monsters'))

    def bind(self):
        hwnd, size = self.window()
        if not hwnd or size[0] != '赛尔号' or size[2:] != [1600, 900]:
            raise RuntimeError('请将 1600×900 赛尔号窗口置于前台')
        if self.bound is not None and self.bound != (hwnd, size):
            raise RuntimeError('游戏窗口已更换')
        self.bound = (hwnd, size)
        return self.bound

    def valid(self):
        return not self.down(0x78) and self.bound == self.window()

    def frame(self):
        hwnd, size = self.bind()
        point = w.POINT()
        if not self.u.ClientToScreen(hwnd, c.byref(point)):
            raise RuntimeError('无法获取游戏客户区')
        x, y = point.x, point.y
        frame = ImageGrab.grab((x, y, x+size[2], y+size[3]), all_screens=True)
        if not self.valid():
            raise RuntimeError('窗口失焦或已停止')
        return frame

    async def recognize(self, image):
        writer = DataWriter()
        writer.write_bytes(image.convert('RGBA').tobytes('raw', 'BGRA'))
        with SoftwareBitmap(BitmapPixelFormat.BGRA8, image.width, image.height) as bitmap:
            bitmap.copy_from_buffer(writer.detach_buffer())
            return await self.ocr.recognize_async(bitmap)

    def read(self, frame, rect, scale=2, threshold=None):
        x, y, right, bottom = rect
        image = frame.crop(rect)
        if threshold:
            image = ImageOps.grayscale(image).point(lambda p: 0 if p >= threshold else 255)
        if scale != 1:
            image = image.resize((image.width*scale, image.height*scale))
        result = self.loop.run_until_complete(self.recognize(image))
        lines = []
        for line in result.lines:
            boxes = [word.bounding_rect for word in line.words]
            if not boxes:
                continue
            left = min(b.x for b in boxes)
            top = min(b.y for b in boxes)
            width = max(b.x+b.width for b in boxes) - left
            height = max(b.y+b.height for b in boxes) - top
            lines.append((normalize(line.text), [int(x+(left+width/2)/scale), int(y+(top+height/2)/scale)]))
        return lines

    def tap(self, xy, valid=None):
        self.click(*self.bound, dict(xy=xy), valid or self.valid)
        self.sent = True

    def swipe_up(self, xy, valid):
        x, y = xy
        if not (40 <= x < 1560 and 210 <= y <= 865) or not valid():
            raise RuntimeError('滑动位置无效')
        u = self.u
        def move(i):
            _, point = self.point(*self.bound, [x, y-i*10])
            if not valid() or not u.SetCursorPos(point.x, point.y):
                raise RuntimeError('滑动已中止')
        move(0)
        time.sleep(.06)
        if not valid() or self.down(1):
            raise RuntimeError('鼠标忙或动作失效')
        u.mouse_event(2,0,0,0,0)
        try:
            for i in range(1, 17):
                time.sleep(.018)
                move(i)
        finally:
            u.mouse_event(4,0,0,0,0)
        self.sent = True
        print('已上滑药剂', xy)

    def enter_wild(self):
        marks = self.read(self.frame(), (1020, 805, 1225, 852))
        if len(marks) != 1 or marks[0][0] != '狂野模式':
            raise RuntimeError('请打开巅峰模式选择页，未识别到狂野模式')
        print('已识别狂野模式')
        self.tap(marks[0][1])

    def wild_button(self, frame):
        rank = self.read(frame, (1280, 439, 1510, 487))
        if not any(re.search(r'\d+分$', name) for name, _ in rank):
            return None
        if len(self.read(frame, (110,195,452,235), 3)) < 2:
            return None
        # The shop is a different diamond at (1509, 560). Never click there.
        for name, xy in self.read(frame, (1280,600,1500,709)):
            if name in ('开始匹配','开始战斗','匹配','开始对战','开始挑战','对战'):
                return xy
        if all(r > 100 and g < 40 and b < 40 for r,g,b in
               (frame.getpixel((1398,y)) for y in (626,645,662))):
            return [1398,645]
        return None

    def queue_once(self):
        self.enter_wild()
        for _ in range(28):
            time.sleep(.25)
            frame = self.frame()
            button = self.wild_button(frame)
            if button:
                time.sleep(.25)
                if self.wild_button(self.frame()) == button:
                    self.tap(button)
                    print('已点击一次狂野模式入口，等待禁选。不会自动确认警告或购买。')
                    return
        raise RuntimeError('未确认狂野开局按钮，已停止')

    def draft(self, plan, valid):
        keys = plan.get('batch') or plan['keys']
        phase = plan['token'][1]
        expected = {'ban':'禁止', 'starter':'首发', 'lineup':'出战'}[phase]
        while valid():
            frame = self.frame()
            lines = self.read(frame, (690,95,910,235), 2)
            if expected in ''.join(s for s,_ in lines):
                break
            time.sleep(.1)
        else:
            return
        for key in keys:
            if not valid() or key not in self.buttons:
                return
            self.tap(self.buttons[key][0]['xy'], valid)
            time.sleep(.23)

    def skill(self, frame, plan, valid):
        slot = next((k for k in plan['keys'] if k.startswith('slot:')), None)
        if slot not in self.buttons:
            return False
        x, y = self.buttons[slot][0]['xy']
        rect = (x-98, 701, x+98, 776) if slot=='slot:5' else (x-114,730,x+114,774)
        for threshold in (None,205):
            lines = self.read(frame, rect, 3, threshold)
            names = [s for s,_ in lines]
            if any(match_name(plan['label'], name) for name in [*names,''.join(names)]):
                if valid() and countdown(self.frame()):
                    self.tap([x,y], valid)
                    return True
        return False

    def reserve(self, frame, plan, valid):
        key = next((k for k in plan['keys'] if '-bench:' in k), None)
        if key not in self.buttons:
            return False
        xy = self.buttons[key][-1]['xy']
        x = xy[0]
        target = normalize(plan['label'].removeprefix('换').strip())
        for attempt in range(6):
            names = self.read(frame, (x-106,819,x+106,862), 3)
            if any(match_name(target,s) for s,_ in names):
                if valid() and countdown(self.frame()):
                    self.tap(xy, valid)
                    return True
            if not valid():
                break
            if attempt == 0 and plan['token'][1] == 'fight':
                controls = self.read(frame, (1320,779,1446,864), 3)
                if not any('精灵' in s for s,_ in controls):
                    return False
                self.tap([1380,818], valid)
            time.sleep(.22)
            frame = self.frame()
        return False

    def medicine(self, frame, plan, valid):
        control = self.read(frame, (1442,691,1569,782), 3)
        if not any(name == '道具' for name,_ in control):
            return False
        self.tap([1500,736], valid)
        expected = normalize(plan['label'])
        if len(expected) < 3:
            return False
        for _ in range(6):
            time.sleep(.22)
            if not valid():
                return False
            frame = self.frame()
            lines = self.read(frame, (20,475,1440,875))
            if any(word in text for text,_ in lines for word in ('购买','支付','充值','钻石')):
                return False
            hits = [xy for name,xy in lines if name == expected]
            if len(hits)==1 and valid() and countdown(self.frame()):
                self.swipe_up(hits[0], valid)
                return True
        return False

    def perform(self, plan, valid):
        self.sent = False
        if plan['token'][1] in ('ban','starter','lineup'):
            self.draft(plan, valid)
            return
        kind = plan['keys'][0].split(':')[0]
        action = {'skill':self.skill, 'item':self.medicine,
                  'switch':self.reserve, 'replace':self.reserve}.get(kind)
        if not action:
            print('需人工操作', kind)
            return
        while valid():
            frame = self.frame()
            if not countdown(frame):
                time.sleep(.10)
                continue
            time.sleep(.09)
            frame = self.frame()
            if not countdown(frame):
                continue
            if action(frame, plan, valid):
                print('动作已发出，等待游戏反馈')
                return
            if self.sent:
                print('面板已打开，未核对到目标，请接管')
                return
            time.sleep(.15)

def watch(v, since, worker):
    seen, previous, session = set(), None, None
    deadline = time.perf_counter() + 100
    while v.valid():
        time.sleep(.035)
        event = latest()
        if not session and time.perf_counter() > deadline:
            print('没有收到新对局，未再次匹配')
            return
        if event == previous or event.get('at',0) <= since or event.get('worker') != worker:
            continue
        previous = event
        if event.get('end'):
            print('本局结束或数据源中断')
            return
        plan = event.get('plan')
        if not plan:
            if event.get('reason'):
                print(event['reason'])
            continue
        token = tuple(plan['token'])
        bid, phase, turn = token
        current = worker, 'battle' if phase in ('fight','replace') else 'draft', bid
        if not same_session(session, current):
            print('对局已更换，停止')
            return
        session = current
        if token in seen:
            continue
        print(phase, turn, plan['label'], plan['keys'])
        def valid():
            return v.valid() and latest() == event and time.perf_counter()-event['at'] < 20
        try:
            v.perform(plan, valid)
        except RuntimeError as exc:
            print('中止当前操作', exc)
        if v.sent:
            seen.add(token)
        else:
            print('未点击：建议已变化、面板不符或超时')


def launch(v, wild):
    HOME.mkdir(exist_ok=True)
    lock = HOME/'listening'
    lock.touch(exist_ok=False)
    try:
        since = time.perf_counter()
        assistant = subprocess.Popen([str(ROOT/'app'/'SeerAssistant.exe')], cwd=ROOT)
        print('等待模型就绪，请处理助手的管理员提示，然后切回赛尔号巅峰模式选择页。F9 停止。')
        worker = None
        while time.perf_counter()-since < 150:
            if v.down(0x78):
                return
            event = latest()
            if event.get('ready') and event.get('at',0) > since:
                worker = event['worker']
            if worker and v.window()[0] and v.window()[1] and v.window()[1][0]=='赛尔号':
                v.bind()
                break
            if assistant.poll() is not None:
                raise RuntimeError('助手已经退出')
            time.sleep(.2)
        else:
            raise RuntimeError('未等到模型和游戏前台')
        print('模型及窗口已就绪')
        if wild:
            v.queue_once()
        watch(v, since, worker)
    finally:
        lock.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--enter', action='store_true', help='只进入狂野，不发起匹配')
    mode.add_argument('--wild', action='store_true', help='打开助手，从巅峰选择页进入狂野并匹配一局')
    mode.add_argument('--battle', action='store_true', help='打开助手，只托管下一局，不匹配')
    args = parser.parse_args()
    v = Vision()
    if args.wild or args.battle:
        launch(v, args.wild)
    elif args.enter:
        v.enter_wild()
    else:
        im = v.frame()
        print('模式入口', v.read(im, (1020,805,1225,852)))
        print('开局区域', v.wild_button(im), '回合倒计时', countdown(im))


if __name__ == '__main__':
    try:
        main()
    except FileExistsError:
        sys.exit('已有控制器在监听')
    except (RuntimeError, KeyboardInterrupt) as error:
        sys.exit(str(error) or '已停止')
