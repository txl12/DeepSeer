"""Exercise the resident worker without a game, input APIs, or administrator rights."""
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

import action_reload as ar
import controller as ctl
from test_autobattle import FakeDesktop, fight


class Stub(FakeDesktop):
    def __init__(self, *, mouse=True):
        super().__init__()
        self.closed = False

    def close(self):
        self.closed = True


class ReloadTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / '.autobattle'
        self.old = Stub()
        self.pilot = ctl.Pilot(self.root, 'ranked-loop', desktop=self.old, threaded=False)
        self.addCleanup(self.pilot.close)
        self.gate = ar.ReloadGate(self.folder)
        self.addCleanup(self.gate.close)

    def signal(self):
        ar.write(self.gate.command, self.gate.session + ' ' + 'c' * 32)

    def stage(self):
        mod = ar.fresh_actions()
        self.assertIs(mod.Halt, ctl.Halt)
        self.assertIsNot(mod.plan_for, ctl.plan_for)
        self.assertIsNot(mod.vision, ctl.vision)
        mod.Desktop = Stub
        return mod

    def test_preserves_mode_pause_bound_window_and_history(self):
        p = self.pilot
        p.finished.add(9)
        p.bound = 1
        p.pause('F9')
        current = p.sync
        self.signal()
        with patch.object(ar, 'fresh_actions', return_value=self.stage()):
            self.gate.poll(p)
        self.assertTrue(self.old.closed)
        self.assertTrue(p.paused)
        self.assertEqual(p.bound, 1)
        self.assertEqual(p.queue_match, 'ranked-loop')
        self.assertTrue(p.ranked_loop)
        self.assertIs(p.sync, current)
        self.assertEqual(p.finished, {9})
        self.assertIs(p.desk.sample_round.__self__, current)
        self.assertEqual(ar.read(self.gate.status).split()[1], 'loaded')
        p.tick()
        self.assertTrue(p.paused)
        self.assertFalse(self.old.plays or p.desk.plays)
        self.assertFalse((self.folder / 'run-once').exists())

    def test_in_flight_work_defers_one_reload(self):
        self.signal()
        with patch.object(ar, 'fresh_actions', return_value=self.stage()) as load:
            for field, value in [('session', (True, 9)), ('started', True), ('queued_until', 7),
                                 ('settle_until', 12), ('pending', object())]:
                with patch.object(self.pilot, field, value):
                    self.gate.next_check = 0
                    self.gate.poll(self.pilot)
                    self.assertEqual(ar.read(self.gate.status).split()[1], 'waiting')
            load.assert_not_called()
            for _ in range(2):
                self.gate.next_check = 0
                self.gate.poll(self.pilot)
            load.assert_called_once()
            self.assertFalse(self.gate.pending)

    def test_live_frame_during_staging_wins(self):
        mod = self.stage()
        new = Stub()
        mod.Desktop = Mock(return_value=new)
        def load():
            self.pilot.before(fight()[0])
            return mod
        self.assertFalse(self.pilot.reload_actions(load))
        self.assertTrue(new.closed)
        self.assertFalse(self.old.closed)
        self.assertIs(self.pilot.desk, self.old)

    def test_first_lobby_tick_accepts_both_queued_and_new_requests(self):
        for before in (True, False):
            with self.subTest(before=before), patch.object(ar.time, 'monotonic', return_value=10), \
                    patch.object(ar, 'fresh_actions', return_value=self.stage()) as load:
                self.gate.next_check = 0
                self.pilot.settle_until = 20
                if before:
                    self.signal()
                self.gate.poll(self.pilot)
                load.assert_not_called()
                if not before:
                    self.signal()
                self.pilot.settle_until = 0
                self.gate.poll(self.pilot)
                load.assert_called_once()
                self.assertEqual(ar.read(self.gate.status).split()[1], 'loaded')

    def test_locked_ack_retries_only_the_reply_without_pausing_or_reloading(self):
        self.signal()
        self.pilot.settle_until = 20
        self.gate.poll(self.pilot)
        self.assertEqual(ar.read(self.gate.status).split()[1], 'waiting')
        self.pilot.settle_until = 0
        with patch.object(ar, 'fresh_actions', return_value=self.stage()) as load:
            with patch.object(ar, 'write', side_effect=PermissionError()):
                self.gate.poll(self.pilot)
            self.assertTrue(self.gate.pending)
            self.pilot.started = True
            self.gate.poll(self.pilot)
            self.assertFalse(self.gate.pending)
            self.assertFalse(self.pilot.paused)
            self.assertEqual(ar.read(self.gate.status).split()[1], 'loaded')
            load.assert_called_once()

    def test_bad_update_keeps_previous_driver(self):
        self.signal()
        with patch.object(ar, 'fresh_actions', side_effect=SyntaxError()):
            self.gate.poll(self.pilot)
        self.assertFalse(self.old.closed)
        self.assertIs(self.pilot.desk, self.old)
        self.assertIs(self.pilot.planner, ctl.plan_for)
        self.assertEqual(ar.read(self.gate.status).split()[1], 'failed')

    def test_unknown_or_previous_session_never_activates(self):
        for data in ('ranked-loop', 'a' * 32 + ' ' + 'b' * 32, self.gate.session + ' ../x.py'):
            ar.write(self.gate.command, data)
            self.gate.next_check = 0
            self.gate.poll(self.pilot)
        self.assertFalse(self.old.closed)
        self.gate.close()
        self.assertEqual(ar.request(self.folder), 'offline')

    def test_separate_client_reloads_twice_without_replacing_input_thread(self):
        script = self.root / 'engine/action_reload.py'
        script.parent.mkdir()
        script.write_bytes(Path(ar.__file__).read_bytes())
        self.gate.close()
        self.pilot.pause('F9')
        import threading
        with patch.object(ctl, 'ordinary_user', return_value=True), \
                patch.object(ar, 'fresh_actions', return_value=self.stage()) as load:
            thread = threading.Thread(target=self.pilot.run, daemon=True)
            self.pilot.thread = thread
            thread.start()
            try:
                end = time.monotonic() + 2
                while not self.gate.status.exists() and time.monotonic() < end:
                    time.sleep(.01)
                for _ in range(2):
                    run = subprocess.run([sys.executable, '-I', '-B', str(script)], timeout=9,
                                         capture_output=True, text=True)
                    self.assertEqual(run.returncode, 0, run.stderr or run.stdout)
                    self.assertTrue(thread.is_alive() and self.pilot.paused)
                self.assertEqual(load.call_count, 2)
            finally:
                self.pilot.close()
        self.assertFalse(thread.is_alive())
        self.assertFalse(self.gate.status.exists())
