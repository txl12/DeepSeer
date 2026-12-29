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
    elif phase in ('fight', 'replace'):
        battle = msg['battle']
        live = battle['_live']
        if (msg['type'] != 'battle_snapshot' or battle['battle_id'] != bid
                or battle.get('partial') or live.get('partial') or live.get('round', turn) != turn
                or not unique(live['legal_actions']) or kind not in ('skill', 'switch', 'pass', 'item')
                or (phase == 'replace' and kind != 'switch')):
            return None
        player = live['current']['player']
        if kind == 'skill':
            skills = [s['id'] for s in player['skills']]
            if skills.count(target) != 1 or not positive(player['pet_id']):
                return None
            keys = [f"skill:{player['pet_id']}:{target}", f"slot:{skills.index(target) + 1}"]
        elif kind == 'switch':
            if target == player['pet_id']:
                return None
            keys = [f"{'replace' if phase == 'replace' else 'switch'}:{target}"]
        else:
            keys = [f'item:{target}' if field else 'pass']
    else:
        return None
    return dict(token=[bid, phase, turn], keys=keys, label=best.get('label', kind))


def publish(received, msg, result):
    # A single replaceable event, with no raw snapshot or history.
    try:
        if not (HOME / 'listening').is_file():
            return
        try:
            plan = decision(msg, result)
        except (KeyError, TypeError, ValueError, IndexError, AttributeError):
            plan = None
        data = dict(at=received, worker=os.getpid(), plan=plan, end=result.get('type') == 'end'
                    or msg.get('type') == 'source_lost')
        temp = HOME / f'{os.getpid()}.tmp'
        temp.write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')
        temp.replace(EVENT)
    except (OSError, ValueError, TypeError, AttributeError):
        # Controller failures must not interrupt the original assistant.
        return
