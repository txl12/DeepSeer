"""Priority notices run inside the single input loop. No real windows or input."""
import tempfile
import time
import unittest
from unittest.mock import patch

from controller import F8, F9, Halt, Pilot
from test_autobattle import draft
from test_practice_loop import Desk, pair


class PriorityNotice(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.desk = Desk()
        self.visible = True
        self.probes = []
        self.desk.priority_notice = self.probe
        self.pilot = Pilot(root.name, 'ranked-two', desktop=self.desk, threaded=False)
        self.addCleanup(self.pilot.close)
        self.pilot.tick()

    def probe(self, guard, note, scope):
        guard()
        self.probes.append((scope, guard))
        return self.visible

    def send(self, msg, reply):
        self.pilot.before(msg)
        self.pilot.observe(msg, reply, time.perf_counter())

    def last_probe(self):
        self.assertTrue(self.probes, 'expected a priority notice probe before battle input')
        return self.probes[-1]

    def test_needs_bound_match_but_not_advice(self):
        self.pilot.tick()
        self.assertFalse(self.probes)
        self.send(pair()[0], {'type': 'stop'})
        self.assertIsNone(self.pilot.pending)
        self.pilot.tick()
        self.assertEqual(self.last_probe()[0], (False, 7))
        self.assertFalse(self.desk.plays)

    def test_modal_preempts_advice_without_refreshing_its_age(self):
        self.send(*pair())
        now = time.perf_counter()
        self.pilot.tick()
        self.assertTrue(self.probes)
        self.assertFalse(self.desk.plays)
        self.visible = False
        with patch('controller.time.perf_counter', return_value=now + 25):
            self.pilot.tick()
            self.assertFalse(self.desk.plays)
            self.send(*pair())
            self.pilot.tick()
        self.assertEqual(self.desk.plays, ['skill'])

    def test_f9_revokes_pending_notice_and_battle_input(self):
        self.send(*pair())
        self.pilot.tick()
        guard = self.last_probe()[1]
        self.desk.keys.add(F9)
        self.pilot.tick()
        self.desk.keys.clear()
        with self.assertRaises(Halt):
            guard()
        self.pilot.tick()
        self.assertTrue(self.pilot.paused)
        self.assertEqual(len(self.probes), 1)
        self.assertFalse(self.pilot.pending or self.desk.plays)

    def test_focus_change_revokes_notice_before_down(self):
        self.send(*pair())
        self.pilot.tick()
        self.desk.window_id = 2
        with self.assertRaises(Halt):
            self.last_probe()[1]()
        self.assertFalse(self.desk.plays)

    def test_draft_guard_cannot_transfer_to_battle(self):
        self.send(*pair(7, lambda: draft('lineup')))
        self.pilot.tick()
        scope, guard = self.last_probe()
        self.assertEqual(scope, (True, 7))
        self.send(*pair())
        with self.assertRaises(Halt):
            guard()
        self.assertFalse(self.desk.plays)

    def test_two_matches_revoke_old_guards_and_never_requeue(self):
        for bid in (7, 8):
            self.send(*pair(bid))
            self.pilot.tick()
            scope, guard = self.last_probe()
            self.assertEqual(scope, (False, bid))
            self.send(*pair(bid, winner='player'))
            self.pilot.tick()
            self.pilot.tick()
            with self.assertRaises(Halt):
                guard()
        self.desk.keys.add(F8)
        self.pilot.tick()
        self.assertTrue(self.pilot.stop.is_set())
        self.assertEqual(self.desk.queues, ['ranked-loop'] * 2)
        self.assertEqual(self.desk.settle.call_count, 2)
        self.assertFalse(self.desk.plays)
