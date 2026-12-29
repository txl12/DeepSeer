"""Synthetic OCR text, not captures or assumed game layout coordinates."""
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from vision import SIZE, View, result_return, unsafe_result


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


if __name__ == '__main__':
    unittest.main()
