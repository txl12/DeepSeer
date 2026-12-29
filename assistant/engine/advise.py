import argparse
import json
import sys
from pathlib import Path
from time import perf_counter
from autobattle import clock_correction, completed_rounds, display_round, settlement_round
from signs85 import NAMES, STAR_STATUS, phase_signs
import buffs85
import hud110
from life119 import Lives
from journal import compare, finish, report, append, STATS

class Gap(ValueError):
    pass

def actions(raw):
    result = []
    for a in raw if isinstance(raw, list) else []:
        try:
            result.append(action(a))
        except (KeyError, TypeError, ValueError):
            continue
    return result

def switchable(legal, history):
    if history and (not all((((history[-1].get('state') or {}).get(s) or {}).get('hp') for s in SIDES))):
        return None
    go = [a['to_pet_id'] for a in legal if 'to_pet_id' in a]
    if not go or not any((a['action_type'] == 'pass' for a in legal)):
        return None
    return go

def safe_state(raw, notes, scope):
    state = {}
    for side, name in zip(SIDES, ('我方', '对方')):
        p = raw.get(side) if isinstance(raw, dict) else None
        if not isinstance(p, dict):
            raise Gap('缺' + scope + name + '状态')
        for key, label in (('pet_id', '出战编号'), ('hp', '体力')):
            if type(p.get(key)) is not int or p[key] < (key == 'pet_id'):
                raise Gap('缺' + scope + name + label)
        out = state[side] = {'pet_id': number(p['pet_id']), 'hp': p['hp']}
        raw_buffs = p.get('buffs')
        if isinstance(raw_buffs, list) and all((isinstance(b, dict) and all((type(b.get(k)) is int and b[k] >= 0 for k in ('id', 'sp_type', 'source_type', 'source_id', 'num', 'extra'))) and isinstance(b.get('data'), list) and all((type(v) is int for v in b['data'])) for b in raw_buffs)):
            out['visible_buff_ids'] = [b['id'] for b in raw_buffs]
        if type(p.get('max_hp')) is int and 0 < p['max_hp'] < 100000 and (p['max_hp'] >= p['hp']):
            out['max_hp'] = p['max_hp']
        else:
            notes.append(name + '体力上限未知')
        for key in ('shield', 'const_shield'):
            if type(p.get(key)) is int and 0 <= p[key] < 100000:
                out[key] = p[key]
        res = p.get('damage_resist')
        if isinstance(res, list) and len(res) == 3 and all((type(v) is int and 0 <= v <= 35 for v in res)):
            out['damage_resist'] = res
        else:
            notes.append(name + '伤害抗性未知')
        if side == 'enemy' and isinstance(p.get('shown_pp'), list):
            out['shown_pp'] = [dict(id=h['id'], pp=h['pp']) for h in p['shown_pp'] if isinstance(h, dict) and type(h.get('id')) is int and (h['id'] > 0) and (type(h.get('pp')) is int) and (0 <= h['pp'] <= 255)]
        stages = p.get('stages')
        if isinstance(stages, dict):
            out['stages'] = {k: stages[k] for k in STATS if type(stages.get(k)) is int and -6 <= stages[k] <= 6}
        if len(out.get('stages', {})) < len(STATS):
            notes.append(name + '能力不全')
        for field, keys, label in [('statuses', ('id', 'turns'), '异常'), ('signs', ('id', 'lv'), '印记'), ('skills', ('id', 'pp'), '配招'), ('bench_hp', ('pet_id', 'hp', 'max_hp'), '后备体力')]:
            if side == 'enemy' and field in ('skills', 'bench_hp'):
                continue
            if not isinstance(p.get(field), list):
                notes.append(name + label + '不全')
                continue
            valid = []
            for item in p[field]:
                if not isinstance(item, dict) or any((type(item.get(k)) is not int or not 0 <= item[k] <= 2 ** 31 - 1 for k in keys)):
                    notes.append(name + label + '不全')
                    continue
                v = {k: item[k] for k in keys}
                if field == 'signs':
                    v['engine_mark'] = item.get('engine_mark') is True
                    for k in ('turns', 'sp'):
                        if type(item.get(k)) is int and -2 ** 31 <= item[k] < 2 ** 31:
                            v[k] = item[k]
                if field == 'statuses' and (v['id'] >= 45 or not 0 < v['turns'] < 10000):
                    notes.append(f"{name}异常 #{v['id']} 没有认出")
                    continue
                if field == 'bench_hp' and (not v['hp'] <= v['max_hp'] < 100000):
                    continue
                if field == 'bench_hp' and v['max_hp'] == 0:
                    del v['max_hp']
                valid.append(v)
            if field == 'skills' and len(valid) != len(p[field]):
                notes.append('配招缺格，保留已知槽位')
                continue
            out[field] = valid[:5] if field == 'skills' else valid
        if 'signs' in out:
            out['signs'].extend(phase_signs(p))
    return state

def round_drains(current, state, notes):
    rest = dict(current)
    for side, label in zip(SIDES, ('我方', '对方')):
        raw = current[side].get('buffs')
        if not isinstance(raw, list) or not all((isinstance(b, dict) for b in raw)):
            continue
        found = [b for b in raw if b.get('id') == 289]
        if len(found) != 1:
            continue
        b = found[0]
        if (b.get('sp_type'), b.get('source_type'), b.get('source_id')) != (1, 1, 1):
            continue
        data = b.get('data')
        if not (isinstance(data, list) and len(data) == 3 and (data[0] == b.get('num')) and all((type(x) is int and 0 < x <= 1000 for x in data))):
            continue
        state[side]['round_drain'] = data
        rest[side] = dict(current[side], buffs=[x for x in raw if x is not b])
        notes.append(f'{label}效果 #289 吸取体力剩{data[0]}回合')
    return rest

def title(rt, a):
    if not a:
        return '动作未知'
    kind = a['action_type']
    if kind == 'skill':
        k = a['skill_id']
        return rt.moves.get(k, f'技能 #{k}')
    if kind == 'item':
        k = a['item_id']
        return rt.items.get(k, f'药 #{k}')
    if kind == 'switch':
        k = a['to_pet_id']
        return '换 ' + rt.names.get(k, f'#{k}')
    return '空过'

def describe(rt, state, acts):
    notes = []
    unknown = []
    unlearned = []
    for side, name in zip(SIDES, ('我方', '对方')):
        p = state[side]
        for v in p.get('signs', []):
            if v.get('engine_mark'):
                continue
            code = v['id']
            label = NAMES.get(code, '未知印记')
            extra = ''
            if code not in NAMES:
                unknown.append((side, code))
                extra = '，没有认出'
            elif code == 202 and 'public_drones' in p:
                extra = '，本体' if p['pet_id'] == 4258 else '，阵亡后继承'
            elif not rt.binding(v, p['pet_id']):
                extra = '，仅显示'
            elif code in (143, 149) and v.get('sp', 0) > 0:
                extra = f"，{v['sp']} 点"
            elif code == 94:
                status = STAR_STATUS.get(v['lv'])
                extra = f'，{status}转星赐' if status else '，状态值待核'
            notes.append(f"{name}印记 #{code} {label} ×{v['lv']}" + extra)
        for h in p.get('skills', []):
            k = h['id']
            if k not in rt.learned:
                label = rt.moves.get(k, f'技能 #{k}')
                unlearned.append(label)
                notes.append(f'{label} #{k} 没学过')
    for a in acts:
        if 'item_id' in a and a['item_id'] not in rt.battle_items:
            notes.append(f"药 #{a['item_id']} {title(rt, a)} 只记录")
    return (notes, unknown, unlearned)

def differences(diff):
    result = []
    for d in diff:
        if d['field'] != 'hp' or d['engine'] is None:
            continue
        name = '我方' if d['side'] == 'player' else '对方'
        if d['engine'] > 0 and d['observed'] == 0:
            result.append(name + '提前倒下')
        if d['engine'] == 0 and d['observed'] > 0:
            result.append(name + '仍存活')
    return result

def public_falls(history, current):
    out = set()

    def see(p):
        pid = p.get('pet_id')
        if not pid:
            return
        if p.get('hp') == 0:
            out.add(pid)
        elif (p.get('hp') or 0) > 0:
            out.discard(pid)
    for rec in history:
        p = (rec.get('state') or {}).get('enemy') or {}
        for q in p.get('bench_hp') or []:
            see(q)
        see(p)
    for q in current.get('bench_hp') or []:
        if q.get('hp', 0) > 0:
            see(q)
    if current.get('hp', 0) > 0:
        see(current)
    return out

class Reserve151:

    def __init__(self, rt):
        from concurrent.futures import ThreadPoolExecutor
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='hud-history')
        self.blank = self.pool.submit(rt.spare)

    def close(self):
        self.pool.shutdown(wait=True)
        if not self.blank.exception():
            rt = self.blank.result()
            rt.arena.lib.release_view151(rt.view151)
            rt.arena.close()

class Projection151:

    def __init__(self, owner):
        self.reserve = owner.rt.reserve151
        self.cancelled = False
        self.active = False
        self.barrier = None
        self.tail = self.reserve.pool.submit(self.begin, owner.bid, owner.root)

    def begin(self, bid, root):
        if self.cancelled:
            return
        self.session = Session(self.reserve.blank.result(), root)
        self.session.bid = bid

    def step(self, msg, board, barrier, advance, first_unknown=False):
        if self.cancelled:
            return
        s = self.session
        s.board = board
        if first_unknown:
            s.started = False
        if barrier == 'waiting':
            s.locked = s.latest
        elif barrier == 'source_lost':
            s.locked = s.latest = None
        s.advance_only = advance
        return s.process(msg)

    def next_score(self, msg, board, unknown):
        barrier, self.barrier = (self.barrier, None)
        first_unknown = unknown and (not self.active)
        if unknown:
            self.active = True
        if self.active and (not unknown) and self.tail.done() and (not self.tail.exception()):
            s = self.session
            b = msg['battle']
            if s.started and s.history == b['turns'][:len(s.history)] and (len(b['turns']) - len(s.history) <= 1) and (s.rt.equipment(b['players']) == s.rt.gear):
                return self.step(msg, board, barrier, False)
        self.tail = self.reserve.pool.submit(self.step, msg, board, barrier, True, first_unknown)
        return None

class Session:

    def __init__(self, rt, root):
        self.close_projection()
        self.rt = rt
        self.root = root
        self.projection = None
        self.advance_only = False
        self.pending_gap = False
        self.known_only = getattr(rt, 'known_only', False)
        self.previous_title = getattr(self, 'current_title', None)
        self.current_title = None
        self.bid = None
        self.debug = getattr(self, 'debug', False)
        self.board = None
        self.candidates = None
        self.opponent_size = None
        self.revealed = set()
        self.receipts = 0
        self.missed = None
        self.locked = None
        self.latest = None
        self.visible_hp = {}
        self.loss = None
        self.buffer = []
        self.points = {}
        self.first_record = False
        self.reported_traits = set()
        self.warned_own = False
        self.history = []
        self.pending = []
        self.started = False
        self.closed = False
        self.replaying = False
        self.recent = []
        self.changed = 0

    def close_projection(self):
        if getattr(self, 'projection', None):
            self.projection.cancelled = True
            self.projection = None

    def prepare_projection(self, ids):
        if self.known_only or self.projection or (not any((i and i not in self.rt.index for i in ids))):
            return
        if not hasattr(self.rt, 'reserve151'):
            self.rt.reserve151 = Reserve151(self.rt)
        self.projection = Projection151(self)

    def write(self, kind, turn, **kwargs):
        if self.known_only or self.replaying:
            return
        if self.first_record:
            kwargs['version'] = self.rt.version
            self.first_record = False
        self.buffer.append(dict(kind=kind, turn=turn, **kwargs))

    def resume_curve(self):
        path = self.root / str(self.bid) / 'advisor.jsonl'
        self.first_record = not path.exists() or not path.stat().st_size
        if self.first_record:
            return
        with path.open(encoding='utf-8') as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(r, dict) or r.get('battle_id') != self.bid or r.get('kind') != 'advice':
                    continue
                board = r.get('draft_board')
                if isinstance(board, list) and len(board) == 19 and (board[0] == 1) and all((type(x) is int and 0 <= x <= 2 ** 31 - 1 for x in board)):
                    self.board = board
                if r.get('phase') in ('fight', 'replace') and type(r.get('turn')) is int and isinstance(r.get('win_prob'), (float, int)) and (0 <= r['win_prob'] <= 1):
                    self.points[r['turn']] = r['win_prob']

    def curve(self, history):
        falls = {r['turn'] + 1: [s for s in SIDES if r.get('state', {}).get(s, {}).get('hp') == 0] for r in history}
        return [dict(turn=t, win_prob=p, down=falls.get(t, [])) for t, p in sorted(self.points.items())]

    def flush(self):
        if self.buffer:
            append(self.root, self.bid, self.buffer)
            self.buffer.clear()

    def stop(self, reason, t):
        if self.bid is not None:
            self.write('stop', t, reason=reason)
        return dict(type='stop', status=reason, curve=self.curve(self.history))

    def restore_xin(self, side, swap):
        if swap.get('to_pet_id') != 3788 or 'arrival' in swap:
            return swap
        for rec in reversed(self.history):
            pet = rec.get('state', {}).get(side, {})
            if not isinstance(pet, dict) or pet.get('pet_id') != 3788:
                continue
            if not any((isinstance(a, dict) and a.get('side') == side and (a.get('skill_id') == 26543) and (not a.get('not_executed')) for a in rec.get('actions', []))):
                continue
            buffs = pet.get('buffs')
            if not isinstance(buffs, list):
                continue
            icons = [b for b in buffs if isinstance(b, dict) and b.get('id') == 671]
            if len(icons) == 1 and icons[0] == dict(id=671, sp_type=2, source_type=1, source_id=1, num=1, extra=0, data=[1]):
                return dict(swap, xin_spent=True)
        return swap

    def replace(self, swaps, t):
        for raw in swaps or []:
            side = raw['side']
            if side not in SIDES:
                continue
            v = dict(side=side, action_type='switch', to_pet_id=number(raw['to_pet_id']))
            if v in self.pending:
                continue
            if side in self.pre['replace'] and self.pre[side]['pet_id'] != v['to_pet_id']:
                entry = dict(v)
                if 'arrival' in raw:
                    entry['arrival'] = raw['arrival']
                self.pre = self.rt.play({side: self.restore_xin(side, entry)})
                if side == 'player':
                    self.entry_pp(raw.get('arrival'), t)
            self.pending.append(v)
            self.write('replacement', t, swap=v)

    def entry_pp(self, arrival, t):
        seen = arrival.get('skills') if isinstance(arrival, dict) else None
        if not seen:
            return
        me = self.pre['player']
        if me['pet_id'] != arrival.get('pet_id') or [h['id'] for h in me['skills']] != [h['id'] for h in seen]:
            self.write('entry_pp_gap', t, pet_id=me['pet_id'], seen=seen)
            return
        self.learn_loss(me, arrival)
        if any((a['pp'] != b['pp'] for a, b in zip(me['skills'], seen))):
            self.pre = self.rt.sync({'player': dict(pet_id=me['pet_id'], hp=me['hp'], skills=seen)})

    def killed(self):
        last = self.history[-1] if self.history else {}
        return last.get('state', {}).get('player', {}).get('hp') == 0 and any((isinstance(a, dict) and a.get('side') == 'enemy' and ('skill_id' in a) and (not a.get('not_executed')) for a in last.get('actions', [])))

    def learn_loss(self, model, seen):
        if self.loss or not self.candidates or (not self.killed()):
            return
        hosts = [p for p in self.candidates['other'] if p in self.rt.entry_loss]
        if not hosts or not model or model['pet_id'] != seen['pet_id'] or ('skills' not in seen):
            return
        had = {h['id']: h['pp'] for h in model['skills']}
        now = {h['id']: h['pp'] for h in seen['skills']}
        if had.keys() != now.keys():
            return
        row = self.rt.entry_loss[hosts[0]]
        gone = [i for i in had if had[i] > 0 and (not now[i])]
        if gone and len(gone) == min(row[3], sum((v > 0 for v in had.values()))) and all((had[i] == now[i] for i in had if i not in gone)):
            self.loss = (hosts[0], row)
            self.rt.call(entry_loss=row)
            self.write('entry_loss', len(self.history) + 1, pet_id=hosts[0], lost=gone)

    def barren(self, legal, state, history):
        rows = {r['pet_id']: r for r in self.pre['player']['bench_pp']}
        incoming = 'enemy' in self.pre['replace']
        due = self.loss if 'player' in self.pre['replace'] and self.killed() else None
        out = {}
        for o in legal:
            r = rows.get(o.get('to_pet_id'))
            if not r:
                continue
            left = sum((v > 0 for v in r['pp']))
            fallen = r['lost'] and r['pp'][4] <= 0 and (not incoming)
            if left > (due[1][3] if due else 0) and (not fallen):
                continue
            steps = []
            if incoming:
                foe = next((p for p in self.reserves(history, state) if p), None)
                if not foe:
                    continue
                steps.append(dict(enemy=dict(action_type='switch', to_pet_id=foe)))
            steps.append({'player': o} if 'player' in self.pre['replace'] else dict(player=o, enemy=dict(action_type='pass')))
            try:
                p = hud110.branch(self.rt, steps, **dict(entry_loss=due[1], entry_due=True) if due else {})['player']
            except (OSError, ValueError) as e:
                self.write('barren_error', len(history) + 1, swap=o, reason=type(e).__name__)
                continue
            if p['pet_id'] != o['to_pet_id'] or not p['hp']:
                continue
            if p.get('duel_locked') and (not incoming):
                out[o['to_pet_id']] = '落败状态，' + ('第五招没 PP' if p['duel_locked'] == 'empty' else '没有第五招') + '，上场放不出招'
            elif not p['can_use']:
                out[o['to_pet_id']] = ('PP 用完' if not left else hud110.loss_text(due[1])) + '，上场放不出招'
        return out

    def reserves(self, history, state):
        seen = dict.fromkeys(self.rt.known_foe, 1.0)
        seen.pop(state['enemy']['pet_id'], None)
        extinct = public_falls(history, state['enemy'])
        for pid in extinct:
            seen.pop(pid, None)
        if self.board:
            unseen = [p for p in self.board[7:] if p and p not in self.board[4:7] and (p not in self.rt.known_foe)]
            left = 6 - len(self.rt.known_foe)
            if left > 0:
                seen.update(((p, min(1.0, left / len(unseen))) for p in unseen))
        elif self.candidates and self.candidates.get('opponent_only'):
            known = self.revealed.union(self.rt.known_foe)
            unseen = [p for p in self.candidates['other'] if p not in known and p not in extinct]
            left = self.opponent_size - len(known) if self.opponent_size else None
            if left and left > 0 and unseen:
                seen.update(((p, min(1.0, left / len(unseen))) for p in unseen))
        if getattr(self.rt, 'known_only', False):
            return {p: w for p, w in seen.items() if p in self.rt.index}
        if not self.candidates:
            self.write('missing_candidates', len(history) + 1, reason='未收到双方完整候选，按已露面和已知后备估计')
        if not seen:
            reserves = self.revealed - extinct
            active = state['enemy']['pet_id']
            seen.update(((p, 1.0) for p in sorted(reserves) if p != active))
            if not seen and self.candidates and (len(self.rt.known_foe) < 6):
                seen.update(((p, 1.0) for p in self.candidates['other'] if p not in extinct and p != active and (p not in self.rt.known_foe)))
        return seen

    def settle(self, rec):
        rt = self.rt
        t = rec['turn']
        settled = settlement_round(rec, t, completed_rounds(self.history))
        notes = []
        truth = safe_state(rec.get('state'), notes, '结算')
        self.replace(rec.get('replacements'), t)
        self.pending = []
        acts = {}
        for side in SIDES:
            found = actions([v for v in rec.get('actions', []) if isinstance(v, dict) and v.get('side') == side])
            if len(found) == 1:
                acts[side] = found[0]
                raw = next((v for v in rec['actions'] if isinstance(v, dict) and v.get('side') == side))
                if 'to_pet_id' in found[0]:
                    if 'arrival' in raw:
                        found[0]['arrival'] = raw['arrival']
                    elif found[0]['to_pet_id'] == truth[side]['pet_id'] and 'damage_resist' in truth[side]:
                        found[0]['entry_resist'] = truth[side]['damage_resist']
                if 'skill_id' in found[0] and type(raw.get('original_skill_id')) is int:
                    found[0]['original_skill_id'] = raw['original_skill_id']
        revived = {}
        for swap in rec.get('replacements', []):
            side = swap.get('side')
            entry = swap.get('arrival') or {}
            if side in self.pre['replace'] and 'skill_id' in acts.get(side, {}) and (entry.get('pet_id') == self.pre[side]['pet_id'] == 3577) and (entry.get('hp') == self.pre[side]['hp'] == 0):
                revived[side] = dict(pet_id=entry['pet_id'], hp=1)
        if revived:
            self.pre = rt.sync(revived, round_no=settled - 1)
            notes.append('补位后已实际出招，按圣光祝福保留 1 点体力')
        elif clock_correction(self.pre, settled - 1, t - 1) is not None:
            # Advance the clock before replaying this known action. Do not
            # synthesize the missing moves or reset a pending KO replacement.
            self.pre = rt.sync({}, round_no=settled - 1)
            notes.append('结算跳号，已按服务器回合校时')
        click = actions([rec.get('clicked')])
        clicked = click[0] if click else None
        causes = []
        for side, who in zip(SIDES, ('我方', '对方')):
            causes.append(who + '魂印 ' + str(self.pre[side]['soul']))
            a = acts.get(side, {})
            if 'skill_id' in a:
                h = a['skill_id']
                causes.append(f"{who}技能 {h} 词条 {rt.effects.get(h, '未知')}")
                if h not in rt.learned:
                    notes.append(f'{who}{title(rt, a)} #{h} 没学过')
            elif 'item_id' in a:
                causes.append(f"{who}药剂 {a['item_id']}")
        extra, _, _ = describe(rt, truth, list(acts.values()) + click)
        notes.extend(extra)
        try:
            if len(acts) != 2:
                raise ValueError('双方动作不全')
            replay = acts
            if self.pre['player']['soul'] == 2577 and clicked and ('skill_id' in clicked) and (acts['player']['action_type'] == 'pass') and self.history:
                prev = self.history[-1]['state']['player']
                raw = next((a for a in rec['actions'] if isinstance(a, dict) and a.get('side') == 'player'))
                effects = prev.get('buffs')
                if raw.get('not_executed') is True and prev.get('pet_id') == self.pre['player']['pet_id'] and (clicked in actions(rec.get('legal_actions'))) and isinstance(effects, list) and any((isinstance(e, dict) and (e.get('id'), e.get('sp_type'), e.get('source_type'), e.get('source_id')) == (774, 1001, 1, 2) and (type(e.get('num')) is int) and (e['num'] > 0) for e in effects)):
                    replay = dict(acts, player=clicked)
            foe = truth['enemy']
            if foe['pet_id'] == 4853 and self.pre['enemy']['pet_id'] != foe['pet_id'] and (self.pre['enemy']['hp'] > 0) and ('skill_id' in acts['enemy']) and (not any((v.get('side') == 'enemy' for v in rec.get('replacements', [])))):
                swap = dict(action_type='switch', to_pet_id=foe['pet_id'], entry_skill=acts['enemy']['skill_id'])
                if 'damage_resist' in foe:
                    swap['entry_resist'] = foe['damage_resist']
                replay = dict(replay, enemy=swap)
            speeds = rt.match123.speeds(self.pre['enemy']['pet_id'])
            pred = rt.play({side: self.restore_xin(side, a) for side, a in replay.items()}, speeds, switchable(actions(rec.get('legal_actions')), self.history))
            if any((v.get('side') == 'player' for v in rec.get('replacements', []))):
                self.learn_loss(pred['player'], truth['player'])
        except ValueError:
            pred = {s: {} for s in SIDES}
            notes.append('动作不全或模拟未能结算，按实况继续')
        for s in SIDES:
            if pred[s] and self.pre[s]['pet_id'] != pred[s]['pet_id']:
                who = '我方' if s == 'player' else '对方'
                causes.append(f"{who}入场魂印 {pred[s]['soul']}")
        self.lives.settle(rec, self.pre, truth, notes)
        self.missed = (t, hud110.miss(pred, truth))
        diff = compare(pred, truth, causes)
        notes.extend(differences(diff))
        self.recent = list(dict.fromkeys(notes))
        self.changed = len(diff)
        labels = ' / '.join((title(rt, acts.get(s)) for s in SIDES))
        lost = any((p['hp'] > 0 and p['pet_id'] == truth['player']['pet_id'] and (truth['player']['hp'] == 0) for p in self.pre['player']['bench_hp']))
        observations = rt.match123.update(rec, self.pre) if rt.match123.use_damage else []
        if 'speed_comparisons' in pred:
            note = rt.match123.observe_order(rec, self.pre, pred['speed_comparisons'])
            if note:
                observations.append(note)
        self.write('settle', t, panel123=rt.match123.describe(truth), observations=observations, actions=acts, labels=labels, clicked=clicked, clicked_label=title(rt, clicked) if clicked else None, notes=self.recent, lost=lost, diff=diff, events=pred.get('events', []), observed=truth, predicted={s: {k: pred[s][k] for k in truth[s] if k in pred[s]} for s in SIDES})
        self.pre = rt.sync(truth, round_no=settled if not pred['player'] else None)
        self.history.append(rec)

    def reset(self, b):
        self.history = []
        self.pending = []
        self.lives = Lives(b)
        self.pre = self.rt.open(b)
        if self.loss:
            self.rt.call(entry_loss=self.loss[1])
        self.started = True

    def entry_hp(self, live, history):
        current = dict(live['current'])
        guesses = {}
        if history[:len(self.history)] != self.history:
            self.visible_hp.clear()
        for rec in history[len(self.history):]:
            for side, p in rec.get('state', {}).items():
                if p.get('hp', 0) > 0:
                    self.visible_hp[side, p['pet_id']] = p['hp']
        entering = {(a['side'], a['to_pet_id']) for a in live.get('pending_switches') or []}
        if len(history) == len(self.history):
            entering.update(((a['side'], a['to_pet_id']) for a in self.pending))
        for side, p in current.items():
            key = (side, p['pet_id'])
            if p['hp'] > 0:
                self.visible_hp[key] = p['hp']
                continue
            prior = history[-1]['state'].get(side, {}) if history else {}
            changed = prior.get('hp') == 0 and prior.get('pet_id') != p['pet_id']
            if live.get('trigger') != 'switch' or 'statuses' in p or (not (key in entering or changed)):
                continue
            last = self.visible_hp.get(key)
            maximum = p.get('max_hp')
            if not maximum and self.started and (self.pre[side]['pet_id'] == p['pet_id']):
                maximum = self.pre[side]['max_hp']
            hp = min(last, maximum) if last and maximum else last or maximum
            if not hp:
                continue
            guesses[side] = f'先按上次的 {hp} 点算' if last else '先按满血算'
            current[side] = dict(p, hp=hp)
            if 'bench_hp' in p:
                current[side]['bench_hp'] = [dict(v, hp=hp) if v.get('pet_id') == p['pet_id'] else v for v in p['bench_hp']]
        return (dict(live, current=current), guesses)

    def handle(self, msg):
        start = perf_counter()
        kind = msg.get('type')
        if kind == 'waiting':
            if self.projection:
                self.projection.barrier = 'waiting'
            self.locked = self.latest
            return dict(type='stop', status='等待对方选人' if msg.get('cmd') == 45144 else '等待结算')
        if kind == 'source_lost':
            if self.projection:
                self.projection.barrier = 'source_lost'
            self.locked = self.latest = None
            if not self.known_only and self.bid and (not self.closed) and self.receipts:
                finish(self.root / str(self.bid))
            return self.stop('数据断了', len(self.history) + 1)
        if kind == 'bp_snapshot':
            b = msg['bp']
            bid = number(b['session_id'])
        else:
            require(kind == 'battle_snapshot', '未知快照')
            b = msg['battle']
            bid = number(b['battle_id'])
            if b.get('events') and 'enemy_pet' in b['events'][0]:
                import panel123
                shown = panel123.revealed(b)
                players = b['players']
                enemy = players['enemy']
                keep = ('pet_id', 'hp', 'max_hp', 'level', 'dv', 'ev', 'nature', 'panel_effects', 'soul_id', 'initial_max_hp')
                pets = [{k: z[k] for k in keep if k in z} for z in enemy['pets'] if z.get('pet_id') in shown]
                enemy = dict(enemy, pets=pets)
                enemy.pop('goggles', None)
                if 'cloth_ids' in enemy:
                    enemy['cloth_ids'] = [v for v in enemy['cloth_ids'] if str(v) not in self.rt.pool.cfg['goggles']]
                b = dict(b, players=dict(players, enemy=enemy))
                msg = dict(msg, battle=b)
        if bid != self.bid:
            self.__init__(self.rt, self.root)
            self.bid = bid
            self.resume_curve()
        rt = self.rt
        if kind == 'bp_snapshot':
            if b.get('my_bag') and b.get('opponent_pool') and (msg.get('source') != 'screen') and (not b.get('partial')):
                self.candidates = dict(own=[number(v['pet_id']) for v in b['my_bag']], other=[number(v['pet_id']) for v in b['opponent_pool'] if v['catch_time'] not in b.get('my_bans', [])])
                self.prepare_projection((v.get('pet_id') for v in b['my_bag'] + b['opponent_pool']))
                self.write('candidates', 0, **self.candidates)
            elif msg.get('source') != 'screen' and b.get('opponent_pool') and (not b.get('my_bag')) and (set(b.get('missing', [])) <= {'my_bag', 'rule_mode'}):
                pool = b['opponent_pool']
                slots = {number(v['catch_time']) for v in pool}
                if len(slots) == len(pool) and set(b.get('my_bans', [])) <= slots:
                    self.board = None
                    self.candidates = dict(opponent_only=True, other=[number(v['pet_id']) for v in pool if v['catch_time'] not in b.get('my_bans', [])])
                    self.write('candidates', 0, **self.candidates)
            require(not self.started and (not self.closed), '选人已结束')
            if not b.get('my_bag') and b.get('opponent_pool') and (msg.get('source') != 'screen'):
                return dict(type='stop', status='没读到你的 12 只，打完这局会自动恢复')
            if 'opponent_pool' not in b or 'my_bag' not in b:
                return dict(type='stop', status='正在读双方精灵')
            if msg.get('source') == 'screen' or b.get('partial'):
                raise Gap('选人通信不完整')
            if b['phase'] == 'ban' and len(b.get('my_bans', [])) >= 3:
                return dict(type='stop', status='等对手禁完')
            if b['phase'] == 'lineup' and len({b['my_starter'], *b.get('my_lineup', [])}) >= 6:
                return dict(type='stop', status='选好了，等开打')
            result, self.board, t = rt.bp(b, source=msg.get('source'))
            if self.board:
                result['draft_board'] = self.board
            phase = b['phase']
        else:
            live = b['_live']
            history = b['turns']
            if b.get('changed_own'):
                self.write('resistance_change', len(history) + 1, changes=b['changed_own'])
            sources_own = {p['pet_id']: p.get('source_own', '估') for p in b['players']['player']['pets']}
            estimates_own = [k for k, v in sources_own.items() if v == '估']
            current_enemy = live.get('current', {}).get('enemy', {})
            falls = public_falls(history, current_enemy)
            size = b['players']['enemy'].get('team_size')
            self.opponent_size = size
            exhausted = bool(size and len(falls) >= size and (current_enemy.get('hp') == 0))
            prior = None
            if not self.known_only and (not b.get('result')) and (not exhausted):
                pid = current_enemy.get('pet_id')
                roster = [p.get('pet_id') for side in SIDES for p in b['players'][side]['pets']]
                self.prepare_projection([pid, *roster])
                if self.projection:
                    try:
                        prior = self.projection.next_score(msg, self.board, pid not in rt.index)
                    except Exception as exc:
                        self.write('projection_error', len(history) + 1, reason=type(exc).__name__)
            self.revealed.update((p['pet_id'] for p in b['players']['enemy']['pets'] if p.get('pet_id')))
            for p in live.get('current', {}).get('enemy', {}).get('bench_hp', []):
                if p.get('hp', 0) > 0 and p.get('pet_id'):
                    self.revealed.add(p['pet_id'])
            for rec in history[self.receipts:]:
                actual = {a.get('side'): a for a in rec.get('actions', [])}
                labels = ' / '.join(('未出手' if actual.get(k, {}).get('not_executed') else title(rt, actual.get(k)) for k in SIDES))
                self.write('receipt', rec['turn'], resistance_estimates=estimates_own, labels=labels, observed={k: {'hp': p['hp']} for k, p in rec['state'].items() if 'hp' in p}, clicked_label=title(rt, rec['clicked']) if rec.get('clicked') else None, replaced='、'.join((hud110.SIDES[a['side']] + ' ' + title(rt, a) for a in rec.get('replacements', []))))
                supply, _ = buffs85.rescue(history[:self.receipts + 1], [])
                fields = ('pet_id', 'hp', 'max_hp', 'skills', 'shown_pp', 'statuses', 'stages', 'signs', 'buffs')
                self.write('public_turn', rec['turn'], server_round=rec.get('server_round'), actions=actions(rec.get('actions')), remaining=supply, state={side: {k: p[k] for k in fields if k in p} for side, p in rec['state'].items()})
                self.receipts += 1
            if 'current' in live:
                live, guesses = self.entry_hp(live, history)
                parsed = safe_state(live['current'], [], '当前')
                buffs85.read(round_drains(live['current'], parsed, []), parsed, [], rt, b)
                entries = hud110.inventory(rt, live['current'], parsed, history)
                self.write('scene', len(history) + 1, entries=entries)
                self.latest = (completed_rounds(history) + 1, not parsed['player']['hp'])
                if self.locked != self.latest:
                    self.locked = None
            winner = b.get('result', {}).get('winner') if b.get('result') else None
            if winner:
                require(winner in (*SIDES, 'draw'), '结算未知')
            if live.get('trigger') not in ('battle_start', 'battle_begin', 'turn_end', 'battle_end', 'switch', 'decision') or any(('state_source' in rec for rec in history)) or 'visible_actions' in live or (msg.get('source') == 'screen'):
                raise Gap('只接收通信快照')
            if not self.known_only:
                fresh = [x for x in rt.trait_notes(b) if x not in self.reported_traits]
                if fresh:
                    self.write('traits', len(history) + 1, notes=fresh)
                    self.reported_traits.update(fresh)
            unconfirmed = b.get('rule_mode') == 'six_unconfirmed' and b.get('fight_type') == 0 and (len(b['players']['player']['pets']) == size == 6)
            if b.get('rule_mode', 'sports') != 'sports' and (not unconfirmed):
                if winner:
                    return self.end(len(history), winner)
                return self.stop('非竞技对局', len(history) + 1)
            notes = []
            if not winner:
                state = safe_state(live.get('current'), notes, '当前')
                legal = actions(live.get('legal_actions'))
                if 'player' in guesses and all(('to_pet_id' in a for a in legal)):
                    legal.extend((dict(action_type='skill', skill_id=h['id']) for h in state['player'].get('skills', []) if h['pp'] and h['id']))
                    legal.append(dict(action_type='pass'))
                if not legal:
                    raise Gap('缺合法动作')
                if live.get('partial') or b.get('partial'):
                    notes.append('通信快照不完整')
            require(not self.closed, '对局已结束')
            self.recent = []
            self.changed = 0
            self.current_title = b['players']['player'].get('title_id')
            changed = self.started and rt.equipment(b['players']) != rt.gear
            conflict = history[:len(self.history)] != self.history
            if not self.started or conflict or changed:
                old = 0 if conflict else len(self.history)
                self.reset(b)
                if conflict:
                    notes.append('历史已校正')
                self.write('start', 1, own=rt.mine, lead=rt.known_foe[0], gear=rt.gear[2], skills=rt.skill_ids, baseline='我方物防按五维唯一解补全，无解或多解沿用原值。已露面对手按进场培养推算，缺字段按体力选模板。', panels=rt.panel_sources)
            else:
                old = len(self.history)
            changed_own = []
            for pet in b['players']['player']['pets']:
                k = pet['pet_id']
                if 'own_resistance' in pet and pet['own_resistance'] != rt.resist_own[k]:
                    changed_own.append([rt.mine.index(k), k, pet['own_resistance']])
            if changed_own:
                rt.call(arrival_own=changed_own)
                for _, k, row in changed_own:
                    rt.resist_own[k] = row
            rt.versions(b['players'])
            rt.match123.refresh(b)
            for rec in history[len(self.history):]:
                self.replaying = len(self.history) < old
                try:
                    self.settle(rec)
                except (ValueError, KeyError, TypeError, IndexError):
                    self.write('gap', len(self.history) + 1, reason='历史结算不全，按下一个可见局面恢复')
                    self.history.append(rec)
                    self.pending = []
                    notes.append('历史结算不全')
                finally:
                    self.replaying = False
            if winner:
                return self.end(len(history), winner)
            t = len(history) + 1
            completed = completed_rounds(history)
            limit = self.pre['max_rounds']
            if exhausted or 0 < limit <= completed:
                return self.stop('等待对局结算', t)
            if self.advance_only:
                self.pending_gap |= '历史结算不全' in notes
                return {}
            if self.known_only and current_enemy.get('pet_id') not in rt.index:
                return self.stop('等待已学对手', t)
            if live.get('trigger') == 'switch' and self.locked == self.latest and (self.locked is not None):
                return self.stop('等待结算', t)
            switched = live.get('pending_switches') or [dict(side=s, to_pet_id=state[s]['pet_id']) for s in self.pre['replace'] if state[s]['pet_id'] != self.pre[s]['pet_id']]
            if self.loss and self.loss[0] in falls:
                rt.call(entry_loss=[])
                self.loss = None
            self.replace(switched, t)
            if any((v['side'] == 'player' for v in self.pending)):
                self.learn_loss(self.pre['player'], state['player'])
            current_source = live['current']
            if live.get('trigger') == 'switch' and any((z.get('side') == 'enemy' for z in live.get('pending_switches', []))):
                skip = {'shield', 'const_shield', 'stages', 'buffs', 'marks', 'statuses'}
                current_source = {s: {k: v for k, v in p.items() if k not in skip} for s, p in current_source.items()}
                state = safe_state(current_source, [], '补位')
            if live.get('trigger') == 'switch' and history:
                for swap in self.pending:
                    side = swap['side']
                    pet = state[side]
                    entered = self.pre[side]
                    if not (swap['to_pet_id'] == pet['pet_id'] == entered['pet_id'] == 4706 and history[-1]['state'][side].get('hp') == 0 and (entered['soul'] in (2291, 2344)) and ('statuses' not in live['current'][side]) and (0 < pet['hp'] < pet.get('max_hp', 0)) and (entered['hp'] == entered['max_hp'])):
                        continue
                    bench = pet.get('bench_hp', [])
                    if side == 'player':
                        if len(bench) != 6 or any((q['hp'] for q in bench if q['pet_id'] != pet['pet_id'])):
                            continue
                    else:
                        size = b['players'][side].get('team_size')
                        seen = {p['pet_id']: p.get('hp') for r in history for p in (r['state'][side],)}
                        if not size or sum((h == 0 for i, h in seen.items() if i != pet['pet_id'])) != size - 1:
                            continue
                    pet['hp'] = pet['max_hp']
                    for q in bench:
                        if q['pet_id'] == pet['pet_id']:
                            q['hp'] = pet['hp']
            if live.get('trigger') == 'switch' and history and (self.pre['player']['soul'] == 2577) and ('statuses' not in live['current']['player']) and any((x.get('side') == 'player' and x.get('to_pet_id') == self.pre['player']['pet_id'] for x in live.get('pending_switches') or [])):
                prev = history[-1]['state']
                foe = state['enemy']
                entered = self.pre['enemy']
                if prev['player'].get('hp') == 0 and prev['enemy'].get('pet_id') == foe['pet_id'] == entered['pet_id']:
                    old = prev['enemy']
                    lost_shield = any((foe.get(k) == old.get(k) and foe.get(k, 0) > 0 and (entered[k] == 0) for k in ('shield', 'const_shield')))
                    lost_boost = foe.get('stages') == old.get('stages') and any((n > 0 and entered['stages'].get(k) == 0 for k, n in foe.get('stages', {}).items()))
                    if (lost_shield or lost_boost) and foe.get('statuses') and (foe['statuses'] == old.get('statuses')):
                        for key in ('shield', 'const_shield', 'stages'):
                            if key in foe and foe[key] == old.get(key):
                                foe[key] = entered[key]
                        stale = {a['id'] for a in foe['statuses']}
                        stars = {i for i, name in hud110.STATUS.items() if name in ('星赐', '星哲', '星赎')}
                        if stars & stale:
                            used = {a['skill_id'] for a in history[-1]['actions'] if a.get('side') == 'enemy' and 'skill_id' in a and (not a.get('not_executed'))}
                            if any((sk['id'] in used and 2397 in sk['effects'] for sk in entered['skills'])):
                                stale.update((e['amount'] for e in self.pre['events'] if e['kind'] == 'status' and e['actor'] == e['target'] == 1 and (e['amount'] in stars)))
                        foe['statuses'] = [a for a in entered['statuses'] if a['id'] not in stale]
            live_diff = compare(self.pre, state, ['选招前快照'])
            notes.extend(differences(live_diff))
            buff_notes = []
            others = round_drains(current_source, state, buff_notes)
            for p in state.values():
                if p['hp'] and any((v['id'] == 62 and (not v.get('engine_mark')) and (0 < v['lv'] <= 3) for v in p.get('signs', []))):
                    p['immune'] = True
            self.lives.publish(current_source, state)
            buffs85.read(others, state, buff_notes, rt, b)
            left, legal = buffs85.rescue(history, legal)
            go = switchable(actions(live.get('legal_actions')), history)
            if go is not None:
                state['player']['switchable'] = go
            repair = self.pending_gap or '历史结算不全' in notes
            correction = completed if repair else clock_correction(self.pre, completed, len(history))
            self.pre = rt.sync(state, live=True, round_no=correction)
            self.pending_gap = False
            notes.extend(rt.soul_notes(self.pre))
            phase = 'replace' if not state['player']['hp'] or all(('to_pet_id' in v for v in legal)) else 'fight'
            current, _, _ = describe(rt, state, legal)
            notes.extend(current)
            notes.extend(self.recent)
            if self.locked == self.latest:
                return self.stop('等待结算', t)
            if live.get('round', t) != t or live.get('trigger') == 'battle_start':
                return self.stop('等待出招', t)
            blind = self.pre['replace'] == ['enemy']
            seen = live['current']
            view = state
            if blind:
                gone = dict(pet_id=state['enemy']['pet_id'], hp=0)
                seen = {**seen, 'enemy': gone}
                view = {**state, 'enemy': gone}
                entries = [v for v in entries if v['side'] != 'enemy']
            if self.pre['player']['pet_id'] == view['player']['pet_id']:
                locks = {k: self.pre['player'][k] for k in ('action_locked', 'duel_locked', 'duel_fifth') if k in self.pre['player']}
                view = {**view, 'player': {**view['player'], **locks}}
            legal, excluded, blocks = hud110.filter_actions(rt, legal, seen, view)
            idle = {} if self.known_only else self.barren(legal, state, history)
            rest = [v for v in legal if v.get('to_pet_id') not in idle]
            if rest:
                excluded += [dict(v, reason=idle[v['to_pet_id']]) for v in legal if v.get('to_pet_id') in idle]
                legal = rest
            for v in excluded:
                v['action'] = title(rt, v)
            if not legal:
                return self.stop(excluded[0]['reason'] if excluded else '没有可确认的动作', t)
            rt.observe_live(b)
            if blind:
                foes = self.reserves(history, state)
                shown = len(foes)
                hidden = 0 if self.board or self.candidates else (size or 6) - len(self.revealed.union(rt.known_foe))
                if hidden > 0 or not foes:
                    foes[0] = max(1, hidden)
                if self.candidates and self.candidates.get('opponent_only'):
                    prior = None
                result = rt.blind(state, dict(legal_actions=legal), self.board, foes, prior)
            else:
                result = rt.decide(state, dict(legal_actions=legal), self.board, prior)
            if self.known_only:
                return result
            adopted = result is prior
            if adopted:
                self.write('known_score', t, reason='已学对手回场，合法动作相同', simulated=result.get('simulated'))
            if blind and result.get('simulated'):
                hint = f"他换谁还不知道，{result['simulated']} 种可能一起算"
                if 0 in foes and self.candidates:
                    hint = '已收对面名单，剩余人选无法确认'
                elif 0 in foes:
                    hint = '没看到对面名单，' + (f'露过面的 {shown} 只一起算，其余' if shown else '') + '按未知算'
            notes.extend(buff_notes)
            if state['enemy']['pet_id'] in (3994, 3697, 3396, 3592, 4969):
                notes.append('刚加入，还没练熟')
            result.update(notice='', notes=list(dict.fromkeys(notes)), gear=rt.gear[2])
            skip, reserve_notes = hud110.reserve_advice(rt, result, view, self.lives, blocks, history)
            if phase == 'fight':
                hud110.shortlist(result, view, blocks, history, skip)
            hud110.decorate(result, entries, seen, view, left, blocks, excluded)
            for candidate in result['top'][:3]:
                item = candidate.get('item_id')
                if item in left:
                    candidate['remaining'] = left[item]
            if blind:
                if self.candidates and self.candidates.get('opponent_only'):
                    result['pool_hint'] = hint
                result['hints'] = [hint, *result['hints']][:3]
                result['notice'] = ' · '.join(filter(None, (hint, result['notice'])))
            previous = self.missed[1] if self.missed and self.missed[0] == t - 1 else ''
            if guesses:
                warning = '。'.join((hud110.SIDES[side] + '刚上场那只血量还没报，' + text for side, text in guesses.items()))
                result['hints'] = [warning, *result['hints']][:3]
                result['notice'] = ' · '.join(filter(None, (warning, result['notice'])))
            if phase == 'replace' and self.loss and self.killed():
                warning = f'对方队里按有{rt.names[self.loss[0]]}算，' + hud110.loss_text(self.loss[1])
                result['hints'] = [warning, *result['hints']][:3]
                result['notice'] = ' · '.join(filter(None, (warning, result['notice'])))
            hud110.star_warning(result, seen['enemy'])
            if 'item' in live.get('legal_unknown', []):
                result['inventoryWarning'] = '药品库存未知'
            reasons = (hud110.risk(result, previous, seen), self.lives.warning(state))
            result['uncertain'] = '。'.join(dict.fromkeys((r for r in reasons if r)))
            if not blind:
                rt.match123.hint(state, result)
            involved = set(rt.mine) | {state['enemy']['pet_id']}
            if blind and (not adopted):
                involved.update(foes)
            estimates = []
            for pid in sorted(involved):
                if pid not in rt.trained and pid in rt.race151:
                    rt.similar(pid)
                    estimates.append(rt.estimates[pid])
            if estimates:
                text = '、'.join((v['name'] for v in estimates)) + '没学过，按相近精灵估'
                result['notice'] = ' · '.join(filter(None, (text, result['notice'])))
                result['uncertain'] = '。'.join(filter(None, (text, result['uncertain'])))
                result['hints'] = [text, *result['hints']][:3]
                self.write('estimate', t, choices=estimates)
            if live_diff:
                self.write('correction', t, diff=live_diff)
            if result['win_prob'] < 0.01:
                warning = '这局基本输了，拼一手'
                result['notice'] = ' · '.join(filter(None, (warning, result['notice'])))
                result['hints'] = [warning, *result['hints']][:3]
            if reserve_notes:
                result['hints'] = (reserve_notes + result['hints'])[:3]
                result['notice'] = ' · '.join([*reserve_notes, result['notice']]).rstrip(' ·')
        if b.get('rule_mode') == 'six_unconfirmed':
            result['mode_warning'] = '6v6，模式未确认'
        if phase in ('fight', 'replace'):
            if rt.missing_live:
                result['missing_inputs'] = rt.missing_live
            if not rt.notified_live:
                notice = '宝石没算进建议'
                result['notice'] = ' · '.join(filter(None, (notice, result.get('notice'))))
                result['mode_warning'] = ' · '.join(filter(None, (notice, result.get('mode_warning'))))
                rt.notified_live = True
        if phase in ('fight', 'replace'):
            self.write('own_resistance', t, sources=sources_own, values=rt.resist_own, estimated=estimates_own)
            if estimates_own and (not self.warned_own):
                names = '、'.join((rt.names.get(k, str(k)) for k in estimates_own))
                warning = names + '抗性没读到，按常见配置估'
                for field in ('notice', 'mode_warning'):
                    result[field] = ' · '.join(filter(None, (warning, result.get(field))))
                self.warned_own = True
        result.update(type='advice', phase=phase, turn=t, battle_id=bid)
        result['replay_ms'] = round(elapsed(start) - result['model_ms'], 3)
        self.write('advice', t, **{k: v for k, v in result.items() if k not in ('turn', 'battle_id', 'type')})
        if phase in ('fight', 'replace'):
            self.points[t] = result['win_prob']
            result['curve'] = self.curve(history)
        result.pop('raw_policy', None)
        self.after_reply = True
        result['total_ms'] = elapsed(start)
        return result

    def end(self, t, winner):
        self.close_projection()
        self.write('end', t, winner=winner)
        self.flush()
        finish(self.root / str(self.bid))
        self.closed = True
        return dict(type='end', battle_id=self.bid, status={'player': '胜利', 'enemy': '落败', 'draw': '平局'}[winner], turn=t)

    def process(self, msg):
        self.after_reply = False
        try:
            return self.handle(msg)
        except Gap as e:
            result = self.stop(str(e), len(self.history) + 1)
            b = msg.get('battle', {})
            win = (b.get('result') or {}).get('winner')
            if win in (*SIDES, 'draw') and self.bid and (not self.closed):
                return self.end(len(b['turns']), win)
            return result
        except Exception as e:
            self.started = False
            battle = msg.get('battle', {})
            final = (battle.get('result') or {}).get('winner')
            if final in (*SIDES, 'draw') and self.bid == battle.get('battle_id') and (not self.closed):
                self.write('gap', len(battle['turns']), reason='实况已收到，模拟结算不全')
                return self.end(len(battle['turns']), final)
            if isinstance(e, ValueError) and e.args and (str(e.args[0]) in REASONS):
                reason = e.args[0]
            else:
                reason = '局面不符，暂停建议'
            if self.debug:
                import traceback
                traceback.print_exc()
            return self.stop(reason, len(self.history) + 1)
        finally:
            if not self.after_reply:
                self.flush()
REASONS = ('缺己方六只', '配招不全', '没有可确认的动作', '候选没学过', '选人信息不全', '违反竞技限制', '候选不全', '首发或后排没学过', '场上这只没学过，先自己打', '非竞技对局', '引擎与实况不符')

def serve_requests(args, session, own_resistance, look, unavailable, pilot):
    def ignored(status):
        # One response per input line. Look.follow normally advances the
        # C# reply number, but would also forward the stale input for simulation.
        if look:
            look.replies += 1
        print(json.dumps(dict(type='stop', status=status), ensure_ascii=False), flush=True)

    print(json.dumps(dict(type='ready', version=session.rt.version)), flush=True)
    source = args.replay.open(encoding='utf-8') if args.replay else sys.stdin
    live_display = args.progress and not args.replay and args.logs.resolve() == Path(__file__).resolve().parents[1] / 'logs'
    for line in source:
        received = perf_counter()
        obj = {}
        if look and not pilot:
            look.cancel()
        try:
            obj = json.loads(line)
            if 'battle_id' in obj and 'turns' in obj:
                obj = dict(type='battle_snapshot', battle=obj)
            if pilot:
                # Late frames must not cancel a new draft, reset the model's
                # session or replace an in-flight forecast for the next game.
                if pilot.stale(obj):
                    ignored('已忽略上一局的迟到快照')
                    continue
                if look:
                    look.cancel()
                pilot.before(obj)
            if obj.get('type') == 'battle_snapshot':
                own_resistance.feed(obj)
                if look:
                    line = json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + '\n'
            response = session.process(obj)
        except (ValueError, TypeError, AttributeError):
            if pilot:
                pilot.pause('快照损坏')
                if look:
                    look.cancel()
                ignored('快照损坏，自动操作已暂停')
                continue
            response = session.stop('快照损坏', len(session.history) + 1)
        if response.get('type') == 'advice' and response.get('phase') in ('fight', 'replace') and response.get('top'):
            reason = look.skip(response, session) if look else unavailable
            response = {**response, **({'forecast_skip': reason} if reason else {'forecast_seconds': look.limit})}
        if pilot:
            pilot.observe(obj, response, received)
            response = pilot.present(obj, response)
        elif live_display:
            response = display_round(obj, response)
        forecast_response = response
        if response.get('phase') == 'replace':
            response = {**response, 'phase': 'fight'}
        try:
            print(json.dumps(response, ensure_ascii=False, separators=(',', ':')), flush=True)
        finally:
            session.flush()
        if look:
            look.follow(line, forecast_response)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--logs', type=Path, default=Path('logs'))
    parser.add_argument('--replay', type=Path)
    parser.add_argument('--debug', action='store_true')
    parser.add_argument('--progress', action='store_true')
    parser.add_argument('--summary', action='store_true')
    args = parser.parse_args()
    if args.summary:
        print(report(sorted((p.parent for p in args.logs.glob('*/advisor.jsonl')))))
        sys.exit()

    def progress(stage):
        if args.progress:
            print(json.dumps(dict(type='loading', status=stage), ensure_ascii=False), flush=True)
    progress('准备运行环境')
    from policy import Runtime, SIDES, require, number, elapsed, action
    import atexit
    look = None
    unavailable = '已关闭'
    switch = Path(__file__).resolve().parents[1] / 'forecast.json'
    try:
        config = json.loads(switch.read_text(encoding='utf-8')) if switch.exists() else dict(on=False)
        if config['on'] is True:
            from reviewer import Look
            look = Look(args.logs, config)
            atexit.register(look.close)
    except Exception as e:
        look = None
        unavailable = '后台异常'
        args.logs.mkdir(parents=True, exist_ok=True)
        with (args.logs / 'forecast.log').open('a', encoding='utf-8') as f:
            f.write('推演没有启动 ' + repr(e) + '\n')
    session = Session(Runtime(progress=progress), args.logs)
    if look:
        look.bind(session)
    session.rt.reserve151 = Reserve151(session.rt)
    session.rt.reserve151.blank.result()
    atexit.register(session.rt.reserve151.close)
    import sqlite3
    from paths import ENGINE
    with sqlite3.connect((ENGINE / 'scripts/data/processed/seer_unity.sqlite').as_uri() + '?mode=ro', uri=True) as db:
        hud110.catalog(db)
    session.debug = args.debug
    from resist_own import Own
    own_resistance = Own(args.logs, session.rt.pool.cfg)
    pilot = None
    try:
        from autobattle import start_auto
        pilot = start_auto(args, pp_caps=hud110.caps, catalog=session.rt)
        if pilot:
            if look:
                look.push_guard = pilot.forecast_current
    except Exception:
        import traceback
        traceback.print_exc(file=sys.stderr)
    try:
        serve_requests(args, session, own_resistance, look, unavailable, pilot)
    finally:
        if pilot:
            pilot.close()
