"""Synthetic replay of a roster with only the last two live portraits left."""
import unittest
from unittest.mock import Mock, patch

from autobattle import plan_for
from controller import Halt
from test_autobattle import RetryDesktop, fight
from vision import bench_name_slot


ROWS = [('混 元 天 尊', (132, 839)), ('～ 956 / 1047', (376, 804)),
        ('圣 光 莫 妮 卡', (351, 839))]


def compact_plan():
    msg, reply = fight('switch', to_pet_id=5, label='换 圣光莫妮卡')
    player = msg['battle']['_live']['current']['player']
    player['pet_id'] = 4
    for i in (0, 1, 2, 5):
        player['bench_hp'][i].update(hp=0, max_hp=0)
    return plan_for(msg, reply)


class CompactBench(unittest.TestCase):
    def test_ko_with_cap_remains_but_removed_portraits_shift(self):
        msg, reply = fight('switch', to_pet_id=5)
        self.assertEqual(plan_for(msg, reply).bench_hint, 0)
        self.assertEqual(compact_plan().slots, (5,))
        self.assertEqual(compact_plan().bench_hint, 2)
        msg['battle']['_live']['current']['player']['bench_hp'][1]['max_hp'] = 0
        self.assertEqual(plan_for(msg, reply).bench_hint, 4)

    def test_first_removed_portrait_changes_second_reserve_to_first(self):
        msg, reply = fight('switch', 'replace', to_pet_id=2, label='换 帝录天锋')
        player = msg['battle']['_live']['current']['player']
        player['pet_id'] = 6
        player['bench_hp'][1]['hp'] = 10
        player['bench_hp'][0].update(hp=0, max_hp=0)
        plan = plan_for(msg, reply)
        self.assertEqual(plan.bench_hint, 1)
        self.assertEqual(bench_name_slot([('帝录天锋', (132,839)), ('艾夏拉', (351,839))],
                                         plan.label), 1)

    def test_strict_caption_and_unique_column(self):
        self.assertEqual(bench_name_slot(ROWS, '换 圣光莫妮卡'), 2)
        for label in ('换 莫妮卡', '换 #3711', '换 ', '圣光莫妮卡', None):
            self.assertIsNone(bench_name_slot(ROWS, label))
        for rows in (ROWS * 2, [('圣光莫妮卡', (351, 805))], [('圣光莫妮卡', (470, 839))]):
            self.assertIsNone(bench_name_slot(rows, '换 圣光莫妮卡'))

    def setUp(self):
        self.desk = RetryDesktop()
        self.desk.same_round = Mock(return_value=True)

    def drive(self, frames):
        d = self.desk
        d.view.read = Mock(side_effect=frames)
        with patch('controller.bar', return_value='bench'), patch('controller.time.sleep'):
            d.switch_pet(compact_plan(), lambda: True, d.claim, d.messages.append)

    def test_each_attempt_rechecks_and_never_targets_old_slot(self):
        self.drive([ROWS] * 6)
        self.assertEqual(self.desk.claims, 1)
        self.assertEqual(self.desk.taps, [((294, 773), drag) for drag in (False, False, True, False, False)])
        self.assertEqual(self.desk.same_round.call_count, 6)

    def test_changed_position_or_missing_name_prevents_press(self):
        self.drive([ROWS, [('圣光莫妮卡', (132, 839))]])
        self.assertFalse(self.desk.taps)
        self.drive([ROWS, ROWS, []])
        self.assertEqual(len(self.desk.taps), 2)

    def test_revoked_or_new_round_blocks_second_sample(self):
        self.desk.same_round.side_effect = [True, False]
        self.drive([ROWS])
        self.assertFalse(self.desk.taps)
        self.desk.same_round.side_effect = [True, Halt()]
        with self.assertRaises(Halt):
            self.drive([ROWS])
        self.assertFalse(self.desk.taps)
