"""Only the observed bounded status gaps may retain a verified skill plan."""
from copy import deepcopy
import unittest

from autobattle import current_valid, plan_for
from test_historical_gap import snapshot


def gap(trigger, kind='skill', **fields):
    msg, reply, live = snapshot(3, kind, **fields)
    live['trigger'] = trigger
    live['missing'] += ['网络数据缺了一段', 'turns[2].enemy.stages']
    if trigger == 'turn_end':
        fields = ('player.stages', 'enemy.stages')
    else:
        fields = ('enemy.stages', 'enemy.statuses')
        live['pending_switches'] = [dict(side='enemy', to_pet_id=8)]
    for field in fields:
        side, key = field.split('.')
        del live['current'][side][key]
        live['missing'].append(field)
    return msg, reply, live


class SkillStateGaps(unittest.TestCase):
    def test_only_skill_planning_accepts_exact_gaps_and_never_invents_state(self):
        for trigger in ('turn_end', 'switch'):
            msg, reply, live = gap(trigger)
            before = deepcopy(msg)
            self.assertFalse(current_valid(live, msg['battle']['turns']))
            plan = plan_for(msg, reply)
            self.assertEqual((plan.server_round, plan.actor, plan.slots), (3, 1, (5,)))
            self.assertEqual(msg, before)
            for kind, fields in [('switch', {'to_pet_id': 4}), ('item', {'item_id': 300861})]:
                msg, reply, live = gap(trigger, kind, **fields)
                self.assertIsNone(plan_for(msg, reply))

    def test_marker_must_describe_exactly_what_is_absent(self):
        for trigger in ('turn_end', 'switch'):
            for extra in ('player.statuses', 'player.hp', 'enemy.skills', 'turns[3].enemy.stages'):
                msg, reply, live = gap(trigger)
                live['missing'].append(extra)
                self.assertIsNone(plan_for(msg, reply))
            msg, reply, live = gap(trigger)
            live['missing'].pop()
            self.assertIsNone(plan_for(msg, reply))
            msg, reply, live = gap(trigger)
            live['current']['enemy']['stages'] = {}
            self.assertIsNone(plan_for(msg, reply))
            msg, reply, live = gap(trigger)
            live['trigger'] = 'decision'
            self.assertIsNone(plan_for(msg, reply))
            msg, reply, live = gap(trigger)
            del live['current']['player']['statuses']
            self.assertIsNone(plan_for(msg, reply))

    def test_only_one_pending_enemy_entering_the_active_slot(self):
        for pending in ([], [dict(side='enemy', to_pet_id=99)], [dict(side='player', to_pet_id=8)],
                        [dict(side='enemy', to_pet_id=8)] * 2, [dict(side='enemy', to_pet_id=8.0)]):
            msg, reply, live = gap('switch')
            live['pending_switches'] = pending
            self.assertIsNone(plan_for(msg, reply))
        msg, reply, live = gap('turn_end')
        live['pending_switches'] = [dict(side='enemy', to_pet_id=8)]
        self.assertIsNone(plan_for(msg, reply))

    def test_hp_slots_pp_and_team_still_required(self):
        for trigger in ('turn_end', 'switch'):
            for side in ('player', 'enemy'):
                msg, reply, live = gap(trigger)
                live['current'][side]['hp'] = 0
                self.assertIsNone(plan_for(msg, reply))
            for slot, field, value in [(4, 'pp', 0), (4, 'pp', None), (0, 'pp', -1),
                                       (0, 'pp', False), (0, 'id', 11), (0, 'id', None)]:
                msg, reply, live = gap(trigger)
                live['current']['player']['skills'][slot][field] = value
                self.assertIsNone(plan_for(msg, reply))
            msg, reply, live = gap(trigger)
            live['current']['player']['bench_hp'] = live['current']['player']['bench_hp'][1:]
            self.assertIsNone(plan_for(msg, reply))

    def test_both_legal_lists_must_match_once(self):
        for trigger in ('turn_end', 'switch'):
            for source in ('game', 'model'):
                for n in (0, 2):
                    msg, reply, live = gap(trigger)
                    if source == 'game':
                        live['legal_actions'] = reply['top'] * n
                    else:
                        reply['legal'] = reply['top'] * n
                    self.assertIsNone(plan_for(msg, reply))

    def test_ignores_wrong_session_round_or_non_network_state(self):
        for trigger in ('turn_end', 'switch'):
            msg, reply, live = gap(trigger)
            self.assertIsNone(plan_for(msg, dict(reply, battle_id=8)))
            self.assertIsNone(plan_for(msg, dict(reply, turn=2)))
            self.assertIsNone(plan_for(msg, dict(reply, turn=5, record_turn=3)))
            self.assertIsNone(plan_for(dict(msg, source='screen'), reply))
            msg['battle']['turns'][0]['state_source'] = 'screen'
            self.assertIsNone(plan_for(msg, reply))


if __name__ == '__main__':
    unittest.main()
