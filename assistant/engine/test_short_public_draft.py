"""A compact fixture for authority, recorded slots and the narrow 12/6 exception."""
import copy
import unittest

from autobattle import confirmed_short_draft


class ShortDraft(unittest.TestCase):
    def setUp(self):
        def bag(n, first):
            return [dict(slot=i, pet_id=first+i, catch_time=1000+first+i) for i in range(1, n+1)]
        self.data = dict(phase='starter', rule_mode='sports', my_bag=bag(12, 100),
                         opponent_pool=bag(6, 200), my_bans=[1201], opp_bans=[1101, 1102, 1103])
        self.source = {'seq': 34}

    def test_observed_formats(self):
        for phase in ('starter', 'lineup'):
            for n in (1, 2):
                d = dict(self.data, phase=phase, my_bans=[1201, 1204][:n])
                with self.subTest(phase=phase,n=n):
                    self.assertTrue(confirmed_short_draft(d, self.source))

    def test_authority(self):
        for s in (None, 'screen', {}, {'seq': True}, {'seq': 0}, {'seq': -2}, {'seq': '34'}):
            with self.subTest(source=s):
                self.assertFalse(confirmed_short_draft(self.data, s))
        for one in (dict(phase='ban'), dict(phase='ended'), dict(partial=True), dict(missing=['data']),
                    dict(rule_mode='six_unconfirmed'), dict(rule_mode='ranked')):
            with self.subTest(field=one):
                self.assertFalse(confirmed_short_draft(dict(self.data, **one), self.source))

    def test_no_fabricated_bans(self):
        for patch in (dict(my_bans=[]), dict(my_bans=[1201,1202,1203]), dict(opp_bans=[1101,1102]),
                      dict(opp_bans=[1101,1101,1103]), dict(my_bans=[1201,1201]),
                      dict(my_bans=[1101]), dict(opp_bans=[1101,1102,1201]), dict(my_bans=[True])):
            with self.subTest(patch=patch):
                self.assertFalse(confirmed_short_draft(dict(self.data, **patch), self.source))
        for field in ('my_bans','opp_bans','my_bag','opponent_pool'):
            d = dict(self.data)
            d.pop(field)
            self.assertFalse(confirmed_short_draft(d, self.source))

    def test_no_missing_or_ambiguous_slots(self):
        for group in ('my_bag','opponent_pool'):
            for field in ('slot', 'pet_id', 'catch_time'):
                for value in ('duplicate', False, 0):
                    d = copy.deepcopy(self.data); rows=d[group]
                    rows[-1][field] = rows[0][field] if value == 'duplicate' else value
                    self.assertFalse(confirmed_short_draft(d, self.source))
            d = copy.deepcopy(self.data); d[group].pop()
            self.assertFalse(confirmed_short_draft(d, self.source))

if __name__ == '__main__':
    unittest.main()
