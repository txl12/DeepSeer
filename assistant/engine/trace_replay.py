"""Export one local battle as a public-field-only decision trace."""
import argparse
from collections import defaultdict
import json
from pathlib import Path

from autobattle import FIELDS, decision_round, plan_for, positive, receipt


def records(path):
    with path.open(encoding='utf-8-sig') as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def only_switch(actions):
    return bool(actions) and all(positive(a.get('to_pet_id')) for a in actions)


def pet(p):
    hp, cap, number = p.get('hp'), p.get('max_hp'), p.get('pet_id')
    if not (positive(number) and positive(cap) and type(hp) is int and 0 <= hp <= cap):
        return dict(name='精灵未知', hp=0, max=0)
    return dict(name=f'精灵 #{number}', hp=hp, max=cap)


def action(best):
    kind = best.get('action_type')
    if kind == 'pass':
        return '空过'
    number = best.get(FIELDS.get(kind))
    names = {'skill': '技能', 'switch': '换精灵', 'item': '药品'}
    return f'{names[kind]} #{number}' if kind in names and positive(number) else '建议未知'


def choice_key(a):
    kind = a.get('action_type')
    return kind, a.get(FIELDS.get(kind)), a.get('remaining')


def verify(plan, subsequent):
    verdicts = {receipt(plan, msg) for msg in subsequent}
    verdicts.discard(None)
    # A missing receipt can be filled by a later corrected snapshot.
    evidence = {v for v in verdicts if '回执缺失' not in v}
    if len(evidence) > 1:
        return 'gap', '后续回执不一致，未核实'
    if not evidence:
        return ('gap', '该回合回执缺失') if verdicts else ('pending', '未收到操作回执')
    verdict = evidence.pop()
    if verdict in ('选择及执行一致', '补位已上场'):
        return 'ok', verdict
    if verdict == '执行一致（无选择回执）':
        return 'pending', '结算动作相符，未核实选择来源'
    return 'mismatch', verdict


def replay(folder):
    frames = [m for m in records(folder / 'snapshots.jsonl')
              if m.get('type') == 'battle_snapshot' and m.get('source') != 'screen']
    battles = {m['battle']['battle_id'] for m in frames}
    if len(battles) != 1 or not positive(next(iter(battles))):
        raise ValueError
    choices = defaultdict(list)
    for row in records(folder / 'advice.jsonl'):
        a = json.loads(row['line'])
        if a.get('type') != 'advice' or a.get('phase') not in ('fight', 'replace'):
            continue
        dense = a.get('record_turn', a['turn'])
        # The desktop protocol flattens forced replacements into fight.
        phase = 'replace' if only_switch(a.get('legal')) else a['phase']
        choices[a['battle_id'], dense, phase].append(dict(a, phase=phase))

    groups = defaultdict(dict)
    for i, msg in enumerate(frames):
        b = msg['battle']
        live = b.get('_live', {})
        dense = live.get('round')
        if (b.get('result') or not positive(dense) or dense != len(b['turns']) + 1
                or live.get('trigger') not in ('battle_begin', 'turn_end', 'decision', 'switch')):
            continue
        current = live['current']
        forced = current.get('player', {}).get('hp') == 0 or only_switch(live.get('legal_actions'))
        phase = 'replace' if forced else 'fight'
        turn = decision_round(b['turns'], dense)
        key = b['battle_id'], dense, phase
        # Collapse identical decision frames, ignoring capture timestamps.
        identity = json.dumps([b.get('rule_mode'), b.get('partial'), b.get('players'), live],
                              sort_keys=True)
        groups[key].setdefault(turn, {}).setdefault(identity, i)

    rows = []
    for key, by_round in groups.items():
        for turn, ids in by_round.items():
            phase = key[2]
            candidates = {}
            for a in choices[key]:
                if ('record_turn' in a and a['turn'] != turn) or (
                        'record_turn' not in a and len(by_round) != 1):
                    continue
                best = (a.get('top') or [{}])[0]
                # Ignore repeated model scores, never merge different first choices.
                legal = sorted(json.dumps(choice_key(x)) for x in a.get('legal') or [])
                signature = json.dumps([choice_key(best), legal])
                candidates.setdefault(signature, a)
            states = [frames[i]['battle']['_live']['current'] for i in ids.values()]
            sides = {}
            for side in ('player', 'enemy'):
                pets = [pet(s.get(side, {})) for s in states]
                sides[side] = pets[0] if all(p == pets[0] for p in pets) else pet({})
            entry = dict(turn=turn, phase=phase, action='未配对', status='gap',
                         detail='同一决策有多种快照或建议' if candidates else '缺少唯一对应建议', **sides)
            if len(ids) == len(candidates) == 1:
                i, a = next(iter(ids.values())), next(iter(candidates.values()))
                best = (a.get('top') or [{}])[0]
                entry['action'] = action(best)
                reasons = []
                plan = plan_for(frames[i], a, reasons=reasons)
                if plan:
                    entry['status'], entry['detail'] = verify(plan, frames[i+1:])
                else:
                    reason = '模型建议空过' if best.get('action_type') == 'pass' else '动作或快照未通过校验'
                    entry.update(status='skip', detail=next(iter(reasons), reason))
            rows.append(entry)
    return sorted(rows, key=lambda r: (r['turn'], r['phase'] != 'replace'))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('folder', type=Path)
    cli.add_argument('-o', type=Path, required=True)
    args = cli.parse_args()
    try:
        rows = replay(args.folder)
        if not rows:
            raise ValueError
        with args.o.open('x', encoding='utf-8') as out:
            json.dump(rows, out, ensure_ascii=False, separators=(',', ':'))
            out.write('\n')
    except FileExistsError:
        raise SystemExit('输出文件已存在，未覆盖') from None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError):
        raise SystemExit('无法导出，请检查单局日志格式和输出位置') from None


if __name__ == '__main__':
    main()
