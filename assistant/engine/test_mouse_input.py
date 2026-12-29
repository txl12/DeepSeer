"""Offline MouseInput checks. No window, cursor, or device is accessed."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from controller import Halt, MouseInput


class FakeMouse(MouseInput):
    start = (42, 56)

    def __init__(self):
        # Bypass native setup and fail if any new method touches user32.
        self.u = SimpleNamespace()
        self.position = self.start
        self.moves = []
        self.events = []
        self.fail_down = False
        self.in_use = False

    def pointer(self):
        return self.position

    def move(self, xy):
        self.moves.append(xy)
        self.position = xy

    def button(self, pressed):
        if pressed and self.fail_down:
            raise OSError('simulated DOWN failure')
        self.events.append('down' if pressed else 'up')

    def project(self, bound, xy):
        return xy[0] + 20, xy[1] + 30

    def busy(self, held):
        return self.in_use

    def claim(self):
        self.events.append('claim')


@patch('controller.time.sleep')
class MouseInputTests(unittest.TestCase):
    def setUp(self):
        self.device = FakeMouse()
        self.bound = (731, ['赛尔号', 'UnityWndClass', 1600, 900])
        self.xy = (340, 765)
        self.screen = (360, 795)

    def press(self, guard=lambda: True, **options):
        self.device.press(self.bound, self.xy, guard, self.device.claim, **options)

    def test_double_moves_once_claims_once_and_restores_once(self, sleep):
        self.press(double=True)
        self.assertEqual(self.device.moves, [self.screen, self.device.start])
        self.assertEqual(self.device.events, ['down', 'claim', 'up', 'down', 'up'])

    def test_swipe_projects_twenty_steps_then_restores(self, sleep):
        self.press(swipe=True)
        d = self.device
        expected = [(360, 795 - 16*i) for i in range(21)]
        self.assertEqual(d.moves, [*expected, d.start])
        self.assertEqual(d.events, ['down', 'claim', 'up'])

    def test_f9_during_swipe_releases_the_button(self, sleep):
        d = self.device
        def guard():
            if len(d.moves) >= 4:
                raise Halt('F9')
            return True
        with self.assertRaises(Halt):
            self.press(guard, swipe=True)
        self.assertEqual(d.events, ['down', 'claim', 'up'])
        self.assertEqual([xy for xy in d.moves if xy != d.start],
                         [(360, 795), (360, 779), (360, 763), (360, 747)])

    def test_user_moving_during_click_keeps_control(self, sleep):
        d = self.device
        manual = (900, 520)
        def interfere(delay):
            if 'down' in d.events:
                d.position = manual
        sleep.side_effect = interfere
        try:
            self.press(double=True)
        except Halt:
            pass
        self.assertEqual(d.events, ['down', 'claim', 'up'])
        self.assertEqual(d.moves, [self.screen])
        self.assertEqual(d.pointer(), manual)

    def test_failed_down_does_not_claim_or_repeat(self, sleep):
        d = self.device
        d.fail_down = True
        with self.assertRaises(OSError):
            self.press(double=True)
        self.assertNotIn('claim', d.events)
        self.assertEqual(d.moves, [self.screen, d.start])

    def test_cancellation_after_down_still_releases(self, sleep):
        d = self.device
        def cancelled():
            raise Halt('new snapshot')
        with self.assertRaises(Halt):
            d.press(self.bound, self.xy, lambda: True, cancelled, double=True)
        self.assertEqual(d.events, ['down', 'up'])

    def test_manual_input_prevents_starting_a_gesture(self, sleep):
        self.device.in_use = True
        with self.assertRaises(Halt):
            self.press(swipe=True)
        self.assertEqual(self.device.moves, [])
        self.assertEqual(self.device.events, [])


if __name__ == '__main__':
    unittest.main()
