"""SeerAPI fixtures only. No requests or game input."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from autobattle import plan_for
from controller import Pilot
from seer_catalog import CACHE, load_fifths, refresh
from test_autobattle import fight


class CatalogTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.folder = self.root / '.autobattle'
        self.skill = dict(id=37460, max_pp=0, learned_by_pets=[dict(id=4661)])
        self.pet = dict(id=4661, skill=[dict(is_fifth=True, skill=dict(id=37460))])
        self.data = {
            'metadata': dict(snapshot_hash='a' * 64),
            'skill?ids=37460&limit=1': dict(total=1, items=[self.skill]),
            'pet?ids=4661&limit=1': dict(total=1, items=[self.pet]),
        }

    def update(self):
        return refresh(self.root, {37460}, self.data.__getitem__)

    def test_hosted_and_branch_fields_and_offline_pilot(self):
        for field in ('skill', 'skills'):
            if field == 'skills':
                self.pet['skills'] = self.pet.pop('skill')
            self.assertEqual(self.update(), ('a' * 64, 1))
            with patch('urllib.request.urlopen', side_effect=AssertionError('unexpected request')):
                pilot = Pilot(self.root, threaded=False, desktop=type('Fake', (), {})())
                self.assertEqual(pilot.fifths, {37460: {4661}})

    def test_failed_update_does_not_replace_previous_cache(self):
        self.update()
        old = (self.folder / CACHE).read_bytes()
        for error in (TimeoutError(), OSError()):
            with self.assertRaises(type(error)):
                refresh(self.root, {37460}, lambda _: self.fail_fetch(error))
        self.data['pet?ids=4661&limit=1']['items'] = []
        with self.assertRaises(ValueError):
            self.update()
        self.data['pet?ids=4661&limit=1']['items'] = [self.pet]
        self.skill['max_pp'] = False
        with self.assertRaises(ValueError):
            self.update()
        self.skill['max_pp'] = 0
        self.pet['id'] = 4662
        with self.assertRaises(ValueError):
            self.update()
        self.assertEqual((self.folder / CACHE).read_bytes(), old)

    @staticmethod
    def fail_fetch(error):
        raise error

    def test_mixed_version_and_duplicate_results_are_rejected(self):
        def changed(path):
            if path.startswith('pet?'):
                self.data['metadata'] = dict(snapshot_hash='b' * 64)
            return self.data[path]
        with self.assertRaisesRegex(ValueError, 'snapshot changed'):
            refresh(self.root, {37460}, changed)
        page = dict(total=2, items=[self.skill, self.skill])
        self.data['skill?ids=37460&ids=38319&limit=2'] = page
        with self.assertRaisesRegex(ValueError, 'unexpected'):
            refresh(self.root, {38319, 37460}, self.data.__getitem__)
        self.assertFalse(self.folder.exists())

    def test_missing_or_invalid_cache_uses_original_local_rules(self):
        self.assertEqual(load_fifths(self.folder), {})
        self.folder.mkdir()
        for contents in ('{', '[]', '{"format":1}', 'null', 'false'):
            (self.folder / CACHE).write_text(contents, encoding='utf-8')
            self.assertEqual(load_fifths(self.folder), {})

    def test_requires_both_references_and_integer_zero(self):
        for change in ('not_fifth', 'ordinary', 'not_learnt'):
            self.pet['skill'][0]['is_fifth'] = change != 'not_fifth'
            self.skill['max_pp'] = 5 if change == 'ordinary' else 0
            self.skill['learned_by_pets'] = [] if change == 'not_learnt' else [dict(id=4661)]
            self.assertEqual(self.update()[1], 0)
            self.assertEqual(load_fifths(self.folder), {37460: set()})

    def test_only_confirmed_owner_and_fifth_can_use_missing_cap(self):
        self.update()
        index = load_fifths(self.folder)
        msg, reply = fight('skill', skill_id=37460)
        player = msg['battle']['_live']['current']['player']
        player['skills'][4] = dict(id=37460, pp=0)
        self.assertIsNone(plan_for(msg, reply, fifths=index, pp_caps={37460: 0}))
        player['pet_id'] = player['bench_hp'][0]['pet_id'] = 4661
        self.assertIsNone(plan_for(msg, reply, pp_caps={}))
        self.assertEqual(plan_for(msg, reply, fifths=index, pp_caps={}).slots, (5,))
        self.assertIsNone(plan_for(msg, reply, fifths={37460: set()}, pp_caps={37460: 0}))
        for invalid in (5, False, '0'):
            self.assertIsNone(plan_for(msg, reply, fifths=index, pp_caps={37460: invalid}))
        self.assertIsNone(plan_for(msg, dict(reply, legal=[]), fifths=index))
        skills = player['skills']
        skills[0], skills[4] = skills[4], skills[0]
        self.assertIsNone(plan_for(msg, reply, fifths=index))


if __name__ == '__main__':
    unittest.main()
