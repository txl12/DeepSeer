"""Offline probes only. No real window, pointer, or game is consulted."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from check_mouse import hover_test
from controller import Halt


class FakeDesk:
    def __init__(self):
        self.bound = 731, ['赛尔号', 'UnityWndClass', 1600, 900]
        self.origin = (106, 72)
        self.pointer = (900, 650)
        self.menu = '精灵图鉴物品战队基地'
        self.messages = []
        self.response = 'none'
        self.view = self
        # No input or window-moving APIs other than these recorded messages.
        self.input = SimpleNamespace(send=self.record)
        self.u = SimpleNamespace(
            GetCursorPos=Mock(side_effect=self.get_cursor),
            ClientToScreen=Mock(side_effect=self.client_to_screen),
            ChildWindowFromPointEx=Mock(return_value=self.bound[0]),
            WindowFromPoint=Mock(return_value=self.bound[0]),
            SendMessageTimeoutW=Mock(side_effect=self.send),
        )

    def target(self):
        return self.bound

    def down(self, key):
        return False

    def get_cursor(self, ptr):
        ptr._obj.x, ptr._obj.y = self.pointer
        return True

    def client_to_screen(self, hwnd, ptr):
        ptr._obj.x += self.origin[0]
        ptr._obj.y += self.origin[1]
        return True

    def record(self, hwnd, msg, keys, point):
        self.messages.append((hwnd, msg, keys, point))
        return True

    def send(self, hwnd, msg, keys, point, flags, timeout, result):
        result._obj.value = 1 if msg == 0x84 else 0  # HTCLIENT, no special dialog keys
        return self.record(hwnd, msg, keys, point)

    def frame(self, guard):
        guard()
        return self

    def read(self, image, box, *options):
        return [(self.menu, (1120, 858))]

    def crop(self, rect):
        plain = ((61, 67), (78, 90), (151, 168))
        changed = ((0, 255), (0, 255), (0, 255))
        if self.messages and self.messages[-1][1] in (0x200, 0x2A1):
            x = self.messages[-1][3] & 0xffff
            if self.response == 'both' or (self.response == 'target' and rect[0] <= x < rect[2]):
                return SimpleNamespace(getextrema=lambda: changed)
        return SimpleNamespace(getextrema=lambda: plain)


class FixedWindowTests(unittest.TestCase):
    def setUp(self):
        self.desk = FakeDesk()
        for obj in (patch('check_mouse.time.sleep'), patch('builtins.print'),
                    patch('check_mouse.c.WinDLL', create=True,
                          side_effect=AssertionError('A probe must use only the supplied desk'))):
            obj.start()
            self.addCleanup(obj.stop)

    def test_probes_never_press_keys_or_reposition_window(self):
        d = self.desk
        result = hover_test(d)
        self.assertEqual(result, {'post': (0, 0), 'send': (0, 0), 'hover': (0, 0)})
        self.assertEqual({msg for _, msg, _, _ in d.messages}, {0x84, 0x87, 0x200, 0x2A1})
        for hwnd, msg, keys, point in d.messages:
            self.assertEqual(hwnd, d.bound[0])
            self.assertEqual(keys, 0)
            if msg == 0x87:
                self.assertEqual(point, 0)
            elif msg in (0x200, 0x2A1):
                self.assertIn((point & 0xffff, point >> 16), [(730, 851), (1363, 851)])
        self.assertEqual(d.origin, (106, 72))
        self.assertEqual(d.pointer, (900, 650))

    def test_hit_test_uses_screen_position_even_left_of_primary_monitor(self):
        d = self.desk
        d.origin = (-1700, -900)
        hover_test(d)
        hits = [point for _, msg, _, point in d.messages if msg == 0x84]
        self.assertEqual(hits, [(x & 65535) | ((-49 & 65535) << 16) for x in (-970, -337)])

    def test_only_target_specific_change_is_counted(self):
        for response, expected in [('target', (6, 6)), ('both', (0, 0))]:
            with self.subTest(response=response):
                d = FakeDesk()
                d.response = response
                self.assertEqual(hover_test(d), dict.fromkeys(('post', 'send', 'hover'), expected))

    def test_obscured_target_or_no_reply_blocks_all_hover(self):
        d = self.desk
        d.u.WindowFromPoint.return_value = 888
        with self.assertRaises(Halt):
            hover_test(d)
        self.assertEqual(d.messages, [])
        d.u.WindowFromPoint.return_value = d.bound[0]
        d.u.SendMessageTimeoutW.side_effect = None
        d.u.SendMessageTimeoutW.return_value = 0
        with self.assertRaises(Halt):
            hover_test(d)
        self.assertEqual(d.messages, [])

    def test_without_lobby_no_messages(self):
        self.desk.menu = '其他页面'
        with self.assertRaises(Halt):
            hover_test(self.desk)
        self.assertEqual(self.desk.messages, [])

    def test_motion_before_probe_aborts(self):
        for field in ('origin', 'pointer'):
            with self.subTest(field=field):
                d = FakeDesk()
                def shift(*args):
                    setattr(d, field, (701, 622))
                with patch('check_mouse.time.sleep', side_effect=shift), self.assertRaises(Halt):
                    hover_test(d)
                self.assertEqual(d.messages, [])

    def test_motion_during_probe_prevents_another_message(self):
        d = self.desk
        def shift(*args):
            if d.messages:
                d.origin = (107, 72)
        with patch('check_mouse.time.sleep', side_effect=shift), self.assertRaises(Halt):
            hover_test(d)
        self.assertEqual([msg for _, msg, _, _ in d.messages], [0x84, 0x84, 0x87, 0x200])


if __name__ == '__main__':
    unittest.main()
