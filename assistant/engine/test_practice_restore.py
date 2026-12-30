"""Only the exact no-price practice recovery panel can receive one confirmation."""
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

    def enable_restore(self):
        self.rows[(1320, 578, 1472, 716)] = [('练习赛', (1396, 605)), ('匹配', (1399, 651))]
        self.enterContext(patch('vision.practice_banner', return_value=True))
        self.ranked = self.enterContext(patch('vision.ranked_button', return_value=False))
        self.d.restore_practice = Desktop.restore_practice.__get__(self.d)
        self.d.tap.side_effect = lambda xy, guard, claim: (guard(), claim())
        self.p.pet_names = {5: '测试精灵', 9: '另一只'}

    def test_restores_exact_roster_only_once_before_real_receipt(self):
        self.enable_restore()
        deadline = self.p.queued_until
        self.p.tick()
        self.assertTrue(self.p.restore_sent_at)
        self.assertEqual(self.p.queued_until, deadline)
        self.assertFalse(self.p.started or self.p.finished)
        self.p.next_notice_check = 0
        self.p.tick()
        self.d.tap.assert_called_once()
        self.assertEqual(self.d.tap.call_args.args[0], (903, 601))

    def test_fees_extra_names_and_ranked_background_are_never_authorized(self):
        self.enable_restore()
        body = self.rows[vision._TIMEOUT_BODY]
        for extra in ('购买', '付费', '消耗道具', '￥10', '另一种', '100', '支付'):
            body[1] = ('测试精灵' + extra, (800, 445))
            self.assertFalse(self.d.restore_practice(Mock(), Mock(), self.p.pet_names))
        body[1] = ('测试精灵', (800, 445))
        self.ranked.return_value = True
        self.assertFalse(self.d.restore_practice(Mock(), Mock(), self.p.pet_names))
        self.ranked.return_value = False
        self.rows[(1320, 578, 1472, 716)] = [('开始', (1396, 605)), ('匹配', (1399, 651))]
        self.assertFalse(self.d.restore_practice(Mock(), Mock(), self.p.pet_names))
        self.d.tap.assert_not_called()

    def test_roster_must_match_both_frames(self):
        self.enable_restore()
        with patch('vision.practice_restore_target',
                   side_effect=[('测试精灵', (903, 609)), ('另一只', (903, 609))]):
            self.assertFalse(self.d.restore_practice(Mock(), Mock(), self.p.pet_names))
        self.d.tap.assert_not_called()
