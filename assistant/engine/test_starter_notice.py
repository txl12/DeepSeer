"""Offline checks for the single-button starter timeout acknowledgement."""
import unittest
from unittest.mock import Mock, patch

import vision
from controller import Desktop, Halt, pixels
from test_timeout_draft_vision import BODY, BUTTON, PROBES, TEXT, TITLE


def notice():
    frame = Mock()
    frame.load.return_value = dict(PROBES)
    frame.lines = {
        TITLE: [('提示', (800, 286))],
        BODY: [('你由于超时没有选择自己的首发精灵，我们随机帮你选择了首发', (799, 439)),
               ('精灵！', (792, 467))],
        BUTTON: [('确认', (799, 609))],
    }
    return frame


class StarterNoticeTests(unittest.TestCase):
    def setUp(self):
        self.first, self.second = notice(), notice()
        self.desktop = Desktop.__new__(Desktop)
        self.desktop.view = Mock()
        self.desktop.view.read.side_effect = lambda image, box, *args, **kw: image.lines[box]
        self.desktop.frame = Mock(return_value=self.second)
        self.guard, self.note = Mock(), Mock()

        def tap(xy, guard, claim):
            guard()
            claim()

        self.desktop.tap = Mock(side_effect=tap)
        sleep = patch('controller.time.sleep')
        sleep.start()
        self.addCleanup(sleep.stop)

    def identify(self, image):
        return vision.starter_timeout_dialog(self.desktop.view, image, pixels(image))

    def handle(self):
        return self.desktop.handle_starter_notice(self.first, self.guard, self.note)

    def test_full_message_and_punctuation_required(self):
        self.assertEqual(self.identify(self.first), (799, 609))
        for call in self.desktop.view.read.call_args_list:
            self.assertTrue(call.kwargs['preserve_text'])
        first, second = self.first.lines[BODY]
        for lines in ([first], [second, first], [first, ('精灵', second[1])],
                      [first, second, ('购买', (799, 501))], [(TEXT, (792, 454))]):
            with self.subTest(lines=lines):
                self.first.lines[BODY] = lines
                self.assertIsNone(self.identify(self.first))

    def test_combat_crop_translucent_strip_needs_both_matching_edges(self):
        data = self.first.load.return_value
        data[400, 340] = (164, 185, 235)
        self.assertIsNone(self.identify(self.first))
        data[400, 557] = (164, 185, 235)
        self.assertEqual(self.identify(self.first), (799, 609))
        data[1200, 340] = (164, 185, 235)
        self.assertIsNone(self.identify(self.first))

    def test_combat_reobserves_after_dismissal_without_claiming_a_move(self):
        from types import SimpleNamespace
        claim = Mock()
        def wait(plan, guard, detect, note):
            self.assertIsNone(detect(self.first))
            self.assertIsNone(detect(self.second))
            return None
        self.desktop.ready_turn = wait
        self.desktop.play(SimpleNamespace(phase='fight'), self.guard, claim, self.note)
        self.desktop.tap.assert_called_once()
        claim.assert_not_called()

    def test_rejects_neighbor_actions_and_wrong_controls(self):
        for x in (635, 700, 900, 967):
            with self.subTest(x=x):
                self.first = notice()
                self.first.load.return_value[x, 606] = (57, 85, 151)
                self.assertFalse(self.handle())
        for box, lines in ((TITLE, [('警告', (800, 286))]),
                           (BUTTON, [('确认', (799, 609)), ('取消', (833, 610))]),
                           (BUTTON, [('确认', (817, 609))])):
            with self.subTest(lines=lines):
                self.first = notice()
                self.first.lines[box] = lines
                self.assertFalse(self.handle())
        self.desktop.tap.assert_not_called()
        self.desktop.frame.assert_not_called()

    def test_two_matching_frames_claim_once_even_if_notice_persists(self):
        self.second.lines[BUTTON] = [('确认', (801, 608))]
        self.assertTrue(self.handle())
        self.assertTrue(self.desktop.starter_notice_sent)
        self.assertTrue(self.handle())
        self.desktop.frame.assert_called_once_with(self.guard)
        self.desktop.tap.assert_called_once()
        self.assertEqual(self.desktop.tap.call_args.args[:2], ((801, 608), self.guard))

    def test_ban_and_starter_can_survive_as_two_distinct_notices(self):
        self.first.lines[BODY] = self.second.lines[BODY] = [(' '.join(TEXT), (792, 453))]
        self.assertTrue(self.handle())
        self.assertTrue(self.handle())
        self.desktop.tap.assert_called_once()
        self.assertTrue(self.desktop.ban_notice_sent)
        self.assertFalse(self.desktop.starter_notice_sent)
        self.first = notice()
        self.desktop.frame.return_value = notice()
        self.assertTrue(self.handle())
        self.assertTrue(self.desktop.starter_notice_sent)
        self.assertEqual(self.desktop.tap.call_count, 2)

    def test_ban_requires_exact_text_and_same_kind_twice(self):
        for text in (TEXT + '购买', TEXT.replace('，', '/'), TEXT[:-1]):
            self.first.lines[BODY] = [(text, (792, 453))]
            self.assertFalse(self.handle())
        self.first.lines[BODY] = [(TEXT, (792, 453))]
        self.assertTrue(self.handle())  # different second frame
        self.assertFalse(self.desktop.ban_notice_sent)
        self.desktop.tap.assert_not_called()

    def test_second_frame_change_blocks_tap_and_does_not_claim(self):
        self.second.lines[BUTTON] = [('确认', (808, 609))]
        self.assertTrue(self.handle())
        self.second.lines[BUTTON] = self.first.lines[BUTTON]
        self.second.lines[BODY].append(('继续战斗', (800, 510)))
        self.assertTrue(self.handle())
        self.desktop.tap.assert_not_called()
        self.assertFalse(self.desktop.starter_notice_sent)

    def test_guard_revoked_during_second_read_stops_before_tap(self):
        def read(image, box, *args, **kwargs):
            if image is self.second:
                self.guard.side_effect = Halt()
            return image.lines[box]

        self.desktop.view.read.side_effect = read
        with self.assertRaises(Halt):
            self.handle()
        self.desktop.tap.assert_not_called()
        self.assertFalse(self.desktop.starter_notice_sent)

    def test_heading_requires_bright_strokes_and_dark_spacing(self):
        data = self.first.load.return_value
        rgb = pixels(self.first)
        self.assertFalse(vision.starter_heading(rgb))
        for point, color in PROBES.items():
            if point[1] < 210 and color == (102, 102, 102):
                data[point] = (255, 255, 255)
        self.assertTrue(vision.starter_heading(rgb))
        for point, color in (((739, 183), (102, 102, 102)), ((767, 181), (255, 255, 255))):
            with self.subTest(point=point), patch.dict(data, {point: color}):
                self.assertFalse(vision.starter_heading(rgb))
