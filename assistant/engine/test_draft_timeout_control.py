"""Practice-only, phase-bound notice recovery; all windows and input faked."""
from contextlib import ExitStack
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch, Mock
import tempfile
import time

import vision
from controller import F9, Pilot, Desktop, Halt
from test_practice_loop import Desk
from test_autobattle import draft


class TimeoutScope(TestCase):
    def boot(self, mode):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.desk = Desk()
        self.p = Pilot(root.name, mode, desktop=self.desk, threaded=False)
        self.addCleanup(self.p.close)
        self.p.tick()
        self.attempts = []
        self.claims = []
        def notice(guard, note, sent, acked, claim, acknowledge):
            guard()
            self.attempts.append((sent, acked))
            self.saved_guard = guard
            if not sent:
                claim()
                self.claims.append(1)
            return True
        self.desk.draft_timeout_once = notice

    def send(self, phase='starter', seq=4, partial=True):
        msg, result = draft(phase)
        msg['source'] = {'seq': seq}
        if partial:
            msg['bp'].update(partial=True, missing=['my_bag'])
        self.p.before(msg)
        self.p.observe(msg, dict(type='stop'), time.perf_counter())
        self.p.timeout_poll = 0

    def test_automatic_or_explicit_manual_practice_without_advice(self):
        for mode in ('practice-panel','practice-panel-manual'):
            with self.subTest(mode=mode):
                self.boot(mode)
                self.send()
                self.assertIsNone(self.p.pending)
                self.p.tick()
                self.p.timeout_poll = 0
                self.p.tick()
                self.assertEqual(self.attempts, [(False,False),(True,False)])
                self.assertEqual(self.claims, [1])
                self.assertFalse(self.desk.plays)

    def test_generic_panel_and_nonstarter_never_authorize_notice(self):
        self.boot('panel')
        self.p.configure(play=True)
        self.send()
        self.p.tick()
        self.assertFalse(self.attempts)
        self.boot('practice-panel')
        self.send(phase='ban')
        self.p.tick()
        self.assertFalse(self.attempts)

    def test_new_phase_invalidates_guard_and_late_starter_cannot_reopen(self):
        self.boot('practice-panel')
        self.send()
        self.p.tick()
        guard = self.saved_guard
        self.send('lineup',seq=5)
        with self.assertRaises(Halt):
            guard()
        self.send('starter',seq=4)
        self.p.tick()
        self.assertEqual(self.claims, [1])
        self.assertIsNone(self.p.timeout_context)
        self.assertEqual(len(self.attempts),1)

    def test_late_starter_advice_cannot_reopen_completed_phase(self):
        self.boot('practice-panel')
        message, recommendation = draft('starter')
        message['source'] = {'seq': 4}
        self.p.before(message)
        self.p.observe(message, recommendation, time.perf_counter())
        job = self.p.pending
        self.assertIsNotNone(job)
        self.assertTrue(self.p.guard(job))
        self.send('lineup', seq=5)
        self.p.before(message)
        self.p.observe(message, recommendation, time.perf_counter())
        self.assertIsNone(self.p.pending)
        with self.assertRaises(Halt):
            self.p.guard(job)

    def test_f9_and_lost_focus_block_notice(self):
        self.boot('practice-panel')
        self.send()
        self.desk.keys.add(F9)
        self.p.tick()
        self.desk.keys.clear()
        self.p.tick()
        self.assertFalse(self.attempts)
        self.assertTrue(self.p.paused)
        self.boot('practice-panel')
        self.send()
        self.p.tick()
        self.desk.window_id = 2
        with self.assertRaises(Halt):
            self.saved_guard()
        self.assertTrue(self.p.paused and self.p.focus_suspended)


class TimeoutVisionEntry(TestCase):
    def setUp(self):
        self.d = Desktop.__new__(Desktop)
        self.d.view = Mock()
        self.d.view.read.return_value = [('\u9996\u53d1', (800,120))]
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.stack.enter_context(patch('controller.time.sleep'))
        self.stack.enter_context(patch('controller.pixels', side_effect=lambda image:image))
        self.stack.enter_context(patch('controller.draft_board',side_effect=lambda rgb: rgb=='board'))
        self.stack.enter_context(patch('controller.draft_dialog',return_value=False))
        self.stack.enter_context(patch.object(vision,'timeout_draft_geometry',create=True,
                          side_effect=lambda rgb: rgb in ('notice','unknown','moved')))
        self.stack.enter_context(patch.object(vision,'timeout_draft_dialog',create=True,
                          side_effect=lambda view,image,rgb,phase: (800,609) if rgb=='notice'
                          else (810,609) if rgb=='moved' else None))
        self.sends=[]
        self.acks=[]
        self.d.tap=lambda xy,guard,claim: (guard(),claim(),self.sends.append(xy))

    def step(self, first, second=None, sent=False, acked=False):
        frames=iter((first, second or first))
        self.d.frame=lambda guard:(guard(),next(frames))[-1]
        return self.d.draft_timeout_once(lambda:True,lambda _:None,sent,acked,
                        lambda:None,lambda:self.acks.append(True))

    def test_click_needs_two_complete_matching_frames_and_no_repeat(self):
        self.assertTrue(self.step('notice','unknown'))
        self.assertTrue(self.step('notice','moved'))
        self.assertTrue(self.step('notice','board'))
        self.assertFalse(self.sends)
        self.assertTrue(self.step('notice'))
        self.assertEqual(self.sends,[(800,609)])
        self.assertTrue(self.step('notice',sent=True))
        self.assertEqual(self.sends,[(800,609)])

    def test_starter_requires_exact_heading_and_rechecks_at_click(self):
        from autobattle import plan_for
        plan = plan_for(*draft('starter'))
        self.d.view.read.return_value = [('出战', (800,120))]
        self.assertFalse(self.d.starter_board('board'))
        self.d.view.read.return_value = [('出战阵容首发', (800,120))]
        self.assertFalse(self.d.starter_board('board'))
        self.d.view.read.return_value = [('选择', (800,120)), ('首发精灵', (800,165))]
        self.assertTrue(self.d.starter_board('board'))
        self.d.view.read.return_value = [('选择首发精灵', (800,120)), ('出战', (800,165))]
        self.assertFalse(self.d.starter_board('board'))
        self.d.view.read.return_value = [('首发', (800,120))]
        self.assertTrue(self.d.starter_board('board'))

        def change_after_ready(guard, detect):
            self.assertTrue(detect('board'))
            self.assertTrue(detect('board'))
            self.d.view.read.return_value = [('出战', (800,120))]
            return 'board', True

        self.d.wait_panel = change_after_ready
        self.d.frame = lambda guard: 'board'
        with self.assertRaises(Halt):
            self.d.draft(plan, lambda: True, lambda: None, lambda _: None)
        self.assertFalse(self.sends)

    def test_clear_requires_two_positive_board_frames_after_send(self):
        self.assertTrue(self.step('blank',sent=True))
        self.assertTrue(self.step('board','blank',sent=True))
        self.assertFalse(self.acks)
        self.assertFalse(self.step('board',sent=True))
        self.assertEqual(self.acks,[True])


if __name__ == '__main__':
    main()
