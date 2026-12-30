"""No UI. Run the real Pilot before/observe/tick entry points with synthetic clocks."""
import time
import tempfile
import unittest
from controller import F9, Pilot
from test_autobattle import FakeDesktop, fight
from test_round_history import snapshot


class RoundRecovery(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.desk = FakeDesktop()
        self.pilot = Pilot(root.name, desktop=self.desk, threaded=False)
        self.addCleanup(self.pilot.close)

    def send(self, msg, answer, age=0):
        self.pilot.before(msg)
        self.pilot.observe(msg, answer, time.perf_counter() - age)

    def sample(self, value):
        self.desk.shown = value
        self.pilot.next_read = 0
        self.pilot.tick()

    def gap(self):
        m, r = snapshot(1, 3)
        self.send(m, dict(type='stop'))
        self.sample(5)
        self.sample(5)
        self.assertEqual(self.pilot.sync.data, 4)
        self.assertTrue(self.pilot.sync.gap)
        return m, r

    def test_new_unsent_advice_survives_false_high_ocr_but_requires_exact_round(self):
        m, r = self.gap()
        self.send(m, r)
        self.assertIsNotNone(self.pilot.pending, 'new valid advice was discarded during OCR gap')
        original = self.pilot.pending[1]
        self.sample(5)
        self.sample(4)
        self.sample(3)
        self.sample(3)
        self.assertFalse(self.pilot.sync.gap)
        self.assertFalse(self.desk.plays)  # lower but NOT matching
        self.sample(4)
        self.assertFalse(self.desk.plays)
        self.sample(4)
        self.assertEqual(self.pilot.pending[1], original)
        self.pilot.tick()
        self.assertEqual(self.desk.plays, ['skill'])
        self.send(m, r)
        self.pilot.tick()
        self.assertEqual(self.desk.plays, ['skill'])

    def test_real_gap_never_advances_recorder_clock_or_replays_expired_advice(self):
        m, r = self.gap()
        self.send(m, r, age=21)
        self.sample(5)
        self.assertIsNone(self.pilot.pending)
        self.sample(4)
        self.sample(4)
        self.pilot.tick()
        self.assertFalse(self.desk.plays)
        self.assertEqual(self.pilot.sync.data, 4)
        # The first genuinely new server snapshot may skip the absent row.
        m, r = snapshot(1, 3, 5)
        self.sample(6)
        self.sample(6)
        self.send(m, r)
        self.pilot.tick()
        self.assertEqual(self.pilot.sync.data, 6)
        self.assertEqual(self.desk.plays, ['skill'])

    def test_f9_cancels_deferred_evidence(self):
        m, r = self.gap()
        self.send(m, r)
        self.desk.keys.add(F9)
        self.pilot.tick()
        self.desk.keys.clear()
        self.assertIsNone(self.pilot.pending)
        self.sample(4); self.sample(4)
        self.assertTrue(self.pilot.paused)
        self.assertFalse(self.desk.plays)

    def test_new_incomplete_snapshot_revokes_deferred_plan(self):
        m, r = self.gap()
        self.send(m, r)
        self.send(m, dict(type='stop'))
        self.sample(4); self.sample(4)
        self.pilot.tick()
        self.assertFalse(self.desk.plays)
        self.assertIsNone(self.pilot.pending)

    def test_missing_receipt_is_not_confirmation_and_late_backfill_is_not_replay(self):
        m, r = fight()
        self.send(m, r)
        self.pilot.tick()
        p = self.pilot
        key = next(iter(p.sent))
        m, reply = snapshot(2)
        self.send(m, dict(type='stop'))
        self.assertNotIn(key, p.confirmed, 'missing receipt was treated as confirmed')
        self.assertIn(key, p.unverified)
        self.assertIn(key, p.sent)
        m, r = snapshot(1, 2)
        act = dict(r['top'][0], side='player')
        m['battle']['turns'][0].update(clicked=act, actions=[act])
        self.send(m, dict(type='stop'))
        self.assertIn(key, p.confirmed)
        self.assertNotIn(key, p.unverified)
        self.assertEqual(self.desk.plays, ['skill'])


if __name__ == '__main__':
    unittest.main()
