"""Exercise the explicit resize command with fake Win32 calls only."""
import unittest
from unittest.mock import Mock, patch

from game_size import resize


class GameSizeTests(unittest.TestCase):
    def setUp(self):
        self.user = Mock()
        self.kernel = Mock()
        self.game = self.enterContext(patch('game_size.game', return_value=(70, 31)))
        self.enterContext(patch('game_size.time.sleep'))
        self.size = (1600, 900)
        self.user.IsIconic.return_value = self.user.IsZoomed.return_value = False
        self.user.IsHungAppWindow.return_value = False
        self.user.GetWindowLongW.return_value = 8

        def outer(hwnd, rect):
            r = rect._obj
            r.left, r.top = 241, 19
            r.right, r.bottom = r.left + self.size[0] + 16, r.top + self.size[1] + 39
            return True

        def client(hwnd, rect):
            rect._obj.right, rect._obj.bottom = self.size
            return True

        def change(hwnd, order, x, y, width, height, flags):
            self.size = width - 16, height - 39
            return True

        self.user.GetWindowRect.side_effect = outer
        self.user.GetClientRect.side_effect = client
        self.user.SetWindowPos.side_effect = change

    def request(self, width=1280):
        return resize(self.user, self.kernel, width, 70, 31)

    def test_uses_actual_border_preserves_order_and_restores(self):
        for width, height in [(1280, 720), (1360, 765), (1440, 810), (1536, 864), (1600, 900)]:
            self.user.SetWindowPos.reset_mock()
            old = self.size
            self.assertEqual(self.request(width), (old, (width, height), (241, 19), True))
            self.user.SetWindowPos.assert_called_once_with(70, None, 0, 0, width + 16, height + 39, 0x216)
        self.user.SetForegroundWindow.assert_not_called()

    def test_idempotent_and_unknown_widths_rejected(self):
        self.user.GetWindowLongW.return_value = 0
        self.assertFalse(self.request(1600)[-1])
        for width in (1280.0, 0, 1359, 1920):
            with self.assertRaises(ValueError):
                self.request(width)
        self.user.SetWindowPos.assert_not_called()

    def test_stale_handle_or_changed_owner_aborts_before_resize(self):
        self.game.side_effect = [(71, 31), (70, 31), (70, 32)]
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                self.request()
        self.user.SetWindowPos.assert_not_called()

    def test_rejects_invalid_geometry_and_window_state(self):
        for name in ('IsIconic', 'IsZoomed', 'IsHungAppWindow'):
            getattr(self.user, name).return_value = True
            with self.assertRaises(RuntimeError):
                self.request()
            getattr(self.user, name).return_value = False
        self.user.GetClientRect.side_effect = lambda *_: False
        with self.assertRaises(OSError):
            self.request()
        self.user.SetWindowPos.assert_not_called()

    def test_ignored_resize_and_lost_topmost_cannot_report_success(self):
        self.user.SetWindowPos.side_effect = None
        self.user.SetWindowPos.return_value = True
        with self.assertRaises(RuntimeError):
            self.request()
        self.user.SetWindowPos.assert_called_once()
        self.user.GetWindowLongW.side_effect = [8, 0]
        with self.assertRaises(RuntimeError):
            self.request(1600)
