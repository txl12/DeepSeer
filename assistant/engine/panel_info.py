"""Read-only panel text. Never render recorder labels, account data or raw errors."""
import unicodedata

from autobattle import FIELDS, bench_hint, decision_round, plan_for, positive, team_slots
from vision import ITEM_NAMES


WAIT = ('等待竞技对局数据', '', '暂无建议')
DRAFT = {'ban': '禁用', 'starter': '首发', 'lineup': '出战'}


def _name(names, number, width):
    if not positive(number):
        return '未知'
    name = names.get(number) if isinstance(names, dict) else None
    text = ''.join(c for c in name if c.isprintable()).strip() if isinstance(name, str) else ''
    if not text:
        text = f'#{number}' if number <= 999999 else '未知'
    # Widths are in half-width units. Leave room for HP, PP and action counts.
    lengths = [2 if unicodedata.east_asian_width(c) in 'WFA' else 1 for c in text]
    if sum(lengths) <= width:
        return text
    used = 0
    for i, length in enumerate(lengths):
        used += length
        if used > width - 2:
            return text[:i] + '…'
    return text


def _fighter(side, p, names):
    hp, cap = p.get('hp'), p.get('max_hp')
    life = f'{hp}/{cap}' if positive(cap) and type(hp) is int and 0 <= hp <= cap < 100000 else '?/?'
    return f"{side} {_name(names, p.get('pet_id'), 19-len(life))} {life}"


def _skills(skills, names):
    if not isinstance(skills, list) or len(skills) != 5:
        return '技能栏数据不足，等待五格技能'
    cells = []
    for slot, skill in enumerate(skills, 1):
        skill = skill if isinstance(skill, dict) else {}
        pp = skill.get('pp')
        count = str(pp) if type(pp) is int and 0 <= pp <= 999 else '?'
        name = _name(names, skill.get('id'), (9 if slot <= 3 else 17) - len(count))
        cells.append(f'{slot} {name} PP{count}')
    return '  '.join(cells[:3]) + '\n' + '  '.join(cells[3:])


def _draft(msg, result, names):
    bp = msg['bp']
    def count(key):
        group = bp.get(key)
        return len(group) if isinstance(group, list) else '?'
    first = f"选人  我方 {count('my_bag')} 只  对方 {count('opponent_pool')} 只"
    phase = DRAFT.get(bp.get('phase'), '选人')
    plan = plan_for(msg, result)
    if plan:
        name = _name(names, result['top'][0].get('pet_id'), 20)
        third = f'{phase} {name}  第 {plan.slots[0]} 格'
    else:
        third = '选人数据不足' if result.get('top') else '暂无选人建议'
    return first, '等待上场精灵的技能数据', third


def _advice(battle, result, pets, moves):
    live = battle['_live']
    if battle.get('result') or result.get('type') == 'end':
        return '本局已结束'
    if result.get('type') != 'advice' or not result.get('top'):
        return '暂无建议'
    turn = result.get('record_turn', result.get('turn'))
    history = battle.get('turns')
    if (not positive(battle.get('battle_id')) or not positive(result.get('battle_id'))
            or result['battle_id'] != battle['battle_id'] or not positive(result.get('turn'))
            or result.get('phase') not in ('fight', 'replace') or not positive(turn)
            or not positive(live.get('round')) or turn != live['round']
            or not isinstance(history, list) or turn != len(history) + 1
            or ('record_turn' in result and decision_round(history, turn) != result.get('turn'))):
        return '建议与当前快照不符'
    best = result['top'][0]
    kind = best.get('action_type')
    if kind == 'pass':
        return '首选空过，等待结算'
    target = best.get(FIELDS.get(kind))
    if kind not in FIELDS or not positive(target):
        return '首选动作数据不足'
    if kind == 'skill':
        skills = live['current']['player'].get('skills') or []
        slots = [i for i, s in enumerate(skills, 1)
                 if isinstance(s, dict) and positive(s.get('id')) and s['id'] == target]
        slot = slots[0] if len(skills) == 5 and len(slots) == 1 else '?'
        choice = f'技能{slot}格 {_name(moves, target, 14)}'
    elif kind == 'switch':
        try:
            slot = (team_slots(battle) or {}).get(target, '?')
            if positive(slot) and bench_hint(live['current']['player'], slot):
                slot = '?'
        except (AttributeError, TypeError, KeyError):
            slot = '?'
        choice = f'换宠{slot}格 {_name(pets, target, 14)}'
    else:
        choice = f'药品 {_name(ITEM_NAMES, target, 14)} 待定位'

    def check(options):
        if not isinstance(options, list) or not all(isinstance(a, dict) for a in options):
            return '未知'
        hits = sum(a.get('action_type') == kind and positive(a.get(FIELDS[kind]))
                   and a[FIELDS[kind]] == target for a in options)
        return '唯一' if hits == 1 else '重复' if hits else '缺失'

    game, model = check(live.get('legal_actions')), check(result.get('legal'))
    verdict = '合法动作均唯一' if game == model == '唯一' else f'游戏{game} 模型{model}'
    return f'{choice}  {verdict}'


def describe(msg, result, pet_names, move_names) -> tuple[str, str, str]:
    try:
        kind = msg.get('type')
        if kind not in ('bp_snapshot', 'battle_snapshot') or msg.get('source') == 'screen':
            return WAIT
        draft = kind == 'bp_snapshot'
        data = msg['bp' if draft else 'battle']
        if data.get('rule_mode') != 'sports':
            return WAIT
        result = result if isinstance(result, dict) else {}
        if draft:
            return _draft(msg, result, pet_names)
        live = data['_live']
        if 'visible_actions' in live or any('state_source' in t for t in data.get('turns', [])):
            return WAIT
        current = live['current']
        player, enemy = current.get('player') or {}, current.get('enemy') or {}
        first = _fighter('我', player, pet_names) + '  ' + _fighter('敌', enemy, pet_names)
        skills = _skills(player.get('skills'), move_names)
        return first, skills, _advice(data, result, pet_names, move_names)
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return '对局数据不完整', '', '等待新快照'
