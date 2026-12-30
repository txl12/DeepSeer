"""Practice and opt-in ranked loops. Clicks, OCR, windows and snapshots are simulated."""
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from controller import SettlementProgress, BlockedInput, Desktop, F8, F9, Halt, Pilot
from test_autobattle import FakeDesktop, draft, fight

SCORE_CARD = ('enemy', '王者0分', 34, (799, 704))


def pair(bid=7, factory=fight, winner=None):
    msg, reply = factory()
    reply['battle_id'] = bid
    if 'battle' in msg:
        msg['battle']['battle_id'] = bid
    else:
        msg['bp']['session_id'] = bid
    if winner:
        msg['battle']['result'] = {'winner': winner}
        reply = dict(type='end', battle_id=bid, status='结束')
    return msg, reply


class Desk(FakeDesktop):
    def __init__(self):
        super().__init__()
        self.queues = []
        self.settle = Mock(return_value=True)
        self.ranked_card_evidence = Mock(return_value=None)

    def queue_once(self, guard, note, mode, *, claim=None):
        guard()
        if claim:
            claim()
        self.queues.append(mode)
        return True

    def settle_once(self, guard, note, winner, pages):
        guard()
        return self.settle(winner, pages)


class PracticeLoop(unittest.TestCase):
    def boot(self, mode='practice-loop'):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Desk()
        self.p = Pilot(tmp.name, mode, desktop=self.d, threaded=False)
        self.addCleanup(self.p.close)

    def send(self, msg, reply):
        self.p.before(msg)
        self.p.observe(msg, reply, time.perf_counter())

    def begin(self):
        self.boot()
        self.p.tick()
        self.send(*pair())
        self.p.tick()

    def test_multiple_games_reset_and_old_packets_cannot_cancel_new_job(self):
        self.boot()
        p = self.p
        for i, winner in enumerate(('player', 'enemy', 'draw'), 7):
            for _ in range(3):
                p.tick()
            self.assertEqual(self.d.queues, ['practice-match'] * (i-6))
            self.send(*pair(i, draft))
            job = p.pending
            for factory, outcome in ((draft, None), (fight, 'player'), (fight, None)):
                old = pair(i-1, factory, outcome)
                if i > 7:
                    self.assertTrue(p.stale(old[0]))
                    self.send(*old)
                    self.assertIs(p.pending, job)
            p.tick()
            self.send(*pair(i))
            p.tick()
            self.assertTrue(p.sent)
            p.sync.sample(9)
            p.sync.sample(9)
            p.show_gap()
            self.assertTrue(p.sync.gap)
            p.confirmed.update(p.sent)
            self.send(*pair(i, winner=winner))
            self.assertFalse(p.forecast_current(pair(i)[1]))
            self.assertFalse(p.started or p.sent or p.confirmed or p.pending or p.session)
            self.assertIs(self.d.sample_round.__self__, p.sync)
            self.assertFalse(p.sync.gap or p.sync.data or p.sync.screen)
            self.assertFalse(p.queue_match)
            self.send(*pair(i, winner=winner))
            p.tick()
            self.assertFalse(self.d.notice)
            self.assertTrue(p.queue_match)
            self.assertFalse(p.stop.is_set())
        self.assertEqual(self.d.plays, ['ban', 'skill'] * 3)
        self.assertEqual(self.d.settle.call_count, 3)
        self.assertEqual(p.finished, {7, 8, 9})

    def test_modes_without_loop_end_after_one_game(self):
        for mode in (False, 'practice-match', 'sports-match'):
            self.boot(mode)
            self.p.tick()
            self.send(*pair())
            self.send(*pair(winner='player'))
            self.p.tick()
            self.assertTrue(self.p.stop.is_set())
            self.assertEqual(self.p.status, '本局结束，托管停止')
            self.assertLessEqual(len(self.d.queues), 1)

    @patch('controller.time.sleep')
    def test_two_practices_after_old_score_never_queue_a_third(self, sleep):
        self.boot('practice-two')
        p = self.p
        self.d.ranked_card_evidence.return_value = SCORE_CARD
        p.tick()
        self.assertEqual(p.settled_pages.visual_card, SCORE_CARD)
        self.assertFalse(p.settled_pages.ranked or p.finished or self.d.queues)
        p.settled_pages.ranked_lobby = True
        p.tick()
        self.assertTrue(p.paused)
        self.assertFalse(self.d.queues)
        self.d.keys.add(F8)
        p.tick()
        self.d.keys.clear()
        self.d.ranked_card_evidence.return_value = None
        for bid in (7, 8):
            p.tick()
            p.tick()
            self.assertEqual(self.d.queues, ['practice-match'] * (bid - 6))
            self.send(*pair(bid))
            p.tick()
            self.assertEqual(p.practice_bid, bid)
            self.send(*pair(bid, winner='enemy'))
            self.assertFalse(p.settled_pages.visual_card or p.stop.is_set())
            p.tick()
        self.assertTrue(p.stop.is_set())
        self.assertFalse(p.auto_next or p.queue_match)
        self.assertEqual(p.finished, {7, 8})
        self.d.keys.add(F8)
        for _ in range(5):
            p.tick()
        self.assertEqual(self.d.queues, ['practice-match'] * 2)
        self.assertEqual(self.d.settle.call_count, 3)

    @patch('controller.time.sleep')
    def test_lobby_only_has_no_match_or_battle_permissions(self, sleep):
        for ranked in (False, True):
            self.boot('lobby-only')
            p = self.p
            self.assertFalse(p.auto_play or p.auto_next or p.queue_match or p.loop)
            self.d.ranked_card_evidence.return_value = SCORE_CARD
            p.tick()
            with self.assertRaises(Halt):
                p.guard()
            self.assertFalse(p.settled_pages.retry)
            p.settled_pages.ranked_lobby = ranked
            p.tick()
            self.assertTrue(p.stop.is_set())
            self.assertIn('未匹配', p.status)
            self.d.keys.add(F8)
            p.tick()
            self.assertFalse(p.finished or self.d.queues or self.d.plays)

    def test_lobby_only_on_any_other_page_exits_without_input(self):
        self.boot('lobby-only')
        self.p.tick()
        self.assertTrue(self.p.stop.is_set())
        self.d.settle.assert_not_called()
        self.assertFalse(self.d.queues or self.d.plays)

    def test_practice_cap_counts_down_even_without_match_receipt(self):
        self.boot('practice-two')
        self.p.tick()
        self.assertEqual(self.p.queue_claims, 1)
        self.p.queued_until = time.perf_counter() - 1
        self.p.tick()
        self.assertTrue(self.p.stop.is_set())
        self.assertEqual(self.d.queues, ['practice-match'])

    def test_bounded_mode_refuses_changed_queue_or_spent_budget(self):
        for mode, count in (('ranked-loop', 0), ('sports-match', 0), ('practice-match', 2)):
            self.boot('practice-two')
            self.p.queue_claims = count
            self.p.next_mode = mode
            self.p.tick()
            self.assertTrue(self.p.stop.is_set())
            self.assertFalse(self.d.queues)
            self.d.settle.assert_not_called()

    def boot_practice_restore(self, visible=True, mode='practice-one'):
        self.boot(mode)
        self.p.pet_names = {123: '测试精灵'}
        self.restore_visible = visible
        self.lobby_verified = False

        def restore(guard, claim, names):
            guard()
            if not self.restore_visible:
                return False
            self.assertEqual(names, self.p.pet_names)
            claim()
            self.restore_visible = False
            return True

        def lobby(guard):
            guard()
            return self.lobby_verified

        self.d.restore_practice = restore
        self.d.restored_lobby = lobby
        self.p.tick()

    def test_two_click_cap_includes_restore_only_attempt(self):
        self.boot_practice_restore(mode='practice-two')
        self.p.tick()
        self.assertTrue(self.p.restore_sent_at)
        self.lobby_verified = True
        self.p.restore_sent_at -= 6
        self.p.next_notice_check = 0
        self.p.tick()
        self.p.tick()
        self.assertEqual(self.p.queue_claims, 2)
        self.send(*pair(7))
        self.send(*pair(7, winner='enemy'))
        self.p.tick()
        self.assertTrue(self.p.stop.is_set())
        self.assertIn('已结算 1 局', self.p.status)
        self.assertEqual(self.p.finished, {7})
        self.d.keys.add(F8)
        self.p.tick()
        self.assertEqual(self.d.queues, ['practice-match'] * 2)

    def test_calibration_hold_cancels_before_binding_and_before_down(self):
        self.boot('practice-two')
        hold = self.p.root / 'hold-match'
        hold.touch()
        self.p.tick()
        self.assertIsNone(self.p.bound)
        self.assertFalse(self.d.queues)
        hold.unlink()
        original = self.d.queue_once
        def interrupted(*args, **kwargs):
            hold.touch()
            return original(*args, **kwargs)
        self.d.queue_once = interrupted
        with self.assertRaises(Halt):
            self.p.tick()
        self.assertEqual(self.p.queue_claims, 0)
        self.assertFalse(self.d.queues)

    def test_completed_games_also_cap_bounded_mode(self):
        self.boot('practice-two')
        self.p.finished.update([7, 8])
        self.p.tick()
        self.assertTrue(self.p.stop.is_set())
        self.assertFalse(self.d.queues)

    def test_preexisting_practice_restore_accepts_draft_without_queue(self):
        self.boot_practice_restore()
        self.assertTrue(self.p.restore_sent_at)
        self.send(*pair(1, draft))
        self.p.tick()
        self.assertEqual(self.p.practice_bid, 1)
        self.assertEqual(self.d.plays, ['ban'])
        self.assertFalse(self.d.queues or self.p.auto_next)

    def test_preexisting_restore_waits_for_lobby_and_grace_period_before_queue(self):
        self.boot_practice_restore()
        self.assertTrue(self.p.restore_sent_at)
        self.lobby_verified = True
        self.p.next_notice_check = 0
        self.p.tick()
        self.assertFalse(self.d.queues)
        self.p.restore_sent_at -= 6
        self.p.next_notice_check = 0
        self.p.tick()
        self.assertFalse(self.d.queues)
        self.p.tick()
        self.assertEqual(self.d.queues, ['practice-match'])
        self.assertEqual(self.p.queue_claims, 1)
        self.assertFalse(self.p.auto_next)

    def test_restore_after_queue_never_refunds_the_claim_on_lobby_return(self):
        self.boot_practice_restore(visible=False)
        self.assertEqual(self.d.queues, ['practice-match'])
        self.restore_visible = True
        self.p.next_notice_check = 0
        self.p.tick()
        self.assertTrue(self.p.restore_sent_at)
        self.p.restore_sent_at -= 6
        self.lobby_verified = True
        for _ in range(3):
            self.p.next_notice_check = 0
            self.p.tick()
        self.assertEqual(self.d.queues, ['practice-match'])
        self.assertEqual(self.p.queue_claims, 1)
        self.assertFalse(self.p.auto_next or self.p.queue_match)

    def test_one_practice_settles_without_auto_next(self):
        self.boot('practice-one')
        p = self.p
        self.assertFalse(p.auto_next or p.settled_pages.ranked)
        self.d.ranked_card_evidence.return_value = SCORE_CARD
        p.tick()
        self.d.ranked_card_evidence.assert_not_called()
        self.assertEqual((p.queue_claims, p.queue_limit), (1, 1))
        for msg in (pair(1, draft), pair(1)):
            self.send(*msg)
            self.assertEqual(p.practice_bid, 1)
            self.assertFalse(p.auto_next)
            p.tick()
        self.send(*pair(1, winner='player'))
        self.assertFalse(p.auto_next)
        p.tick()
        self.assertTrue(p.stop.is_set())
        self.assertEqual(p.finished, {1})
        self.d.keys.add(F8)
        p.tick()
        self.assertEqual(self.d.queues, ['practice-match'])
        self.assertEqual(self.d.settle.call_count, 1)
        self.assertFalse(p.auto_next or p.queue_match)

    def test_one_ranked_settles_without_auto_next(self):
        self.boot('ranked-one')
        p = self.p
        self.assertFalse(p.auto_next)
        self.d.ranked_card_evidence.return_value = SCORE_CARD
        p.tick()
        self.d.ranked_card_evidence.assert_not_called()
        self.assertEqual(p.queue_claims, 1)
        for msg in (pair(1, draft), pair(1), pair(1, winner='enemy')):
            self.send(*msg)
            self.assertFalse(p.auto_next)
            p.tick()
        self.assertTrue(p.stop.is_set())
        self.assertIn('已返回大厅，不再匹配', p.status)
        self.d.keys.add(F8)
        for _ in range(4):
            p.tick()
        self.assertEqual(self.d.queues, ['ranked-loop'])
        self.assertEqual(self.d.settle.call_count, 1)
        self.assertFalse(p.auto_next or p.queue_match)

    def test_single_missing_receipt_cannot_requeue(self):
        for mode, entry in [('ranked-one', 'ranked-loop'), ('practice-one', 'practice-match')]:
            with self.subTest(mode=mode):
                self.boot(mode)
                p = self.p
                p.tick()
                p.queued_until = time.perf_counter() - 1
                p.tick()
                self.assertTrue(p.stop.is_set())
                self.assertFalse(p.auto_next)
                self.assertEqual(self.d.queues, [entry])

    def test_two_ranked_only_then_stop_after_lobby_even_on_f8(self):
        self.boot('ranked-two')
        p = self.p
        self.assertTrue(p.ranked_loop and p.settled_pages.ranked)
        self.assertIn('影响段位', p.status)
        for index, winner in enumerate(('player', 'enemy'), 1):
            p.tick()
            p.tick()
            self.assertEqual(p.queue_claims, index)
            self.assertEqual(self.d.queues, ['ranked-loop'] * index)
            self.send(*pair(index, draft))
            self.assertIsNone(p.practice_bid)
            p.tick()
            self.send(*pair(index))
            p.tick()
            self.send(*pair(index, winner=winner))
            self.assertFalse(p.stop.is_set())
            p.tick()
        self.assertTrue(p.stop.is_set())
        self.assertIn('两局排位赛结算完成', p.status)
        self.assertFalse(p.auto_next or p.queue_match)
        self.assertEqual(p.finished, {1, 2})
        self.d.keys.add(F8)
        for _ in range(4):
            p.tick()
        self.assertEqual(self.d.queues, ['ranked-loop'] * 2)
        self.assertEqual(self.d.settle.call_count, 2)

    def test_ranked_two_revokes_changed_mode_before_down(self):
        self.boot('ranked-two')
        def switch_during_ocr(guard, note, mode, *, claim):
            guard()
            self.p.queue_match = self.p.next_mode = 'practice-match'
            guard()
            self.fail('changed mode was allowed to press')
        self.d.queue_once = switch_during_ocr
        with self.assertRaises(Halt):
            self.p.tick()
        self.p.tick()
        self.assertTrue(self.p.stop.is_set())
        self.assertEqual(self.p.queue_claims, 0)

    def test_ranked_two_lost_receipt_never_retries(self):
        self.boot('ranked-two')
        self.p.tick()
        self.p.queued_until = time.perf_counter() - 1
        self.p.tick()
        self.p.tick()
        self.assertTrue(self.p.stop.is_set())
        self.assertEqual(self.d.queues, ['ranked-loop'])

    def test_explicit_ranked_loop_binds_its_queue_and_pauses_on_f9(self):
        self.boot('ranked-loop')
        for bid in (7, 8):
            self.p.tick()
            self.p.tick()
            self.assertEqual(self.d.queues, ['ranked-loop'] * (bid - 6))
            self.send(*pair(bid, draft))
            self.assertIsNone(self.p.practice_bid)
            self.p.tick()
            self.send(*pair(bid))
            self.p.tick()
            self.send(*pair(bid, winner='enemy'))
            self.assertTrue(self.p.settled_pages.ranked)
            self.p.tick()
        self.d.keys.add(F9)
        self.p.tick()
        self.d.keys.clear()
        self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertEqual(self.d.plays, ['ban', 'skill'] * 2)
        self.assertEqual(self.d.queues, ['ranked-loop'] * 2)

    def test_no_takeover_without_own_queue_even_after_blocked_single_practice(self):
        for mode in ('practice-match', 'practice-one', 'ranked-loop'):
            self.boot(mode)
            self.d.queue_once = Mock(side_effect=BlockedInput('匹配模式不符'))
            self.p.tick()
            self.assertIn('匹配模式不符', self.p.status)
            self.send(*pair())
            self.p.tick()
            self.assertTrue(self.p.stop.is_set())
            self.assertFalse(self.p.pending or self.d.plays)

    def stalled_ranked_match(self):
        self.boot('ranked-loop')
        self.p.tick()
        self.send(*pair())
        self.p.tick()
        self.d.shown = 34
        self.d.ranked_card_evidence.reset_mock()
        self.d.ranked_card_evidence.return_value = SCORE_CARD
        self.p.sync.sample(34)
        self.p.sync.sample(34)
        self.assertTrue(self.p.sync.gap)

    @patch('controller.time.sleep')
    def test_missing_end_requires_quiet_gap_and_stable_score_before_lobby(self, sleep):
        self.stalled_ranked_match()
        self.p.tick()
        self.d.ranked_card_evidence.assert_not_called()
        self.p.next_card_check = 0
        self.p.tick()
        self.assertEqual(self.d.ranked_card_evidence.call_count, 3)
        self.assertEqual(self.p.finished, {7})
        self.assertEqual(self.p.settled_pages.visual_card, SCORE_CARD)
        self.assertFalse(self.p.started or self.p.session or self.p.pending or self.p.sent)
        self.assertTrue(self.p.stale(pair(winner='enemy')[0]))
        self.d.settle.assert_not_called()
        self.p.tick()
        self.d.settle.assert_called_once_with('enemy', self.p.settled_pages)
        self.assertEqual(self.d.queues, ['ranked-loop'])
        self.p.tick()
        self.assertEqual(self.d.queues, ['ranked-loop'] * 2)

    @patch('controller.time.sleep')
    def test_score_at_start_only_in_continuous_ranked_mode(self, sleep):
        for mode in ('practice-loop', 'practice-match', 'sports-match', 'panel', 'ranked-loop'):
            self.boot(mode)
            self.d.ranked_card_evidence.return_value = SCORE_CARD
            self.p.tick()
            self.assertFalse(self.p.finished)
            if mode == 'ranked-loop':
                self.assertFalse(self.d.queues)
                self.assertEqual(self.p.settled_pages.visual_card, SCORE_CARD)
                self.assertTrue(self.p.settle_until)
            else:
                self.d.ranked_card_evidence.assert_not_called()
                self.assertFalse(self.p.settle_until)

    @patch('controller.time.sleep')
    def test_score_must_match_the_screen_round_and_remain_stable(self, sleep):
        self.stalled_ranked_match()
        self.d.ranked_card_evidence.side_effect = [
            ('enemy', '王者0分', 33, (799, 704)), SCORE_CARD, None]
        for _ in range(2):
            self.p.next_card_check = 0
            self.p.tick()
            self.assertFalse(self.p.finished or self.p.settle_until)
            self.assertEqual(self.p.session, (False, 7))
        self.d.settle.assert_not_called()

    def test_f9_or_new_snapshot_revokes_score_check(self):
        for interrupt in (lambda: self.d.keys.add(F9), lambda: self.p.before(pair()[0])):
            self.stalled_ranked_match()
            self.p.next_card_check = 0
            with patch('controller.time.sleep', side_effect=lambda _: interrupt()):
                with self.assertRaises(Halt):
                    self.p.tick()
            self.assertFalse(self.p.finished or self.p.settle_until)
            self.assertEqual(self.p.session, (False, 7))
            self.d.settle.assert_not_called()

    def test_unsafe_or_unrelated_end(self):
        m, r = pair(winner='player')
        for (message, reply), reason in [
                ((dict(type='source_lost'), {}), '对局中通信中断'),
                (pair(8, winner='enemy'), '结算局号不一致'),
                (pair(winner='unknown'), '缺少有效胜负结果'),
                ((m, dict(r, battle_id=8)), '结算局号不一致'),
                ((m, dict(type='stop')), '缺少结束回执'),
                ((dict(m, source='screen'), r), '结算来源或模式未核实'),
                ((pair()[0], r), '缺少有效胜负结果'),
                ((dict(m, battle=dict(m['battle'], rule_mode='wild')), r), '结算来源或模式未核实'),
                (pair(8), '对局局号变化'),
                (pair(factory=draft), '战斗中收到选人数据')]:
            self.begin()
            self.send(message, reply)
            self.p.tick()
            self.assertTrue(self.p.stop.is_set())
            self.assertIn(reason, self.p.status)
            self.assertIn('连续练习已停止', self.p.status)
            self.d.settle.assert_not_called()
            self.assertEqual(len(self.d.queues), 1)

    def test_source_lost_after_settlement_stops_before_queue(self):
        self.begin()
        self.send(*pair(winner='player'))
        self.send(dict(type='source_lost'), dict(type='stop'))
        self.p.tick()
        self.assertTrue(self.p.stop.is_set())
        self.assertIn('结算后通信中断', self.p.status)
        self.d.settle.assert_not_called()
        self.assertEqual(len(self.d.queues), 1)

    def test_draft_received_while_paused_does_not_announce_restart(self):
        self.boot()
        self.p.tick()
        self.d.keys.add(F9)
        self.p.tick()
        self.d.keys.clear()
        self.send(*pair(factory=draft))
        self.assertEqual(self.p.status, '暂停 · F9')
        self.assertTrue(self.p.paused)
        self.assertFalse(self.p.pending)

    def test_must_have_clicked_practice_before_play(self):
        self.boot()
        self.send(*pair())
        self.p.tick()
        self.assertTrue(self.p.stop.is_set())
        self.assertFalse(self.d.queues or self.d.plays)

    def test_pre_inference_revocation(self):
        self.boot()
        def interrupt(guard, note, mode, *, claim):
            guard()
            self.p.before(pair(factory=draft)[0])
            guard()
            self.fail('queued on a changing menu')
        self.d.queue_once = interrupt
        with self.assertRaises(Halt):
            self.p.tick()
        self.assertFalse(self.p.queue_match or self.p.queued_until)

    def test_f9_latches_until_f8_even_when_result_arrives(self):
        self.begin()
        self.d.keys.add(F9)
        self.p.tick()
        self.d.keys.clear()
        self.send(*pair(winner='player'))
        self.p.tick()
        self.assertTrue(self.p.status.startswith('暂停 · '))
        self.assertIn('保持暂停', self.p.status)
        self.d.settle.assert_not_called()
        self.d.keys.add(F8)
        self.p.tick()
        self.d.keys.clear()
        self.p.tick()
        self.d.keys.add(F9)
        self.p.tick()
        self.d.keys.clear()
        self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertEqual(len(self.d.queues), 1)
        self.d.keys.add(F8)
        self.p.tick()
        self.p.tick()
        self.assertEqual(len(self.d.queues), 2)

    def test_focus_and_window_identity(self):
        self.begin()
        self.send(*pair(winner='player'))
        self.d.window_id = 21
        self.p.tick()
        self.d.keys.add(F8)
        self.p.tick()
        self.assertTrue(self.p.paused)
        self.d.settle.assert_not_called()

    def test_no_result_or_queue_receipt_never_blindly_repeats(self):
        self.boot()
        self.p.tick()
        self.p.queued_until = time.perf_counter() - 1
        self.p.tick()
        self.assertTrue(self.p.stop.is_set())
        self.assertEqual(len(self.d.queues), 1)
        self.begin()
        self.send(*pair(winner='player'))
        self.d.settle.return_value = False
        self.p.tick()
        self.p.settle_until = time.perf_counter() - 1
        with self.assertRaises(Halt):
            self.p.tick()
        self.assertTrue(self.p.paused)
        self.assertEqual(len(self.d.queues), 1)


class Screens(unittest.TestCase):
    def setUp(self):
        self.d = Desktop.__new__(Desktop)
        self.d.view = Mock()
        self.d.frame = Mock()
        self.d.tap = Mock(side_effect=lambda xy, guard, claim: (guard(), claim()))
        for name in ('time.sleep', 'pixels', 'competitive', 'practice_banner', 'ranked_button',
                     'result_panel', 'result_dialog'):
            context = patch('controller.' + name, return_value=False)
            setattr(self, name.split('.')[-1], context.start())
            self.addCleanup(context.stop)

    def test_visual_recovery_only_dismisses_the_verified_card_twice_checked(self):
        progress = SettlementProgress(ranked=True)
        progress.visual_card = SCORE_CARD
        self.d.ranked_card_evidence = Mock()
        def step():
            return self.d.settle_once(Mock(), Mock(), 'enemy', progress)
        for changed in (None, ('enemy', '王者1分', 34, (799, 704)),
                        ('player', '王者0分', 34, (799, 704))):
            self.d.ranked_card_evidence.side_effect = [SCORE_CARD, changed]
            self.assertFalse(step())
            self.d.tap.assert_not_called()
            self.result_dialog.assert_not_called()
        self.d.ranked_card_evidence.side_effect = [SCORE_CARD, SCORE_CARD]
        self.assertFalse(step())
        self.d.tap.assert_called_once()
        self.assertEqual(self.d.tap.call_args.args[0], SCORE_CARD[3])
        self.competitive.return_value = self.ranked_button.return_value = True
        self.d.view.read.return_value = [('开始', (1395, 620)), ('匹配', (1395, 670))]
        self.assertTrue(step())
        self.d.tap.assert_called_once()

    def test_cleanup_lobby_must_be_stable_and_cannot_trigger_a_ranked_click(self):
        progress = SettlementProgress()
        progress.visual_card = SCORE_CARD
        self.competitive.return_value = True
        self.d.practice_text = Mock(return_value=True)
        self.d.ranked_text = Mock(return_value=True)
        self.ranked_button.side_effect = [True, False, True, True]
        self.practice_banner.side_effect = [False, True, False, False]
        def step():
            return self.d.settle_once(Mock(), Mock(), 'enemy', progress)
        self.assertFalse(step())
        self.assertTrue(step())
        self.assertTrue(progress.ranked_lobby)
        self.d.tap.assert_not_called()

    def test_lobby_only_never_retries_even_after_long_delay(self):
        progress = SettlementProgress(retry=False)
        progress.visual_card = SCORE_CARD
        self.d.ranked_card_evidence = Mock(return_value=SCORE_CARD)
        for t in (100, 103, 107):
            with patch('controller.time.perf_counter', return_value=t):
                self.assertFalse(self.d.settle_once(Mock(), Mock(), 'enemy', progress))
        self.d.tap.assert_called_once()

    def test_ranked_rechecks_both_frames_before_matching_and_after_settlement(self):
        self.competitive.return_value = self.ranked_button.return_value = True
        self.d.view.read.return_value = [('开始', (1395, 620)), ('匹配', (1395, 670))]
        claim = Mock()
        def queue():
            return self.d.queue_once(Mock(), Mock(), 'ranked-loop', claim=claim)
        def settle():
            return self.d.settle_once(Mock(), Mock(), 'player', SettlementProgress(ranked=True))
        for step in (queue, settle):
            self.practice_banner.side_effect = [False, True]
            with self.assertRaises(BlockedInput):
                step()
            self.practice_banner.side_effect = None
            self.d.view.read.side_effect = [self.d.view.read.return_value, [('购买', (1395, 620))]]
            self.assertFalse(step())
            self.d.view.read.side_effect = None
            self.d.tap.assert_not_called()
        self.assertTrue(settle())
        self.assertTrue(queue())
        claim.assert_called_once()
        self.d.tap.assert_called_once()

    def test_ranked_notice_then_score_are_distinct_and_need_stable_frames(self):
        progress = SettlementProgress(ranked=True)
        def step():
            return self.d.settle_once(Mock(), Mock(), 'player', progress)
        with patch('controller.vision.ranked_score', return_value=None) as score:
            self.result_dialog.return_value = (800, 609)
            self.assertFalse(step())
            self.result_dialog.return_value = None
            score.side_effect = [(800, 704), (816, 704)]
            self.assertFalse(step())
            self.d.tap.assert_called_once()
            score.side_effect = None
            score.return_value = (800, 704)
            self.assertFalse(step())
            self.assertEqual([c.args[0] for c in self.d.tap.call_args_list], [(800, 609), (800, 704)])
            self.assertEqual(progress.acknowledged, {'战斗结果'})
            self.competitive.return_value = self.ranked_button.return_value = True
            self.d.view.read.return_value = [('开始', (1395, 620)), ('匹配', (1395, 670))]
            self.assertTrue(step())
            self.assertEqual(progress.acknowledged, {'战斗结果', '结算提示'})

    def test_gold_button_fallback_is_only_for_missing_or_partial_text(self):
        ok = [('开始', (1394, 620)), ('匹配', (1395, 670))]
        for first in ([], ok[:1]):
            self.d.view.read.side_effect = [first, ok]
            self.assertTrue(self.d.ranked_text(Mock()))
            self.assertTrue(self.d.view.read.call_args.kwargs['blue'])
        self.d.view.read.side_effect = [[('购买', (1395, 670))], ok]
        self.assertFalse(self.d.ranked_text(Mock()))

    def test_settle_two_distinct_pages_once_each(self):
        sent = SettlementProgress()
        clock = 100.0
        self.clock = patch('controller.time.perf_counter', side_effect=lambda: clock)
        with self.clock:
            step = lambda: self.d.settle_once(Mock(), Mock(), 'player', sent)
            self.result_panel.return_value = (1267, 833)
            self.assertFalse(step())
            self.assertFalse(step())
            self.result_panel.return_value = None
            self.result_dialog.return_value = (799, 609)
            self.assertFalse(step())
            self.assertFalse(step())
            self.assertEqual([c.args[0] for c in self.d.tap.call_args_list], [(1267, 833), (799, 609)])
            self.assertEqual(sent.acknowledged, {'战斗结果'})
            self.competitive.return_value = self.practice_banner.return_value = True
            self.d.practice_text = Mock(return_value=False)
            self.assertFalse(step())
            self.d.practice_text.return_value = True
            self.assertTrue(step())
            self.assertEqual(sent.acknowledged, {'战斗结果', '结算提示'})
            self.ranked_button.return_value = True
            with self.assertRaises(BlockedInput):
                step()

    def test_unstable_pages_never_click(self):
        for other in (None, (902, 751)):
            self.result_panel.side_effect = [(1267, 833), other]
            self.assertFalse(self.d.settle_once(Mock(), Mock(), 'player', SettlementProgress()))
        self.d.tap.assert_not_called()

    def test_button_changes_between_reads(self):
        self.competitive.return_value = self.practice_banner.return_value = True
        self.d.practice_text = Mock(return_value=True)
        for bad in ('practice-loop', 'other', 'sports-match'):
            with self.assertRaises(BlockedInput):
                self.d.queue_once(Mock(), Mock(), bad, claim=Mock())
        self.ranked_button.side_effect = (False, True)
        with self.assertRaises(BlockedInput):
            self.d.queue_once(Mock(), Mock(), 'practice-match', claim=Mock())
        self.ranked_button.side_effect = None
        self.d.practice_text.side_effect = (True, False)
        self.assertFalse(self.d.queue_once(Mock(), Mock(), 'practice-match', claim=Mock()))
        self.d.tap.assert_not_called()

    def test_practice_needs_readable_countdown(self):
        for text, expected in [('11 ： 19 ： 53', True), ('00:00:10', False), ('', False)]:
            self.d.view.read.side_effect = [[('练习赛匹配', (0, 0))], [(text, (0, 0))] if text else []]
            self.assertEqual(self.d.practice_text(Mock()), expected)


if __name__ == '__main__':
    unittest.main()
