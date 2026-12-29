"""Synthetic test fixtures. No game window or real input required."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from autobattle import plan_for, receipt, start_auto
from controller import Pilot, F9


def fight(kind='skill', phase='fight', **fields):
    act = dict(action_type=kind, **(fields or {'skill_id': 14}))
    roster = [dict(pet_id=i, hp=0 if i == 2 else 10, max_hp=0 if i == 2 else 10)
              for i in range(1, 7)]
    pet = dict(**roster[0], bench_hp=roster, stages=[], statuses=[],
               skills=[dict(id=10+i, pp=2) for i in range(5)])
    enemy = dict(pet_id=8, hp=10, max_hp=10, stages=[], statuses=[])
    live = dict(round=1, trigger='battle_begin', current=dict(player=pet, enemy=enemy),
                legal_actions=[act], partial=True, missing=['网络数据缺了一段'])
    b = dict(battle_id=7, _live=live, rule_mode='sports', turns=[],
             players=dict(player=dict(pets=roster)))
    return (dict(type='battle_snapshot', battle=b),
            dict(type='advice', phase=phase, turn=1, battle_id=7, top=[act], legal=[act]))


def draft(phase='ban'):
    bag = [dict(pet_id=i, catch_time=i+100, slot=i, banned=False) for i in range(1, 13)]
    picks = [dict(**p, action_type=phase) for p in bag]
    bp = dict(session_id=7, rule_mode='sports', phase=phase, my_bag=bag,
              opponent_pool=bag, my_starter=101 if phase == 'lineup' else None)
    picks.reverse()
    return (dict(type='bp_snapshot', bp=bp),
            dict(type='advice', phase=phase, turn=1, battle_id=7, grid=bag,
                 top=picks[:3], legal=picks, selection=[picks[-1], *picks[:5]]))


class Plans(unittest.TestCase):
    def test_slots_do_not_follow_legal_order(self):
        self.assertEqual(plan_for(*fight()).slots, (5,))
        self.assertEqual(plan_for(*fight('switch', to_pet_id=5)).slots, (5,))
        self.assertEqual(plan_for(*fight('item', item_id=300861)).ids, (300861,))
        for item in [None, 123456]:
            self.assertIsNone(plan_for(*fight('item', item_id=item)))
        for target in [1, 2, 7]:
            self.assertIsNone(plan_for(*fight('switch', to_pet_id=target)))

    def test_reject_stale_unknown_or_incomplete(self):
        for key, value in [('source', 'screen'), ('rule_mode', 'wild'), ('partial', True),
                           ('result', 'win'), ('round', 2), ('legal_actions', []),
                           ('missing', ['player.statuses']), ('missing', [])]:
            m, r = fight()
            b = m['battle']
            d = m if key == 'source' else b if key in ('rule_mode', 'partial', 'result') else b['_live']
            d[key] = value
            self.assertIsNone(plan_for(m, r), key)
        m, r = fight()
        m['battle']['_live']['current']['player']['skills'][-1]['pp'] = 0
        self.assertIsNone(plan_for(m, r))

    def test_group_and_echo(self):
        for phase, slots in [('ban', (12, 11, 10)), ('starter', (12,)),
                             ('lineup', (12, 11, 10, 9, 8))]:
            m, r = draft(phase)
            p = plan_for(m, r)
            self.assertEqual(p.slots, slots)
            self.assertIsNone(receipt(p, m))
            m['bp'].update(my_bans=p.ids, my_starter=p.ids[0], my_lineup=p.ids)
            self.assertEqual(receipt(p, m), '选人回执一致')
        m, r = draft()
        r['grid'][-1]['banned'] = True
        self.assertIsNone(plan_for(m, r))

    def test_click_and_settlement_are_separate(self):
        m, r = fight()
        p = plan_for(m, r)
        self.assertIsNone(receipt(p, m))
        act = dict(side='player', **r['top'][0])
        rec = dict(turn=1, clicked=act, actions=[dict(act, not_executed=True)])
        m['battle']['turns'].append(rec)
        self.assertEqual(receipt(p, m), '选择一致，未按建议结算')
        rec['actions'] = [act]
        self.assertEqual(receipt(p, m), '选择及执行一致')
        rec['clicked'] = dict(act, skill_id=10)
        self.assertEqual(receipt(p, m), '选择回执不同')

    def test_opt_in_never_applies_to_replay_or_exercise(self):
        with patch.dict(os.environ, {}):
            for replay in [True, False]:
                os.environ['DEEPSEER_AUTOPLAY'] = 'sports-match'
                self.assertIsNone(start_auto(SimpleNamespace(logs=Path('exercise/logs'),
                                                            replay=replay, progress=True)))


class FakeDesktop:
    def __init__(self):
        self.window_id = 1
        self.keys, self.plays = set(), []

    def down(self, key):
        return key in self.keys

    def window(self):
        return self.window_id

    target = window

    def play(self, plan, guard, claim, note):
        guard()
        claim()
        self.plays.append(plan.kind)


class Integration(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.desk = FakeDesktop()
        self.p = Pilot(root.name, desktop=self.desk, threaded=False)
        self.addCleanup(self.p.close)

    def send(self, *pair, age=0):
        self.p.observe(*pair, time.perf_counter() - age)
        self.p.tick()

    def test_dedupe_and_end(self):
        self.send(*fight())
        self.send(*fight())
        self.send(*fight('switch', to_pet_id=6))
        self.send(dict(type='source_lost'), {})
        self.send(*draft())
        self.assertEqual(self.desk.plays, ['skill'])
        self.assertTrue(self.p.stop.is_set())

    def test_new_event_f9_stale_focus(self):
        self.send(*fight(), age=25)
        self.p.observe(*fight(), time.perf_counter())
        self.send(dict(type='waiting'), dict(type='stop'))
        self.desk.window_id = 2
        self.send(*fight())
        self.assertTrue(self.p.paused)
        self.desk.keys.add(F9)
        self.send(*fight())
        self.assertEqual(self.desk.plays, [])


if __name__ == '__main__':
    unittest.main()
