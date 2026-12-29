"""Synthetic snapshots with a persistent missing field on a settled turn."""
import tempfile
import time
import unittest

from autobattle import plan_for
from controller import Pilot
from test_autobattle import FakeDesktop, fight


OLD = 'turns[2].player.stages'
INCOMPLETE = '当前精灵状态不完整或有未识别的缺失字段'


def snapshot(turn=3, kind='skill', **fields):
    msg, reply = fight(kind, **fields)
    battle = msg['battle']
    battle['turns'] = [dict(turn=i, server_round=i) for i in range(1, turn)]
    live = battle['_live']
    live.update(round=turn, trigger='turn_end', missing=[OLD])
    reply['turn'] = turn
    return msg, reply, live


class HistoricalGap(unittest.TestCase):
    def rejected(self, msg, reply, reason=INCOMPLETE):
        reasons = []
        self.assertIsNone(plan_for(msg, reply, reasons=reasons))
        self.assertEqual(reasons, [reason])

    def test_persistent_second_turn_flag_does_not_block_third_or_later_turns(self):
        with tempfile.TemporaryDirectory() as root:
            desk = FakeDesktop()
            pilot = Pilot(root, desktop=desk, threaded=False)
            try:
                for turn in range(3, 8):
                    msg, reply, live = snapshot(turn)
                    pilot.observe(msg, reply, time.perf_counter())
                    self.assertEqual(pilot.pending[0].server_round, turn)
                    pilot.tick()
                    self.assertEqual(live['missing'], [OLD])
                self.assertEqual(desk.plays, ['skill'] * 5)
            finally:
                pilot.close()

    def test_only_settled_status_fields_are_ignored(self):
        msg, reply, live = snapshot()
        live['missing'] += ['网络数据缺了一段', 'turns[1].enemy.statuses',
                            'turns[1].enemy.stages', 'turns[2].player.statuses']
        self.assertEqual(plan_for(msg, reply).slots, (5,))
        for bad in ('player.stages', 'enemy.statuses', 'turns[2].player.hp',
                    'turns[2].ally.stages', 'turns[0].enemy.stages', 'turns[3].player.stages',
                    'turns[02].player.stages', 'turns[2].player.stages.extra', None):
            with self.subTest(field=bad):
                live['missing'] = [OLD, bad]
                self.rejected(msg, reply)

    def test_current_state_must_be_complete_even_when_not_flagged(self):
        for side in ('player', 'enemy'):
            for field in ('stages', 'statuses'):
                with self.subTest(side=side, field=field):
                    msg, reply, live = snapshot()
                    del live['current'][side][field]
                    self.rejected(msg, reply)

    def test_index_must_match_a_settled_history_row(self):
        for recorded in (1, 3, '2', 2.0, None):
            with self.subTest(recorded=recorded):
                msg, reply, _ = snapshot()
                msg['battle']['turns'][1]['turn'] = recorded
                self.rejected(msg, reply)
        msg, reply, _ = snapshot(2)
        self.rejected(msg, reply)

    def test_both_legal_lists_still_require_exactly_one_match(self):
        for source in ('游戏', '模型'):
            for count in (0, 2):
                with self.subTest(source=source, count=count):
                    msg, reply, live = snapshot()
                    if source == '游戏':
                        live['legal_actions'] = reply['top'] * count
                    else:
                        reply['legal'] = reply['top'] * count
                    self.rejected(msg, reply, source + '合法动作中缺少目标或目标重复')

    def test_history_exception_does_not_bypass_slot_pp_or_reserve_checks(self):
        msg, reply, live = snapshot(skill_id=11)
        skills = live['current']['player']['skills']
        skills[1]['pp'] = 0
        self.rejected(msg, reply, '技能 PP 耗尽或未知')
        skills[1]['pp'] = 1
        skills[0]['id'] = 11
        self.rejected(msg, reply, '精灵已倒下或技能栏无法唯一定位')
        msg, reply, _ = snapshot(kind='switch', to_pet_id=2)
        self.rejected(msg, reply, '换宠目标不在可用后备中')

    def test_skip_log_uses_server_round_and_reason_without_dispatch(self):
        msg, reply, live = snapshot()
        msg['battle']['turns'][1]['server_round'] = 7
        live['missing'].append('enemy.stages')
        with tempfile.TemporaryDirectory() as root:
            pilot = Pilot(root, desktop=FakeDesktop(), threaded=False)
            try:
                pilot.observe(msg, reply, time.perf_counter())
                self.assertIsNone(pilot.pending)
                self.assertFalse(pilot.sent)
                self.assertIn(f'第 8 回合 跳过 · {INCOMPLETE}', pilot.logfile.read_text(encoding='utf-8'))
            finally:
                pilot.close()


if __name__ == '__main__':
    unittest.main()
