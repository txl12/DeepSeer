"""No real inputs: transient collisions, manual-first panel, and sticky F9."""
import tempfile,time,unittest
from controller import Pilot,MouseBusy,MOUSE_STABLE,F9
from test_practice_loop import Desk,pair

class MouseAvoidance(unittest.TestCase):
    def boot(self,mode='panel'):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        self.d=Desk();self.point=(1,2)
        self.d.mouse_idle_sample=lambda:self.point
        self.p=Pilot(t.name,mode,desktop=self.d,threaded=False)
        self.addCleanup(self.p.close)
        if mode=='panel':self.p.configure(play=True)
        self.p.tick()
    def send(self, winner=None):
        m,r=pair(winner=winner)
        self.p.before(m);self.p.observe(m,r,time.perf_counter())
    def settle_mouse(self):
        self.p.tick();self.p.mouse_since-=MOUSE_STABLE+.01;self.p.tick()
    def test_pre_down_collision_waits_until_idle_and_rechecks(self):
        self.boot();self.send()
        play=self.d.play
        self.d.play=lambda *args:(_ for _ in ()).throw(MouseBusy('pointer'))
        self.p.tick()
        self.assertTrue(self.p.mouse_wait);self.assertFalse(self.p.paused)
        self.assertIsNotNone(self.p.pending)
        self.d.play=play;self.point=None;self.p.tick();self.point=(2,3);self.p.tick()
        self.assertFalse(self.d.plays)
        self.point=(4,5);self.p.tick();self.assertFalse(self.d.plays)
        self.p.mouse_since-=MOUSE_STABLE+.01;self.p.tick()
        self.assertEqual(self.d.plays,['skill'])
    def test_after_down_never_repeats_claim(self):
        self.boot();self.send()
        def claimed(plan,guard,claim,note):
            guard();claim();self.d.plays.append('skill');raise MouseBusy('pointer',sent=True)
        self.d.play=claimed
        self.p.tick();self.assertIsNone(self.p.pending);self.settle_mouse()
        self.send();self.p.tick();self.assertEqual(self.d.plays,['skill'])
    def test_manual_F9_while_yielding_is_latched(self):
        self.boot();self.send()
        self.d.play=lambda *args:(_ for _ in ()).throw(MouseBusy('pointer'))
        self.p.tick();self.d.keys.add(F9);self.p.tick();self.d.keys.clear();self.p.tick()
        self.assertTrue(self.p.paused);self.assertFalse(self.p.mouse_wait)
        self.assertFalse(self.d.plays)
    def test_new_snapshot_revokes_retained_unsent_job(self):
        self.boot();self.send()
        self.d.play=lambda *args:(_ for _ in ()).throw(MouseBusy('pointer'))
        self.p.tick();self.p.before({'type':'waiting'})
        self.assertIsNone(self.p.pending)
        self.settle_mouse();self.assertFalse(self.d.plays)
    def test_manual_first_practice_panel_does_not_click_match(self):
        self.boot('practice-panel-manual')
        self.assertTrue(self.p.auto_play and self.p.auto_next);self.assertFalse(self.d.queues)
        self.send();self.p.tick()
        self.assertEqual(self.d.plays,['skill'])
        self.send(winner='player');self.p.tick();self.p.tick()
        self.assertEqual(self.d.queues,['practice-match'])

if __name__=='__main__':unittest.main()
