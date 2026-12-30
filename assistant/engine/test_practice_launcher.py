"""Verify launcher routing with temporary requests and a mocked Pilot."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from autobattle import start_auto, take_request


class PracticeLauncher(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.request = self.root / '.autobattle' / 'run-once'
        self.request.parent.mkdir()
        self.args = SimpleNamespace(logs=self.root / 'logs', replay=False, progress=True)
        location = patch('autobattle.__file__', str(self.root / 'engine' / 'autobattle.py'))
        location.start()
        self.addCleanup(location.stop)
        pilot = patch('controller.Pilot')
        self.pilot = pilot.start()
        self.addCleanup(pilot.stop)

    def test_loop_and_existing_modes_start_once_only(self):
        caps = {38319: 0}
        for mode, queue in [('practice-loop', 'practice-loop'), ('practice-match', 'practice-match'),
                            ('ranked-loop', 'ranked-loop'),
                            ('sports-match', 'sports-match'), ('sports', False), ('panel', 'panel'),
                            ('practice-panel', 'practice-panel'), ('practice-panel-manual', 'practice-panel-manual')]:
            with self.subTest(mode=mode):
                self.pilot.reset_mock()
                self.request.write_text(mode + '\n', encoding='ascii')
                self.assertIs(start_auto(self.args, pp_caps=caps), self.pilot.return_value)
                self.assertFalse(self.request.exists())
                self.assertIsNone(start_auto(self.args))
                self.pilot.assert_called_once_with(self.root, queue_match=queue, pp_caps=caps)

    def test_invalid_or_expired_requests_never_enable_a_loop(self):
        for mode in ('loop', 'ranked-loops', 'sports-loop', 'practice-loop\nranked',
                     'practice-loop'.ljust(32) + 'ranked'):
            self.request.write_text(mode, encoding='ascii')
            self.assertIsNone(start_auto(self.args))
            self.assertFalse(self.request.exists())
        self.request.write_text('practice-loop', encoding='ascii')
        os.utime(self.request, (0, 0))
        self.assertIsNone(take_request(self.request))
        self.assertFalse(self.request.exists())
        self.pilot.assert_not_called()

    def test_replay_exercise_and_non_live_workers_leave_request_untouched(self):
        self.request.write_text('practice-loop', encoding='ascii')
        for changes in [dict(replay=True), dict(progress=False), dict(logs=self.root / 'exercise' / 'logs')]:
            args = SimpleNamespace(**{**vars(self.args), **changes})
            self.assertIsNone(start_auto(args))
            self.assertTrue(self.request.exists())
        self.pilot.assert_not_called()

    @unittest.skipUnless(os.name == 'nt', 'Windows cmd semantics')
    def test_no_existing_process_does_not_abort_before_start(self):
        # Reproduce findstr's "no prior instance" exit code. Run only the
        # request-writing section in an isolated directory, never the GUI.
        base = Path(__file__).resolve().parents[1]
        cmd = (base / 'AutoBattle-1600.cmd').read_text(encoding='ascii')
        snippet = cmd[cmd.index('echo See .autobattle'):cmd.index('start "" /wait')]
        batch = self.root / 'flag-test.cmd'
        batch.write_text('@echo off\nset DEEPSEER_AUTOPLAY=practice-loop\n'
                         'cmd /d /c exit 1\n' + snippet + 'echo reached-stub\nexit /b 0\n',
                         encoding='ascii')
        result = subprocess.run([os.environ['COMSPEC'], '/d', '/c', batch.name],
                                cwd=self.root, capture_output=True, timeout=5)
        self.assertIn(b'reached-stub', result.stdout)
        self.assertEqual(take_request(self.request), 'practice-loop')

    def test_batch_entries_are_explicit_and_reject_unknown_modes_before_start(self):
        # Inspect text only. Neither launcher may be executed by these tests.
        base = Path(__file__).resolve().parents[1]
        cmd = (base / 'AutoBattle-1600.cmd').read_text(encoding='ascii')
        before_start = cmd.split('cd /d', 1)[0]
        self.assertIn('if not [%2]==[] goto usage', before_start)
        self.assertIn('set "DEEPSEER_AUTOPLAY="', before_start)
        self.assertIn('if [%1]==[] set "DEEPSEER_AUTOPLAY=practice-match"', before_start)
        options = re.findall(r'if /I "%~1"=="([\w-]+)" set "DEEPSEER_AUTOPLAY=([\w-]+)"', before_start)
        self.assertEqual(dict(options), {
            'panel': 'panel', 'practice': 'practice-match', 'loop': 'practice-loop',
            'watch': 'sports', 'ranked': 'sports-match', 'ranked-loop': 'ranked-loop',
            'practice-panel': 'practice-panel', 'practice-panel-manual': 'practice-panel-manual',
        })
        self.assertIn('if not defined DEEPSEER_AUTOPLAY goto usage', before_start)
        self.assertIn('exit /b 2', cmd.split(':usage\n', 1)[1].split(':missing\n', 1)[0])
        wrapper = (base / 'Practice-Loop.cmd').read_text(encoding='ascii')
        self.assertIn('if not [%1]==[]', wrapper)
        self.assertEqual(wrapper.strip().splitlines()[-1], '"%~dp0AutoBattle-1600.cmd" loop')

    def test_ranked_loop_has_a_separate_explicit_entry_and_warning(self):
        base = Path(__file__).resolve().parents[1]
        wrapper = (base / 'Ranked-Loop.cmd').read_text(encoding='ascii')
        self.assertIn('if not [%1]==[]', wrapper)
        self.assertEqual(wrapper.strip().splitlines()[-1], '"%~dp0AutoBattle-1600.cmd" ranked-loop')
        cmd = (base / 'AutoBattle-1600.cmd').read_text(encoding='ascii')
        before_marker = cmd.split('> ".autobattle\\run-once"', 1)[0]
        self.assertIn('Continuous ranked matches affect your rank. F9 pauses.', before_marker)


if __name__ == '__main__':
    unittest.main()
