"""Synthetic OCR text, not captures or assumed game layout coordinates."""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from vision import SIZE, View, ranked_score, result_dialog, result_panel, result_return, unsafe_result


class ResultVision(unittest.TestCase):
    def setUp(self):
        self.result = ('战斗胜利', (31, 47))
        self.button = ('返回', (93, 101))

    def test_only_the_recognized_action_center_can_be_returned(self):
        for title in ('胜 利！', '对战失败', '失败', '比赛胜利', '平局', '战斗结果', '对局结算'):
            for action in ('返回', '继续', '返回大厅', '点击空白处继续', '点 击 任 意 位 置 返 回'):
                for xy in ((65, 87), (1251, 226)):
                    frame = [(title, self.result[1]), ('耗时', (78, 54)), (action, xy)]
                    self.assertEqual(result_return(iter(frame)), xy)

    def test_header_and_one_verdict_are_compatible(self):
        self.assertEqual(result_return([('战斗结果', (90, 51)), self.result, self.button]),
                         self.button[1])
        for extra in ('战斗失败', '平局', '继续', '返回', '返回大厅', '继续游戏'):
            self.assertIsNone(result_return([self.result, self.button, (extra, (120, 155))]))

    def test_a_heading_or_return_label_alone_is_insufficient(self):
        for frame in ([], [self.result], [self.button], [self.result, self.result],
                      [('加载失败', (1, 1)), self.button],
                      [('战斗胜利奖励', (1, 1)), self.button],
                      [self.result, ('点击屏幕', (60, 70))],
                      [self.result, ('关闭', (60, 70))],
                      [self.result, ('继续', self.result[1])]):
            self.assertIsNone(result_return(frame))

    def test_any_risk_in_the_frame_vetoes_the_button(self):
        for danger in ('购买药剂', '充值', '复活', '消耗', '花费米币', '领 取', '支付', '确认', '取 消',
                       '是否', '提示', '再 来 一 局', '继续战斗', '退出战斗', '确定', '逃跑', '排 位',
                       '重新匹配', '挑战', '邀请', '投降', '恢复体力', '返回战斗', '第３回合', '下一场',
                       '￥１２', '＄３', '？', '首发', '选择出战精灵'):
            with self.subTest(danger=danger):
                frame = [self.result, self.button, (danger, (104, 93))]
                self.assertTrue(unsafe_result(frame))
                self.assertIsNone(result_return(frame))

    def test_split_warning_is_rejected_but_split_actions_never_guess_a_point(self):
        for first, second in [('购', '买'), ('再', '来一局'), ('退', '出战斗'), ('确', '认')]:
            lines = [(first, (45, 67)), (second, (75, 67))]
            self.assertIsNone(result_return([self.result, *lines, self.button]))
        self.assertIsNone(result_return([self.result, ('返', (54, 67)), ('回', (73, 67))]))

    def test_invalid_center_in_either_required_line_fails_closed(self):
        for point in (None, (1,), (1, 2, 3), (-1, 9), (SIZE[0], 5), (5, SIZE[1]), (3.4, 20), (True, 3)):
            self.assertIsNone(result_return([self.result, ('返回', point)]))
            self.assertIsNone(result_return([('胜利', point), self.button]))

    def test_optional_raw_ocr_keeps_question_and_currency_symbols(self):
        # No Windows OCR engine, capture or image package is needed.
        box = SimpleNamespace(x=40, y=12, width=30, height=18)
        line = SimpleNamespace(text='￥ 1 ？', words=[SimpleNamespace(bounding_rect=box)])
        view = object.__new__(View)
        view.loop = SimpleNamespace(run_until_complete=lambda _: SimpleNamespace(lines=[line]))
        view.recognize = lambda _: None
        image = SimpleNamespace(crop=lambda _: None)
        with patch.dict(sys.modules, {'PIL': SimpleNamespace(ImageOps=None)}):
            self.assertEqual(view.read(image, (0, 0, *SIZE), 1), [('1', (55, 21))])
            raw = view.read(image, (0, 0, *SIZE), 1, preserve_text=True)
            self.assertTrue(unsafe_result(raw))
            self.assertIsNone(result_return([self.result, self.button, *raw]))


class ResultPanel(unittest.TestCase):
    def setUp(self):
        self.image = object()
        self.full = (0, 0, *SIZE)
        self.header = (1080, 55, 1460, 330)
        self.footer = (1115, 790, 1460, 880)
        self.lines = {
            self.full: [('统计', (480, 105))],
            self.header: [('胜 利', (1260, 142))],
            self.footer: [('点 击 任 意 位 置 继 续', (1267, 833))],
        }
        self.pixels = {(x, y): (2, 2, 2) if y == 750 else (253, 198, 43)
                       for x in (50, 230, 371, 515, 687, 908) for y in (750, 752, 753, 754)}
        self.view = Mock()
        self.view.read.side_effect = lambda image, box, *args, **kw: self.lines[box]

    def locate(self):
        return result_panel(self.view, self.image, lambda x, y: self.pixels[x, y])

    def test_full_frame_risk_scan_then_separate_title_and_footer(self):
        self.assertEqual(self.locate(), (1267, 833))
        self.assertEqual(self.view.read.call_args_list, [
            call(self.image, self.full, 1, preserve_text=True),
            call(self.image, self.header, .35, 225, preserve_text=True),
            call(self.image, self.footer, 1, preserve_text=True),
        ])

    def test_defeat_and_draw_use_detected_prompt_center(self):
        self.lines[self.footer] = [('点击任意位置继续', (1280, 821))]
        for text in ('失 败', '落败', '败 北', '战败', '平 局'):
            self.lines[self.header] = [(text, (1254, 141))]
            self.assertEqual(self.locate(), (1280, 821))

    def test_gray_defeat_needs_matching_receipt_and_lower_threshold(self):
        self.lines[self.header] = [('失 败', (1276, 193))]
        rgb = lambda x, y: self.pixels[x, y]
        self.assertEqual(result_panel(self.view, self.image, rgb, 'enemy'), (1267, 833))
        self.assertIn(call(self.image, self.header, .30, 185, preserve_text=True),
                      self.view.read.call_args_list)
        for other in ('player', 'draw', 'unknown'):
            self.assertIsNone(result_panel(self.view, self.image, rgb, other))

    def test_all_six_rails_and_dark_borders_required(self):
        self.pixels[515, 750] = (223, 181, 41)
        self.assertIsNone(self.locate())
        self.pixels[515, 750] = (2, 2, 2)
        for y in (752, 753, 754):
            self.pixels[687, y] = (2, 2, 2)
        self.assertIsNone(self.locate())
        self.view.read.assert_not_called()

    def test_global_veto_prevents_local_ocr(self):
        for warning in ('确认', '再来一局', '购 买', '排位赛', '取消', '？', '返回', '点击继续'):
            self.lines[self.full] = [(warning, (789, 488))]
            self.view.read.reset_mock()
            self.assertIsNone(self.locate())
            self.assertEqual(self.view.read.call_count, 1)

    def test_local_labels_must_be_unambiguous_and_inside_their_crops(self):
        for box, rows in [
            (self.header, []), (self.footer, []),
            (self.header, [('胜利', (50, 55))]),
            (self.header, [('战斗结果', (1200, 121))]),
            (self.header, [('胜利', (1200, 121)), ('失败', (1355, 121))]),
            (self.footer, [('点击任意位置继续', (1267, 500))]),
            (self.footer, [('点击任意位置继续？', (1267, 833))]),
            (self.footer, [('返回', (1267, 833))]),
            (self.footer, [('继续', (1267, 833))]),
            (self.footer, self.lines[self.footer] * 2),
        ]:
            with self.subTest(rows=rows), patch.dict(self.lines, {box: rows}):
                self.assertIsNone(self.locate())

    def test_grayscale_threshold_precedes_fractional_resize(self):
        operations = []
        image, region = Mock(), Mock(width=380, height=275)
        image.crop.return_value = region
        def threshold(convert):
            operations.append((convert(224), convert(225)))
            return region
        region.point.side_effect = threshold
        region.resize.side_effect = lambda size: operations.append(size)
        view = object.__new__(View)
        view.loop = SimpleNamespace(run_until_complete=lambda _: SimpleNamespace(lines=[]))
        view.recognize = lambda _: None
        ops = SimpleNamespace(grayscale=lambda im: im)
        with patch.dict(sys.modules, {'PIL': SimpleNamespace(ImageOps=ops)}):
            view.read(image, self.header, .35, 225)
        self.assertEqual(operations, [(255, 0), (133, 96)])
        self.assertTrue(all(type(n) is int for n in operations[-1]))


class RankedScore(unittest.TestCase):
    def test_dismiss_requires_all_three_exact_lines_and_matching_winner(self):
        close = [('点击屏幕关闭', (799, 704))]
        title = [('胜 利', (801, 218))]
        points = [('王者 6 分', (800, 605))]
        def locate(frames, winner='player'):
            view = Mock()
            view.read.side_effect = frames
            return ranked_score(view, object(), winner)
        self.assertEqual(locate([close, title, points]), (799, 704))
        loss = [('失败', (801, 218))]
        self.assertEqual(locate([close, loss, points], 'enemy'), (799, 704))
        self.assertIsNone(locate([close, loss, points], 'player'))
        for outcome in ('enemy', 'draw', None):
            self.assertIsNone(locate([close, title, points], outcome))
        for frames in (
                [close, title, []], [close, [('失败', (801, 218))]],
                [close, title, points + [('购买', (800, 613))]],
                [[('点击屏幕关闭', (911, 705))]], [[('点击屏幕关闭并再战', (800, 705))]],
                [close, title, [('王者6分?', (800, 605))]]):
            self.assertIsNone(locate(frames))


class ResultDialog(unittest.TestCase):
    def setUp(self):
        self.image = object()
        self.message = (10, 355, 1590, 546)
        self.button = (685, 575, 915, 648)
        self.lines = {
            self.message: [('恭 喜 你 获 得 了 胜 利', (799, 453))],
            self.button: [('确 认', (800, 609))],
            (450, 552, 1150, 680): [],
        }
        self.pixels = {
            (15, 340): (145, 170, 231),
            (15, 447): (236, 242, 250), (1580, 447): (236, 242, 250),
            (745, 606): (57, 85, 151), (849, 606): (57, 85, 151),
            (635, 606): (230, 235, 240), (967, 606): (235, 241, 245),
        }
        self.view = Mock()
        self.view.read.side_effect = lambda image, box, *args, **kw: self.lines[box]

    def locate(self, winner='player'):
        return result_dialog(self.view, self.image, lambda x, y: self.pixels[x, y], winner)

    def test_single_victory_confirmation_uses_ocr_center(self):
        self.assertEqual(self.locate(), (800, 609))
        self.assertEqual(self.view.read.call_args_list, [
            call(self.image, self.message, 1, preserve_text=True),
            call(self.image, self.button, 2, preserve_text=True),
        ])
        self.lines[self.button] = [('确认', (805, 607))]
        self.assertEqual(self.locate(), (805, 607))

    def test_unknown_or_conflicting_winner_does_not_dismiss(self):
        for winner in (None, '', 'player2', 'draw', 'enemy'):
            self.assertIsNone(self.locate(winner))
        for text in ('战斗失败', '本场比赛为平局', '恭喜你获得了胜利？', '恭喜你获得了胜利再来一局'):
            self.lines[self.message] = [(text, (799, 453))]
            self.assertIsNone(self.locate())

    def test_opponent_concession_after_verified_win_in_both_modes(self):
        def ranked(winner):
            return result_dialog(self.view, self.image, lambda x, y: self.pixels[x, y],
                                 winner, ranked=True)
        self.lines[self.message] = [('对方认输！你获得胜利！', (799, 453))]
        self.assertEqual(ranked('player'), (800, 609))
        self.assertEqual(self.locate(), (800, 609))
        self.assertIsNone(self.locate('enemy'))
        self.assertIsNone(ranked('enemy'))
        for msg in ('对方认输', '确认认输？', '对方认输！你获得胜利！再来一局'):
            self.lines[self.message] = [(msg, (799, 453))]
            self.assertIsNone(ranked('player'))
            self.assertIsNone(self.locate())

    def test_scaled_concession_uses_wider_button_row_only_for_blank_ocr(self):
        wide = (450, 552, 1150, 680)
        self.lines[self.message] = [('对 方 认 输 ！ 你 获 得 胜 利 ！', (792, 453))]
        self.lines[self.button] = []
        self.lines[wide] = [('确 认', (799, 608))]
        self.assertEqual(self.locate(), (799, 608))
        self.assertIsNone(self.locate('enemy'))
        for rows in ([], [('确认', (920, 609))], [('确认', (800, 609)), ('取消', (640, 609))],
                     [('确认购买', (800, 609))]):
            with self.subTest(rows=rows), patch.dict(self.lines, {wide: rows}):
                self.assertIsNone(self.locate())
        self.lines[self.button] = [('确认￥1', (799, 608))]
        self.assertIsNone(self.locate())

    def test_single_defeat_confirmation_only_after_loss(self):
        self.lines[self.message] = [('很 遗 憾 ， 你 战 败 了', (799, 453))]
        self.assertEqual(self.locate('enemy'), (800, 609))
        self.assertIn(call(self.image, self.message, 2, preserve_text=True), self.view.read.call_args_list)
        self.assertIsNone(self.locate('player'))
        for text in ('很遗憾，你战败了？', '很遗憾，你战败了再来一局', '很遗憾丿你战败了'):
            self.lines[self.message] = [(text, (799, 453))]
            self.assertIsNone(self.locate('enemy'))

    def test_extra_text_or_misplaced_labels_block_confirmation(self):
        for box, rows in [
            (self.message, []), (self.button, []),
            (self.message, self.lines[self.message] + [('购买药剂', (813, 497))]),
            (self.message, [('恭喜你获得了胜利', (250, 453))]),
            (self.button, [('确认', (895, 609))]),
            (self.button, [('确认', (800, 609)), ('取消', (700, 604))]),
            (self.button, [('确定', (800, 609))]),
            (self.button, [('确认￥1', (800, 609))]),
        ]:
            with self.subTest(rows=rows), patch.dict(self.lines, {box: rows}):
                self.assertIsNone(self.locate())

    def test_second_button_or_missing_border_blocks_before_ocr(self):
        for xy in ((15, 340), (15, 447), (1580, 447), (745, 606), (849, 606)):
            with patch.dict(self.pixels, {xy: (12, 12, 12)}):
                self.assertIsNone(self.locate())
        for x in (635, 967):
            for blue in ((57, 85, 151), (66, 158, 247)):
                with patch.dict(self.pixels, {(x, 606): blue}):
                    self.assertIsNone(self.locate())
        self.view.read.assert_not_called()


if __name__ == '__main__':
    unittest.main()
