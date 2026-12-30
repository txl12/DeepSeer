"""Practice preparation notices are read-only, never battle receipts."""
import tempfile
import unittest
from unittest.mock import Mock, patch

import vision
from controller import Desktop, Halt, Pilot
from test_practice_loop import Desk, pair


class PracticeRestore(unittest.TestCase):
    def setUp(self):
        self.rows = {
            vision._TIMEOUT_BODY: [('以下精灵未满状态，是否立即恢复？', (795, 418)),
                                  ('测试精灵', (800, 445))],
            vision._TIMEOUT_TITLE: [('提 示', (800, 285))],
            vision._QUEUE_CHOICES: [('确 认', (903, 601)), ('取 消', (694, 615))],
        }
        self.d = Desk()
        self.d.shown = Mock()
        self.d.view = Mock()
        self.d.view.read.side_effect = lambda image, rect, *a, **kw: self.rows[rect]
        self.d.practice_queue_notice = Desktop.practice_queue_notice.__get__(self.d)
        self.d.tap = Mock()
        self.dialog = self.enterContext(patch('vision.draft_dialog', return_value=True))
        self.enterContext(patch('controller.time.sleep'))
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.p = Pilot(root, 'practice-one', desktop=self.d, threaded=False)
        self.addCleanup(self.p.close)
        self.p.tick()

    def test_animated_button_order_and_prompt_do_not_trigger_input(self):
        deadline = self.p.queued_until
        self.p.tick()
        self.assertIn('精灵状态恢复提示', self.p.status)
        self.assertNotIn('测试精灵', self.p.status)
        self.assertEqual(self.dialog.call_count, 2)
        self.assertEqual(self.p.queued_until, deadline)
        self.assertEqual(self.d.queues, ['practice-match'])
        self.assertFalse(self.p.started or self.p.finished or self.p.auto_next)
        self.d.tap.assert_not_called()

    def test_rejects_fees_swapped_buttons_and_lost_geometry(self):
        self.rows[vision._TIMEOUT_BODY].append(('消耗赛尔豆', (800, 473)))
        self.assertFalse(self.d.practice_queue_notice(Mock()))
        self.rows[vision._TIMEOUT_BODY].pop()
        self.dialog.side_effect = [True, False]
        self.assertFalse(self.d.practice_queue_notice(Mock()))
        self.dialog.side_effect = None
        self.rows[vision._QUEUE_CHOICES] = [('确认', (694, 609)), ('取消', (903, 609))]
        self.assertFalse(self.d.practice_queue_notice(Mock()))
        self.d.tap.assert_not_called()

    def test_new_snapshot_revokes_observation(self):
        def discard(guard):
            self.p.before(pair()[0])
            return True
        self.d.practice_queue_notice = discard
        with self.assertRaises(Halt):
            self.p.tick()
        self.assertNotIn('恢复提示', self.p.status)
        self.d.tap.assert_not_called()
