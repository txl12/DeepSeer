"""Exercise the entire PP gesture against fake frames and a fake mouse."""
from unittest import TestCase
from unittest.mock import patch

from autobattle import plan_for, receipt
from controller import Desktop, ROUND_RECT
from medicine_icons import SLOTS
from test_autobattle import fight
from test_medicine_icons import ACTIVE_ROWS, LABELS
from test_mouse_input import FakeMouse


class Tray(Desktop):
    """Never construct a native Desktop, open a window, or send system input."""
    def __init__(self, plan, cache, slot, variant=0):
        self.mouse = FakeMouse()
        self.can_swipe = True
        self.view = self
        self.medicine_cache = cache
        self.turn = plan.server_round
        self.panel = 'skills'
        self.steps = []
        self.icon = {(slot[0]+dx, slot[1]+dy): (r,g,b)
                     for dx,dy,r,g,b in cache['icons'][str(plan.ids[0])][variant]}

    def target(self):
        return (1, ['fixture', 'test', 1600, 900])

    def frame(self, guard):
        guard()
        return self

    def load(self):
        return self

    def __getitem__(self, xy):
        x,y = xy
        if 780 <= x < 815 and 281 <= y < 300:
            return (255,255,255)
        if self.panel == 'skills' and y == 770:
            return (65,135,237)
        if self.panel in ('HP', 'PP'):
            center = 123 if self.panel == 'HP' else 342
            if abs(x-center) < 100 and y in ACTIVE_ROWS:
                return ACTIVE_ROWS[y]
            if self.panel == 'PP' and xy in self.icon:
                return self.icon[xy]
        return (0,0,0)

    def read(self, image, box, *args, **kwargs):
        if box == ROUND_RECT:
            return [(f'第{self.turn}回合', (800,92))]
        return [(t,p) for t,p in LABELS if box[0] <= p[0] < box[2]]

    def tap(self, xy, guard, claim=None, swipe=False):
        super().tap(xy, guard, claim, swipe)
        self.steps.append((xy,swipe))
        if not swipe and xy == (1500,736):
            self.panel = 'HP'
        if not swipe and self.panel == 'HP' and xy == (342,708):
            self.panel = 'PP'

    def simulate(self, plan):
        with patch('controller.time.sleep'):
            self.play(plan, lambda: True, self.mouse.claim, lambda _: None)
        return self.steps


class PPReplay(TestCase):
    def test_both_pp_items_plan_switch_swipe_and_distinguish_receipts(self):
        def icon(color):
            return [[[x,y,*color] for y in range(-15,15,5) for x in range(-15,15,5)]]
        cache = {'categories': {'PP': [300018,300750]},
                 'icons': {'300018': icon((210,190,20)), '300750': icon((20,80,220))}}
        for item, slot in [(300018,SLOTS[4]), (300750,SLOTS[0])]:
            msg, advice = fight('item', item_id=item)
            plan = plan_for(msg, advice)
            tray = Tray(plan, cache, slot)
            self.assertEqual(tray.simulate(plan),
                             [((1500,736),False), ((342,708),False), (slot,True)])
            self.assertEqual(tray.mouse.events.count('claim'), 1)
            self.assertEqual(tray.mouse.moves[-2], (slot[0]+20, slot[1]+30-320))
            self.assertEqual(tray.mouse.position, tray.mouse.start)
            self.assertIsNone(receipt(plan, msg))
            chosen = advice['top'][0]
            actual = dict(chosen, side='player', not_executed=True)
            msg['battle']['turns'] = [dict(turn=1, server_round=1, clicked=chosen, actions=[actual])]
            self.assertEqual(receipt(plan, msg), '选择一致，未按建议结算')
            actual['not_executed'] = False
            self.assertEqual(receipt(plan, msg), '选择及执行一致')

    def test_inventory_and_both_legal_lists_must_allow_the_drug(self):
        for field in ('game', 'model', 'remaining'):
            msg, advice = fight('item', item_id=300018)
            if field == 'game':
                msg['battle']['_live']['legal_actions'] = []
            elif field == 'model':
                advice['legal'] = []
            else:
                advice['top'][0]['remaining'] = 0
            self.assertIsNone(plan_for(msg, advice))
