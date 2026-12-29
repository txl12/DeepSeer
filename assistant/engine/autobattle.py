"""Optional live advice bridge. The inference worker never generates input."""
import json
import os
from pathlib import Path

HOME = Path(__file__).resolve().parents[1] / '.autobattle'
EVENT = HOME / 'latest.json'
FIELDS = {'skill': 'skill_id', 'switch': 'to_pet_id', 'item': 'item_id',
          'pass': None, 'ban': 'catch_time', 'lineup': 'catch_time', 'starter': 'catch_time'}


def positive(value):
    return type(value) is int and value > 0


def verified_team(battle):
    player = battle['_live']['current']['player']
    roster = [p['pet_id'] for p in battle.get('players', {}).get('player', {}).get('pets', [])]
    bench = player.get('bench_hp', [])
    if (len(roster) != 6 or len(set(roster)) != 6 or not all(map(positive, roster))
            or roster != [p['pet_id'] for p in bench] or player['pet_id'] not in roster
            # The recorder clears max_hp on defeated reserves (0/0).
            or any(type(p.get('max_hp')) is not int or type(p.get('hp')) is not int
                   or not 0 <= p['hp'] <= p['max_hp']
                   or (p['max_hp'] == 0 and p['pet_id'] == player['pet_id']) for p in bench)
            or bench[roster.index(player['pet_id'])]['hp'] != player.get('hp')):
        return []
    return roster


def usable_gap(live, team, turn, kind):
    # A historical transport gap may remain flagged on later full decisions.
    # Never accept missing current fields, inferred moves, or incomplete rosters.
    if (live.get('missing') != ['网络数据缺了一段'] or not team
            or kind not in ('skill', 'switch', 'item') or live.get('round') != turn
            or live.get('trigger') not in ('battle_begin', 'turn_end', 'decision', 'switch')):
        return False
    for side in ('player', 'enemy'):
        pet = live['current'][side]
        if (not positive(pet.get('pet_id')) or not positive(pet.get('max_hp'))
                or type(pet.get('hp')) is not int or not 0 <= pet['hp'] <= pet['max_hp']
                or pet.get('stages') is None or pet.get('statuses') is None):
            return False
    return True


def decision(msg, result):
    if result.get('type') != 'advice' or msg.get('source') == 'screen':
        return None
    phase, turn, bid = result['phase'], result['turn'], result['battle_id']
    if not positive(bid) or not positive(turn) or not result.get('top'):
        return None
    best = result['top'][0]
    kind = best['action_type']
    field = FIELDS[kind]
    target = best[field] if field else None
    if field and not positive(target):
        return None

    def unique(options):
        return sum(a.get('action_type') == kind and
                   (not field or a.get(field) == target) for a in options) == 1

    if not unique(result['legal']):
        return None
    keys = []
    gap = False
    batch = []
    if phase in ('ban', 'starter', 'lineup'):
        bp = msg['bp']
        if (msg['type'] != 'bp_snapshot' or bp['session_id'] != bid or bp.get('partial')
                or bp['phase'] != phase or kind != phase):
            return None
        rows = [p for p in result['grid'] if p['catch_time'] == target and not p['banned']]
        if len(rows) != 1 or rows[0]['pet_id'] != best['pet_id']:
            return None
        slot = rows[0]['slot']
        if type(slot) is not int or slot < 0:
            return None
        keys.append(f'{phase}:{slot}')
        # The client submits the whole group, not a snapshot per mouse click.
        if phase in ('ban', 'lineup'):
            if phase == 'ban':
                chosen = set(bp.get('my_bans', []))
                options, count = result['top'], 3 - len(chosen)
            else:
                chosen = {bp.get('my_starter'), *bp.get('my_lineup', [])}
                options, count = result.get('selection', []), 6 - len(chosen)
            remaining = [p for p in options if p['catch_time'] not in chosen][:count]
            if count > 1 and len(remaining) == count:
                for option in remaining:
                    matches = [p for p in result['grid'] if not p['banned']
                               and p['catch_time'] == option['catch_time'] and p['pet_id'] == option['pet_id']]
                    if (len(matches) != 1 or not any(a['action_type'] == phase and
                            a['catch_time'] == option['catch_time'] for a in result['legal'])):
                        return None
                    batch.append(f"{phase}:{matches[0]['slot']}")
                if batch[0] != keys[0] or len(set(batch)) != count:
                    return None
    elif phase in ('fight', 'replace'):
        battle = msg['battle']
        live = battle['_live']
        if (msg['type'] != 'battle_snapshot' or battle['battle_id'] != bid
                or battle.get('partial') or live.get('round', turn) != turn
                or not unique(live['legal_actions']) or kind not in ('skill', 'switch', 'pass', 'item')
                or (phase == 'replace' and kind != 'switch')):
            return None
        player = live['current']['player']
        team = verified_team(battle)
        gap = bool(live.get('partial') or live.get('missing'))
        if gap and not usable_gap(live, team, turn, kind):
            return None
        if kind == 'skill':
            skills = [s['id'] for s in player['skills']]
            if skills.count(target) != 1 or not positive(player['pet_id']):
                return None
            if gap and (not player['hp'] or not positive(player['skills'][skills.index(target)].get('pp'))):
                return None
            keys = [f"skill:{player['pet_id']}:{target}", f"slot:{skills.index(target) + 1}"]
        elif kind == 'switch':
            if target == player['pet_id']:
                return None
            keys = [f"{'replace' if phase == 'replace' else 'switch'}:{target}"]
            if team:
                if target not in team or not player['bench_hp'][team.index(target)]['hp']:
                    return None
                keys.append(f'{phase}-bench:{team.index(target) + 1}')
        elif kind == 'item':
            if player.get('hp') == 0 or best.get('remaining') == 0:
                return None
            keys = [f'item:{target}']
        else:
            keys = ['pass']
    else:
        return None
    plan = dict(token=[bid, phase, turn], keys=keys, label=best.get('label', kind))
    if gap:
        plan['network_gap'] = True
    if phase in ('fight', 'replace'):
        plan['actor'] = player['pet_id']
    if batch:
        plan['batch'] = batch
    return plan


def event_for(received, msg, result):
    if result.get('type') == 'ready':
        return dict(at=received, worker=os.getpid(), plan=None, ready=True)
    plan = decision(msg, result)
    data = dict(at=received, worker=os.getpid(), plan=plan, end=result.get('type') == 'end'
                or msg.get('type') == 'source_lost')
    if result.get('phase') == 'fight' and result.get('top') and result['top'][0]['action_type'] in ('item', 'pass'):
        for candidate in result['top'][1:]:
            if candidate['action_type'] in ('skill', 'switch'):
                alternative = decision(msg, dict(result, top=[candidate]))
                if alternative:
                    data['alternative'] = alternative
                    break
        data['reason'] = '首选是道具或空过，预设未配置；无可执行备选时请手动操作'
    elif not plan and result:
        missing = msg.get('battle', {}).get('_live', {}).get('missing', [])
        data['reason'] = result.get('status') or ('未通过校验 ' + '、'.join(missing)).strip()
    return data


def publish(received, msg, result):
    # A single replaceable event, with no raw snapshot or history.
    try:
        if not (HOME / 'listening').is_file():
            return
        try:
            data = event_for(received, msg, result)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            data = dict(at=received, worker=os.getpid(), plan=None, end=False, reason='快照字段不完整')
        temp = HOME / f'{os.getpid()}.tmp'
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        temp.replace(EVENT)
    except (OSError, ValueError, TypeError, AttributeError):
        # Controller failures must not interrupt the original assistant.
        return
