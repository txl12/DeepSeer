"""No desktop access. Simulate query results including unstable Z order."""
import ctypes as c
from ctypes import wintypes as w
import os
import unittest
from unittest.mock import Mock, patch

import occlusion as o


GAME, OVERLAY = 0x100000011, 0x100000017


def fill(pointer, kind, values):
    c.cast(pointer, c.POINTER(kind))[0] = kind(*values)
    return True


class Occlusion(unittest.TestCase):
    def setUp(self):
        u, d = self.u, self.d = Mock(), Mock()
        api = patch.object(o, '_apis', return_value=(u, d))
        self.api = api.start()
        self.addCleanup(api.stop)
        u.IsWindow.return_value = u.IsWindowVisible.return_value = True
        u.IsIconic.return_value = False
        u.GetTopWindow.return_value = OVERLAY
        u.GetWindow.return_value = GAME
        u.GetClientRect.side_effect = lambda h, p: fill(p, w.RECT, (0, 0, 1600, 900))
        u.ClientToScreen.side_effect = lambda h, p: fill(p, w.POINT, (-1800, 50))
        self.rect = (-1190, 174, -810, 202)
        u.GetWindowRect.side_effect = lambda h, p: fill(p, w.RECT, self.rect)
        self.cloaked = set()
        def cloak(h, attr, ptr, size):
            if attr != o.DWMWA_CLOAKED or size != c.sizeof(w.DWORD):
                return -1
            fill(ptr, w.DWORD, (int(h in self.cloaked),))
            return 0
        d.DwmGetWindowAttribute.side_effect = cloak
        u.GetWindowThreadProcessId.side_effect = lambda h, p: fill(p, w.DWORD, (os.getpid(),))
        def name(h, buf, size):
            buf.value = 'Static'
            return 6
        u.GetClassNameW.side_effect = name
        u.GetWindowLongW.return_value = o.NOTICE_FLAGS

    def test_topmost_game_stops_scan_before_lower_windows(self):
        self.u.GetTopWindow.return_value = GAME
        self.assertFalse(o.occluded(GAME))
        self.u.GetTopWindow.assert_called_once_with(None)
        self.u.GetWindow.assert_not_called()
        self.u.GetWindowRect.assert_not_called()

    def draft_host(self):
        u = self.u
        self.rect = (-505, 19, -192, 235)
        u.GetWindowRect.side_effect = lambda h, p: fill(
            p, w.RECT, (-1808, 19, -192, 958) if h == GAME else self.rect)
        u.GetClassNameW.side_effect = lambda h, s, n: setattr(s, 'value', 'WindowsForms10.Window.8') or 23
        u.GetWindowTextW.side_effect = lambda h, s, n: setattr(s, 'value', 'DeepSeer V1.5-test') or 18
        u.GetForegroundWindow.return_value = GAME
        parent = patch.object(o, '_assistant_parent', return_value=os.getpid())
        self.addCleanup(parent.stop)
        return parent.start()

    def test_fold_never_bypasses_cover(self):
        self.draft_host()
        self.assertTrue(o.fold_draft_panel(GAME))
        self.u.ShowWindowAsync.assert_called_once_with(OVERLAY, 7)
        self.assertTrue(o.occluded(GAME))
        self.u.IsIconic.side_effect = lambda h: h == OVERLAY
        self.assertFalse(o.occluded(GAME))

    def test_fold_refuses_wrong_host_focus_title_or_geometry(self):
        parent = self.draft_host()
        parent.return_value = None
        self.assertFalse(o.fold_draft_panel(GAME))
        parent.return_value = os.getpid()+1
        self.assertFalse(o.fold_draft_panel(GAME))
        parent.return_value = os.getpid()
        self.u.GetForegroundWindow.side_effect = [GAME, OVERLAY]
        self.assertFalse(o.fold_draft_panel(GAME))
        self.u.GetForegroundWindow.side_effect = None
        self.rect = (-505, 19, -192, 234)
        self.assertFalse(o.fold_draft_panel(GAME))
        self.rect = (-505, 19, -192, 235)
        self.u.GetWindowTextW.side_effect = lambda *_: 0
        self.assertFalse(o.fold_draft_panel(GAME))
        self.u.ShowWindowAsync.assert_not_called()

    def test_negative_origin_edge_and_one_pixel_overlap(self):
        self.rect = (-200, 51, 200, 52)
        self.assertFalse(o.occluded(GAME))
        self.u.GetWindow.assert_called_once_with(OVERLAY, o.GW_HWNDNEXT)
        self.rect = (-201, 51, 200, 52)
        self.assertTrue(o.occluded(GAME))
        self.rect = (-1800, 49, -1000, 50)
        self.assertFalse(o.occluded(GAME))
        self.rect = (-1801, 49, -1799, 51)
        self.assertTrue(o.occluded(GAME))

    def test_invisible_minimized_and_cloaked_others_do_not_cover(self):
        self.u.IsWindowVisible.side_effect = lambda h: h != OVERLAY
        self.assertFalse(o.occluded(GAME))
        self.u.IsWindowVisible.side_effect = None
        self.u.IsIconic.side_effect = lambda h: h == OVERLAY
        self.assertFalse(o.occluded(GAME))
        self.u.IsIconic.side_effect = None
        self.cloaked.add(OVERLAY)
        self.assertFalse(o.occluded(GAME))

    def test_game_must_be_present_visible_restored_and_uncloaked(self):
        self.u.GetTopWindow.return_value = GAME
        self.assertTrue(o.occluded(None))
        for fn, value in ((self.u.IsWindow, False), (self.u.IsWindowVisible, False),
                          (self.u.IsIconic, True)):
            fn.return_value = value
            self.assertTrue(o.occluded(GAME))
            fn.return_value = not value
        self.cloaked.add(GAME)
        self.assertTrue(o.occluded(GAME))

    def test_ignore_only_known_notice_with_correct_pid_class_flags_and_bounds(self):
        self.assertTrue(o.occluded(GAME))
        self.assertTrue(o.occluded(GAME, GAME))
        self.assertFalse(o.occluded(GAME, OVERLAY))
        for fn, replacement in (
                (self.u.GetWindowThreadProcessId, lambda h, p: fill(p, w.DWORD, (os.getpid()+1,))),
                (self.u.GetClassNameW, lambda *args: 0),
                (self.u.GetWindowLongW, lambda *args: o.NOTICE_FLAGS & ~0x20)):
            before, fn.side_effect = fn.side_effect, replacement
            self.assertTrue(o.occluded(GAME, OVERLAY))
            fn.side_effect = before
        self.rect = (-1190, 173, -810, 202)
        self.assertTrue(o.occluded(GAME, OVERLAY))

    def test_unrelated_transparent_window_above_game_also_blocks(self):
        self.u.GetWindow.side_effect = [73, GAME]
        self.assertTrue(o.occluded(GAME, OVERLAY))
        self.assertEqual(self.u.GetWindow.call_count, 1)

    def test_empty_truncated_or_cyclic_walk_cannot_authorize_input(self):
        self.rect = (0, 0, 123, 32)
        self.u.GetTopWindow.return_value = None
        self.assertTrue(o.occluded(GAME))
        self.u.GetTopWindow.return_value = OVERLAY
        self.u.GetWindow.return_value = None
        self.assertTrue(o.occluded(GAME))
        self.u.GetWindow.side_effect = [73, OVERLAY]
        self.assertTrue(o.occluded(GAME))
        self.assertEqual(self.u.GetWindow.call_count, 3)
        self.u.GetWindow.side_effect = OSError()
        self.assertTrue(o.occluded(GAME))

    def test_failed_queries_block_even_if_the_overlay_is_normally_ignored(self):
        for fn in (self.u.GetClientRect, self.u.ClientToScreen, self.u.GetWindowRect):
            before, fn.side_effect = fn.side_effect, lambda *args: False
            self.assertTrue(o.occluded(GAME, OVERLAY))
            fn.side_effect = before
        self.d.DwmGetWindowAttribute.side_effect = [0, -1]
        self.assertTrue(o.occluded(GAME, OVERLAY))
        self.api.side_effect = OSError('API unavailable')
        self.assertTrue(o.occluded(GAME))
