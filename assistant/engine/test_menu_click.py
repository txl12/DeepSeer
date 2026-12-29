"""Exercise menu transitions without opening a window or touching the mouse."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from check_mouse import menu_test
from controller import Halt


class FakeMenu:
    def __init__(self, screen):
        self.screen = screen
        self.taps = []
        self.mouse = SimpleNamespace(pointer=Mock(return_value=(1100, 200)), busy=lambda held: False)
        self.view = self
        self.change = True

    def target(self):
        return 123

    def down(self, key):
        return False

    def frame(self, check):
        check()
        return self

    def getpixel(self, point):
        return (255, 255, 255) if self.screen == 'atlas' else (0, 0, 0)

    def read(self, im, box):
        if self.screen == 'lobby':
            return [(text, (940, 858)) for text in ('精灵', '图鉴', '物品', '战队', '基地')]
        if self.screen == 'atlas':
            return [('图鉴等级', (0, 0))]
        return []

    def tap(self, xy, check):
        check()
        self.taps.append(xy)
        if self.change:
            self.screen = 'atlas' if self.screen == 'lobby' else 'lobby'


@patch('check_mouse.time.sleep')
@patch('builtins.print')
class MenuClick(unittest.TestCase):
    def test_one_click_per_verified_transition(self, output, sleep):
        d = FakeMenu('lobby')
        menu_test(d, 'atlas')
        self.assertEqual(d.taps, [(939, 820)])
        menu_test(d, 'back')
        self.assertEqual(d.taps, [(939, 820), (108, 32)])

    def test_navigation_away_or_manual_input_cancels_before_press(self, output, sleep):
        d = FakeMenu('atlas')
        sleep.side_effect = lambda delay: setattr(d, 'screen', 'competitive')
        with self.assertRaises(Halt):
            menu_test(d, 'back')
        self.assertFalse(d.taps)
        sleep.side_effect = None
        d.screen = 'lobby'
        d.mouse.pointer.side_effect = [(10, 10), (11, 10)]
        with self.assertRaises(Halt):
            menu_test(d, 'atlas')
        self.assertFalse(d.taps)

    def test_no_retry_after_missing_destination(self, output, sleep):
        d = FakeMenu('lobby')
        d.change = False
        with self.assertRaises(Halt):
            menu_test(d, 'atlas')
        self.assertEqual(d.taps, [(939, 820)])
