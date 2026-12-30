"""Offline OCR and pixel checks for the ranked opening-hours notice."""
import tempfile
import unittest
from unittest.mock import Mock, patch

import vision
from controller import Desktop, F9, Halt, Pilot
from test_practice_loop import Desk, pair
from test_timeout_draft_vision import BODY, BUTTON, PROBES, TITLE


class RankedClosedTests(unittest.TestCase):
    def setUp(self):
        self.image = object()
        self.colors = dict(PROBES)
        self.rows = {
            TITLE: [('提 示', (800, 285))],
            BODY: [('6V6 巅 峰 战 的 开 放 时 间 为 每 日 1 1 ： 00 一 1 5 ： 00 和 1 8 ： 00 一 22 ： 00 ， 请 稍', (800, 439)),
                   ('后 再 来 。', (793, 467))],
            BUTTON: [('确 认', (799, 609))],
        }
        self.view = Mock()
        self.view.read.side_effect = lambda image, box, *args, **kw: self.rows.get(box, [])

    def identify(self):
        return vision.ranked_closed_dialog(
            self.view, self.image, lambda x, y: self.colors.get((x, y), (0, 0, 0)))

    def test_exact_opening_hours_and_single_confirmation(self):
        self.assertEqual(self.identify(), (799, 609))
        self.view.read.assert_any_call(self.image, TITLE, 2, None, preserve_text=True)
        self.view.read.assert_any_call(self.image, BODY, 1, None, preserve_text=True)
        self.view.read.assert_any_call(self.image, BUTTON, 2, None, preserve_text=True)

    def test_partial_changed_or_additional_text_is_unsafe(self):
        first, last = self.rows[BODY]
        text, pos = first
        for lines in ([first], [last, first], [first, ('后再来', last[1])],
                      [(text.replace('22', '23'), pos), last],
                      [(text.replace('6V6', '3V3'), pos), last],
                      [first, last, ('购买', (799, 500))],
                      [(text, (845, 439)), last]):
            with self.subTest(lines=lines):
                self.rows[BODY] = lines
                self.assertIsNone(self.identify())

    def test_missing_or_changed_title_is_unsafe(self):
        for lines in ([], [('警告', (800, 285))], [('提示', (832, 285))]):
            with self.subTest(lines=lines):
                self.rows[TITLE] = lines
                self.assertIsNone(self.identify())

    def test_only_one_centered_confirmation_is_allowed(self):
        confirm = self.rows[BUTTON][0]
        for lines in ([], [('取消', (799, 609))], [('确认', (825, 609))],
                      [confirm, confirm], [confirm, ('取消', (830, 609))]):
            with self.subTest(lines=lines):
                self.rows[BUTTON] = lines
                self.assertIsNone(self.identify())

    def test_exact_words_cannot_override_changed_geometry(self):
        for point, color in (((400, 557), (0, 0, 0)), ((745, 606), (0, 0, 0)),
                             ((900, 606), (57, 85, 151))):
            with self.subTest(point=point):
                self.colors = dict(PROBES)
                self.colors[point] = color
                self.assertIsNone(self.identify())


class RankedClosedFlow(unittest.TestCase):
    def boot(self, mode='ranked-one'):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        d = self.desk = Desk()
        d.view = Mock()
        d.shown = Mock()
        d.tap = Mock(side_effect=lambda xy, guard, claim: (guard(), claim()))
        d.ranked_text = Mock(return_value=True)
        d.dismiss_ranked_closed = Desktop.dismiss_ranked_closed.__get__(d)
        self.p = Pilot(root.name, mode, desktop=d, threaded=False)
        self.addCleanup(self.p.close)
        for name, value in [('time.sleep', None), ('vision.timeout_draft_geometry', False),
                            ('competitive', True), ('practice_banner', False), ('ranked_button', True)]:
            self.enterContext(patch('controller.' + name, return_value=value))
        self.identify = self.enterContext(patch('vision.ranked_closed_dialog', return_value=(799, 609)))
        self.p.tick()
        self.identify.assert_not_called()

    def test_double_read_and_two_consecutive_lobby_frames_then_stop(self):
        self.boot()
        self.desk.ranked_text.side_effect = [True, False, True, True]
        self.p.tick()
        self.p.tick()
        self.assertEqual(self.identify.call_count, 2)
        self.desk.tap.assert_called_once()
        self.assertEqual(self.desk.ranked_text.call_count, 4)
        self.assertIn('已核实返回大厅', self.p.status)
        self.assertTrue(self.p.stop.is_set())
        self.assertFalse(self.p.queued_until or self.p.finished or self.p.auto_next)
        self.assertEqual(self.p.queue_claims, 1)
        self.assertEqual(self.desk.queues, ['ranked-loop'])

    def test_missing_lobby_consumes_request_without_claiming_a_win_or_retry(self):
        self.boot('ranked-two')
        self.desk.ranked_text.return_value = False
        self.p.tick()
        self.p.tick()
        self.desk.tap.assert_called_once()
        self.assertTrue(self.p.stop.is_set())
        self.assertIn('未核实返回大厅', self.p.status)
        self.assertFalse(self.p.auto_next or self.p.finished)
        self.assertEqual(self.desk.queues, ['ranked-loop'])

    def test_second_frame_moved_or_lost_keeps_original_deadline(self):
        self.boot()
        deadline = self.p.queued_until
        for last in [None, (810, 609)]:
            self.identify.side_effect = [(799, 609), last]
            self.p.next_notice_check = 0
            self.p.tick()
            self.desk.tap.assert_not_called()
            self.assertEqual(self.p.queued_until, deadline)

    def test_start_of_real_match_revokes_queued_prompt_during_ocr(self):
        self.boot()
        def begin(*args):
            self.p.before(pair()[0])
            return (799, 609)
        self.identify.side_effect = begin
        with self.assertRaises(Halt):
            self.p.tick()
        self.desk.tap.assert_not_called()
        self.assertTrue(self.p.started)
        self.assertFalse(self.p.stop.is_set())

    def test_pause_before_down_cancels_confirmation(self):
        self.boot()
        def pause(xy, guard, claim):
            self.desk.keys.add(F9)
            guard()
            self.fail('F9 must revoke the gesture')
        self.desk.tap.side_effect = pause
        with self.assertRaises(Halt):
            self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertFalse(self.p.stop.is_set())

    def test_interrupted_after_down_cannot_send_again(self):
        self.boot('ranked-loop')
        def interrupt(xy, guard, claim):
            guard()
            claim()
            raise Halt()
        self.desk.tap.side_effect = interrupt
        with self.assertRaises(Halt):
            self.p.tick()
        self.p.tick()
        self.desk.tap.assert_called_once()
        self.assertFalse(self.p.auto_next)
        self.assertTrue(self.p.stop.is_set())
        self.assertIn('未核实返回大厅', self.p.status)

    def test_practice_never_dismisses_a_ranked_notice(self):
        self.boot('practice-two')
        self.p.tick()
        self.identify.assert_not_called()
        self.desk.tap.assert_not_called()
