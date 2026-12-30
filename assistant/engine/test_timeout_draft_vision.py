"""Positive pixel probes come from the 08:22:25 user screenshot.
OCR test doubles are separate from the actual Windows OCR verification.
No player names, IDs or original screenshot are stored in the repo.
"""
import unittest
from unittest.mock import Mock,patch
from vision import timeout_draft_geometry,timeout_draft_dialog,draft_observation,draft_question

PROBES={tuple(row[:2]):tuple(row[2:]) for row in [[15,340,145,170,231],[15,557,145,170,231],[400,340,145,170,231],[400,557,145,170,231],[1200,340,145,170,231],[1200,557,145,170,231],[1580,340,145,170,231],[1580,557,145,170,231],[15,447,236,242,250],[1580,447,236,242,250],[730,606,57,85,151],[745,606,57,85,151],[849,606,57,85,153],[869,606,57,85,151],[635,606,9,14,30],[700,606,10,16,32],[900,606,10,15,32],[967,606,14,20,46],[739,183,102,102,102],[748,183,102,102,102],[760,183,102,102,102],[784,186,102,102,102],[739,189,102,102,102],[751,189,102,102,102],[760,189,102,102,102],[781,192,102,102,102],[793,192,102,102,102],[748,195,102,102,102],[760,195,102,102,102],[775,198,102,102,102],[742,201,102,102,102],[754,201,102,102,102],[787,201,102,102,102],[739,207,102,102,102],[751,207,102,102,102],[767,181,23,44,69],[787,181,23,46,72],[765,189,23,50,74],[769,189,23,51,74],[767,191,23,49,73],[765,193,23,50,74],[769,195,23,49,73],[767,199,23,49,73],[797,199,23,55,77],[769,201,23,49,73],[797,201,24,53,76],[767,203,23,48,72],[797,203,23,51,75]]}
TITLE=(750,260,850,315)
BODY=(10,355,1590,546)
BUTTON=(745,580,855,640)
TEXT='你由于超时没有禁用对方精灵，我们随机帮你选择了禁用！'


class TimeoutDraftVision(unittest.TestCase):
    def setUp(self):
        self.rgb=dict(PROBES)
        self.rows={TITLE:[('提示',(800,286))],
                   BODY:[(TEXT,(792,454))],
                   BUTTON:[('确认',(799,609))]}
        self.v=Mock()
        self.v.read.side_effect=lambda im,box,scale,threshold,**opts: self.rows.get(box,[])
        self.readrgb=lambda x,y:self.rgb.get((x,y),(0,0,0))

    def identify(self,phase='starter'):
        return timeout_draft_dialog(self.v,Mock(),self.readrgb,phase)

    def test_real_probe_signature_and_full_text(self):
        self.assertTrue(timeout_draft_geometry(self.readrgb))
        self.assertEqual(self.identify(),(799,609))
        self.assertEqual(len(self.v.read.call_args_list),3)
        self.assertTrue(all(x.kwargs.get('preserve_text') is True for x in self.v.read.call_args_list))
        for phase in ('ban','lineup','battle','',None):
            self.assertIsNone(self.identify(phase))

    def test_generic_timeout_or_other_modal_never_authorized(self):
        for text in (TEXT[:-1],TEXT+'购买',TEXT.replace('禁用','首发'),
                     '操作超时，请确认！','恭喜你获得了胜利','是否放弃禁用？',
                     TEXT+'领取奖励',TEXT.replace('随机','自动'),TEXT+'¥1'):
            with self.subTest(text=text):
                self.rows[BODY]=[(text,(792,454))]
                self.assertIsNone(self.identify())
        self.rows[BODY]=[(TEXT,(792,454)),('继续战斗',(800,515))]
        self.assertIsNone(self.identify())

    def test_two_buttons_or_border_mismatch_never_authorized(self):
        for point,color in (((635,606),(66,158,247)),((967,606),(57,85,151)),
                            ((400,557),(0,0,0)),((745,606),(20,20,20))):
            with self.subTest(point=point):
                self.rgb=dict(PROBES)
                self.rgb[point]=color
                self.assertFalse(timeout_draft_geometry(self.readrgb))
                self.assertIsNone(self.identify())
        self.rgb=dict(PROBES)
        for point in ((739,183),(748,183),(760,183),(784,186)):
            self.rgb[point]=(20,20,20)
        self.assertTrue(timeout_draft_geometry(self.readrgb))
        self.assertIsNone(self.identify())

    def test_button_title_and_coordinates_must_be_exact(self):
        for box,value in [(TITLE,[('警告',(800,286))]),
                          (BUTTON,[('确认',(820,609))]),
                          (BUTTON,[('确认',(799,609)),('取消',(825,610))]),
                          (BUTTON,[('确认？',(799,609))]),
                          (BODY,[(TEXT,(820,454))])]:
            with self.subTest(box=box,value=value):
                self.setUp();self.rows[box]=value
                self.assertIsNone(self.identify())

    def test_local_diagnostic_broadened_without_click_permission(self):
        raw='你已经选择了3只精灵，确定继续吗？'
        self.assertTrue(draft_observation('ban',raw))
        self.assertIsNone(draft_question('ban',raw))
        for text in [TEXT,'是否购买禁用资格','确认账号123456','https://x.cn','精灵'+('甲'*81)]:
            self.assertIsNone(draft_observation('ban',text))
        with patch.dict('vision.VERIFIED_DRAFT_QUESTIONS',{'ban':frozenset({draft_observation('ban',raw)})}):
            self.assertIsNone(draft_question('ban',raw))  # Also needs ban semantics.
