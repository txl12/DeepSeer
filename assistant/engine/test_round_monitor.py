"""Exercise the input thread's panel waits with a virtual clock and frames."""
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from autobattle import Plan
from controller import Desktop, Pilot, ROUND_POLL, ROUND_RECT
from vision import countdown


class Screen(Desktop):
    def __init__(self):
        self.view = self
        self.elapsed = 0
        self.frames = 0
        self.reads = []
        self.taps = []
        self.notice = ''

    def down(self, key):
        return False

    def window(self):
        return 1

    target = window

    def show_gap(self, bound, text):
        self.notice = text

    def sleep(self, seconds):
        self.elapsed += seconds

    def frame(self, guard):
        guard()
        self.frames += 1
        panel, turn = self.scene(self.frames)
        def crop(rect):
            assert rect == ROUND_RECT
            return SimpleNamespace(tobytes=lambda: str(turn).encode())
        return SimpleNamespace(load=lambda: {(0, 0): panel}, turn=turn, crop=crop)

    def read(self, image, rect, *opts):
        self.reads.append((self.elapsed, image.turn))
        return [(f'第{image.turn}回合', (800, 92))] if image.turn else []

    def tap(self, xy, guard, claim=None, swipe=False):
        guard()
        if claim:
            claim()
        self.taps.append(xy)


class RoundMonitor(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.screen = Screen()
        self.pilot = Pilot(root.name, desktop=self.screen, threaded=False)
        self.addCleanup(self.pilot.close)
        self.pilot.started = True
        self.pilot.session = (False, 7)
        self.pilot.sync.snapshot(dict(turns=[], _live=dict(round=1)))

    def play(self, scene, kind='skill', phase='fight'):
        d = self.screen
        d.scene = scene
        plan = Plan(7, phase, 1, kind, (4,), (4,), 'test', server_round=1)
        self.pilot.pending = (plan, 0)
        with patch('controller.time.perf_counter', lambda: d.elapsed), \
                patch('controller.time.sleep', d.sleep), \
                patch('controller.bar', lambda rgb: rgb(0, 0)):
            self.pilot.tick()

    def assert_stale(self):
        self.assertFalse(self.pilot.sent)
        self.assertIsNone(self.pilot.pending)
        self.assertIn('画面第 2 回合', self.screen.notice)
        self.assertLess(self.screen.elapsed, 1)

    def poll(self, turn, count):
        d = self.screen
        d.scene = lambda _: ('skills', turn)
        with patch('controller.time.perf_counter', lambda: d.elapsed):
            for _ in range(count):
                d.elapsed += ROUND_POLL + .01
                self.pilot.tick()

    def test_idle_unchanged_clock_still_samples_twice_and_rechecks(self):
        self.poll(1, 10)
        self.assertEqual(self.screen.frames, 10)
        self.assertEqual([t for _, t in self.screen.reads], [1, 1, 1])
        self.poll(2, 1)
        self.assertFalse(self.pilot.sync.gap)
        self.poll(2, 1)
        self.assertTrue(self.pilot.sync.gap)
        self.poll(1, 2)
        self.assertFalse(self.pilot.sync.gap)
        self.assertEqual([t for _, t in self.screen.reads[-4:]], [2, 2, 1, 1])
        self.assertFalse(self.screen.taps)

    def test_idle_crop_cannot_authorize_input_or_clear_deferred_job(self):
        self.poll(1, 3)
        self.assertEqual(len(self.screen.reads), 2)
        job = self.pilot.pending = object()
        self.pilot.next_read = 0
        with patch('controller.time.perf_counter', lambda: self.screen.elapsed):
            self.pilot.monitor(expected=job)
        self.assertEqual(len(self.screen.reads), 3)
        self.pilot.pending = None
        self.poll(1, 2)
        count = len(self.screen.reads)
        self.play(lambda _: ('skills', 1))
        self.assertGreater(len(self.screen.reads), count)
        self.assertEqual(len(self.screen.taps), 1)

    def test_bright_background_needs_no_digit_scan(self):
        samples = []
        def bright(x, y):
            samples.append((x, y))
            return (240, 240, 240)
        self.assertFalse(countdown(bright))
        self.assertEqual(len(samples), 4)

    def test_silent_recorder_and_missing_panel_detect_gap_within_two_polls(self):
        self.play(lambda frame: (None, 2))
        self.assert_stale()
        self.assertFalse(self.screen.taps)
        first, second = self.screen.reads
        self.assertGreaterEqual(second[0] - first[0], ROUND_POLL)

    def test_flickering_controls_never_mask_round_change(self):
        self.play(lambda frame: ('skills' if frame % 2 else 'bench', 2))
        self.assert_stale()
        self.assertFalse(self.screen.taps)

    def test_single_misread_while_waiting_does_not_discard_current_skill(self):
        def scene(frame):
            if self.screen.elapsed < .5:
                return None, 9
            if self.screen.elapsed < .8:
                return None, None
            return 'skills', 1
        self.play(scene)
        self.assertEqual(len(self.screen.taps), 1)
        self.assertEqual(len(self.pilot.sent), 1)
        self.assertEqual([value for _, value in self.screen.reads], [9, None, 1])
        self.assertFalse(self.screen.notice)

    def test_opening_bench_in_next_turn_never_clicks_portrait(self):
        self.play(lambda frame: ('skills', 1) if frame <= 2 else ('bench', 2), 'switch')
        self.assert_stale()
        self.assertEqual(self.screen.taps, [(1380, 818)])

    def test_replacement_rechecks_turn_after_automatic_panel_change(self):
        self.play(lambda frame: ('skills', 1) if frame <= 2 else ('bench', 2), 'switch', 'replace')
        self.assert_stale()
        self.assertFalse(self.screen.taps)

    def test_transient_unknown_round_does_not_reopen_the_bench(self):
        def scene(frame):
            if frame <= 2 or len(self.screen.taps) == 3:
                return 'skills', 1
            return 'bench', None if frame <= 4 else 1
        self.play(scene, 'switch')
        self.assertEqual(self.screen.taps, [(1380, 818), (732, 773), (732, 773)])
        self.assertEqual(len(self.pilot.sent), 1)


if __name__ == '__main__':
    unittest.main()
