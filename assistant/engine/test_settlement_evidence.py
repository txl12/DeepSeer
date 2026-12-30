"""Offline settlement evidence regression: no UI capture / mouse input."""
from contextlib import ExitStack
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from controller import BlockedInput, Desktop, Halt, SettlementProgress

PANEL = ('panel', (1267, 833))
DIALOG = ('dialog', (799, 609))
LOBBY = ('lobby', None)
UNKNOWN = ('unknown', None)
RANKED = ('ranked', None)


class SettlementEvidence(TestCase):
    def setUp(self):
        self.progress = SettlementProgress()
        self.desktop = Desktop.__new__(Desktop)
        self.desktop.view = Mock()
        self.desktop.practice_text = lambda image: image == LOBBY
        self.notes = []
        self.presses = []
        self.now = 100
        self.ctx = ExitStack()
        self.addCleanup(self.ctx.close)
        self.ctx.enter_context(patch('controller.time.sleep'))
        self.ctx.enter_context(patch('controller.time.perf_counter', side_effect=lambda: self.now))
        self.ctx.enter_context(patch('controller.pixels', side_effect=lambda image: image))
        self.ctx.enter_context(patch('controller.competitive', side_effect=lambda frame: frame[0] in ('lobby','ranked')))
        self.ctx.enter_context(patch('controller.practice_banner', side_effect=lambda frame: frame[0] == 'lobby'))
        self.ctx.enter_context(patch('controller.ranked_button', side_effect=lambda frame: frame[0] == 'ranked'))
        self.ctx.enter_context(patch('controller.result_panel',
            side_effect=lambda view, image, rgb, winner: image[1] if image[0] in ('panel','ambiguous') else None))
        self.ctx.enter_context(patch('controller.result_dialog',
            side_effect=lambda view, image, rgb, winner: image[1]
            if winner != 'draw' and image[0] in ('dialog','ambiguous') else None))
        def tap(xy, guard, claim):
            guard()
            claim()
            self.presses.append(xy)
        self.desktop.tap = tap

    def step(self, frame, next_frame=None, *, winner='player'):
        frames = iter((frame, frame if next_frame is None else next_frame))
        self.desktop.frame = lambda _: next(frames)
        return self.desktop.settle_once(Mock(), self.notes.append, winner, self.progress)

    def test_double_send_limit_after_positive_persistence_only(self):
        self.assertFalse(self.step(PANEL))
        self.assertFalse(self.progress.acknowledged)
        self.now += 1
        self.assertFalse(self.step(PANEL))
        self.assertEqual(self.presses, [PANEL[1]])
        self.now += .3
        self.assertFalse(self.step(PANEL, UNKNOWN))
        self.assertEqual(self.presses, [PANEL[1]])
        self.assertFalse(self.step(PANEL))
        self.assertEqual(self.presses, [PANEL[1], PANEL[1]])
        self.now += 1.3
        with self.assertRaises(BlockedInput):
            self.step(PANEL)
        self.assertEqual(self.presses, [PANEL[1], PANEL[1]])

    def test_page_progress_acknowledges_and_retires_prior_even_after_delay(self):
        self.step(PANEL)
        self.step(DIALOG)
        self.assertEqual(self.presses, [PANEL[1], DIALOG[1]])
        self.assertEqual(self.progress.acknowledged, {'战斗结果'})
        self.now += 10
        self.step(PANEL)
        self.assertEqual(self.presses, [PANEL[1], DIALOG[1]])
        self.assertFalse(self.step(LOBBY, UNKNOWN))
        self.assertEqual(self.progress.acknowledged, {'战斗结果'})
        self.assertTrue(self.step(LOBBY))
        self.assertEqual(self.progress.acknowledged, {'战斗结果','结算提示'})
        self.step(DIALOG)
        self.assertEqual(self.presses, [PANEL[1], DIALOG[1]])

    def test_lobby_and_ranked_are_never_interchangeable(self):
        self.assertFalse(self.step(LOBBY, UNKNOWN))
        self.assertFalse(self.step(PANEL, LOBBY))
        with self.assertRaises(BlockedInput):
            self.step(LOBBY, RANKED)
        self.assertFalse(self.presses)
        self.assertTrue(self.step(LOBBY))

    def test_moving_button_or_conflicting_winner_cannot_authorize_retry(self):
        self.step(DIALOG)
        self.now += 2
        displaced = ('dialog', (DIALOG[1][0] + 25, DIALOG[1][1]))
        self.assertFalse(self.step(DIALOG, displaced))
        with self.assertRaises(BlockedInput):
            self.step(displaced)
        with self.assertRaises(BlockedInput):
            self.step(DIALOG, winner='enemy')
        self.assertEqual(self.presses, [DIALOG[1]])

    def test_unknown_ambiguous_draw_and_invalid_winner_never_click(self):
        for frame in (UNKNOWN, ('ambiguous', (799, 609))):
            self.assertFalse(self.step(frame))
        self.assertFalse(self.step(DIALOG, winner='draw'))
        with self.assertRaises(BlockedInput):
            self.step(DIALOG, winner=None)
        self.assertFalse(self.presses)

    def test_send_claimed_before_interruption_does_not_mean_acknowledged(self):
        def cancelled(xy, guard, claim):
            claim()
            raise Halt()
        self.desktop.tap = cancelled
        with self.assertRaises(Halt):
            self.step(DIALOG)
        self.assertFalse(self.progress.acknowledged)
        self.assertEqual(self.progress.attempts['结算提示'][3], 1)
        self.now += 2
        self.assertTrue(self.step(LOBBY))
        self.assertEqual(self.progress.acknowledged, {'结算提示'})
        self.progress.clear()
        self.assertEqual(self.progress.attempts, {})
        self.assertEqual(self.progress.acknowledged, set())
