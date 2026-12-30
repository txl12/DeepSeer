"""Button evidence regression. Inputs, focus and OCR are fakes; no live game I/O."""
import unittest
from contextlib import ExitStack
from itertools import count
from types import SimpleNamespace
from unittest.mock import Mock, patch

from controller import BlockedInput, Desktop
from vision import draft_question

# These phrases came from pre-existing synthetic tests, not a live capture.
BAN_FIXTURE = '确定禁用吗'
LINEUP_FIXTURE = '你已经选择5个出战精灵了确定出战吗'
PT = (937, 609)


class ButtonEvidence(unittest.TestCase):
    def queue(self, first, second, *, loop):
        d = Desktop.__new__(Desktop)
        sequence = iter([first, second])
        d.frame = lambda guard: next(sequence)
        d.tap = Mock()
        def read(frame, area, *args, **kwargs):
            self.assertTrue(kwargs.get('preserve_text'))
            value = frame[0] if area[0] == 1320 else frame[1]
            return [(value, (1395, 680))] if value else []
        d.view = SimpleNamespace(read=read)
        with ExitStack() as st:
            for name, fn in [('pixels', lambda x: x), ('competitive', lambda _: True),
                             ('practice_banner', lambda _: True), ('ranked_button', lambda x: x[2])]:
                st.enter_context(patch('controller.' + name, side_effect=fn))
            st.enter_context(patch('controller.time.sleep'))
            try:
                action = d.queue_once(Mock(), Mock(), 'practice-match', claim=Mock() if loop else None)
            except BlockedInput:
                action = 'blocked'
        return action, d.tap.call_count

    def test_both_practice_entries_need_two_safe_frames(self):
        ok = ('练习赛匹配', '00:16', False)
        for loop in (False, True):
            for changed, expected in [
                    (('', '00:16', False), (False, 0)),
                    (('练习赛匹配', '', False), (False, 0)),
                    (('练习赛匹配', '00:1x', False), (False, 0)),
                    (('练习赛匹配', '00:15', False), (False, 0)),
                    (('排位', '00:30', False), (False, 0)),
                    (('练习赛匹配', '00:30', True), ('blocked', 0)),
                    (ok, (True, 1))]:
                with self.subTest(loop=loop, changed=changed):
                    self.assertEqual(self.queue(ok, changed, loop=loop), expected)
                    if expected == (False, 0):
                        self.assertEqual(self.queue(changed, ok, loop=loop), expected)

    def test_no_phase_keyword_or_fixture_is_runtime_authority(self):
        with patch.dict('vision.VERIFIED_DRAFT_QUESTIONS', {}, clear=True):
            for phase, text in [('ban', BAN_FIXTURE), ('lineup', LINEUP_FIXTURE),
                                ('starter', '首发'), ('ban', '禁用'), ('lineup', '出战')]:
                self.assertIsNone(draft_question(phase, text))

    def test_live_draft_questions_require_exact_prompt_and_matching_stage(self):
        for phase, raw in [('ban', '你已经选择三个禁用精灵了，确定禁用吗？'),
                           ('starter', '确定选择该精灵作为你的首发精灵吗？')]:
            with self.subTest(phase=phase):
                self.assertTrue(draft_question(phase, raw))
                self.assertIsNone(draft_question(phase, raw[:-1]))
                self.assertIsNone(draft_question(phase, '购买' + raw))
                self.assertIsNone(draft_question('lineup', raw))
        self.assertIsNone(draft_question('ban', BAN_FIXTURE))
        self.assertIsNone(draft_question('lineup', LINEUP_FIXTURE))

    def test_risks_are_vetoed_even_if_mistakenly_whitelisted(self):
        cases = [('lineup', '是否放弃出战？'), ('lineup', '是否确认排位出战？'),
                 ('ban', '是否花费金币禁用？'), ('starter', '取消首发？'),
                 ('lineup', '确认账户出战？'), ('ban', '禁用需要$3?'), ('starter', '首发')]
        for phase, raw in cases:
            with self.subTest(raw=raw), patch.dict('vision.VERIFIED_DRAFT_QUESTIONS',
                        {phase: frozenset({raw, raw.replace('？', '?')})}):
                self.assertIsNone(draft_question(phase, raw))

    def drive(self, observed, allowed, *, phase='ban', slots=(1,)):
        d = Desktop.__new__(Desktop)
        d.wait_panel = Mock()
        counter = count()
        d.frame = lambda _: min(next(counter) - len(slots), len(observed) - 1)
        d.tap = Mock()
        def read(i, rect, scale, *, preserve_text):
            self.assertTrue(preserve_text)
            return [(observed[i][0], (795, 431))]
        d.view = SimpleNamespace(read=read)
        notes = []
        with ExitStack() as st:
            st.enter_context(patch.dict('vision.VERIFIED_DRAFT_QUESTIONS', {'ban': frozenset(allowed)}))
            st.enter_context(patch('controller.pixels', side_effect=lambda x: x))
            st.enter_context(patch('controller.draft_dialog', side_effect=lambda x: x >= 0 and observed[x][1]))
            st.enter_context(patch('controller.draft_board', side_effect=lambda x: x < 0))
            st.enter_context(patch('controller.time.sleep'))
            d.draft(SimpleNamespace(phase=phase, slots=slots), Mock(), Mock(), notes.append)
        return sum(call.args[0] == PT for call in d.tap.call_args_list), notes

    def test_stuck_modal_gets_at_most_one_confirmation(self):
        taps, notes = self.drive([(BAN_FIXTURE, True)] * 12, [BAN_FIXTURE])
        self.assertEqual(taps, 1)
        self.assertTrue(any('等待阶段回执' in x and '已发送一次' in x for x in notes))

    def test_lineup_needs_five_distinct_picks_and_two_exact_frames(self):
        complete = LINEUP_FIXTURE + '？'
        for slots, text, expected in [((1,2,3,4,5), complete, 1),
                                      ((1,2,3,4), complete, 0),
                                      ((1,2,3,4,4), complete, 0),
                                      ((1,2,3,4,5), LINEUP_FIXTURE, 0)]:
            taps, _ = self.drive([(text, True)]*2, [], phase='lineup', slots=slots)
            self.assertEqual(taps, expected)

    def test_changed_question_geometry_or_currency_discards_confirmation(self):
        for replacement in [(BAN_FIXTURE + '？', True), (BAN_FIXTURE + '￥1', True),
                            ('确定', True), (BAN_FIXTURE, False)]:
            # Even a second allowed string is not the same two-frame observation.
            with self.subTest(replacement=replacement):
                taps, notes = self.drive([(BAN_FIXTURE, True), replacement],
                                         [BAN_FIXTURE, BAN_FIXTURE + '?'])
                self.assertEqual(taps, 0)
                self.assertTrue(any('未点确认' in x for x in notes))

    def test_no_live_reference_requests_manual_confirmation(self):
        taps, notes = self.drive([(BAN_FIXTURE, True)], [])
        self.assertEqual(taps, 0)
        self.assertTrue(any('请手动确认' in x for x in notes))


if __name__ == '__main__':
    unittest.main()
