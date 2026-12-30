"""No real window changes. Verify target binding, one-shot order and reversal."""
import unittest
from unittest.mock import Mock, patch

import game_topmost as pin
from game_topmost import game


class TopmostTests(unittest.TestCase):
    def setUp(self):
        self.user = Mock()
        self.kernel = Mock()
        self.match = self.enterContext(patch('game_topmost.game', return_value=(7, 31)))

    def test_toggle_both_ways_without_activation_move_or_resize(self):
        for mode, before, after, place in [('on', 0, 8, -1), ('off', 8, 0, -2)]:
            self.user.reset_mock()
            self.user.GetWindowLongW.side_effect = [before, after, after]
            self.assertEqual(pin.apply(self.user, self.kernel, mode, 7, 31), (7, 31, bool(after)))
            self.user.SetWindowPos.assert_called_once_with(7, place, 0, 0, 0, 0, 0x213)
            self.user.SetForegroundWindow.assert_not_called()

    def test_status_and_repeated_on_leave_other_topmost_windows_alone(self):
        self.user.GetWindowLongW.return_value = 8
        for mode in ('status', 'on'):
            self.assertEqual(pin.apply(self.user, self.kernel, mode), (7, 31, True))
        self.user.SetWindowPos.assert_not_called()

    def test_replaced_or_mismatched_target_never_receives_the_change(self):
        self.user.GetWindowLongW.return_value = 0
        for hwnd, pid in ((6, 31), (7, 33)):
            with self.assertRaises(RuntimeError):
                pin.apply(self.user, self.kernel, 'on', hwnd, pid)
        self.match.side_effect = [(7, 31), (7, 32)]
        with self.assertRaises(RuntimeError):
            pin.apply(self.user, self.kernel, 'on', 7, 31)
        self.user.SetWindowPos.assert_not_called()

    def test_failed_verification_is_not_success(self):
        self.user.GetWindowLongW.return_value = 0
        with self.assertRaises(RuntimeError):
            pin.apply(self.user, self.kernel, 'on')
        self.user.SetWindowPos.assert_called_once()

    def test_multiple_windows_rejected_before_process_lookup(self):
        self.user.FindWindowExW.side_effect = [7, 8]
        with self.assertRaises(RuntimeError):
            game(self.user, self.kernel)
        self.kernel.OpenProcess.assert_not_called()
