"""Convert one live competitive recommendation into bounded UI slots.

Only scalar IDs, indices and labels cross the inference/input thread boundary.
This module knows nothing about pixels, windows or log files.
"""
import re
from dataclasses import dataclass

DRAFT = ('ban', 'starter', 'lineup')
FIELDS = {'skill': 'skill_id', 'switch': 'to_pet_id', 'item': 'item_id'}
MEDICINES = frozenset((300018, 300749, 300750, 300751, 300861))


@dataclass(frozen=True)
class Plan:
    battle: int
    phase: str
    turn: int
    kind: str
    ids: tuple
    slots: tuple
    label: str
    actor: int = 0
    server_round: int = 0
    roster: tuple = ()
    bench_hint: int = 0

    @property
    def key(self):
        # All bans / reserves are submitted as a group. A replacement and
        # a subsequent skill can legitimately occur in the same turn.
        return self.battle, self.phase, 0 if self.phase in DRAFT else (self.server_round or self.turn)


def positive(n):
    return type(n) is int and n > 0


def team_slots(battle):
    player = battle['_live']['current']['player']
    ids = [p['pet_id'] for p in battle['players']['player']['pets']]
    bench = player['bench_hp']
    if (len(ids) != 6 or len(set(ids)) != 6 or not all(map(positive, ids))
            or ids != [p['pet_id'] for p in bench] or player['pet_id'] not in ids):
        return None
    for row in bench:
        # A defeated reserve can be reported as 0/0.
        if (type(row['hp']) is not int or type(row['max_hp']) is not int
                or not 0 <= row['hp'] <= row['max_hp']):
            return None
        if row['pet_id'] == player['pet_id'] and row['hp'] != player['hp']:
            return None
    return {p['pet_id']: i for i, p in enumerate(bench, 1)
            if p['hp'] > 0 and p['pet_id'] != player['pet_id']}


def bench_hint(player, slot):
    # A KO with a known HP cap can remain visible. Only 0/0 rows indicated
    # removal in the observed client. OCR must confirm a shifted position.
    removed = sum(row['max_hp'] == 0 for row in player['bench_hp'][:slot-1])
    return slot - removed if removed else 0


def confirmed_short_draft(data, source):
    """Evidence for a later sports phase, not a quota or a screen layout."""
    if (not isinstance(data, dict) or not isinstance(source, dict)
            or type(source.get('seq')) is not int or source['seq'] <= 0
            or data.get('phase') not in ('starter', 'lineup')
            or data.get('rule_mode') != 'sports' or data.get('partial') or data.get('missing')):
        return False
    for key, banned_by, size, allowed in (('my_bag', 'opp_bans', 12, (3,)),
                                          ('opponent_pool', 'my_bans', 6, (1, 2))):
        rows, bans = data.get(key), data.get(banned_by)
        if (not isinstance(rows, list) or len(rows) != size or not isinstance(bans, list)
                or len(bans) not in allowed or not all(type(v) is int and v > 0 for v in bans)):
            return False
        if not all(isinstance(row, dict) and
                   all(type(row.get(k)) is int and row[k] > 0 for k in ('slot', 'pet_id', 'catch_time'))
                   for row in rows):
            return False
        catches = {row['catch_time'] for row in rows}
        if ({row['slot'] for row in rows} != set(range(1, size + 1)) or len(catches) != size
                or len({row['pet_id'] for row in rows}) != size or len(set(bans)) != len(bans)
                or not set(bans) <= catches):
            return False
    return True


def draft_plan(bp, result):
    phase, turn = result['phase'], result['turn']
    if (bp['phase'] != phase or bp['session_id'] != result['battle_id']
            or bp.get('partial') or bp.get('missing') or len(bp['my_bag']) != 12
            or len(bp['opponent_pool']) != 12):
        return None
    bag = bp['opponent_pool'] if phase == 'ban' else bp['my_bag']
    if sorted(p['slot'] for p in bag) != list(range(1, 13)):
        return None
    chosen = set()
    if phase == 'ban':
        chosen.update(bp.get('my_bans', []))
        count = 3 - len(chosen)
    elif phase == 'starter':
        if bp.get('my_starter'):
            return None
        count = 1
    else:
        chosen.update([bp['my_starter'], *bp.get('my_lineup', [])])
        count = 6 - len(chosen)
    options = result['selection'] if phase == 'lineup' else result['top']
    group = [a for a in options if a['catch_time'] not in chosen][:count]
    if (count <= 0 or len(group) != count
            or group[0]['catch_time'] != result['top'][0]['catch_time']):
        return None
    ids, slots = [], []
    for a in group:
        key = a['catch_time']
        if a['action_type'] != phase or not positive(key):
            return None
        def lookup(rows):
            matches = [p for p in rows if p['catch_time'] == key]
            if len(matches) != 1 or matches[0]['pet_id'] != a['pet_id']:
                raise ValueError('候选编号不一致')
            return matches[0]
        grid = lookup(result['grid'])
        slot = grid['slot']
        if (grid['banned'] or lookup(result['legal'])['action_type'] != phase
                or not positive(slot) or slot > 12 or slot != lookup(bag)['slot'] or slot in slots):
            return None
        slots.append(slot)
        ids.append(key)
    roster = ()
    if phase == 'lineup':
        by_catch = {p['catch_time']: p['pet_id'] for p in bag}
        ordered = dict.fromkeys([bp['my_starter'], *bp.get('my_lineup', []), *ids])
        roster = tuple(by_catch[key] for key in ordered)
        if len(by_catch) != 12 or len(roster) != 6 or len(set(roster)) != 6:
            return None
    return Plan(bp['session_id'], phase, turn, phase, tuple(ids), tuple(slots),
                ' / '.join(a.get('label', phase) for a in group), roster=roster)


def historical_gap(field, history):
    """Only a status field on a recorded, already settled turn can be stale."""
    if not isinstance(field, str):
        return False
    match = re.fullmatch(r'turns\[([1-9][0-9]{0,2})\]\.(?:player|enemy)\.(?:stages|statuses)', field)
    if not match:
        return False
    turn = int(match[1])
    if turn > len(history):
        return False
    recorded = history[turn - 1].get('turn')
    return positive(recorded) and recorded == turn


def _skill_state_gap(live, missing, history):
    """Check two known recorder omissions without synthesizing combat state."""
    player, enemy = live['current']['player'], live['current']['enemy']
    if (not positive(player.get('hp')) or not positive(enemy.get('hp'))
            or not isinstance(player.get('statuses'), list)
            or any('state_source' in rec for rec in history)):
        return False
    pending = live.get('pending_switches')
    if live['trigger'] == 'turn_end':
        if (missing != {'player.stages', 'enemy.stages'} or pending
                or player.get('stages') is not None or enemy.get('stages') is not None
                or not isinstance(enemy.get('statuses'), list)):
            return False
    elif live['trigger'] == 'switch':
        if (missing != {'enemy.stages', 'enemy.statuses'}
                or enemy.get('stages') is not None or enemy.get('statuses') is not None
                or not isinstance(player.get('stages'), (dict, list))
                or not isinstance(pending, list) or len(pending) != 1
                or pending[0].get('side') != 'enemy'
                or not positive(pending[0].get('to_pet_id'))
                or pending[0]['to_pet_id'] != enemy['pet_id']):
            return False
    else:
        return False
    skills = player.get('skills')
    return (isinstance(skills, list) and len(skills) == 5
            and all(positive(s.get('id')) and type(s.get('pp')) is int
                    and 0 <= s['pp'] <= 255 for s in skills)
            and len({s['id'] for s in skills}) == 5)


def current_valid(live, history=(), *, skill=False):
    # A historical gap stays flagged in later full snapshots. Permit it only
    # with complete current evidence. After a confirmed KO switch the recorder
    # omits two status fields until settlement; do not infer any extra moves.
    missing = set(live.get('missing', []))
    if live.get('partial') and not missing:
        return False
    missing.discard('网络数据缺了一段')
    # The recorder can keep reporting turns[2].player.stages for the
    # rest of the match. This never supplies a value for the live pet.
    missing = {field for field in missing if not historical_gap(field, history)}
    active = live['current']['player']['pet_id']
    replacement = (live['trigger'] == 'switch' and
                   any(x.get('side') == 'player' and x.get('to_pet_id') == active
                       for x in live.get('pending_switches', [])))
    if missing and not (replacement and missing <= {'player.stages', 'player.statuses'}):
        if not skill or not _skill_state_gap(live, missing, history):
            return False
    for side in ('player', 'enemy'):
        pet = live['current'][side]
        if (not positive(pet['pet_id']) or not positive(pet.get('max_hp'))
                or type(pet['hp']) is not int or not 0 <= pet['hp'] <= pet['max_hp']):
            return False
        for key in ('stages', 'statuses'):
            if pet.get(key) is None and f'{side}.{key}' not in missing:
                return False
    return True


def settlement_round(record, index, previous=0):
    """A missing receipt advances the game clock but leaves no history row."""
    value = record.get('server_round')
    minimum = max(previous + 1, index)
    # Keep a previously confirmed gap when a later row has no round field.
    # The client and visible_round support up to three digits.
    return value if positive(value) and minimum <= value <= 999 else minimum


def round_numbers(history):
    """Map dense history indexes to completed game rounds, including the opening."""
    rounds = [0]
    for index, record in enumerate(history, 1):
        rounds.append(settlement_round(record, index, rounds[-1]))
    return rounds


def completed_rounds(history):
    return round_numbers(history)[-1]


def clock_correction(pre, completed, dense):
    # A normal KO can leave the simulator one step short until its forced
    # replacement completes. Its clock must finish that step on its own.
    if completed > dense and not pre['replace'] and pre['round'] != completed:
        return completed
    return None


def decision_round(history, turn):
    """History is indexed by receipt order. Network gaps skip server rounds."""
    return _decision_at(round_numbers(history), turn)


def _decision_at(rounds, turn):
    if positive(turn) and turn <= len(rounds):
        return rounds[turn-1] + 1
    return turn


class RoundSync:
    """One battle. Only the recorder advances data, only OCR advances the screen."""
    def __init__(self):
        self.index = self.data = self.screen = 0
        self.candidate = None

    def snapshot(self, battle):
        history = battle.get('turns')
        turn = (battle.get('_live') or {}).get('round')
        if not isinstance(history, list) or not positive(turn) or turn != len(history) + 1:
            return False
        current = decision_round(history, turn)
        if turn < self.index or current < self.data:
            return False
        self.index, self.data = turn, current
        return True

    def sample(self, value):
        # A single misread must neither create a gap nor clear a confirmed gap.
        # Two consistent readings can correct an earlier erroneous high number.
        if positive(value) and value == self.candidate:
            self.screen = value
        self.candidate = value

    @property
    def gap(self):
        if self.data and self.screen > self.data:
            return f'画面第 {self.screen} 回合 · 数据第 {self.data} 回合，等待同步'
        return ''


def display_round(msg, result):
    """Only translate presentation fields. The model still indexes dense history."""
    if (msg.get('type') != 'battle_snapshot' or not isinstance(msg.get('battle'), dict)
            or result.get('type') not in ('advice', 'stop', 'end') or 'record_turn' in result):
        return result
    history = msg['battle'].get('turns', [])
    if not isinstance(history, list) or not all(isinstance(r, dict) for r in history):
        return result
    shown = result
    rounds = round_numbers(history)
    idx = result.get('turn')
    if positive(idx):
        turn = rounds[-1] if history and result['type'] == 'end' else _decision_at(rounds, idx)
        if turn != idx:
            shown = dict(result, record_turn=idx, turn=turn)
    if shown.get('curve') and rounds[-1] > len(history):
        shown = dict(shown)
        shown['curve'] = [dict(p, turn=_decision_at(rounds, p['turn'])) for p in shown['curve']]
    return shown


def monika_has_law(battle, player):
    """The current actor must have both soul 2492 and an active law counter."""
    if player['pet_id'] != 3711:
        return False
    rows = [p for p in battle['players']['player']['pets'] if p['pet_id'] == 3711]
    if len(rows) != 1 or not any(effect.get('effect_id') == 2492
                                 for effect in rows[0].get('effects', ())):
        return False
    levels = [sign.get('lv') for sign in player.get('signs', ()) if sign.get('id') == 155]
    return len(levels) == 1 and positive(levels[0]) and levels[0] <= 5


def battle_plan(battle, result, *, pp_caps=None, fifths=None, reasons=None):
    def reject(reason):
        if reasons is not None:
            reasons.append(reason)
        return None

    live = battle['_live']
    turn, phase = result.get('record_turn', result['turn']), result['phase']
    if not positive(turn):
        return None
    server = decision_round(battle['turns'], turn)
    if 'record_turn' in result and result['turn'] != server:
        return None
    if (battle['battle_id'] != result['battle_id'] or battle.get('partial')
            or battle.get('result') or live['round'] != turn
            or len(battle['turns']) + 1 != turn
            or live['trigger'] not in ('battle_begin', 'turn_end', 'decision', 'switch')
            or 'visible_actions' in live):
        return reject('对局、回合或快照来源不符')
    best = result['top'][0]
    kind = best['action_type']
    # A missing stat must never authorize a switch or an item. Skills still
    # require both legal-action lists, a verified team, a slot and usable PP.
    if not current_valid(live, battle['turns'], skill=phase == 'fight' and kind == 'skill'):
        return reject('当前精灵状态不完整或有未识别的缺失字段')
    player = live['current']['player']
    team = team_slots(battle)
    # Distinguish no remaining reserves from an inconsistent roster.
    if team is None:
        return reject('队伍顺序或体力不一致')
    if kind not in FIELDS or (phase == 'replace' and kind != 'switch'):
        return None
    target = best[FIELDS[kind]]
    if not positive(target):
        return None
    for source, options in (('游戏', live['legal_actions']), ('模型', result['legal'])):
        if sum(a.get('action_type') == kind and a.get(FIELDS[kind]) == target for a in options) != 1:
            return reject(source + '合法动作中缺少目标或目标重复')
    if kind == 'skill':
        skills = player['skills']
        positions = [i for i, sk in enumerate(skills, 1) if sk['id'] == target]
        if not player['hp'] or len(positions) != 1 or len(skills) != 5:
            return reject('精灵已倒下或技能栏无法唯一定位')
        slot = positions[0]
        pp = skills[slot-1].get('pp')
        if type(pp) is not int or pp < 0:
            return reject('技能 PP 耗尽或未知')
        if pp == 0 and slot != 5:
            # sim/resources/monika_runtime.h: moni_set_law ignores PP
            # during active law. Both live legal lists still gate the move.
            if not monika_has_law(battle, player):
                return reject('技能 PP 耗尽或未知')
        elif pp == 0:
            # A grey, intrinsically zero-PP fifth can still be playable.
            # The index is keyed by skill, but permission is specific to its owner.
            cap = pp_caps.get(target) if pp_caps is not None else None
            if fifths is not None and target in fifths:
                if player['pet_id'] not in fifths[target]:
                    return reject('图鉴未确认该精灵的零 PP 第五技能')
                if cap is None:
                    cap = 0
            elif cap is None and (player['pet_id'], target) == (3711, 38319):
                cap = 0
            if type(cap) is not int or cap != 0:
                return reject('无法确认第五技能允许零 PP')
    elif kind == 'switch':
        if target not in team:
            return reject('换宠目标不在可用后备中')
        slot = team[target]
    else:
        if (not player['hp'] or target not in MEDICINES
                or ('remaining' in best and not positive(best['remaining']))):
            return None
        # Item IDs are stable; the list of legal actions shrinks. The actual
        # button must be resolved by ID from the UI layout, never by list index.
        slot = target
    return Plan(battle['battle_id'], phase, turn, kind, (target,), (slot,),
                best.get('label', kind), player['pet_id'], server,
                bench_hint=bench_hint(player, slot) if kind == 'switch' else 0)


def plan_for(msg, result, *, pp_caps=None, fifths=None, reasons=None):
    if (result.get('type') != 'advice' or not result.get('top')
            or not positive(result.get('battle_id')) or not positive(result.get('turn'))
            or msg.get('source') == 'screen'):
        return None
    try:
        phase = result['phase']
        if phase in DRAFT and msg.get('type') == 'bp_snapshot' and msg['bp'].get('rule_mode') == 'sports':
            return draft_plan(msg['bp'], result)
        if phase in ('fight', 'replace') and msg.get('type') == 'battle_snapshot' and msg['battle'].get('rule_mode') == 'sports':
            return battle_plan(msg['battle'], result, pp_caps=pp_caps, fifths=fifths, reasons=reasons)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        return None
    return None



def receipt(plan, msg):
    """Return a verdict only when the recorder has evidence for this action."""
    if plan.phase in DRAFT:
        bp = msg.get('bp', {})
        # Sometimes the final draft echo is only written by the recorder.
        # The initial six and their order independently verify our picks.
        battle = msg.get('battle') or {}
        if (plan.phase == 'lineup' and plan.roster and battle.get('battle_id') == plan.battle
                and battle.get('_live', {}).get('trigger') == 'battle_begin'):
            pets = battle.get('players', {}).get('player', {}).get('pets', [])
            ids = tuple(p.get('pet_id') for p in pets)
            if len(ids) == 6 and all(map(positive, ids)):
                return '出战六只及顺序一致' if ids == plan.roster else '出战名单或顺序不同'
        if bp.get('session_id') != plan.battle:
            return None
        if plan.phase == 'starter':
            if not bp.get('my_starter'):
                return None
            actual = {bp['my_starter']}
        elif plan.phase == 'ban':
            actual = set(bp.get('my_bans', []))
            if len(actual) < 3:
                return None
        else:
            actual = set(bp.get('my_lineup', []))
            if len(actual) < 5:
                return None
        return '选人回执一致' if set(plan.ids) <= actual else '选人回执不同'
    battle = msg.get('battle', {})
    if battle.get('battle_id') != plan.battle:
        return None
    target = plan.ids[0]
    live = battle.get('_live', {})
    history = battle.get('turns', [])
    rounds = round_numbers(history)
    expected = plan.server_round or plan.turn
    if (plan.phase == 'replace' and live.get('round') == len(history) + 1
            and rounds[-1] + 1 == expected
            and live.get('current', {}).get('player', {}).get('pet_id') == target):
        return '补位已上场'
    # Late receipts can renumber every subsequent history row. Locate our
    # action by the same round used for claiming it, never by the old offset.
    if rounds[-1] < expected:
        return None
    index = next(i for i, n in enumerate(rounds) if n >= expected)
    record = history[index-1]
    if record.get('turn') != index:
        return None
    if rounds[index] > expected:
        return f'第 {expected} 回合回执缺失，收到第 {rounds[index]} 回合，未核实'
    if record.get('server_round', index) != expected:
        return None
    if plan.phase == 'replace':
        rows = [r for r in record.get('replacements', []) if r.get('side') == 'player']
        if not rows:
            return None
        return '补位已上场' if rows[0].get('to_pet_id') == target else '补位回执不同'

    def matches(action):
        return (action and action.get('action_type') == plan.kind
                and action.get(FIELDS[plan.kind]) == target)

    clicked = record.get('clicked')
    executed = next((a for a in record.get('actions', []) if a.get('side') == 'player'), None)
    if clicked and not matches(clicked):
        return '选择回执不同'
    if matches(executed) and not executed.get('not_executed'):
        return '选择及执行一致' if clicked else '执行一致（无选择回执）'
    if matches(clicked):
        return '选择一致，未按建议结算'
    return '结算动作不同' if executed else None


QUEUE_MODES = {'sports': False, 'sports-match': 'sports-match', 'panel': 'panel', 'practice-panel': 'practice-panel', 'practice-panel-manual': 'practice-panel-manual',
               'practice-match': 'practice-match', 'practice-two': 'practice-two',
               'practice-loop': 'practice-loop', 'practice-one': 'practice-one',
               'ranked-one': 'ranked-one', 'ranked-two': 'ranked-two', 'ranked-loop': 'ranked-loop'}


def take_request(path):
    """Consume a single, short-lived launcher request across UAC / worker restarts."""
    import time
    try:
        with path.open(encoding='ascii') as f:
            updated = path.stat().st_mtime
            request = f.read(33)
        path.unlink()
    except (OSError, UnicodeError):
        return None
    mode = request.strip()
    if len(request) <= 32 and 0 <= time.time() - updated < 120 and mode in QUEUE_MODES:
        return mode
    return None


def start_auto(args, *, pp_caps=None, catalog=None):
    """Opt-in only in the live release worker, never in the simulator/forecast."""
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    if args.replay or not args.progress or args.logs.resolve() != root / 'logs':
        return None
    mode = take_request(root / '.autobattle' / 'run-once')
    if not mode:
        return None
    from controller import Pilot
    if mode in ('panel', 'practice-panel', 'practice-panel-manual', 'practice-one',
                'practice-match', 'practice-two', 'practice-loop') and catalog is not None:
        return Pilot(root, queue_match=mode, pp_caps=pp_caps,
                     pet_names=catalog.names, move_names=catalog.moves)
    return Pilot(root, queue_match=QUEUE_MODES[mode], pp_caps=pp_caps)
