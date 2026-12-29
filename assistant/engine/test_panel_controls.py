"""Panel controls with synthetic packets, a fake desktop and no worker threads."""
import tempfile
import time
import unittest

from controller import F8, F9, Halt, Pilot
from test_autobattle import draft
from test_practice_loop import Desk, pair


class PanelControls(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.d = Desk()
        self.p = Pilot(root.name, 'panel', desktop=self.d, threaded=False)
        self.addCleanup(self.p.close)

    def send(self, msg, reply, *, received=None):
        self.p.before(msg)
        self.p.observe(msg, reply, time.perf_counter() if received is None else received)

    def end(self):
        self.send(*pair(winner='player'))

    def test_defaults_follow_two_manual_games_without_input(self):
        self.assertFalse(self.p.auto_play or self.p.auto_next)
        for bid in (7, 8):
            self.p.tick()
            self.send(*pair(bid, draft))
            self.p.tick()
            self.send(*pair(bid))
            self.p.tick()
            self.assertEqual(self.p.session, (False, bid))
            self.send(*pair(bid, winner='draw'))
            self.p.tick()
            self.assertFalse(self.p.stop.is_set())
        self.assertEqual(self.p.finished, {7, 8})
        self.assertFalse(self.d.queues or self.d.plays)
        self.d.settle.assert_not_called()

    def test_play_only_and_toggling_next_preserve_current_job(self):
        self.p.configure(play=True)
        self.p.tick()
        self.send(*pair(factory=draft))
        self.p.tick()
        self.send(*pair())
        self.p.configure(next_game=True)
        self.p.configure(next_game=False)
        self.p.tick()
        self.assertEqual(self.d.plays, ['ban', 'skill'])
        self.end()
        self.p.tick()
        self.assertFalse(self.d.queues or self.p.stop.is_set())
        self.d.settle.assert_not_called()

    def test_next_only_requires_manual_first_game_and_never_plays(self):
        self.p.configure(next_game=True)
        self.p.tick()
        self.assertFalse(self.d.queues)
        self.send(*pair(factory=draft))
        self.p.tick()
        self.send(*pair())
        self.p.tick()
        self.end()
        self.p.configure(play=True)
        self.p.tick()
        self.p.configure(play=False)
        self.p.tick()
        self.p.tick()
        self.send(*pair(8))
        self.p.tick()
        self.assertEqual(self.d.queues, ['practice-match'])
        self.d.settle.assert_called_once()
        self.assertFalse(self.d.plays or self.p.stop.is_set())
        self.assertEqual(self.p.session, (False, 8))

    def test_toggling_on_does_not_authorize_old_inference_or_settlement(self):
        old = time.perf_counter() - 1
        self.p.configure(play=True, next_game=True)
        self.send(*pair(), received=old)
        self.p.tick()
        self.assertFalse(self.d.plays)
        self.send(*pair(winner='enemy'), received=old)
        self.p.tick()
        self.assertEqual(self.p.finished, {7})
        self.d.settle.assert_not_called()
        self.assertFalse(self.d.queues)

    def test_cancelling_in_flight_play_requires_fresh_advice(self):
        self.p.configure(play=True, next_game=True)
        self.send(*pair())
        normal = self.d.play

        def interrupt(plan, guard, claim, note):
            guard()
            self.p.configure(play=False)
            self.p.configure(play=True)
            guard()
            self.fail('old input survived disabling play')

        self.d.play = interrupt
        self.p.tick()
        self.assertFalse(self.p.pending or self.p.sent)
        self.d.play = normal
        self.send(*pair())
        self.p.tick()
        self.p.configure(play=False)
        self.p.configure(play=True)
        self.send(*pair())
        self.p.tick()
        self.assertEqual(self.d.plays, ['skill'])
        self.assertTrue(self.p.auto_next)

    def test_disabling_play_after_click_does_not_send_same_action_twice(self):
        self.p.configure(play=True)
        self.send(*pair())

        def clicked(plan, guard, claim, note):
            guard()
            self.d.plays.append(plan.kind)
            self.p.configure(play=False)
            claim()

        self.d.play = clicked
        self.p.tick()
        self.assertTrue(self.p.sent)
        self.p.configure(play=True)
        self.send(*pair())
        self.p.tick()
        self.assertEqual(self.d.plays, ['skill'])

    def test_cancelling_settlement_while_reading_lobby_revokes_queue(self):
        self.p.configure(next_game=True)
        self.send(*pair())
        self.end()

        def interrupt(winner, pages):
            self.p.configure(next_game=False)
            self.p.configure(next_game=True)
            return True

        self.d.settle.side_effect = interrupt
        with self.assertRaises(Halt):
            self.p.tick()
        self.p.tick()
        self.assertFalse(self.p.queue_match or self.p.settle_until or self.d.queues)

    def test_cancelling_match_before_click_invalidates_menu(self):
        self.p.configure(next_game=True)
        self.send(*pair())
        self.end()
        self.p.tick()

        def interrupt(guard, note, mode, *, claim):
            guard()
            self.p.configure(next_game=False)
            self.p.configure(next_game=True)
            guard()
            self.fail('old menu survived cancelling next game')

        self.d.queue_once = interrupt
        with self.assertRaises(Halt):
            self.p.tick()
        self.p.tick()
        self.assertFalse(self.p.queue_match or self.p.queued_until)

    def test_disabling_next_after_click_preserves_match_receipt(self):
        self.p.configure(next_game=True)
        self.send(*pair())
        self.end()
        self.p.tick()

        def clicked(guard, note, mode, *, claim):
            guard()
            self.d.queues.append(mode)
            self.p.configure(next_game=False)
            claim()
            return True

        self.d.queue_once = clicked
        self.p.tick()
        self.p.configure(next_game=True)
        self.p.tick()
        self.assertTrue(self.p.queued_until)
        self.assertEqual(self.d.queues, ['practice-match'])
        self.send(*pair(8, draft))
        self.assertEqual(self.p.session, (True, 8))
        self.assertFalse(self.p.queued_until or self.p.stop.is_set())

    def test_f9_survives_both_switches_and_settlement_until_fresh_f8(self):
        self.p.configure(play=True)
        self.send(*pair())
        self.d.keys.update((F8, F9))
        self.p.tick()
        self.d.keys.remove(F9)
        self.p.configure(play=False, next_game=True)
        self.p.configure(play=True)
        self.end()
        self.p.tick()
        self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertFalse(self.d.plays or self.d.queues)
        self.d.settle.assert_not_called()
        self.d.keys.clear()
        self.p.tick()
        self.d.keys.add(F8)
        self.p.tick()
        self.p.tick()
        self.p.tick()
        self.assertFalse(self.p.paused)
        self.assertEqual(self.d.queues, ['practice-match'])

    def test_f9_during_input_ignores_already_held_f8(self):
        self.p.configure(play=True)
        self.send(*pair())

        def interrupt(plan, guard, claim, note):
            self.d.keys.update((F8, F9))
            guard()
            self.fail('F9 did not revoke in-flight play')

        self.d.play = interrupt
        self.p.tick()
        self.d.keys.remove(F9)
        self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertFalse(self.p.pending or self.p.sent)

    def test_disconnect_before_queue_is_terminal_even_if_switches_change(self):
        self.p.configure(play=True, next_game=True)
        self.send(*pair())
        self.end()
        self.p.tick()
        self.assertTrue(self.p.queue_match)
        self.send(dict(type='source_lost'), dict(type='stop'))
        self.p.configure(play=False, next_game=False)
        self.p.configure(play=True, next_game=True)
        self.d.keys.add(F8)
        self.p.tick()
        self.assertTrue(self.p.stop.is_set())
        self.assertFalse(self.d.queues or self.d.plays)


if __name__ == '__main__':
    unittest.main()
