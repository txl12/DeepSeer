"""Test asynchronous forecast publication without starting a reviewer or game."""
import io
import json
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from controller import Pilot
from test_autobattle import FakeDesktop, fight

# The real journal depends on the release's model tables.
with patch.dict(sys.modules, journal=SimpleNamespace(append=lambda *args: None)):
    from reviewer import Look


class ForecastGuard(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.pilot = Pilot(root.name, desktop=FakeDesktop(), threaded=False)
        self.addCleanup(self.pilot.close)
        with patch.object(threading.Thread, 'start'):
            self.look = Look(root.name, {'seconds': 30})
        self.look.push_guard = self.pilot.forecast_current
        self.msg, self.reply = fight()
        self.msg['battle']['turns'].append(dict(turn=1, server_round=6))
        self.msg['battle']['_live']['round'] = self.reply['turn'] = 2
        self.pilot.observe(self.msg, self.reply, time.perf_counter())
        self.shown = self.pilot.present(self.msg, self.reply)
        self.look.follow('{}', self.shown)
        self.ticket = self.look.current

    def push(self):
        output = io.StringIO()
        with redirect_stdout(output):
            sent = self.look.push(self.ticket, self.shown['top'], '维持原推')
        self.assertEqual(sent, bool(output.getvalue()))
        return json.loads(output.getvalue()) if sent else None

    def test_server_number_and_single_bad_read_do_not_suppress_current_reply(self):
        self.assertEqual(self.shown['record_turn'], 2)
        self.pilot.sync.sample(8)
        self.assertEqual(self.push()['turn'], 7)

    def test_silent_recorder_blocks_all_late_output_paths(self):
        self.pilot.sync.sample(8)
        self.pilot.sync.sample(8)
        cases = [None, dict(stage=2, change=False, why='维持原推'),
                 dict(stage=2, change=True, move=dict(action_type='skill', skill_id=13)),
                 dict(error='后台异常')]
        for row in cases:
            with self.subTest(row=row):
                self.look.follow('{}', self.shown)
                ticket = self.look.current
                output = io.StringIO()
                with redirect_stdout(output):
                    if row and 'error' in row:
                        self.look.finish(ticket, row['error'])
                    else:
                        self.look.settle(ticket, row, '超时')
                self.assertFalse(ticket.verdict[0])
                self.assertEqual(output.getvalue(), '')
                self.assertIsNone(self.look.current)

    def test_new_server_turn_blocks_old_reply_before_screen_advances(self):
        self.msg['battle']['turns'].append(dict(turn=2, server_round=7))
        self.msg['battle']['_live']['round'] = self.reply['turn'] = 3
        self.pilot.observe(self.msg, self.reply, time.perf_counter())
        self.assertIsNone(self.push())

    def test_closed_match_blocks_its_forecast_but_not_a_later_manual_game(self):
        self.pilot.close()
        self.assertIsNone(self.push())
        self.look.follow('{}', dict(self.shown, battle_id=8, turn=1))
        self.ticket = self.look.current
        self.assertEqual(self.push()['battle_id'], 8)

    def test_no_guard_preserves_original_ticket_cancellation(self):
        self.look.push_guard = None
        self.pilot.sync.sample(8)
        self.pilot.sync.sample(8)
        self.assertEqual(self.push()['turn'], 7)
        self.look.cancel()
        self.assertIsNone(self.push())


if __name__ == '__main__':
    unittest.main()
