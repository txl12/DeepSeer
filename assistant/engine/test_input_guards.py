"""Offline input and receipt races using fake HWNDs and a fake message queue."""
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from controller import BlockedInput, Desktop, F8, F9, Halt, MouseInput, Pilot, WindowInput
from test_autobattle import FakeDesktop, draft, fight


class MessageDesk(FakeDesktop):
    def __init__(self):
        super().__init__()
        self.window_id = (11, ['赛尔号', 'UnityWndClass', 1600, 900])
        self.device = object.__new__(WindowInput)
        self.device.post = self.post
        self.messages = []
        self.fail_down = False

    def post(self, hwnd, message, buttons, point):
        self.messages.append((hwnd, message))
        if self.fail_down and message == WindowInput.DOWN:
            raise OSError('simulated failure to enqueue WM_LBUTTONDOWN')
        return True

    def play(self, plan, guard, claim, note):
        self.device.press(self.window_id, (132, 794), guard, claim)


def settled():
    msg, advice = fight()
    act = advice['top'][0]
    msg['battle']['turns'] = [dict(turn=1, server_round=1, clicked=act,
                                    actions=[dict(act, side='player')])]
    msg['battle']['_live']['round'] = 2
    return msg


class WindowVisibility(unittest.TestCase):
    """Use real visibility and hit tests with a simulated Win32 desktop."""
    def setUp(self):
        self.d = Desktop.__new__(Desktop)
        self.d.view = Mock()
        self.d.mouse = MouseInput.__new__(MouseInput)
        self.u = self.d.u = self.d.mouse.u = Mock()
        self.u.GetForegroundWindow.return_value = 11
        self.u.IsIconic.return_value = False
        self.u.IsWindowVisible.return_value = True
        self.u.IsHungAppWindow.return_value = False
        self.u.FindWindowExW.side_effect = lambda _, after, *_rest: None if after else 11
        self.u.GetWindowTextW.side_effect = lambda h, s, n: setattr(s, 'value', '赛尔号') or 3
        self.u.GetClassNameW.side_effect = lambda h, s, n: setattr(s, 'value', 'UnityWndClass') or 13
        def rect(hwnd, ptr):
            ptr._obj.right, ptr._obj.bottom = 1600, 900
            return True
        self.u.GetClientRect.side_effect = rect
        self.u.GetAsyncKeyState.return_value = 0
        self.bound = self.d.target()
        self.assertEqual(self.bound[0], 11)
        self.claim = Mock()

    def assert_no_input(self):
        self.u.SetCursorPos.assert_not_called()
        self.u.SendInput.assert_not_called()
        self.claim.assert_not_called()

    def test_minimized_or_hidden_even_if_foreground_handle_lingers(self):
        for iconic, visible, reason in ((True, True, '游戏已最小化'),
                                        (False, False, '游戏窗口已隐藏或关闭')):
            self.u.IsIconic.return_value = iconic
            self.u.IsWindowVisible.return_value = visible
            self.assertIsNone(self.d.target())
            self.assertEqual(self.d.suspension_reason(self.bound), reason)
            with self.assertRaises(Halt):
                self.d.frame(lambda: None)
            with self.assertRaises(Halt):
                self.d.press(self.bound, (799, 704), lambda: None, self.claim)
            self.d.view.crop.assert_not_called()
            self.assert_no_input()

    def test_focus_lost_before_press(self):
        self.u.GetForegroundWindow.return_value = 22
        self.assertEqual(self.d.suspension_reason(self.bound), '游戏不在前台')
        with self.assertRaises(Halt):
            self.d.press(self.bound, (799, 704), lambda: None, self.claim)
        self.assert_no_input()

    def test_covered_target_in_foreground(self):
        self.u.WindowFromPoint.return_value = 22
        with self.assertRaisesRegex(BlockedInput, '遮挡'):
            self.d.press(self.bound, (799, 704), lambda: None, self.claim)
        self.assert_no_input()

    def test_partial_cover_away_from_target_denies_frame_and_press(self):
        self.u.WindowFromPoint.return_value = 11
        self.d.cover_probe = Mock(return_value=True)
        with self.assertRaises(Halt):
            self.d.frame(lambda: None)
        with self.assertRaises(Halt):
            self.d.press(self.bound, (799, 704), lambda: None, self.claim)
        self.d.view.crop.assert_not_called()
        self.assert_no_input()

    def test_discard_frame_if_cover_or_movement_during_capture(self):
        self.d.view.crop.return_value.size = (1600, 900)
        self.d.cover_probe = Mock(side_effect=[False, True])
        with self.assertRaises(Halt):
            self.d.frame(lambda: None)
        self.d.cover_probe = Mock(return_value=False)
        def moving(hwnd, point):
            point._obj.x = self.u.ClientToScreen.call_count
            return True
        self.u.ClientToScreen.side_effect = moving
        with self.assertRaises(Halt):
            self.d.frame(lambda: None)
        self.assert_no_input()

    @patch('controller.time.sleep')
    def test_cover_after_cursor_move_prevents_down_and_claim(self, sleep):
        from test_mouse_input import FakeMouse
        self.d.mouse = FakeMouse()
        self.d.cover_probe = Mock(side_effect=[False, False, True])
        with self.assertRaises(Halt):
            self.d.press(self.bound, (799, 704), lambda: None, self.claim)
        self.assertFalse(self.d.mouse.events)
        self.assert_no_input()

    @patch('controller.time.sleep')
    def test_uncovered_capture_and_press_recheck_then_claim_once(self, sleep):
        from test_mouse_input import FakeMouse
        self.d.mouse = FakeMouse()
        self.d.cover_probe = Mock(return_value=False)
        self.d.view.crop.return_value.size = (1600, 900)
        self.assertIs(self.d.frame(lambda: None), self.d.view.crop.return_value)
        self.d.press(self.bound, (799, 704), lambda: None, self.claim)
        self.assertEqual(self.d.mouse.events, ['down', 'up'])
        self.claim.assert_called_once()
        self.assertGreaterEqual(self.d.cover_probe.call_count, 5)


@patch('controller.time.sleep')
class InputGuards(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.desk = MessageDesk()
        self.pilot = Pilot(root.name, desktop=self.desk, threaded=False)
        self.addCleanup(self.pilot.close)

    def observe(self, msg, result):
        self.pilot.before(msg)
        self.pilot.observe(msg, result, time.perf_counter())

    def test_failed_down_cannot_claim_manual_move(self, sleep):
        self.desk.fail_down = True
        self.observe(*fight())
        try:
            self.pilot.tick()
        except OSError:
            self.pilot.pause('模拟发送失败')
        self.assertEqual(self.desk.messages, [(11, WindowInput.MOVE), (11, WindowInput.DOWN)])
        self.assertFalse(self.pilot.sent)
        self.observe(settled(), dict(type='stop'))
        self.assertFalse(self.pilot.confirmed)

    def test_sent_is_published_only_after_down_succeeds(self, sleep):
        def post(*args):
            if args[1] == WindowInput.DOWN:
                self.assertFalse(self.pilot.sent)
            return self.desk.post(*args)
        self.desk.device.post = post
        self.observe(*fight())
        self.pilot.tick()
        self.assertEqual(len(self.pilot.sent), 1)
        self.assertFalse(self.pilot.confirmed)
        self.assertEqual(self.desk.messages[-1], (11, WindowInput.UP))

    def test_new_event_between_move_and_down_still_cancels(self, sleep):
        sleep.side_effect = lambda delay: self.pilot.before(dict(type='waiting'))
        self.observe(*fight())
        self.pilot.tick()
        self.assertEqual(self.desk.messages, [(11, WindowInput.MOVE)])
        self.assertFalse(self.pilot.sent)

    def test_screen_and_waiting_cannot_consume_final_network_receipt(self, sleep):
        self.observe(*fight())
        self.pilot.tick()
        self.observe(dict(settled(), source='screen'), dict(type='stop'))
        self.assertFalse(self.pilot.confirmed)
        self.observe(dict(settled(), type='waiting'), dict(type='stop'))
        self.assertFalse(self.pilot.confirmed)
        final = settled()
        final['battle']['result'] = dict(winner='player')
        self.observe(final, dict(type='end'))
        self.assertEqual(len(self.pilot.confirmed), 1)
        self.assertTrue(self.pilot.stop.is_set())

    def test_late_receipt_can_confirm_a_prior_action_while_unfocused(self, sleep):
        self.observe(*fight())
        self.pilot.tick()
        original = list(self.desk.messages)
        self.assertTrue(original)
        self.desk.window_id = None
        self.pilot.tick()
        self.assertTrue(self.pilot.focus_suspended)
        self.observe(settled(), dict(type='stop'))
        self.pilot.tick()
        self.assertEqual(len(self.pilot.confirmed), 1)
        self.assertEqual(self.pilot.sync.data, 2)
        self.assertFalse(self.pilot.pending)
        self.assertEqual(self.desk.messages, original)

    def test_draft_screen_cannot_consume_network_receipt(self, sleep):
        msg, result = draft()
        self.observe(msg, result)
        self.pilot.tick()
        msg['bp']['my_bans'] = list(next(iter(self.pilot.sent.values())).ids)
        self.observe(dict(msg, source='screen'), dict(type='stop'))
        self.assertFalse(self.pilot.confirmed)
        self.observe(msg, dict(type='stop'))
        self.assertEqual(len(self.pilot.confirmed), 1)

    def test_short_f8_after_pause_can_resume_but_stale_edge_cannot(self, sleep):
        self.observe(*fight('pass'))
        self.pilot.tick()
        edges = {F8: 1}
        self.desk.u = Mock()
        self.desk.u.GetAsyncKeyState.side_effect = lambda vk: edges.pop(vk, 0)
        self.desk.down = lambda vk: Desktop.down(self.desk, vk)
        self.pilot.pause('F9')
        self.pilot.tick()
        self.assertTrue(self.pilot.paused)
        edges.update({F8: 1, F9: 1})
        self.pilot.tick()
        self.pilot.tick()
        self.assertTrue(self.pilot.paused)
        edges[F8] = 1
        self.pilot.tick()
        self.assertFalse(self.pilot.paused)
        self.assertFalse(self.desk.messages)

    def test_f8_cannot_rebind_an_active_session_to_a_different_hwnd(self, sleep):
        self.observe(*fight('pass'))
        self.pilot.tick()
        original = self.desk.window_id
        self.desk.window_id = (22, original[1])
        self.pilot.tick()
        self.assertTrue(self.pilot.paused)
        self.desk.keys.add(F8)
        self.pilot.tick()
        self.assertTrue(self.pilot.paused)
        self.assertEqual(self.pilot.bound, original)
        self.desk.window_id = original
        self.pilot.tick()
        self.assertFalse(self.pilot.paused)
        self.assertFalse(self.desk.messages)
        self.observe(*fight())
        self.pilot.tick()
        self.assertEqual(self.desk.messages[-1], (11, WindowInput.UP))


if __name__ == '__main__':
    unittest.main()
