"""Only synthetic lobby frames and temporary single-game launcher stubs."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

from action_reload import Halt
from auto_one import detect


class LobbyDetection(unittest.TestCase):
    def setUp(self):
        self.desk = Mock(spec=['target', 'down', 'frame', 'practice_text', 'ranked_text'])
        self.desk.target.return_value = (42, ['赛尔号', 'UnityWndClass', 1280, 720])
        self.desk.down.return_value = False
        self.desk.practice_text.return_value = self.desk.ranked_text.return_value = True

        def frame(guard):
            guard()
            return object()

        self.desk.frame.side_effect = frame
        for name, value in [('competitive', True), ('practice_banner', True),
                            ('ranked_button', False), ('draft_dialog', False),
                            ('timeout_draft_geometry', False)]:
            setattr(self, name, self.enterContext(patch('auto_one.' + name, return_value=value)))
        self.enterContext(patch('auto_one.pixels', side_effect=lambda image: image))
        self.enterContext(patch('auto_one.time.sleep'))

    def assert_blocked(self):
        try:
            self.assertIsNone(detect(self.desk))
        except Halt:
            pass

    def test_two_consistent_frames_per_mode(self):
        for practice, code in [(True, 10), (False, 20)]:
            with self.subTest(code=code):
                self.desk.reset_mock()
                self.practice_banner.return_value = practice
                self.ranked_button.return_value = not practice
                self.assertEqual(detect(self.desk), code)
                self.assertEqual(self.desk.frame.call_count, 2)
                reader = self.desk.practice_text if practice else self.desk.ranked_text
                self.assertEqual(reader.call_count, 2)

    def test_no_guessing_on_unclear_or_obstructed_frames(self):
        for check in (self.competitive, self.draft_dialog, self.timeout_draft_geometry,
                      self.practice_banner, self.ranked_button, self.desk.practice_text):
            with self.subTest(check=check):
                check.return_value = not check.return_value
                self.assert_blocked()
                check.return_value = not check.return_value
        self.practice_banner.return_value = False
        self.ranked_button.return_value = True
        self.desk.ranked_text.return_value = False
        self.assert_blocked()

    def test_mode_change_between_frames(self):
        self.practice_banner.side_effect = [True, False]
        self.ranked_button.side_effect = [False, True]
        self.assert_blocked()

    def test_pause_focus_loss_coverage_and_changed_window(self):
        self.desk.down.return_value = True
        self.assert_blocked()
        self.desk.down.return_value = False
        bound = self.desk.target.return_value
        for changed in (None, (43, bound[1]), (42, ['赛尔号', 'UnityWndClass', 1600, 900])):
            with self.subTest(changed=changed):
                self.desk.practice_text.reset_mock()
                self.desk.target.side_effect = lambda: changed if self.desk.practice_text.called else bound
                self.assert_blocked()
        self.desk.target.side_effect = None
        self.desk.frame.side_effect = Halt()
        self.assert_blocked()


@unittest.skipUnless(os.name == 'nt', 'Windows cmd semantics')
class LauncherRoute(unittest.TestCase):
    def test_exact_exit_codes_with_isolated_stubs(self):
        batch = (Path(__file__).resolve().parents[1] / 'Auto-One.cmd').read_text('ascii')
        probe = r'"runtime\python.exe" -I -B -X utf8 "engine\auto_one.py"'
        self.assertEqual(batch.count(probe), 1)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for mode in ('Practice', 'Ranked'):
                (root / f'{mode}-One.cmd').write_text(
                    f'@echo {mode}>>"%~dp0route.log"\n@exit /b 0\n', encoding='ascii')
            log = root / 'route.log'
            env = dict(os.environ, ERRORLEVEL='20')
            for code, args, expected in [(10, [], ['Practice']), (20, [], ['Ranked']),
                                         (0, [], []), (1, [], []), (9009, [], []), (10, ['extra'], [])]:
                with self.subTest(code=code, args=args):
                    log.write_text('', encoding='ascii')
                    stub = batch.replace(probe, f'cmd /d /c exit {code}')
                    (root / 'Auto-One.cmd').write_text(stub, encoding='ascii')
                    subprocess.run(['cmd.exe', '/d', '/c', 'Auto-One.cmd', *args], cwd=root, env=env,
                                   stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
                    self.assertEqual(log.read_text('ascii').splitlines(), expected)


if __name__ == '__main__':
    unittest.main()
