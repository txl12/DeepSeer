"""Offline layout and ownership checks. No real windows."""
import os
import unittest
from unittest.mock import Mock

from ctypes import wintypes as w
from control_panel import dock_if_covering, side_layout
from test_occlusion import fill


class DockTests(unittest.TestCase):
    def test_nine_controls_fit_left_and_right(self):
        for x in (249, 8):
            outer, children = side_layout((0, 0, 1920, 1032), (x, 118, x+1600, 1018), (16, 39))
            left, top, width, height = outer
            self.assertTrue(left + width < x or left > x+1600)
            self.assertTrue(left >= 0 and left + width <= 1920 and top+height <= 1032)
            self.assertEqual(len(children), 9)
            end = 0
            for cx, cy, cw, ch in sorted(children.values(), key=lambda r: r[1]):
                self.assertGreaterEqual(cy, end)
                self.assertTrue(0 <= cx < cx+cw <= width-16 and cy+ch <= height-39)
                end = cy+ch

    def test_not_enough_space_does_not_move_anything(self):
        self.assertIsNone(side_layout((0, 0, 1920, 1032), (160, 100, 1760, 1000), (16, 39)))
        self.assertIsNone(side_layout((0, 0, 1920, 1032), (249, 118, 1849, 1018), (16, 39), 1.5))

    def setUp(self):
        u = self.u = Mock()
        u.FindWindowExW.return_value = 33
        u.GetForegroundWindow.return_value = 11
        u.IsIconic.return_value = False
        u.GetDpiForSystem.return_value = 96
        u.GetWindowThreadProcessId.side_effect = lambda h,p: fill(p,w.DWORD,(os.getpid(),)) and 77
        u.GetClassNameW.side_effect = lambda h,b,n: setattr(b, 'value', 'DeepSeerPanel77') or 15
        u.GetWindowRect.side_effect = lambda h,p: fill(p,w.RECT,(12,12,400,335))
        u.GetClientRect.side_effect = lambda h,p: fill(
            p,w.RECT,(0,0,372,284) if h == 33 else (0,0,1600,900))
        u.ClientToScreen.side_effect = lambda h,p: fill(p,w.POINT,(249,118))
        u.SystemParametersInfoW.side_effect = lambda a,b,p,d: fill(p,w.RECT,(0,0,1920,1032))
        u.GetDlgItem.side_effect = lambda h,k: k

    def test_only_own_controls_move_and_no_activation(self):
        u = self.u
        self.assertTrue(dock_if_covering(u, 11))
        self.assertEqual(u.SetWindowPos.call_count, 10)
        for call in u.SetWindowPos.call_args_list:
            self.assertNotEqual(call.args[0], 11)
            self.assertEqual(call.args[-1], 0x14)
        self.assertEqual(u.SetWindowPos.call_args.args, (33, None, 4, 4, 241, 495, 0x14))
        u.SendMessageW.assert_not_called()

    def test_wrong_process_lost_focus_or_missing_child(self):
        u = self.u
        u.GetForegroundWindow.return_value = 22
        self.assertFalse(dock_if_covering(u, 11))
        u.GetForegroundWindow.return_value = 11
        u.GetDlgItem.side_effect = lambda h,k: k if k != 103 else 0
        self.assertFalse(dock_if_covering(u, 11))
        u.GetDlgItem.side_effect = lambda h,k: k
        u.GetWindowThreadProcessId.side_effect = lambda h,p: fill(p,w.DWORD,(os.getpid()+1,)) and 77
        self.assertFalse(dock_if_covering(u, 11))
        u.SetWindowPos.assert_not_called()
