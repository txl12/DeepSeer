"""Offline input and receipt races using fake HWNDs and a fake message queue."""
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from controller import Desktop, F8, F9, Pilot, WindowInput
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
