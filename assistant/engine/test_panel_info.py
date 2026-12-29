"""Synthetic snapshots only. No game, local logs or runtime model needed."""
from copy import deepcopy
import unicodedata
import unittest

from panel_info import describe
from test_autobattle import draft, fight


class PanelInfo(unittest.TestCase):
    def setUp(self):
        self.pets = {1: '首宠', 4: '后备', 8: '对手', 12: '候选'}
        self.moves = {i: f'招式{i}' for i in range(10, 15)}

    def panel(self, msg, result):
        lines = describe(msg, result, self.pets, self.moves)
        self.assertEqual(len(lines), 3)
        for field in lines:
            for row in field.splitlines():
                width = sum(2 if unicodedata.east_asian_width(c) in 'WFA' else 1 for c in row)
                self.assertLessEqual(width, 50)
        return lines

    def test_current_hp_five_slots_and_zero_pp_are_displayed_without_mutation(self):
        msg, result = fight()
        player = msg['battle']['_live']['current']['player']
        player['skills'][4]['pp'] = 0
        original = deepcopy((msg, result))
        first, skills, choice = self.panel(msg, result)
        self.assertEqual(first, '我 首宠 10/10  敌 对手 10/10')
        self.assertEqual(skills, '1 招式10 PP2  2 招式11 PP2  3 招式12 PP2\n4 招式13 PP2  5 招式14 PP0')
        self.assertIn('技能5格 招式14', choice)
        self.assertIn('均唯一', choice)
        self.assertEqual((msg, result), original)

    def test_check_both_action_lists_independently(self):
        msg, result = fight()
        live = msg['battle']['_live']
        live['legal_actions'] *= 2
        result['legal'] = []
        self.assertIn('游戏重复 模型缺失', self.panel(msg, result)[2])
        live.pop('legal_actions')
        result['legal'] = result['top']
        self.assertIn('游戏未知 模型唯一', self.panel(msg, result)[2])

    def test_switch_position_requires_consistent_roster(self):
        msg, advice = fight('switch', 'replace', to_pet_id=4)
        self.assertIn('换宠4格 后备', self.panel(msg, advice)[2])
        player = msg['battle']['players']['player']
        player['pets'] = player['pets'][::-1]
        self.assertIn('换宠?格 后备', self.panel(msg, advice)[2])

    def test_draft_item_pass_and_no_advice(self):
        msg, result = draft()
        result['top'][0]['label'] = '私人备注'
        first, _, choice = self.panel(msg, result)
        self.assertEqual(first, '选人  我方 12 只  对方 12 只')
        self.assertEqual(choice, '禁用 候选  第 12 格')
        self.assertIn('至尊体力药剂 待定位', self.panel(*fight('item', item_id=300861))[2])
        self.assertIn('空过', self.panel(*fight('pass'))[2])
        self.assertEqual(self.panel(fight()[0], None)[2], '暂无建议')

    def test_resolves_dense_turn_and_rejects_stale_results(self):
        m, r = fight()
        m['battle']['turns'] = [{'turn': 1, 'server_round': 4}]
        m['battle']['_live']['round'] = 2
        self.assertIn('不符', self.panel(m, r)[2])
        r.update(turn=5, record_turn=2)
        self.assertIn('均唯一', self.panel(m, r)[2])
        r['battle_id'] += 1
        self.assertIn('不符', self.panel(m, r)[2])

    def test_unknowns_and_long_names_fit_and_never_take_raw_labels(self):
        m, r = fight()
        self.pets[1] = self.pets[8] = self.moves[10] = self.moves[14] = '特别长的中文名字' * 10
        current = m['battle']['_live']['current']
        current['enemy']['max_hp'] = 0
        current['player']['skills'][3].pop('pp')
        current['player']['name'] = r['top'][0]['label'] = '私人信息'
        first, skills, choice = self.panel(m, r)
        self.assertIn('?/?', first)
        self.assertIn('PP?', skills)
        self.assertIn('…', choice)
        self.assertNotIn('私人信息', first + skills + choice)

    def test_excludes_screen_unconfirmed_modes_and_malformed_data(self):
        for msg, result in [fight(), draft()]:
            self.assertEqual(self.panel(dict(msg, source='screen'), result)[1], '')
            msg.get('battle', msg.get('bp'))['rule_mode'] = 'wild'
            self.assertEqual(self.panel(msg, result)[0], '等待竞技对局数据')
        for malformed in [None, 0, [], '私人信息', {'type': 'battle_snapshot', 'battle': None}]:
            self.assertNotIn('私人信息', ''.join(self.panel(malformed, malformed)))


if __name__ == '__main__':
    unittest.main()
