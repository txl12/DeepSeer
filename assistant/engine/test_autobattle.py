"""Synthetic snapshots and a fake mouse only. Run with unittest discover."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import autobattle as bridge
import controller


def fight(kind='skill', phase='fight', **fields):
    action = dict(action_type=kind, **fields)
    player = dict(pet_id=5, skills=[dict(id=11), dict(id=12)])
    live = dict(current=dict(player=player), legal_actions=[action], round=4)
    msg = dict(type='battle_snapshot', battle=dict(battle_id=7, _live=live))
    result = dict(type='advice', battle_id=7, turn=4, phase=phase,
                  legal=[action], top=[dict(action, label='动作')])
    return msg, result


class AdviceTests(unittest.TestCase):
    def test_alternative_must_be_recommended_and_legal(self):
        msg, result = fight('item', item_id=21)
        skill = dict(action_type='skill', skill_id=12)
        result['top'].append(skill)
        result['legal'] = [*result['legal'], skill]
        self.assertNotIn('alternative', bridge.event_for(1, msg, result))
        msg['battle']['_live']['legal_actions'].append(skill)
        data = bridge.event_for(1, msg, result)
        self.assertEqual(data['plan']['keys'], ['item:21'])
        self.assertEqual(data['alternative']['keys'][-1], 'slot:2')

    def test_group_selection(self):
        rows = [dict(pet_id=i, catch_time=i+100, slot=i, banned=False) for i in range(1, 7)]
        for phase, count in [('ban', 3), ('lineup', 5)]:
            choices = [dict(p, action_type=phase) for p in rows]
            bp = dict(phase=phase, session_id=11, my_starter=106)
            msg = dict(type='bp_snapshot', bp=bp)
            result = dict(type='advice', battle_id=11, phase=phase, turn=1,
                          grid=rows, legal=choices[:5], top=choices[:3],
                          selection=[choices[5], *choices[:5]])
            plan = bridge.decision(msg, result)
            self.assertEqual(plan['batch'], [f'{phase}:{i+1}' for i in range(count)])
            result['legal'] = choices[:1]
            self.assertIsNone(bridge.decision(msg, result))

    def test_network_gap_requires_current_evidence(self):
        msg, result = fight('switch', to_pet_id=8)
        battle = msg['battle']
        live = battle['_live']
        live.update(trigger='turn_end', partial=True, missing=['网络数据缺了一段'])
        current = live['current']
        bench = [dict(pet_id=i, hp=50, max_hp=100) for i in range(5, 11)]
        battle['players'] = dict(player=dict(pets=bench.copy()))
        current['player'].update(hp=50, max_hp=100, stages=[], statuses=[], bench_hp=bench)
        current['enemy'] = dict(pet_id=11, hp=60, max_hp=100, stages=[], statuses=[])
        plan = bridge.decision(msg, result)
        self.assertTrue(plan['network_gap'])
        self.assertEqual(plan['keys'][-1], 'fight-bench:4')
        bench[1].update(hp=0, max_hp=0)
        self.assertEqual(bridge.decision(msg, result)['keys'][-1], 'fight-bench:4')
        bench[1]['hp'] = 1
        self.assertIsNone(bridge.decision(msg, result))
        bench[1]['hp'] = 0
        bench[3]['hp'] = 0
        self.assertIsNone(bridge.decision(msg, result))
        bench[3]['hp'] = 50
        bench.reverse()
        self.assertIsNone(bridge.decision(msg, result))
        bench.reverse()
        live['missing'].append('player.statuses')
        self.assertIsNone(bridge.decision(msg, result))

    def test_actions(self):
        cases = [
            (fight(skill_id=12), ['skill:5:12', 'slot:2']),
            (fight('switch', to_pet_id=8), ['switch:8']),
            (fight('switch', 'replace', to_pet_id=8), ['replace:8']),
            (fight('item', item_id=21), ['item:21']),
            (fight('pass'), ['pass']),
        ]
        for pair, keys in cases:
            with self.subTest(keys=keys):
                self.assertEqual(bridge.decision(*pair)['keys'], keys)

    def test_draft_uses_original_slot(self):
        for phase in ('ban', 'starter', 'lineup'):
            choice = dict(action_type=phase, pet_id=52, catch_time=101)
            row = dict(choice, slot=0, banned=False)
            msg = dict(type='bp_snapshot', bp=dict(phase=phase, session_id=4))
            result = dict(type='advice', battle_id=4, turn=1, phase=phase,
                          top=[choice], legal=[choice], grid=[row])
            self.assertEqual(bridge.decision(msg, result)['keys'], [phase + ':0'])
            row['banned'] = True
            self.assertIsNone(bridge.decision(msg, result))

    def test_refuse_unconfirmed_actions(self):
        for change in (dict(partial=True), dict(round=5), dict(legal_actions=[])):
            msg, result = fight(skill_id=11)
            msg['battle']['_live'].update(change)
            self.assertIsNone(bridge.decision(msg, result))
        msg, result = fight(skill_id=11)
        for change in (dict(type='stop'), dict(top=[]), dict(legal=[]),
                       dict(phase='replace'), dict(battle_id=8), dict(turn=0)):
            self.assertIsNone(bridge.decision(msg, dict(result, **change)))
        msg['battle']['_live']['current']['player']['skills'].append(dict(id=11))
        self.assertIsNone(bridge.decision(msg, result))

    def test_file_bridge(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            event = home / 'latest.json'
            with patch.multiple(bridge, HOME=home, EVENT=event), patch.object(controller, 'EVENT', event):
                pair = fight(skill_id=12)
                bridge.publish(1, *pair)
                self.assertFalse(event.exists())
                (home / 'listening').touch()
                bridge.publish(2, *pair)
                data = controller.latest()
                self.assertEqual(data['plan']['token'], [7, 'fight', 4])
                self.assertNotIn('current', json.dumps(data))
                bridge.publish(3, {}, dict(type='advice'))
                self.assertIsNone(controller.latest()['plan'])
                bridge.publish(4, dict(type='source_lost'), {})
                self.assertTrue(controller.latest()['end'])


class ClickTests(unittest.TestCase):
    def test_preset_layout(self):
        buttons = controller.seer_buttons()
        self.assertEqual(len(buttons), 53)
        self.assertLess(buttons['slot:5'][0]['xy'][0], buttons['slot:1'][0]['xy'][0])
        self.assertEqual(buttons['fight-bench:5'][1], buttons['replace-bench:5'][0])
        for steps in buttons.values():
            for step in steps:
                x, y = step['xy']
                self.assertTrue(0 < x < 1600 and 0 < y < 900)
                self.assertFalse(controller.panel_matches(step['panel'], lambda x,y: (0, 0, 0)))
        def rgb(x, y):
            if x == 800 and y < 330:
                return (255, 255, 255)
            return (60, 140, 214) if y == 770 else (20, 30, 50)
        self.assertFalse(controller.panel_matches('skills', lambda x,y: (60, 140, 214) if y == 770 else (20, 30, 50)))
        self.assertTrue(controller.panel_matches('skills', rgb))
        self.assertFalse(controller.panel_matches('bench', rgb))

    def test_session_boundary(self):
        draft, battle = (10, 'draft', 1), (10, 'battle', 2)
        self.assertTrue(controller.same_session(None, draft))
        self.assertTrue(controller.same_session(draft, battle))
        self.assertTrue(controller.same_session(battle, battle))
        self.assertFalse(controller.same_session(battle, draft))
        self.assertFalse(controller.same_session(battle, (10, 'battle', 3)))
        self.assertFalse(controller.same_session(draft, (11, 'battle', 2)))

    def test_pre_click_checks(self):
        event = dict(at=10)
        target = (1, self.profile['window'])
        self.mouse.window.return_value = target
        self.mouse.down.return_value = False
        with patch.object(controller, 'latest', return_value=event) as read, patch.object(controller.time, 'perf_counter', return_value=11) as now:
            def valid():
                return controller.still_valid(self.mouse, target, event)
            self.assertTrue(valid())
            now.return_value = 15
            self.assertFalse(valid())
            now.return_value = 11
            read.return_value = {}
            self.assertFalse(valid())
            read.return_value = event
            self.mouse.down.return_value = True
            self.assertFalse(valid())
            self.mouse.down.return_value = False
            self.mouse.window.return_value = (2, target[1])
            self.assertFalse(valid())

    def setUp(self):
        self.mouse = Mock()
        self.seen = set()
        self.profile = dict(window=['test', 'fake', 640, 480],
                            buttons={'switch:8': [dict(xy=[5, 6]), dict(xy=[7, 8])]})
        self.event = dict(plan=bridge.decision(*fight('switch', to_pet_id=8)))

    def perform(self, valid=lambda: True):
        controller.execute(self.event, self.profile, self.mouse, 1, self.seen, valid)

    def test_multiple_steps_once(self):
        self.perform()
        self.perform()
        self.assertEqual([call.args[2]['xy'] for call in self.mouse.click.call_args_list],
                         [[5, 6], [7, 8]])

    def test_interrupted_sequence_never_restarts(self):
        with self.assertRaises(RuntimeError):
            self.perform(lambda: not self.mouse.click.called)
        self.perform()
        self.mouse.click.assert_called_once()

    def test_unknown_action(self):
        self.profile['buttons'].clear()
        with self.assertRaises(RuntimeError):
            self.perform()
        self.mouse.click.assert_not_called()

    def test_stop_before_first_click(self):
        with self.assertRaises(RuntimeError):
            self.perform(lambda: False)
        self.mouse.click.assert_not_called()

    def test_guard_mismatch(self):
        fake = Mock()
        fake.point.return_value = ([1, 1], None)
        fake.color.return_value = [0, 0, 0]
        with self.assertRaises(RuntimeError):
            controller.Desktop.click(fake, 1, [], dict(xy=[1, 1], guard=[[1, 1], [255]*3]), lambda: True)
        fake.u.SetCursorPos.assert_not_called()
        fake.u.mouse_event.assert_not_called()


if __name__ == '__main__':
    unittest.main()
