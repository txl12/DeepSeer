"""Focus-recovery regressions: never send actual keyboard/mouse input."""
import tempfile
import time
import unittest
from unittest.mock import patch
from controller import F8, F9, FOCUS_STABLE, Pilot
from test_practice_loop import Desk, pair

class FocusRecovery(unittest.TestCase):
    def boot(self, mode='panel'):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d=Desk()
        self.p=Pilot(d.name,mode,desktop=self.d,threaded=False)
        self.addCleanup(self.p.close)
        self.p.tick()

    def send(self, *, received=None, **kw):
        m,r=pair(**kw)
        self.p.before(m)
        self.p.observe(m,r,time.perf_counter() if received is None else received)

    def lose(self):
        self.d.window_id=2
        self.p.tick()
        self.assertTrue(self.p.paused and self.p.focus_suspended)

    def regain(self):
        self.d.window_id=1
        self.p.tick()
        self.assertTrue(self.p.paused)
        self.p.focus_since-=FOCUS_STABLE+.01
        self.p.tick()
        self.assertFalse(self.p.paused or self.p.focus_suspended)

    def test_temporary_loss_cancels_pending_and_waits_for_fresh_advice(self):
        self.boot()
        self.p.configure(play=True)
        self.send()
        self.assertIsNotNone(self.p.pending)
        self.lose()
        self.assertIsNone(self.p.pending)
        self.send()
        old=time.perf_counter()
        self.regain()
        self.send(received=old)
        self.p.tick()
        self.assertFalse(self.d.plays)
        self.send()
        self.p.tick()
        self.assertEqual(self.d.plays,['skill'])

    def test_overlapping_window_revokes_old_job_until_stable_and_fresh(self):
        self.boot()
        self.p.configure(play=True)
        self.send()
        self.d.cover_probe = lambda bound: True
        for _ in range(4):
            self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertEqual(self.p.cover_count, 1)
        self.assertIsNone(self.p.pending)
        self.assertIsNone(self.p.focus_since)
        old = time.perf_counter()
        self.d.cover_probe = lambda bound: False
        self.regain()
        self.send(received=old)
        self.p.tick()
        self.assertFalse(self.d.plays)
        self.p.sync.sample(2)
        self.p.sync.sample(2)
        self.send()
        self.p.tick()
        self.assertFalse(self.d.plays)

    def test_wrong_window_and_bounce_never_resume(self):
        self.boot()
        self.p.configure(play=True)
        self.send()
        self.lose()
        self.d.window_id=1
        self.p.tick()
        self.p.focus_since-=FOCUS_STABLE+.01
        self.d.window_id=3
        self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertIsNone(self.p.focus_since)
        self.regain()
        self.assertEqual(self.p.bound,1)

    def test_F9_during_focus_loss_stays_latched(self):
        self.boot()
        self.p.configure(play=True)
        self.send()
        self.lose()
        self.d.keys.add(F9)
        self.p.tick()
        self.d.keys.clear()
        self.d.window_id=1
        self.p.tick()
        self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertFalse(self.p.focus_suspended)
        self.send()
        self.p.tick()
        self.assertFalse(self.d.plays)
        self.d.keys.add(F8)
        self.p.tick()
        self.assertFalse(self.p.paused)

    def test_no_duplicate_action_on_same_round_after_focus_loss(self):
        self.boot()
        self.p.configure(play=True)
        self.send()
        self.p.tick()
        self.assertEqual(self.d.plays,['skill'])
        self.lose()
        self.regain()
        self.send()
        self.p.tick()
        self.assertEqual(self.d.plays,['skill'])

    def test_practice_panel_requires_verified_queue(self):
        self.boot('practice-panel')
        self.assertTrue(self.p.auto_play and self.p.auto_next)
        self.assertEqual(self.d.queues,['practice-match'])
        self.send()
        self.p.tick()
        self.assertEqual(self.d.plays,['skill'])

    def test_manual_pause_wins_race_with_automatic_resume(self):
        self.boot()
        self.lose()
        self.d.window_id=1
        self.p.tick()
        self.p.focus_since-=FOCUS_STABLE+1
        real=self.p.resume
        def interleave(current, **kw):
            self.p.pause('panel')
            return real(current, **kw)
        with patch.object(self.p,'resume',side_effect=interleave):
            self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertFalse(self.p.focus_suspended)
        self.assertFalse(self.d.plays)

    def test_focus_recovery_renews_verified_result_window_not_queue_receipt(self):
        self.boot('practice-panel')
        self.send()
        self.p.tick()
        self.lose()
        self.send(winner='player')
        self.p.settle_until-=46
        self.regain()
        self.p.tick()
        self.d.settle.assert_called_once()
        self.assertFalse(self.p.paused)

    def test_practice_panel_initial_switch_can_be_reenabled(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.d=Desk()
        self.p=Pilot(d.name,'practice-panel',desktop=self.d,threaded=False)
        self.addCleanup(self.p.close)
        self.p.configure(next_game=False)
        self.p.tick()
        self.assertFalse(self.d.queues)
        self.p.configure(next_game=True)
        self.p.tick()
        self.assertEqual(self.d.queues,['practice-match'])

    def test_practice_panel_rejects_unclaimed_match(self):
        self.boot('practice-panel')
        self.p.queued_until=0
        self.send()
        self.assertTrue(self.p.stop.is_set())
        self.assertFalse(self.d.plays)

if __name__=='__main__':
    unittest.main()
