"""Synthetic test fixtures. No game window or real input required."""
import os
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from autobattle import plan_for, receipt, start_auto
from controller import BlockedInput, Desktop, Pilot, F9, Halt, WindowInput
from vision import bar, competitive, medicine
from autobattle import clock_correction, completed_rounds, decision_round, display_round, take_request
from vision import practice_banner, ranked_button, visible_round, draft_question


def fight(kind='skill', phase='fight', **fields):
    act = dict(action_type=kind, **(fields or {'skill_id': 14}))
    # The normal gesture fixtures retain all six tiles, including a KO.
    # Reflow after 0/0 is exercised separately in test_compact_bench.
    roster = [dict(pet_id=i, hp=0 if i == 2 else 10, max_hp=10)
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

    def test_server_gap_keeps_dense_model_history(self):
        m, r = fight()
        b = m['battle']
        b['turns'] = [dict(turn=1, server_round=1), dict(turn=2, server_round=2)]
        r['turn'] = b['_live']['round'] = 3
        p = plan_for(m, r)
        b['turns'].append(dict(turn=3, server_round=5, clicked=r['top'][0]))
        self.assertIn('回执缺失', receipt(p, m))
        r['turn'] = b['_live']['round'] = 4
        r['curve'] = [dict(turn=i) for i in range(1, 5)]
        shown = display_round(m, r)
        self.assertEqual([a['turn'] for a in shown['curve']], [1, 2, 3, 6])
        self.assertEqual((shown['turn'], shown['record_turn'], r['turn']), (6, 4, 4))
        self.assertEqual(plan_for(m, shown), plan_for(m, r))
        self.assertEqual(plan_for(m, r).server_round, 6)
        self.assertEqual(completed_rounds(b['turns']), 5)
        self.assertIs(display_round(m, shown), shown)
        stop = display_round(m, dict(type='stop', status='等待结算', curve=r['curve']))
        self.assertEqual([p['turn'] for p in stop['curve']], [1, 2, 3, 6])
        self.assertEqual(display_round(m, dict(type='end', turn=3))['turn'], 5)

    def test_zero_pp_fifth_needs_catalog_zero_and_both_legal_lists(self):
        m, r = fight('skill', skill_id=38319)
        live = m['battle']['_live']
        skills = live['current']['player']['skills']
        skills[4] = dict(id=38319, pp=0)
        caps = {38319: 0}
        self.assertEqual(plan_for(m, r, pp_caps=caps).slots, (5,))
        for bad in (None, {}, {38319: 5}, {38319: False}):
            self.assertIsNone(plan_for(m, r, pp_caps=bad))
        for bad in (None, False, -1, '0'):
            skills[4]['pp'] = bad
            self.assertIsNone(plan_for(m, r, pp_caps=caps))
        skills[4]['pp'] = 0
        skills[0], skills[4] = skills[4], skills[0]
        self.assertIsNone(plan_for(m, r, pp_caps=caps))
        skills[0], skills[4] = skills[4], skills[0]
        self.assertIsNone(plan_for(m, dict(r, legal=[]), pp_caps=caps))
        live['legal_actions'] = []
        self.assertIsNone(plan_for(m, r, pp_caps=caps))

    def test_engine_clock_skips_missing_receipts_but_preserves_replacement(self):
        history = [dict(turn=i, server_round=n) for i, n in enumerate(
            (k for k in range(1, 35) if k not in {16, 21, 24}), 1)]
        self.assertEqual(len(history), 31)
        self.assertEqual(completed_rounds(history), 34)
        self.assertEqual([decision_round(history, i) for i in (16, 17, 21, 23, 31)],
                         [16, 18, 23, 26, 34])
        self.assertEqual(clock_correction(dict(round=15, replace=[]), 16, 15), 16)
        for settled, dense, clock, replacing in [(28, 25, 27, ['player']), (10, 10, 9, ['enemy']),
                                                  (28, 25, 28, []), (0, 0, 0, [])]:
            self.assertIsNone(clock_correction(dict(round=clock, replace=replacing), settled, dense))

    def test_missing_or_invalid_round_is_not_used_as_a_clock(self):
        self.assertEqual(completed_rounds([]), 0)
        for n in [True, 0, -1, 1, 3.5, None, '14', 2**31]:
            self.assertEqual(completed_rounds([{}, dict(server_round=n)]), 2)
        response = dict(type='stop', status='快照损坏')
        self.assertIs(display_round(dict(type='battle_snapshot', battle=None), response), response)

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

    def test_lineup_can_be_confirmed_by_first_roster(self):
        plan = plan_for(*draft('lineup'))
        m, _ = fight()
        b = m['battle']
        b['players']['player']['pets'] = [dict(pet_id=i) for i in (1, 12, 11, 10, 9, 8)]
        self.assertEqual(receipt(plan, m), '出战六只及顺序一致')
        b['players']['player']['pets'].reverse()
        self.assertEqual(receipt(plan, m), '出战名单或顺序不同')
        b['battle_id'] = 8
        self.assertIsNone(receipt(plan, m))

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
        self.shown = 1
        self.notice = ''

    def show_gap(self, bound, text):
        self.notice = text

    def frame(self, guard):
        guard()
        return self.shown

    def read_turn(self, image, guard):
        guard()
        self.sample_round(image)
        return image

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

    def test_explicit_pass_has_no_input(self):
        self.send(*fight('pass'))
        self.assertFalse(self.desk.plays)
        self.assertIn('模型建议空过', self.p.status)

    def sample(self, value):
        self.desk.shown = value
        self.p.next_read = 0
        self.p.tick()

    def test_monitor_silence_hides_stale_advice_and_recovers_from_gap(self):
        m, r = fight()
        self.send(m, dict(type='stop'))
        for value in (9, None, 2):
            self.sample(value)
            self.assertFalse(self.p.sync.gap)
        self.sample(2)
        self.assertIn('画面第 2 回合', self.p.status)
        self.assertIn('画面第 2 回合', self.desk.notice)
        self.send(m, r)
        reply = self.p.present(m, r)
        self.assertEqual((reply['type'], reply['turn']), ('stop', 2))
        self.assertNotIn('top', reply)
        self.assertEqual(self.desk.plays, [])
        m['battle']['turns'] = [dict(turn=1, server_round=2)]
        m['battle']['_live']['round'] = r['turn'] = 2
        self.send(m, r)
        self.assertFalse(self.p.sync.gap)
        self.assertFalse(self.desk.notice)
        self.assertEqual(self.p.present(m, r)['turn'], 3)
        self.assertEqual(self.desk.plays, ['skill'])
        self.send(*fight())
        self.assertEqual(self.p.present(*fight())['type'], 'stop')
        self.assertEqual(self.desk.plays, ['skill'])

    def test_losing_focus_removes_sync_notice(self):
        self.send(*fight('pass'))
        self.sample(2)
        self.sample(2)
        self.assertTrue(self.desk.notice)
        self.desk.window_id = 2
        self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertFalse(self.desk.notice)

    def test_unaddressable_click_never_stops_round_monitor_or_requeues(self):
        self.p.queue_match = 'practice-match'
        with patch.object(self.desk, 'queue_once', create=True, side_effect=BlockedInput()) as queue:
            self.p.tick()
            self.p.tick()
            queue.assert_called_once()
        self.assertIn('取消自动匹配', self.desk.notice)
        with patch.object(self.desk, 'play', side_effect=BlockedInput('窗口坐标未命中')):
            self.send(*fight())
        self.assertFalse(self.p.paused)
        self.assertFalse(self.p.sent)
        self.assertIn('手动操作', self.desk.notice)
        self.sample(2)
        self.sample(2)
        self.assertIn('画面第 2 回合', self.desk.notice)
        self.send(dict(type='source_lost'), dict(type='stop'))
        self.assertFalse(self.desk.notice)

    def test_ocr_recovery_requires_two_frames_and_never_replays_by_itself(self):
        self.send(*fight('pass'))
        for value in (11, 11, None, 1):
            self.sample(value)
        self.assertTrue(self.p.sync.gap)
        self.sample(1)
        self.assertFalse(self.p.sync.gap)
        self.assertFalse(self.desk.plays)
        self.send(*fight())
        self.assertEqual(self.desk.plays, ['skill'])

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

    def test_repeated_draft_does_not_cancel_group(self):
        m, r = draft()
        self.p.observe(m, r, time.perf_counter())
        group = self.p.pending
        self.p.before(m)
        self.p.observe(m, r, time.perf_counter())
        self.assertIs(self.p.pending, group)
        self.p.before(dict(type='waiting'))
        self.assertIsNone(self.p.pending)

    def test_stops_at_another_game(self):
        self.send(*draft())
        m, r = fight()
        m['battle']['battle_id'] = r['battle_id'] = 8
        self.send(m, r)
        self.assertTrue(self.p.stop.is_set())
        self.assertEqual(self.desk.plays, ['ban'])

    def test_launcher_request_consumed_only_once(self):
        path = self.p.root / 'request'
        path.write_text('sports-match\n', encoding='ascii')
        self.assertEqual(take_request(path), 'sports-match')
        self.assertIsNone(take_request(path))
        path.write_text('sports\n', encoding='ascii')
        os.utime(path, (0, 0))
        self.assertIsNone(take_request(path))


@patch('controller.time.sleep')
class WindowMessages(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.device = object.__new__(WindowInput)
        self.device.post = lambda *args: self.events.append(args) or True
        self.bound = (123, ['赛尔号', 'UnityWndClass', 1600, 900])

    def test_cancel_drag_releases_only_the_original_window(self, sleep):
        def check():
            if len(self.events) >= 4:
                raise Halt()
        with self.assertRaises(Halt):
            self.device.press(self.bound, (75, 773), check, swipe=True)
        self.assertEqual([e[0] for e in self.events], [123] * 5)
        self.assertEqual([e[1] for e in self.events], [0x200, 0x201, 0x200, 0x200, 0x202])
        self.assertEqual(self.events[-1][2:], (0, (741 << 16) | 75))

    def test_invalid_point_or_cancelled_press_never_sends_down(self, sleep):
        for point in [(-1, 10), (1600, 0), (0, 900)]:
            with self.assertRaises(ValueError):
                self.device.press(self.bound, point, lambda: True)
        def check():
            if self.events:
                raise Halt()
        with self.assertRaises(Halt):
            self.device.press(self.bound, (0, 0), check)
        self.assertEqual(self.events, [(123, 0x200, 0, 0)])

    def test_unity_uses_cursor_not_lparam(self, sleep):
        d = object.__new__(Desktop)
        d.input = self.device
        d.window = lambda: self.bound
        d.down = lambda key: False
        # Zeroed POINTs mean the physical cursor is at client (0, 0).
        d.u = SimpleNamespace(ClientToScreen=lambda *args: True, GetCursorPos=lambda p: True,
                              FindWindowExW=lambda parent, after, *args: None if after else 123,
                              WindowFromPoint=lambda p: 123, IsHungAppWindow=lambda h: False)
        for xy, swipe in [((275, 480), False), ((0, 0), True)]:
            with self.assertRaises(BlockedInput):
                d.press(self.bound, xy, lambda: True, lambda: self.fail('claimed'), swipe)
        self.assertFalse(self.events)
        d.press(self.bound, (0, 0), lambda: True)
        self.assertEqual([e[1] for e in self.events], [0x200, 0x201, 0x202])
        self.events.clear()
        d.u.WindowFromPoint = lambda p: 456
        with self.assertRaises(BlockedInput):
            d.press(self.bound, (0, 0), lambda: True)
        self.assertFalse(self.events)
        d.u.FindWindowExW = lambda parent, after, *args: 456 if after else 123
        self.assertIsNone(d.target())


class RetryDesktop(Desktop):
    def __init__(self):
        self.taps = []
        self.claims = 0
        self.view = self
        self.turn = 1
        self.closed = False
        self.messages = []

    def read(self, image, rect, *options):
        if rect[1] == 74:
            return [(f'第{self.turn}回合', (799, 92))]
        return [('高级活力药剂', (360, 762))]

    def claim(self):
        self.claims += 1

    def frame(self, guard):
        guard()
        return self

    def load(self):
        return {}

    def tap(self, xy, guard, claim=None, swipe=False):
        guard()
        if claim:
            claim()
        self.taps.append((xy, swipe))


@patch('controller.time.sleep')
class RetryTests(unittest.TestCase):
    def setUp(self):
        self.desk = RetryDesktop()
        self.plan = plan_for(*fight('switch', to_pet_id=4))

    def switch(self, guard=lambda: True):
        d = self.desk
        d.switch_pet(self.plan, guard, d.claim, d.messages.append)

    def test_limit_and_one_claim(self, sleep):
        with patch('controller.bar', return_value='bench'):
            self.switch()
        self.assertEqual(self.desk.claims, 1)
        self.assertEqual(self.desk.taps, [((732, 773), swipe)
                                        for swipe in (False, False, True, False, False)])
        self.assertIn('上限', self.desk.messages[-1])

    def test_waits_for_animation_and_rejects_past_rounds(self, sleep):
        d = self.desk
        m, r = fight('switch', to_pet_id=4)
        m['battle']['turns'].append(dict(turn=1, server_round=6))
        m['battle']['_live']['round'] = r['turn'] = 2
        plan = plan_for(m, r)
        self.assertEqual(plan.server_round, 7)
        with patch.object(d, 'wait_panel', return_value=(None, 'skills')), patch.object(
                d, 'read_turn', side_effect=[6, None, 7, 8, 8]) as read:
            self.assertEqual(d.ready_turn(plan, lambda: True, None, d.messages.append), 'skills')
            self.assertEqual(read.call_count, 3)
            self.assertIsNone(d.ready_turn(plan, lambda: True, None, d.messages.append))
        self.assertFalse(d.taps)

    def test_unknown_first_frame_and_single_bad_number_do_not_trigger_or_drop(self, sleep):
        d = self.desk
        with patch.object(d, 'wait_panel', return_value=(None, 'bench')), patch.object(
                d, 'read_turn', side_effect=[None, 12, 1]) as read:
            self.assertEqual(d.ready_turn(self.plan, lambda: True, None, d.messages.append), 'bench')
        self.assertEqual(read.call_count, 3)

    def test_closed_panel_never_retries(self, sleep):
        with patch('controller.bar', return_value='skills'):
            self.switch()
        self.assertEqual(len(self.desk.taps), 2)

    def test_changed_or_unknown_round_never_retries(self, sleep):
        with patch('controller.bar', return_value='bench'):
            for turn in (2, '?'):
                self.desk.turn = turn
                self.desk.taps.clear()
                self.switch()
                self.assertEqual(len(self.desk.taps), 2)

    def test_waiting_cancels_before_retry(self, sleep):
        d = self.desk
        with tempfile.TemporaryDirectory() as root:
            pilot = Pilot(root, desktop=FakeDesktop(), threaded=False)
            pilot.tick()
            pilot.observe(*fight('switch', to_pet_id=4), time.perf_counter())
            job = pilot.pending
            def cancel(delay):
                if len(d.taps) >= 2:
                    pilot.before({'type': 'waiting'})
            sleep.side_effect = cancel
            with self.assertRaises(Halt):
                self.switch(lambda: pilot.guard(job))
            self.assertEqual(len(d.taps), 2)
            pilot.close()

    def test_retry_open_and_medicine(self, sleep):
        d = self.desk
        with patch('controller.bar', side_effect=['skills'] * 7 + ['bench'] * 2):
            self.assertTrue(d.open_bench(self.plan, 'skills', lambda: True, d.messages.append))
        self.assertEqual(d.taps, [((1380, 818), False)] * 2)
        d.taps.clear()
        d.medicine_cache={'fixture': True}
        with patch('controller.countdown', return_value=True), patch('controller.bar', return_value='skills'), \
             patch('controller.medicine_tab', side_effect=[None,'PP','PP']), \
             patch('controller.locate_icon', return_value=(379,806)):
            d.use_item(plan_for(*fight('item', item_id=300018)), lambda: True, d.claim, d.messages.append, panel='skills')
        self.assertEqual(d.taps, [((1500, 736), False), ((379, 806), True)])
        self.assertEqual(d.claims, 1)

    def test_unverified_swipe_skips_drug_panel_and_allows_second_double(self, sleep):
        d = self.desk
        first_tap = d.tap
        def tap(xy, guard, claim=None, swipe=False):
            if swipe:
                raise BlockedInput()
            first_tap(xy, guard, claim)
        with patch.object(d, 'tap', side_effect=tap), patch('controller.bar', return_value='bench'):
            self.switch()
        self.assertEqual(d.claims, 1)
        self.assertEqual(d.taps, [((732, 773), False)]*4)
        d.taps.clear()
        with patch.object(d, 'ready_turn', return_value='skills'), self.assertRaises(BlockedInput):
            d.play(plan_for(*fight('item', item_id=300018)), lambda: True, d.claim, d.messages.append)
        self.assertFalse(d.taps)


class Layout(unittest.TestCase):
    def test_lobby_requires_both_markers(self):
        def rgb(x, y):
            return (90, 120, 220) if y < 515 else (255, 198, 45)
        self.assertTrue(competitive(rgb))
        self.assertFalse(competitive(lambda x, y: rgb(x, y) if x > 1100 else (0, 0, 0)))

    def test_practice_is_distinct_from_ranked(self):
        ribbon = lambda x, y: (125, 76, 32)
        yellow = lambda x, y: (255, 205, 39)
        self.assertTrue(practice_banner(ribbon))
        self.assertFalse(ranked_button(ribbon))
        self.assertFalse(practice_banner(yellow))
        self.assertTrue(ranked_button(yellow))
        self.assertEqual(visible_round([('第21回合', (800, 92))]), 21)
        self.assertIsNone(visible_round([('未识别', (800, 92))]))
        # Historical OCR fixture, not a verified capture for the live allowlist.
        sample = '你已经选择5个出战精灵了确定出战吗'
        with patch.dict('vision.VERIFIED_DRAFT_QUESTIONS', {'lineup': frozenset({sample})}):
            self.assertEqual(draft_question('lineup', sample), sample)
        self.assertFalse(draft_question('lineup', '是否购买出战药剂'))

    @patch('vision.countdown', return_value=True)
    def test_depleted_moves_do_not_block_bench_button(self, timer):
        for available in range(3):
            samples = {}
            for i, x in enumerate((315, 573, 831, 1089)):
                samples[x, 770] = (65, 135, 237) if i < available else (32, 67, 118)
                samples[x-30, 818] = (50, 109, 170) if i < available else (25, 54, 85)
            def rgb(x, y):
                return samples.get((x, y), (0, 0, 0))
            self.assertEqual(bar(rgb), 'other')
            for x in (1338, 1346, 1425):
                samples[x, 819] = samples[x, 837] = (115, 175, 247)
            self.assertEqual(bar(rgb), 'skills')
        timer.return_value = False
        self.assertIsNone(bar(rgb))

    def test_medicine_needs_unique_target(self):
        line = ('高级活力药剂', (401, 786))
        self.assertEqual(medicine([line], 300018), line[1])
        for lines in [[], [line, line], [line, ('购买', (810, 620))]]:
            self.assertIsNone(medicine(lines, 300018))
        self.assertIsNone(medicine([line], 300750))

    @patch('controller.bar', side_effect=['bench', 'bench', 'skills', 'skills', 'skills'])
    @patch('controller.time.sleep')
    def test_model_slot_to_client_position(self, sleep, panel):
        class Virtual(Desktop):
            can_swipe = True

            def __init__(self):
                self.taps = []
                self.view = self
                self.swipes = []

            def wait_panel(self, *args, **kwargs):
                return None, 'skills'

            def frame(self, guard):
                return self

            def load(self):
                if len(self.taps) < 3:
                    # The two-button question appears after the third pick.
                    return {(15, 447): (0, 0, 0),
                            **{(x, y): (25, 96, 210)
                               for x in (130, 300, 460, 620, 924, 1080, 1250, 1400)
                               for edge in (413, 598, 783) for y in range(edge-3, edge+4)}}
                if (937, 609) in self.taps:
                    return {(15, 447): (0, 0, 0)}
                return {**{(x, 447): (236, 242, 250) for x in (15, 115, 1440, 1570)},
                        **{(x, 608): (57, 85, 151) for x in (640, 741)},
                        **{(x, 608): (66, 158, 247) for x in (841, 963)}, (800, 608): (21, 24, 54)}

            def read(self, *args, **kwargs):
                return [('确定禁用吗', (795, 431))]

            def read_turn(self, *args, **kwargs):
                return 1

            def tap(self, xy, guard, claim=None, swipe=False):
                if claim:
                    claim()
                self.taps.append(xy)
                if swipe:
                    self.swipes.append(xy)

        desk = Virtual()
        # Explicitly inject this fake window's text for the geometry test only.
        with patch.dict('vision.VERIFIED_DRAFT_QUESTIONS', {'ban': frozenset({'确定禁用吗'})}):
            for pair in (draft(), fight(), fight('switch', to_pet_id=4)):
                desk.play(plan_for(*pair), lambda: True, lambda: True, lambda x: None)
        self.assertEqual(desk.taps, [(1432, 690), (1273, 690), (1114, 690),
                                     (937, 609), (132, 794), (1380, 818), (732, 773), (732, 773)])
        self.assertEqual(desk.swipes, [])

        with patch.object(desk, 'wait_panel', return_value=(None, 'bench')):
            desk.play(plan_for(*fight('switch', 'replace', to_pet_id=6)),
                      lambda: True, lambda: True, lambda x: None)
        self.assertEqual(desk.taps[-2:], [(1170, 773), (1170, 773)])
        self.assertEqual(desk.taps.count((1380, 818)), 1)

        desk.medicine_cache={'fixture': True}
        with patch('controller.countdown', return_value=True), \
             patch('controller.medicine_tab',return_value='PP'), \
             patch('controller.locate_icon',return_value=(379,806)):
            desk.play(plan_for(*fight('item', item_id=300018)),
                      lambda: True, lambda: True, lambda x: None)
        self.assertEqual(desk.swipes, [(379, 806)])


if __name__ == '__main__':
    unittest.main()
