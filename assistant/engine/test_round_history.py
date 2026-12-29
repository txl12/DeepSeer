"""Synthetic histories only. No client, model files or recorded matches."""
import tempfile
import time
import unittest

from autobattle import RoundSync, completed_rounds, decision_round, display_round, plan_for, receipt
from controller import Pilot
from test_autobattle import FakeDesktop, fight


def snapshot(*rounds, replacement=False):
    if replacement:
        msg, result = fight('switch', 'replace', to_pet_id=4)
        active = msg['battle']['_live']['current']['player']
        active['hp'] = active['bench_hp'][0]['hp'] = 0
    else:
        msg, result = fight()
    history = msg['battle']['turns']
    for index, value in enumerate(rounds, 1):
        row = dict(turn=index)
        if value is not None:
            row['server_round'] = value
        history.append(row)
    result['turn'] = msg['battle']['_live']['round'] = len(history) + 1
    return msg, result


class RoundHistory(unittest.TestCase):
    def test_missing_or_backward_number_cannot_erase_confirmed_gap(self):
        sync = RoundSync()
        rows = [1, 4, None, 4, 2, 10, None]
        completed = [1, 4, 5, 6, 7, 10, 11]
        for i, expected in enumerate(completed, 1):
            with self.subTest(receipts=i):
                msg, original = snapshot(*rows[:i])
                battle = msg['battle']
                self.assertTrue(sync.snapshot(battle))
                self.assertEqual(completed_rounds(battle['turns']), expected)
                self.assertEqual(sync.data, expected + 1)
                original['curve'] = [dict(turn=j) for j in range(1, i+2)]
                shown = display_round(msg, original)
                self.assertEqual(shown['turn'], expected + 1)
                self.assertEqual([point['turn'] for point in shown['curve']],
                                 [1] + [n+1 for n in completed[:i]])
                self.assertEqual(plan_for(msg, shown).server_round, expected + 1)
                self.assertEqual(display_round(msg, dict(type='end', turn=i))['turn'], expected)
                self.assertEqual(original['turn'], i+1)
                self.assertEqual([p['turn'] for p in original['curve']], list(range(1, i+2)))

    def test_bad_number_cannot_overflow_or_reset_clock(self):
        for invalid in (True, False, -1, 0, 1, 2, '17', 10.5, 1000, 2**31 - 1, 2**63):
            with self.subTest(value=invalid):
                msg, _ = snapshot(1, 4, invalid)
                history = msg['battle']['turns']
                self.assertEqual(completed_rounds(history), 5)
                self.assertEqual(decision_round(history, 4), 6)

    def test_filled_gap_never_sends_twice_in_same_server_round(self):
        with tempfile.TemporaryDirectory() as root:
            desk = FakeDesktop()
            pilot = Pilot(root, desktop=desk, threaded=False)
            try:
                for rounds, current, count in [((1, 3), 4, 1), ((1, 2, 3), 4, 1),
                                               ((1, 2, 3, 4), 5, 2)]:
                    msg, result = snapshot(*rounds)
                    desk.shown = current
                    pilot.before(msg)
                    pilot.observe(msg, result, time.perf_counter())
                    pilot.tick()
                    self.assertEqual(desk.plays, ['skill'] * count)
            finally:
                pilot.close()

    def test_receipt_follows_server_round_after_backfill(self):
        plan = plan_for(*snapshot(1, 3))
        self.assertEqual((plan.turn, plan.server_round), (3, 4))
        msg, result = snapshot(1, 2, 3)
        history = msg['battle']['turns']
        history[-1]['clicked'] = dict(action_type='skill', skill_id=13)
        self.assertIsNone(receipt(plan, msg))
        act = result['top'][0]
        history.append(dict(turn=4, server_round=4, clicked=act, actions=[dict(act, side='player')]))
        self.assertEqual(receipt(plan, msg), '选择及执行一致')
        history[-1]['server_round'] = 5
        self.assertIn('回执缺失', receipt(plan, msg))

    def test_replacement_and_skill_have_separate_keys_after_backfill(self):
        replacement = plan_for(*snapshot(1, 3, replacement=True))
        msg, result = snapshot(1, 2, 3)
        self.assertEqual(replacement.key, plan_for(*snapshot(1, 2, 3, replacement=True)).key)
        self.assertNotEqual(replacement.key, plan_for(msg, result).key)
        self.assertIsNone(receipt(replacement, msg))
        msg['battle']['_live']['current']['player']['pet_id'] = replacement.ids[0]
        self.assertEqual(receipt(replacement, msg), '补位已上场')

    def test_inferred_clock_alone_does_not_prove_execution_after_gap(self):
        plan = plan_for(*snapshot(1, 4))
        msg, result = snapshot(1, 4, None)
        history = msg['battle']['turns']
        act = result['top'][0]
        history[-1].update(clicked=act, actions=[dict(act, side='player')])
        self.assertEqual(completed_rounds(history), plan.server_round)
        self.assertIsNone(receipt(plan, msg))
        history[-1]['server_round'] = plan.server_round
        self.assertEqual(receipt(plan, msg), '选择及执行一致')


if __name__ == '__main__':
    unittest.main()
