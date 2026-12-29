"""Local Chinese OCR and guarded input for the foreground Seer client."""
import asyncio
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import sys
import time
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.vision'))
from PIL import ImageGrab, ImageOps
from winrt.windows.media.ocr import OcrEngine
from winrt.windows.globalization import Language
from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
from winrt.windows.storage.streams import DataWriter

from controller import Desktop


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

    def enter_wild(self):
        marks = self.read(self.frame(), (1020, 805, 1225, 852))
        if len(marks) != 1 or marks[0][0] != '狂野模式':
            raise RuntimeError('请打开巅峰模式选择页，未识别到狂野模式')
        print('已识别狂野模式')
        self.tap(marks[0][1])


if __name__ == '__main__':
    v = Vision()
    if '--enter' in sys.argv:
        v.enter_wild()
        time.sleep(1)
    im = v.frame()
    for box in [(1020,805,1225,852),(1250,490,1580,780),(40,620,610,830)]:
        print(v.read(im, box))
