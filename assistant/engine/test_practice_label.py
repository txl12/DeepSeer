"""Synthetic OCR lines from the practice-button region only."""
import unittest

from vision import practice_label


def read(*parts):
    return practice_label((part, (1400, 600 + 10 * i)) for i, part in enumerate(parts))


class PracticeLabel(unittest.TestCase):
    def test_requires_practice_and_match_or_timer(self):
        self.assertTrue(read('练习赛匹配'))
        self.assertTrue(read(' 练 习 赛 ', '匹 配'))
        self.assertTrue(read('练', '习', '赛', '匹', '配', '12:51:29'))
        self.assertTrue(read('练习赛', '１２ ： ５１ ： ２９'))
        self.assertTrue(read('练习赛', '1:00:00'))
        self.assertTrue(read('练习赛', '01:05'))
        for parts in ((), ('练习赛',), ('练习', '匹配'), ('匹配', '12:51:29'), ('00:30',)):
            self.assertFalse(read(*parts))

    def test_timer_near_transition_rejects_even_a_full_label(self):
        for title in ('练习赛', '练习赛匹配'):
            for timer in ('00:00:00', '0:00:01', '00:00:15', '00:04', '００：１５'):
                self.assertFalse(read(title, timer))
            self.assertTrue(read(title, '00:00:16'))
            self.assertTrue(read(title, '00:16'))

    def test_timer_must_be_well_formed_and_unambiguous(self):
        for timer in ('12:51:99', '00:60:00', '24:00:00', '60:15', '00:7', '0:0:18',
                      '12.51.29', '125129', '12:51:', 'O0:15:16', '12:51:29 00:02:00'):
            with self.subTest(timer=timer):
                self.assertFalse(read('练习赛匹配', timer))

    def test_other_actions_or_unsafe_text_disqualify_the_whole_crop(self):
        for warning in ('排 位 赛', '购买药剂', '确认', '消耗', '支付', '取消', '退出', '继续',
                        '匹配中', '￥', '？', '挑战', '倒计时结束', '练习赛匹配'):
            with self.subTest(warning=warning):
                self.assertFalse(read('练习赛', '匹配', warning))
                self.assertFalse(read(warning, '练习赛匹配', '12:51:29'))
        self.assertFalse(read('练习赛', '购', '买', '12:51:29'))
        self.assertFalse(read('排位赛匹配', '12:51:29'))


if __name__ == '__main__':
    unittest.main()
