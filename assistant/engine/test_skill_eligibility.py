"""Synthetic skill decisions only. No screen capture or game input."""
import unittest

from autobattle import plan_for
from test_autobattle import fight


def monika():
    msg, reply = fight('skill', skill_id=38319)
    player = msg['battle']['_live']['current']['player']
    player['pet_id'] = player['bench_hp'][0]['pet_id'] = 3711
    player['skills'] = [dict(id=k, pp=0) for k in (38317, 38318, 29299, 26359, 38319)]
    return msg, reply, player


class SkillEligibility(unittest.TestCase):
    def law_move(self):
        msg, reply, player = monika()
        player['skills'][2]['id'] = reply['top'][0]['skill_id'] = 26358
        player['signs'] = [{'id': 155, 'lv': 4}]
        msg['battle']['players']['player']['pets'][0]['effects'] = [{'effect_id': 2492}]
        return msg, reply, player

    def test_active_law_allows_regular_zero_pp_move(self):
        msg, reply, player = self.law_move()
        for level in (1, 4, 5):
            player['signs'][0]['lv'] = level
            plan = plan_for(msg, reply, pp_caps={26358: 5})
            self.assertEqual((plan.actor, plan.ids, plan.slots), (3711, (26358,), (3,)))

    def test_law_needs_active_counter_and_own_soul(self):
        msg, reply, player = self.law_move()
        for level in (None, 0, -1, 6, True, '4'):
            player['signs'][0]['lv'] = level
            self.assertIsNone(plan_for(msg, reply))
        for signs in ([], [{'id': 156, 'lv': 4}], [{'id': 155, 'lv': 3}]*2):
            player['signs'] = signs
            self.assertIsNone(plan_for(msg, reply))
        msg, reply, player = self.law_move()
        pets = msg['battle']['players']['player']['pets']
        pets[1]['effects'] = pets[0].pop('effects')
        self.assertIsNone(plan_for(msg, reply))

    def test_law_cannot_replace_missing_pp_or_legal_actions(self):
        for pp in (None, -1, '0', False):
            msg, reply, player = self.law_move()
            player['skills'][2]['pp'] = pp
            self.assertIsNone(plan_for(msg, reply))
        for key in ('legal', 'legal_actions'):
            msg, reply, _ = self.law_move()
            source = reply if key == 'legal' else msg['battle']['_live']
            source[key] = []
            self.assertIsNone(plan_for(msg, reply))

    def test_monika_fifth_can_be_selected_with_all_tiles_grey(self):
        msg, reply, _ = monika()
        for caps in (None, {}, {38319: 0}):
            with self.subTest(caps=caps):
                plan = plan_for(msg, reply, pp_caps=caps)
                self.assertEqual((plan.actor, plan.ids, plan.slots), (3711, (38319,), (5,)))

    def test_monika_needs_two_unambiguous_legal_actions(self):
        for key in ('legal', 'legal_actions'):
            for values in ([], [38318], [38319, 38319]):
                msg, reply, _ = monika()
                source = reply if key == 'legal' else msg['battle']['_live']
                source[key] = [dict(action_type='skill', skill_id=k) for k in values]
                self.assertIsNone(plan_for(msg, reply))

    def test_no_exception_for_different_actor_slot_or_depleted_move(self):
        msg, reply, player = monika()
        player['pet_id'] = player['bench_hp'][0]['pet_id'] = 1
        self.assertIsNone(plan_for(msg, reply))
        msg, reply, player = monika()
        skills = player['skills']
        skills[0], skills[4] = skills[4], skills[0]
        self.assertIsNone(plan_for(msg, reply))
        msg, reply, player = monika()
        reply['top'][0]['skill_id'] = 38318
        self.assertIsNone(plan_for(msg, reply))
        player['skills'][1]['pp'] = 1
        self.assertEqual(plan_for(msg, reply).slots, (2,))

    def test_bad_pp_contradictory_catalog_and_ko_still_fail(self):
        msg, reply, player = monika()
        for cap in (1, False, '0'):
            self.assertIsNone(plan_for(msg, reply, pp_caps={38319: cap}))
        for pp in (-1, False, '0', None):
            player['skills'][4]['pp'] = pp
            self.assertIsNone(plan_for(msg, reply))
        player['skills'][4]['pp'] = 0
        player['hp'] = player['bench_hp'][0]['hp'] = 0
        self.assertIsNone(plan_for(msg, reply))


if __name__ == '__main__':
    unittest.main()
