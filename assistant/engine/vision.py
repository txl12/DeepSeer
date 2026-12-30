"""UI readiness and button positions. The inference worker owns battle state."""
from pathlib import Path
import re
import sys
import unicodedata

SIZE = (1600, 900)
SKILLS = (384, 642, 900, 1158, 132)
ITEM_NAMES = {300018: '高级活力药剂', 300749: '修的神奇药水', 300750: '龙的振奋药水',
              300751: '雷诺的急救包', 300861: '至尊体力药剂'}


def draft_slot(phase, slot):
    left = 955 if phase == 'ban' else 163
    row, col = divmod(slot-1, 4)
    return left + 159 * col, 320 + 185 * row


def competitive(rgb):
    # The yellow competitive pool marker is absent in Wild. Both diamonds
    # and the blue banner must be present in the same unobscured frame.
    def gold(x, y):
        r, g, b = rgb(x, y)
        return r > 222 and 153 <= g <= 250 and b < 108
    return (sum(gold(*p) for p in ((1398, 645), (1398, 592), (1370, 620), (1364, 650),
                                   (1398, 715), (1327, 648), (1447, 656), (1415, 712))) >= 6
            and sum(gold(*p) for p in ((500, 740), (500, 784), (464, 758), (500, 797))) >= 3
            and all(rgb(x, y)[2] - rgb(x, y)[0] > 54 for x, y in ((1395, 477), (1304, 455))))


def practice_banner(rgb):
    # Only practice has a brown ribbon behind the yellow countdown. Check
    # both ends, clear of the digits and the animated gold diamond.
    def ribbon(x, y):
        r, g, b = rgb(x, y)
        return 74 <= r <= 183 and 32 < g < 135 and 5 < b < 83 and r > g + 21 and g > b + 14
    return all(sum(ribbon(x, y) for x in side for y in (690, 695, 700)) >= 6
               for side in ((1319, 1325, 1333, 1340), (1456, 1468, 1478)))


def practice_label(lines):
    """Check the entire button crop, in addition to its practice-only ribbon."""
    raw = unicodedata.normalize('NFKC', ''.join(t for t, _ in lines))
    # Only whitespace may be discarded. Extra text, price symbols, questions
    # and damaged countdowns must fail even if the full label is present.
    text = ''.join(raw.split())
    match = re.fullmatch(r'练习赛(匹配)?(?:(?:([01]?[0-9]|2[0-3]):)?([0-5][0-9]):([0-5][0-9]))?', text)
    if not match:
        return False
    label, hours, minutes, seconds = match.groups()
    if minutes is None:
        return bool(label)
    # Keep a margin before the game can change this button back to ranked.
    remaining = int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds)
    return remaining > 15


def ranked_label(lines):
    """Require the entire raw OCR crop, in reading order, in the ranked button."""
    box = (1320, 578, 1472, 716)
    rows = []
    for row in lines or ():
        if not isinstance(row, (tuple, list)) or len(row) != 2 or len(rows) == 2:
            return False
        text, xy = row
        if not isinstance(text, str) or not _inside(xy, box):
            return False
        # Only remove whitespace. A timer, punctuation or a second action vetoes it.
        rows.append((''.join(text.split()), xy[1]))
    if len(rows) == 1:
        return rows[0][0] == '开始匹配'
    return (len(rows) == 2 and rows[0][0] == '开始' and rows[1][0] == '匹配'
            and rows[0][1] < rows[1][1])


def ranked_button(rgb):
    # Requiring gold where the practice countdown would cover the button
    # prevents treating a transient failure to detect the ribbon as ranked.
    return all(sum(rgb(x, y)[0] > 215 and rgb(x, y)[1] > 145 for x in row) >= 2
               for row in ((1358, 1365, 1370), (1426, 1431, 1438)) for y in (691, 698))


def draft_dialog(rgb):
    # The left blue cancel button is darker than the right confirm button.
    # The client draws its own cursor over button text, so read the question.
    for x in (15, 115, 1440, 1570):
        r, g, b = rgb(x, 447)
        if min(r, g, b) < 200 or b < r:
            return False
    for x in (640, 741):
        r, g, b = rgb(x, 608)
        if not (r < 100 and g < 142 and b > 126 and b > r + 65):
            return False
    for x in (841, 963):
        r, g, b = rgb(x, 608)
        if not (r < 133 and g > 125 and b > 205 and b > g + 32):
            return False
    return max(rgb(800, 608)) < 170


# Full prompts in the 1600x900 ranked client. The lineup wording is the
# two-frame OCR reading at 12:50:17. No automatic learning from live text.
VERIFIED_DRAFT_QUESTIONS = {
    'ban': frozenset({'你已经选择三个禁用精灵了,确定禁用吗?'}),
    'starter': frozenset({'确定选择该精灵作为你的首发精灵吗?'}),
    'lineup': frozenset({'你已经选择5个出战精灵了确定出战吗?'}),
}
_DRAFT_VETO = (
    '购买', '付费', '支付', '充值', '消耗', '花费', '钻石', '金币', '点券', '赛尔豆',
    '商城', '兑换', '领取', '礼包', '取消', '放弃', '投降', '逃跑', '退出', '离开',
    '排位', '段位', '账号', '帐号', '账户', '登录', '重连', '恢复', '超时', '重赛',
)


def draft_observation(phase, text):
    """Collect a short, non-risky modal phrase; never authorizes a click."""
    if not isinstance(text, str):
        return None
    raw = ''.join(unicodedata.normalize('NFKC', text).split())
    if (len(raw) < 4 or any(unicodedata.category(ch) == 'Sc' for ch in raw)
            or any(term in raw for term in _DRAFT_VETO)):
        return None
    if len(raw)>80 or phase not in VERIFIED_DRAFT_QUESTIONS:
        return None
    # Broader local diagnostics, restricted to a short Chinese modal question.
    # Never record accounts, URLs, western identifiers or arbitrary paragraphs.
    if (not re.fullmatch(r'[\u4e00-\u9fff0-9,，。.!?！？:：、()（）《》“”]+',raw)
            or re.search(r'\d{4,}',raw)
            or not any(k in raw for k in ('确认','确定','是否','精灵','选择','禁止','禁用','首发','出战','继续','吗','?'))):
        return None
    return raw


def draft_question(phase, text):
    # Diagnostic observations never become automatic click authority.
    raw = draft_observation(phase,text)
    if not raw or phase not in VERIFIED_DRAFT_QUESTIONS:
        return None
    if {'ban':'禁用','starter':'首发','lineup':'出战'}[phase] not in raw:
        return None
    if not any(k in raw for k in ('确认','确定','是否')):
        return None
    return raw if raw in VERIFIED_DRAFT_QUESTIONS.get(phase, ()) else None


def draft_board(rgb):
    def frame(x, y):
        r, g, b = rgb(x, y)
        return b > 135 and b - r > 52 and b > g
    return all(sum(any(frame(x, y) for y in range(edge-3, edge+4))
                   for edge in (413, 598, 783) for x in row) >= 3
               for row in ((130, 300, 460, 620), (924, 1080, 1250, 1400)))


def countdown(rgb):
    dark = sum(max(rgb(x, 292)) < 170 for x in (752, 760, 840, 848))
    if dark < 3:
        return False
    white = sum(min(rgb(x, y)) > 216 for y in range(261, 326, 5) for x in range(776, 826, 5))
    return 4 <= white <= 100


def bar(rgb):
    if not countdown(rgb):
        return None

    def blue(x, y):
        r, g, b = rgb(x, y)
        return b > 145 and b - r > 60 and g > r + 18
    tiles = (315, 573, 831, 1089)
    if sum(blue(x, 770) for x in tiles) >= 3:
        return 'skills'

    # Depleted moves are rendered at half brightness. Recognise the two
    # bands of each skill tile and require active controls on the right.
    def skill_tile(x):
        top, bottom = rgb(x, 770), rgb(x-30, 818)
        return any(all(abs(a-b) <= 23 for a, b in zip(top + bottom, sample))
                   for sample in ((32, 67, 118, 25, 54, 85), (65, 135, 237, 50, 109, 170)))

    def enabled(x, y):
        r, g, b = rgb(x, y)
        return b > 196 and g > 132 and b > r + 52

    controls = sum(enabled(x, y) for x in (1338, 1346, 1425) for y in (819, 837))
    if controls >= 4 and sum(skill_tile(x) for x in tiles) >= 3:
        return 'skills'
    # With several defeated reserves only a single portrait might be bright.
    dark = sum(max(rgb(x, 840)) < 125 for x in (55, 274, 493, 712, 931, 1150))
    portraits = sum(max(rgb(x, 770)) > 118 for x in (66, 285, 504, 723, 942, 1161))
    green = sum(rgb(x, 822)[1] > 150 and rgb(x, 822)[2] < 165
                for x in (131, 350, 569, 788, 1007, 1226))
    if dark >= 5 and (portraits >= 3 or green):
        return 'bench'
    return 'other'


def clean(text):
    return ''.join(ch for ch in unicodedata.normalize('NFKC', text) if ch.isalnum())


def bench_name_slot(lines, label):
    """Exact name in the bench caption row, never a substring or an HP label."""
    if not isinstance(label, str) or not label.startswith('换 '):
        return None
    def normalize(value):
        return ''.join(unicodedata.normalize('NFKC', value).split())
    name = normalize(label[2:])
    if not name or name.startswith('#'):
        return None
    matches = [(x, y) for text, (x, y) in lines if normalize(text) == name]
    if len(matches) != 1:
        return None
    x, y = matches[0]
    if abs(y - 839) <= 11:
        for i in range(6):
            if abs(x - (132 + 219*i)) <= 45:
                return i + 1
    return None


def visible_round(lines):
    text = ''.join(t for t, _ in lines)
    match = re.fullmatch(r'第([1-9][0-9]{0,2})回合', text)
    return int(match[1]) if match else None


# Only whole OCR lines can identify a result or an action. In particular,
# "继续战斗" and "再来一局" must never be treated as dismissal buttons.
RESULT_TITLE = re.compile(r'(?:战斗|对战|对局|比赛)?(?:胜利|失败|落败|战败|败北|平局)|(?:战斗|对战|对局|比赛)(?:结果|结算)')
RESULT_ACTION = re.compile(r'返回(?:竞技)?大厅|(?:点击(?:屏幕|空白处|任意位置|任意处|任意区域|此处)?)?(?:返回|继续)')
RESULT_RISKS = (
    '购买', '支付', '付款', '充值', '付费', '消费', '消耗', '花费', '扣除', '钻石', '米币',
    '点券', '赛尔豆', '金币', '商城', '商店', '兑换', '抽奖', '领取', '礼包',
    '复活', '恢复', '治疗', '退出', '离开', '放弃', '投降', '逃跑', '认输', '重连', '登录',
    '确认', '确定', '取消', '是否', '提示', '同意', '接受', '拒绝', '邀请', '超时',
    '再来', '再战', '再打', '再玩', '重来', '重试', '重赛', '重开', '下一局', '下一场',
    '继续战斗', '继续对战', '返回战斗', '返回对战',
    '匹配', '排位', '挑战', '出战', '禁用', '首发', '战斗中', '对战中',
)


def unsafe_result(lines):
    """Scan the entire frame, including risks split over multiple OCR lines."""
    raw = unicodedata.normalize('NFKC', ''.join(t for t, _ in lines))
    text = clean(raw)
    return (any(ch in raw for ch in '?¥$') or any(term in text for term in RESULT_RISKS)
            or bool(re.search(r'第[0-9]+回合', text)))


def result_return(lines):
    """Return one text center on a verified result frame, never a fixed fallback."""
    lines = list(lines)
    if unsafe_result(lines):
        return None
    titles, buttons = [], []
    for text, xy in lines:
        label = clean(text)
        if RESULT_TITLE.fullmatch(label):
            titles.append((label, xy))
        elif RESULT_ACTION.fullmatch(label):
            buttons.append(xy)
        elif '继续' in label or '返回' in label:
            return None
    if not titles or len(buttons) != 1:
        return None
    # A neutral heading can accompany a verdict, but competing verdicts
    # may indicate a history list or multiple panels.
    outcomes = {s[-2:] for s, _ in titles if not s.endswith(('结果', '结算'))}
    if len(outcomes) > 1 or any(xy == buttons[0] for _, xy in titles):
        return None
    for xy in [buttons[0], *(p for _, p in titles)]:
        if (not isinstance(xy, tuple) or len(xy) != 2
                or not all(type(n) is int and 0 <= n < edge for n, edge in zip(xy, SIZE))):
            return None
    return buttons[0]


def _inside(xy, box):
    return (isinstance(xy, tuple) and len(xy) == 2 and all(type(n) is int for n in xy)
            and box[0] <= xy[0] < box[2] and box[1] <= xy[1] < box[3])


def result_panel(view, image, rgb, winner=None):
    """Locate the verified 6-card result screen's own continue prompt."""
    def gold(x, y):
        r, g, b = rgb(x, y)
        return abs(r - 253) <= 20 and abs(g - 198) <= 20 and abs(b - 43) <= 20

    for x in (50, 230, 371, 515, 687, 908):
        if max(rgb(x, 750)) > 18 or not any(gold(x, y) for y in (752, 753, 754)):
            return None

    # The full frame can miss both decorative labels. It can still veto a
    # modal, purchase or rematch even if the two local crops look correct.
    full = view.read(image, (0, 0, *SIZE), 1, preserve_text=True)
    if unsafe_result(full):
        return None
    header = (1080, 55, 1460, 330)
    footer = (1115, 790, 1460, 880)

    for text, xy in full:
        label = clean(text)
        if '返回' in label or ('继续' in label and not _inside(xy, footer)):
            return None
    # The gray defeat title disappears at the white victory threshold.
    scale, threshold = (.30, 185) if winner == 'enemy' else (.35, 225)
    title = view.read(image, header, scale, threshold, preserve_text=True)
    if len(title) != 1 or not _inside(title[0][1], header):
        return None
    verdict = clean(title[0][0])
    if not RESULT_TITLE.fullmatch(verdict) or verdict.endswith(('结果', '结算')):
        return None
    if winner is not None:
        expected = {'player': ('胜利',), 'enemy': ('失败', '落败', '战败', '败北'), 'draw': ('平局',)}
        if not verdict.endswith(expected.get(winner, ())):
            return None
    prompt = view.read(image, footer, 1, preserve_text=True)
    if (len(prompt) != 1 or clean(prompt[0][0]) != '点击任意位置继续'
            or not _inside(prompt[0][1], footer)):
        return None
    return result_return([*title, *prompt])


def ranked_card(view, image, expected=None):
    """Read all three fields. Never infer a result from a round number."""
    # The dim battle underneath still shows the turn counter. Check the
    # foreground card only, including the score line above the close prompt.
    def line(box, scale, threshold, pattern, center):
        rows = view.read(image, box, scale, threshold, preserve_text=True)
        if len(rows) != 1:
            return None
        text, xy = rows[0]
        if (not _inside(xy, box) or any(abs(a-b) > 20 for a, b in zip(xy, center))
                or not re.fullmatch(pattern, ''.join(text.split()))):
            return None
        return ''.join(text.split()), xy

    close = line((665, 655, 935, 755), 2, None, '点击屏幕关闭', (800, 704))
    if not close:
        return None
    title = line((655, 145, 945, 300), .35, 185, '胜利|失败', (800, 215))
    if not title:
        return None
    winner = 'player' if title[0] == '胜利' else 'enemy'
    if expected and expected != winner:
        return None
    points = line((590, 570, 1010, 634), 1, None, r'王者[0-9]{1,4}分', (800, 605))
    return (winner, points[0], close[1]) if points else None


def ranked_score(view, image, winner):
    """Return only the centered dismissal on a verified ranked score card."""
    if winner not in ('player', 'enemy'):
        return None
    card = ranked_card(view, image, winner)
    return card[2] if card else None


def result_dialog(view, image, rgb, winner, *, ranked=False):
    """Accept only a verified winner-specific notice with one central button."""
    # With the defeat notice, 1x OCR misreads the comma as a stroke.
    prompts = {'player': (1, '恭喜你获得了胜利'), 'enemy': (2, '很遗憾，你战败了')}
    if winner not in prompts:
        return None

    def near(x, y, color):
        return all(abs(a-b) <= 16 for a, b in zip(rgb(x, y), color))

    if not (near(15, 340, (145, 170, 231))
            and all(near(x, 447, (236, 242, 250)) for x in (15, 1580))
            and all(near(x, 606, (57, 85, 151)) for x in (745, 849))):
        return None
    for x in (635, 967):
        r, g, b = rgb(x, 606)
        if b > 110 and b - r >= 50 and b - g >= 28:
            return None  # Also reject the bright-blue variant of a second button.

    def single_line(box, scale, expected, center, *, button=False):
        rows = view.read(image, box, scale, preserve_text=True)
        if button and not rows:
            # At 1280x720 the tight button crop may be empty after resampling.
            # Keep the original hit area and reject extra text on either side.
            rows = view.read(image, (450, 552, 1150, 680), 1, preserve_text=True)
        if len(rows) != 1:
            return None
        text, xy = rows[0]
        # Keep punctuation, prices and every other non-space character.
        if (''.join(text.split()) not in expected or not _inside(xy, box)
                or any(abs(a-b) > 20 for a, b in zip(xy, center))):
            return None
        return xy

    scale, message = prompts[winner]
    messages = {message}
    # A concession produces the same notice in practice and ranked play.
    if winner == 'player':
        messages.update(('对方认输！你获得胜利！', '对方认输!你获得胜利!'))
    if not single_line((10, 355, 1590, 546), scale, messages, (799, 453)):
        return None
    return single_line((685, 575, 915, 648), 2, {'确认'}, (799, 609), button=True)


# A user-provided practice screenshot (2026-12-30 08:22:25) proved this
# exact single-button notification after the ban timer expired. It is NOT
# the ordinary two-button confirmation and is never allowed as one.
_TIMEOUT_BAN = '你由于超时没有禁用对方精灵，我们随机帮你选择了禁用!'
_TIMEOUT_TITLE = (750,260,850,315)
_TIMEOUT_BODY = (10,355,1590,546)
_TIMEOUT_BUTTON = (745,580,855,640)
_QUEUE_CHOICES = (542, 562, 1060, 666)


def _restore_prompt(view, image, rgb):
    """Return the complete normalized list and button only for the known layout."""
    if not draft_dialog(rgb):
        return False

    def read(box, threshold=None):
        rows = view.read(image, box, 2, threshold, preserve_text=True)
        return [(''.join(unicodedata.normalize('NFKC', raw).split()), xy) for raw, xy in rows]

    def near(row, text, x, y):
        word, point = row
        return (word == text and _inside(point, _QUEUE_CHOICES)
                and abs(point[0] - x) <= 12 and abs(point[1] - y) <= 12)

    body = read(_TIMEOUT_BODY)
    if (len(body) < 2 or body[0][0] != '以下精灵未满状态,是否立即恢复?'
            or any(not _inside(xy, _TIMEOUT_BODY) for _, xy in body)
            or any(term in word for word, _ in body for term in _DRAFT_VETO if term != '恢复')):
        return False
    title = read(_TIMEOUT_TITLE, 200)
    choices = read(_QUEUE_CHOICES)
    # The two captions bob independently. OCR may emit the right one first.
    if len(choices) != 2 or any(not _inside(xy, _QUEUE_CHOICES) for _, xy in choices):
        return False
    choices.sort(key=lambda row: row[1][0])
    if (len(title) == 1 and title[0][0] == '提示' and _inside(title[0][1], _TIMEOUT_TITLE)
            and near(choices[0], '取消', 695, 609) and near(choices[1], '确认', 903, 609)
            and all(abs(x - 800) <= 30 for _, (x, y) in body)
            and all(prev[1][1] < row[1][1] for prev, row in zip(body, body[1:]))):
        return ''.join(word for word, _ in body[1:]), choices[1][1]


def restore_prompt_visible(view, image, rgb):
    return bool(_restore_prompt(view, image, rgb))


def practice_restore_target(view, image, rgb, names):
    """Only the exact practice question and a complete roster, never a price or option."""
    prompt = _restore_prompt(view, image, rgb)
    if not prompt or not names:
        return None
    roster, xy = prompt
    if not roster or len(roster) > 180 or any(unicodedata.category(ch) == 'Sc' for ch in roster):
        return None
    # The client wraps long names across lines. Require every character to
    # belong to a local monster name, including the observed OCR dash variant.
    known = {''.join(unicodedata.normalize('NFKC', n).split()) for n in names.values() if n}
    if '极渊DS-001' in known:
        known.add('极渊DS一001')
    ends = {0}
    for _ in range(12):
        ends = {j for i in ends for j in range(i + 1, min(len(roster), i + 32) + 1)
                if roster[i:j] in known}
        if len(roster) in ends:
            break
        if not ends:
            return None
    else:
        return None
    # The modal dims the lobby to 40%. Require the distinct ribbon and full
    # background label. These samples never authorize a matchmaking click.
    def undim(x, y):
        return tuple(min(255, round(c * 2.5)) for c in rgb(x, y))
    if not practice_banner(undim) or ranked_button(undim):
        return None
    rows = view.read(image, (1320, 578, 1472, 716), 2, 92, preserve_text=True, blue=True)
    if (len(rows) != 2 or [''.join(s.split()) for s, _ in rows] != ['练习赛', '匹配']
            or not _inside(rows[0][1], (1320, 578, 1472, 630))
            or not _inside(rows[1][1], (1320, 630, 1472, 684))):
        return None
    return roster, xy

# Small glyph and spacing samples from the dimmed "首发" heading.
# Caller must independently verify the practice BP and starter stage.
_STARTER_LIGHT = ((739,183),(748,183),(760,183),(784,186),(739,189),(751,189),
                  (760,189),(781,192),(793,192),(748,195),(760,195),(775,198),
                  (742,201),(754,201),(787,201),(739,207),(751,207))
_STARTER_DARK = ((767,181),(787,181),(765,189),(769,189),(767,191),(765,193),
                 (769,195),(767,199),(797,199),(769,201),(797,201),(767,203),
                 (797,203))


def starter_heading(rgb):
    """The unobscured two-character glyph, independently of Windows OCR.

    The ranked starter panel matched 17/17 light and 13/13 dark samples.
    The same characters behind a modal peak below the brightness threshold.
    """
    try:
        return (all(min(rgb(*p)) >= 180 for p in _STARTER_LIGHT)
                and all(max(rgb(*p)) < 205 for p in _STARTER_DARK))
    except (TypeError, ValueError, KeyError, IndexError):
        return False


def timeout_draft_geometry(rgb):
    """Recognize only the single-central-button overlay, not authorization."""
    def near(x,y,color):
        return all(abs(a-b)<=16 for a,b in zip(rgb(x,y),color))
    try:
        # The user's combat crop has a translucent strip across x=400.
        # Only allow that exact alternate shade at BOTH edges of the strip.
        strip = (all(near(400,y,(145,170,231)) for y in (340,557))
                 or all(all(abs(a-b)<=3 for a,b in zip(rgb(400,y),(164,185,235)))
                        for y in (340,557)))
        if not (strip and all(near(x,y,(145,170,231)) for x in (15,1200,1580) for y in (340,557))
                and all(near(x,447,(236,242,250)) for x in (15,1580))
                and all(near(x,606,(57,85,151)) for x in (730,745,849,869))):
            return False
        # Neither outside-button position may carry another blue action.
        for x in (635,700,900,967):
            r,g,b=rgb(x,606)
            if b>110 and b-r>=50 and b-g>=28:
                return False
        return True
    except (TypeError,ValueError,IndexError,KeyError):
        return False


def starter_timeout_dialog(view, image, rgb):
    """The exact two-line notice seen as lineup started and over round one."""
    return _carried_notice(view, image, rgb, (
        ('你由于超时没有选择自己的首发精灵,我们随机帮你选择了首发', (799, 439)),
        ('精灵!', (792, 467))), None)


def late_ban_dialog(view, image, rgb):
    """The ban notice can still obscure combat after a missed draft."""
    return _carried_notice(view, image, rgb, (
        (unicodedata.normalize('NFKC', _TIMEOUT_BAN), (792, 453)),), 188)


def ranked_closed_dialog(view, image, rgb):
    """Exact two-line 6V6 rejection. Windows OCR reads both dashes as 一."""
    return _carried_notice(view, image, rgb, (
        ('6V6巅峰战的开放时间为每日11:00一15:00和18:00一22:00,请稍', (800, 439)),
        ('后再来。', (793, 467))), None, title_threshold=None)


def _carried_notice(view, image, rgb, body, body_threshold, *, title_threshold=175):
    if not timeout_draft_geometry(rgb):
        return None
    for box, scale, threshold, expected in (
            (_TIMEOUT_BODY, 1, body_threshold, body),
            (_TIMEOUT_TITLE, 2, title_threshold, (('提示', (800, 286)),)),
            (_TIMEOUT_BUTTON, 2, None, (('确认', (799, 609)),))):
        rows = view.read(image, box, scale, threshold, preserve_text=True)
        if len(rows) != len(expected):
            return None
        for (raw, xy), (word, center) in zip(rows, expected):
            if (not isinstance(raw, str) or not _inside(xy, box)
                    or any(abs(a-b) > 12 for a,b in zip(xy, center))
                    or ''.join(unicodedata.normalize('NFKC', raw).split()) != word):
                return None
    return rows[0][1]


def timeout_draft_dialog(view, image, rgb, phase):
    """Recognize the exact recorded ban-timeout acknowledgement on starter."""
    if phase!='starter' or not timeout_draft_geometry(rgb):
        return None
    def gray(p):
        r,g,b=rgb(*p)
        return (299*r+587*g+114*b)/1000
    try:
        if (sum(gray(p)>=76 for p in _STARTER_LIGHT)<15
                or sum(gray(p)<=62 for p in _STARTER_DARK)<11):
            return None
    except (TypeError,ValueError,IndexError,KeyError):
        return None

    def exact(box,scale,threshold,word,center,tol):
        rows=view.read(image,box,scale,threshold,preserve_text=True)
        if len(rows)!=1:return None
        raw,xy=rows[0]
        if (not isinstance(raw,str) or not _inside(xy,box)
                or any(abs(a-b)>tol for a,b in zip(xy,center))):
            return None
        normalized=''.join(unicodedata.normalize('NFKC',raw).split())
        expected=''.join(unicodedata.normalize('NFKC',word).split())
        return xy if normalized==expected else None

    if not exact(_TIMEOUT_TITLE,2,180,'提示',(800,286),15):return None
    if not exact(_TIMEOUT_BODY,1,188,_TIMEOUT_BAN,(792,454),22):return None
    return exact(_TIMEOUT_BUTTON,3,200,'确认',(799,609),12)


def medicine(lines, item_id):
    name = ITEM_NAMES.get(item_id)
    if not name or any(k in text for text, _ in lines for k in ('购买', '支付', '充值', '钻石')):
        return None
    hits = [xy for text, xy in lines if text == name and 35 < xy[0] < 1320 and 510 < xy[1] < 867]
    return hits[0] if len(hits) == 1 else None


class View:
    """Only inspect the game client. Keep every frame in memory."""
    def __init__(self):
        site = Path(__file__).resolve().parents[1] / '.vision312'
        if site.is_dir() and str(site) not in sys.path:
            sys.path.insert(0, str(site))
        from PIL import ImageGrab
        self.grab = ImageGrab.grab
        self.loop = None

    def crop(self, x, y, dimensions=SIZE):
        width, height = dimensions
        return self.grab((x, y, x+width, y+height), all_screens=True)

    def close(self):
        if self.loop:
            self.loop.close()
            self.loop = None

    def read(self, image, rect, scale=2, threshold=None, *, preserve_text=False, blue=False):
        if not self.loop:
            import asyncio
            from winrt.windows.globalization import Language
            from winrt.windows.media.ocr import OcrEngine
            self.ocr = OcrEngine.try_create_from_language(Language('zh-Hans-CN'))
            if not self.ocr:
                raise RuntimeError('缺少 Windows 简体中文 OCR')
            self.loop = asyncio.new_event_loop()
        from PIL import ImageOps
        x, y, right, bottom = rect
        region = image.crop(rect)
        if threshold:
            channel = region.getchannel('B') if blue else ImageOps.grayscale(region)
            region = channel.point(lambda p: 0 if p >= threshold else 255)
        if scale != 1:
            region = region.resize((max(1, int(region.width*scale)), max(1, int(region.height*scale))))
        result = self.loop.run_until_complete(self.recognize(region))
        lines = []
        for line in result.lines:
            boxes = [word.bounding_rect for word in line.words]
            if not boxes:
                continue
            left = min(b.x for b in boxes)
            top = min(b.y for b in boxes)
            width = max(b.x+b.width for b in boxes) - left
            height = max(b.y+b.height for b in boxes) - top
            text = line.text if preserve_text else clean(line.text)
            lines.append((text, (int(x+(left+width/2)/scale), int(y+(top+height/2)/scale))))
        return lines

    async def recognize(self, image):
        from winrt.windows.graphics.imaging import SoftwareBitmap, BitmapPixelFormat
        from winrt.windows.storage.streams import DataWriter
        writer = DataWriter()
        writer.write_bytes(image.convert('RGBA').tobytes('raw', 'BGRA'))
        with SoftwareBitmap(BitmapPixelFormat.BGRA8, image.width, image.height) as bitmap:
            bitmap.copy_from_buffer(writer.detach_buffer())
            return await self.ocr.recognize_async(bitmap)
