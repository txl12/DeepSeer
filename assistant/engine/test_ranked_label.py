"""Synthetic ranked-menu labels and independent ribbon guard checks."""
import unittest

from vision import ranked_button, ranked_label


class RankedLabel(unittest.TestCase):
    def test_whole_label_or_two_ordered_lines(self):
        self.assertTrue(ranked_label([(' 开 始　匹 配 ', (1398, 645))]))
        self.assertTrue(ranked_label([('开 始', (1399, 603)), ('匹 配', (1396, 651))]))
        self.assertFalse(ranked_label([('匹配', (1398, 603)), ('开始', (1398, 651))]))
        self.assertFalse(ranked_label([('开始', (1398, 651)), ('匹配', (1398, 603))]))
        self.assertFalse(ranked_label([('开始', (1398, 625)), ('匹配', (1398, 625))]))

    def test_wrong_mode_timer_or_other_action_blocks_label(self):
        for text in ('', '开始', '匹配', '练习赛匹配', '练习赛开始匹配', '开始匹配中',
                     '0001', '开始匹配？', '开始匹配00:01:05', '开始匹配￥', '开始匹配取消'):
            self.assertFalse(ranked_label([(text, (1398, 630))]))
        for extra in ('练习赛', '12：53：20', '购买药剂', '确认', '开始匹配', '！'):
            self.assertFalse(ranked_label([('开始匹配', (1398, 630)), (extra, (1398, 689))]))
            self.assertFalse(ranked_label([('开始', (1398, 602)), ('匹配', (1398, 645)),
                                           (extra, (1398, 690))]))

    def test_every_line_must_be_in_the_button_crop(self):
        self.assertTrue(ranked_label([('开始', (1320, 578)), ('匹配', (1471, 715))]))
        for xy in ((1319, 645), (1472, 610), (1398, 577), (1398, 716), (1398.0, 640),
                   (1398,), None):
            self.assertFalse(ranked_label([('开始匹配', xy)]))
            self.assertFalse(ranked_label([('开始', (1398, 612)), ('匹配', xy)]))
        for lines in ([], None, [None], [('开始匹配',)], [(None, (1398, 645))]):
            self.assertFalse(ranked_label(lines))

    def test_ranked_gold_checks_still_require_both_sides_and_rows(self):
        gold, ribbon = (241, 181, 42), (112, 68, 25)
        self.assertTrue(ranked_button(lambda x, y: gold))
        for row in (691, 698):
            for left in (1358, 1426):
                self.assertFalse(ranked_button(lambda x, y: ribbon
                                                if y == row and left <= x < left + 10 else gold))


if __name__ == '__main__':
    unittest.main()
