"""Offline medicine lane + template identity controls (no live game input)."""
import unittest
from contextlib import ExitStack
from itertools import chain,repeat
from types import SimpleNamespace
from unittest.mock import Mock,patch
from medicine_icons import CATEGORIES, SLOTS, medicine_tab, tab_point, locate_icon
from controller import Desktop

LABELS=[('HP药剂',(123,708)),('PP药剂',(342,708)),('状态药剂',(561,708))]


class MedicineVision(unittest.TestCase):
    def test_active_tab_must_be_unique_gradient(self):
        expected={688:(30,93,178),701:(32,94,181),719:(27,125,201),725:(33,143,208)}
        for category,chosen in [('HP',{123}),('PP',{342}),('STATUS',{561}),(None,{123,342}),(None,set())]:
            def rgb(x,y):
                return expected.get(y,(0,0,0)) if any(abs(x-cx)<100 for cx in chosen) else (88,110,142)
            self.assertEqual(medicine_tab(rgb),category)

    def test_tab_exact_text_and_geometry(self):
        self.assertEqual(tab_point(LABELS,'PP'),(342,708))
        for labels in (LABELS[:2], LABELS+[LABELS[1]], [*LABELS[:1],('PP购买',(342,708)),*LABELS[2:]],
                       [*LABELS[:1],('PP药剂',(520,708)),*LABELS[2:]]):
            self.assertIsNone(tab_point(labels,'PP'))

    def test_match_unique_identity_and_slot_not_order(self):
        def view(color):return [[x,y,*color] for y in range(-15,15,5) for x in range(-15,15,5)]
        cache={'categories': {'PP':[300018,300750]},
               'icons': {'300018':[view((210,190,20))], '300750':[view((20,80,220))]}}
        for slot in (SLOTS[1],SLOTS[9]):
            def rgb(x,y):return (210,190,20) if abs(x-slot[0])<25 and abs(y-slot[1])<25 else (20,80,220)
            self.assertEqual(locate_icon(rgb,cache,300018,'PP'),slot)
            self.assertIsNone(locate_icon(rgb,cache,300018,'HP'))
        self.assertIsNone(locate_icon(lambda x,y:(210,190,20),cache,300018,'PP'))
        cache['icons']['300750']=[view((210,190,20))]
        self.assertIsNone(locate_icon(rgb,cache,300018,'PP'))


class MedicineFlow(unittest.TestCase):
    def drive(self,active,points,*,panel='medicine',labels=LABELS,same_round=True,cache=True):
        d=Desktop.__new__(Desktop)
        d.medicine_cache={} if not cache else {'validated':True}
        d.frame=Mock(return_value=object())
        d.view=Mock()
        d.view.read.side_effect=lambda im,rect,*a,**kw: [(t,xy) for t,xy in labels if rect[0]<=xy[0]<rect[2]]
        d.same_round=Mock(return_value=same_round)
        d.tap=Mock(side_effect=lambda xy, guard, claim=None, swipe=False: (guard(),claim() if claim else None))
        claim=Mock(); note=Mock()
        plan=SimpleNamespace(ids=(300018,),kind='item',label='fixture',server_round=47)
        with ExitStack() as st:
            st.enter_context(patch('controller.time.sleep'))
            st.enter_context(patch('controller.pixels',return_value=lambda x,y:(0,0,0)))
            st.enter_context(patch('controller.countdown',return_value=True))
            st.enter_context(patch('controller.bar',return_value='skills'))
            st.enter_context(patch('controller.medicine_tab',side_effect=chain(active,repeat(active[-1]))))
            st.enter_context(patch('controller.locate_icon',side_effect=chain(points,repeat(None))))
            d.use_item(plan,Mock(),claim,note,panel=panel)
        return [(c.args[0],c.kwargs.get('swipe',False)) for c in d.tap.call_args_list],claim.call_count,note

    def test_already_open_hp_switch_to_pp_not_close(self):
        taps,claims,_=self.drive(['HP','HP','HP','PP','PP'],[(485,806),(485,806)])
        self.assertEqual(taps,[((342,708),False),((485,806),True)])
        self.assertEqual(claims,1)

    def test_closed_skills_open_only_once(self):
        taps,claims,_=self.drive([None,'PP','PP'],[(908,806),(908,806)],panel='skills')
        self.assertEqual(taps,[((1500,736),False),((908,806),True)])
        self.assertEqual(claims,1)

    def test_missing_label_or_stale_or_cache_means_no_input(self):
        for kwargs in ({'labels':[]},{'same_round':False},{'cache':False}):
            taps,claims,_=self.drive(['HP'],[],**kwargs)
            self.assertEqual((taps,claims),([],0))

    def test_flickering_identity_and_failed_switch_never_swipe(self):
        taps,claims,note=self.drive(['PP'],[(62,806),(168,806),(62,806),None])
        self.assertEqual((taps,claims),([],0))
        taps,claims,_=self.drive(['HP'],[])
        self.assertEqual((taps,claims),([((342,708),False)],0))

    def test_next_skill_closes_known_medicine_tray_before_claim(self):
        for label,ready,expected,claims in (
                ('战斗','skills',[(1380,736),(384,794)],1),
                ('战斗',None,[(1380,736)],0),
                ('道具','skills',[],0)):
            d=Desktop.__new__(Desktop)
            d.frame=Mock(return_value=object())
            d.view=Mock()
            d.view.read.return_value=[(label,(1380,736))]
            d.ready_turn=Mock(side_effect=['medicine',ready])
            d.same_round=Mock(return_value=True)
            d.tap=Mock(side_effect=lambda xy, guard, claim=None: (guard(),claim() if claim else None))
            claim=Mock()
            plan=SimpleNamespace(phase='fight',kind='skill',slots=(1,),label='fixture')
            with patch('controller.pixels'), patch('controller.medicine_tab',return_value='PP'), patch('controller.countdown',return_value=True):
                d.play(plan,Mock(),claim,Mock())
            self.assertEqual([c.args[0] for c in d.tap.call_args_list],expected)
            self.assertEqual(claim.call_count,claims)


if __name__=='__main__':unittest.main()
