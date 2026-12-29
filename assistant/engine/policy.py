import ctypes as ct
import hashlib
import json
import os
import copy
import re
import sqlite3
import sys
import threading
from pathlib import Path
from time import perf_counter
from autobattle import completed_rounds, confirmed_short_draft
import numpy as np
from model import load_checkpoint
from draft import Draft
from env import Arena, Pool, D, BOARD
from schema21 import CLOCK, ACTION, KNOWN, TOTAL, ROWS, WIDTH
from model import Policy, vocabulary
from paths import ENGINE
from version import check_version
from signs85 import RULES
import buffs85
import panel123
SIDES = ('player', 'enemy')
IDS = {'skill': 'skill_id', 'switch': 'to_pet_id', 'item': 'item_id', 'pass': None}

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def number(x):
    require(type(x) is int and 0 < x <= 2 ** 31 - 1, '编号缺失')
    return x

def action(a):
    kind = a['action_type']
    field = IDS[kind]
    return {'action_type': kind, **({field: number(a[field])} if field else {})}

def elapsed(start):
    return round((perf_counter() - start) * 1000, 3)
BINARY_SHA256 = {'build/libarena.dll': 'e71d82229d2d0eda75ba6b721650a90189b664a05254600762d2965cb24876fa', 'build/libgcc_s_seh-1.dll': '874c71d6ab97764c103168948c7dc824e3d267329044722bc83780eac18b658f', 'build/libsbs_rand.dll': 'fe0ee41c44769bed2bc824b40804fe86a03b300de64470344693f654bdab4118', 'build/libstdc++-6.dll': 'd302ede8a76df607049c7ad0aa8f04b25c55dbf10fb970bf511e2833503a7658', 'build/libwinpthread-1.dll': 'f869a46ea3b0e544cdeb39416d1618253e8aa741225798804f902b24b53f4eae', 'engine/resources/moves_lib/moves.dll': 'a1b84bc73e457ae45662a2e32d02a832c08539e60b99adf316297a653c3765ee', 'engine/resources/soul_lib/soul.dll': 'e8493a04cfe9467988a9986aad63411b025425fc7516bbf5616b67a4b96d035f', 'engine/resources/suit_lib/suit.dll': 'b53745601939944101350feab8b8d89248835d5ce924caafc847b44e9e747ea3'}

def check_libraries(root):
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*.dll') if p.is_file()}
    require(actual == set(BINARY_SHA256), '引擎动态库清单不符 ' + str(sorted(actual ^ set(BINARY_SHA256))))
    for name, expected in BINARY_SHA256.items():
        path = root / name
        require(path.resolve() == path and hashlib.sha256(path.read_bytes()).hexdigest() == expected, '引擎动态库版本混用，拒绝启动 ' + name)

class Runtime:

    def __init__(self, refine=None, progress=None):
        self.fork_gate = threading.Lock()
        self.requests = []
        self.refine = refine
        root = ENGINE.parent
        if progress:
            progress('核对引擎动态库')
        check_libraries(root)
        if progress:
            progress('核对存档')
        self.version = json.loads((root / 'g4-45.json').read_text())
        file = root / self.version['file']
        with file.open('rb') as f:
            require(hashlib.file_digest(f, 'sha256').hexdigest() == self.version['sha256'], '权重损坏')
        if progress:
            progress('载入存档')
        checkpoint = load_checkpoint(file)
        check_version(checkpoint, file)
        require(checkpoint['step'] == self.version['step'], '发布步数不符')
        games = checkpoint['games']
        require(type(games) is int and games >= 0, '存档局数不符')
        self.version.update(games=games, release=root.name)
        self.version['engine'] = checkpoint['engine_sha256']
        if progress:
            progress('读取精灵和配招')
        ids = root / 'see/ids.json'
        require(ids.is_file() and hashlib.sha256(ids.read_bytes()).hexdigest() == self.version.get('ids_sha256'), '发布目录的编号表与模型不匹配')
        require(json.loads(ids.read_text())['engine'] == checkpoint['engine_sha256'], '编号表与引擎不匹配')
        vocab = checkpoint['vocab']
        for key, table in (('pets', 'pets.weight'), ('moves', 'moves.weight'), ('sources', 'public.sources.weight')):
            require(len(vocab[key]) == len(set(vocab[key])) == checkpoint['model'][table].shape[0], '编号表与模型形状不匹配 ' + key)
        self.pool = pool = Pool()
        self.notified_live = False
        self.missing_live = []
        for item in pool.entries:
            item.pop('gems', None)
            item.pop('curseTiming', None)
        require(vocabulary(pool, vocab) == vocab, '编号表含模型未学习的行，请先迁移模型')
        self.learned = set(checkpoint['vocab']['moves'])
        if progress:
            progress('载入模型')
        self.net = Policy(checkpoint['shape'], vocab, checkpoint['model'])
        if progress:
            progress('载入对战规则')
        self.arena = arena = Arena(pool, 1, 1)
        pool.origin_live = arena
        lib = arena.lib
        lib.advisor.restype = ct.c_char_p
        lib.advisor.argtypes = [ct.c_void_p, ct.c_char_p, ct.c_void_p, ct.c_void_p]
        self.index = {int(v): i for i, v in enumerate(pool.ids)}
        trained = json.loads((root / 'see/trained-pets.json').read_bytes())
        require(trained and vocab['pets'][:len(trained)] == trained, '迁档前词表与模型不符')
        self.trained = set(trained).intersection(self.index)
        with sqlite3.connect((ENGINE / 'scripts/data/processed/seer_unity.sqlite').as_uri() + '?mode=ro', uri=True) as db:
            self.race151 = {i: tuple(row) for i, *row in db.execute('select id,type,type2,hp,atk,def,sp_atk,sp_def,spd from monsters')}
            self.components = {i: set(json.loads(v)) for i, v in db.execute('select id,en from skill_types where en is not null')}
            self.estimates = {}
            self.book123 = panel123.load(db)
            self.moves = dict(db.execute('select id,name from moves'))
            self.stars_live = dict(db.execute('select idx,star_level from new_se where stat=1'))
            self.trait_rows = {}
            self.trait_names = {}
            for idx, eid, args, name in db.execute('select idx,effect_id,args,desc from new_se where stat=1'):
                params = tuple(map(int, (args or '').split()))
                key = (eid, params + (0,) * (8 - len(params)))
                self.trait_rows.setdefault(key, []).append(idx)
                self.trait_names[idx] = name
            self.entry_loss = {pid: list(map(int, args.split())) for pets, args in db.execute('select pet_id,args from effect_icon where effect_id in (1663,1919)') for pid in json.loads(pets)}
            self.battle_items = {i for i, in db.execute('select item_id from battle_items')}
            self.wear_stats = list(db.execute('select item_id,stat_index,amount,add_way,target_monster from custom_equip_stats where pvp=1'))
            self.titles = {}
            for i, name, memo, target in db.execute('select id,name,memo,target_monster from title_stats'):
                found = re.search('\\bspe_name_bonus=(\\d+)\\b', memo or '')
                if found and int(found.group(1)) > 0:
                    self.titles.setdefault(int(found.group(1)), []).append((i, name, target))
            self.items = dict(db.execute('select item_id,name from battle_items'))
            self.cloths = {k: (name, suit) for k, name, suit in db.execute('select item_id,name,suit_id from equip')}
            self.suits = {k: (name, set(json.loads(parts))) for k, name, parts in db.execute('select id,name,cloths from suit where cloths is not null') if parts and parts.startswith('[')}
            self.names = dict(db.execute('select id,name from monsters'))
            self.buff_moves = buffs85.catalog(db)
            self.effects = dict(db.execute('select id,side_effect from moves'))
        self.levels = pool.rules.membership[pool.rules.labels][None]
        self.public = pool.rules.public(self.levels)

    def spare(self):
        import copy
        other = copy.copy(self)
        for name in ('frame', 'sync', 'call'):
            other.__dict__.pop(name, None)
        other.known_only = True
        other.requests = []
        other.arena = Arena(self.pool, 1, 1)
        lib = other.arena.lib
        lib.make_view151.argtypes = []
        lib.make_view151.restype = ct.c_void_p
        lib.release_view151.argtypes = [ct.c_void_p]
        lib.release_view151.restype = None
        lib.view151.argtypes = [ct.c_void_p] * 2 + [ct.c_char_p, ct.c_void_p, ct.c_void_p]
        lib.view151.restype = ct.c_char_p
        other.view151 = lib.make_view151()
        if not other.view151:
            other.arena.close()
            raise MemoryError('无法准备第二份对局')
        return other

    def call(self, **request):
        answer = self.send(request)
        if 'start' in request:
            self.requests.clear()
        self.requests.append(request)
        return answer

    def restore(self):
        for request in self.requests:
            self.send(request)

    def branch(self):
        other = copy.copy(self)
        for name in ('frame', 'sync', 'call'):
            other.__dict__.pop(name, None)
        other.requests = []
        other.known_foe = list(self.known_foe)
        other.match123 = copy.deepcopy(self.match123, {id(self): other, id(self.book123): self.book123})
        return other

    def send(self, request):
        a = self.arena
        args = (a.ptr, json.dumps(request).encode(), a.base.ctypes.data, a.mask.ctypes.data)
        if getattr(self, 'known_only', False):
            with self.fork_gate:
                out = a.lib.view151(self.view151, *args)
            if not out:
                raise ValueError('引擎与实况不符')
        else:
            out = a.lib.advisor(*args)
        if not out:
            raise ValueError('引擎与实况不符', a.lib.arena_error().decode())
        return json.loads(out)

    def score(self, x, legal, opts, bp=False):
        t = perf_counter()
        require(legal.any(), '没有可确认的动作')
        p, v = self.net(x, legal, bp=bp)
        probs = p[0]
        if self.refine and (not bp):
            probs = self.refine(x.copy(), legal.copy(), probs.copy())
        require(np.isfinite(probs).all() and (probs >= 0).all() and (abs(probs.sum() - 1) < 0.001) and (not probs[~legal[0]].any()) and np.isfinite(v).all(), '模型输出无效')
        top = [dict(opts[i], confidence=float(probs[i])) for i in (-probs).argsort() if legal[0, i]]
        return dict(top=top[:3], **{} if bp else dict(raw_policy=top), win_prob=(1 + v.item()) / 2, model_ms=elapsed(t), legal=[opts[i] for i in np.flatnonzero(legal[0])])

    def bp(self, data, *, source=None):
        six = data.get('rule_mode') == 'six_unconfirmed' and len(data.get('my_bag', [])) == 12 and (len(data.get('opponent_pool', [])) == 12)
        require((data.get('rule_mode', 'sports') == 'sports' or six) and (not data.get('partial')), '选人信息不全')
        full = [data['my_bag'], data['opponent_pool']]
        enemy = [p for p in full[1] if number(p['pet_id']) in self.index]
        if len(enemy) < 6:
            enemy = full[1]
        bags = [full[0], enemy]
        estimated = [p['pet_id'] for bag in bags for p in bag if p['pet_id'] not in self.trained]
        skipped = [self.names.get(p['pet_id'], str(p['pet_id'])) for p in full[1] if p not in enemy]
        idx = np.zeros((1, 2, 12), np.int32)
        pos = []
        for s, bag in enumerate(bags):
            ids = [number(p['pet_id']) for p in bag]
            require(6 <= len(ids) <= 12 and len(set(ids)) == len(ids), '候选不全')
            idx[0, s, :len(bag)] = [self.index[self.similar(p)] for p in ids]
            rules = self.pool.rules
            groups = [rules.groups[p][0] if p in rules.groups else len(rules.cap) - 1 for p in ids]
            counts = np.bincount(groups, minlength=len(rules.cap))
            require((counts <= rules.cap).all(), '违反竞技限制')
            pos.append({number(p['catch_time']): i for i, p in enumerate(bag)})
            require(len({p['catch_time'] for p in full[s]}) == len(full[s]), '候选号重复')
        draft = Draft(self.pool, idx, self.levels)
        phase = data['phase']
        bans = [data.get('opp_bans', []), data.get('my_bans', [])]
        for s in range(2):
            require(len(set(bans[s])) == len(bans[s]) <= 3, '禁选重复')
            for k in bans[s]:
                if k in pos[s]:
                    draft.banned[0, s, pos[s][k]] = True
        if phase == 'ban':
            draft.turn = len(bans[1])
            require(draft.turn < 3, '等待首发')
        else:
            require(all(len(b) == 3 for b in bans) or confirmed_short_draft(data, source), '缺禁用名单')
            draft.turn = 3
            if phase == 'lineup':
                chosen = [data['my_starter']] + [k for k in data.get('my_lineup', []) if k != data['my_starter']]
                require(len(set(chosen)) == len(chosen) < 6, '后排已满或重复')
                for n, k in enumerate(chosen, 1):
                    require(k in pos[0], '首发或后排不在候选名单')
                    j = pos[0][k]
                    require(not draft.banned[0, 0, j], '首发或后排被禁')
                    draft.chosen[0, 0, j] = n
                if data.get('opp_starter') in pos[1]:
                    draft.chosen[0, 1, pos[1][data['opp_starter']]] = 1
                draft.turn += len(chosen)
            else:
                require(phase == 'starter', '未知选人阶段')
        x, legal = draft.view()
        target = int(phase == 'ban')
        legal[0, 0, len(bags[target]):] = False
        for row, s in enumerate((target, 1 - target)):
            x[0, 0, 16 + row * 72 + 6 * len(bags[s]):16 + (row + 1) * 72] = 0
        prefix = {'ban': '禁', 'starter': '首发', 'lineup': '选'}[phase]
        opts = [dict(action_type=phase, pet_id=p['pet_id'], catch_time=p['catch_time'], label=prefix + ' ' + self.names[p['pet_id']]) for p in bags[target]]
        board = None
        if all((len(b) == 3 for b in bans)):
            board = [1] + [bags[s][pos[s][k]]['pet_id'] if k in pos[s] else 0 for s in range(2) for k in bans[s]]
            board += [p['pet_id'] for p in bags[1]] + [0] * (12 - len(bags[1]))
        result = self.score(x[:, 0], legal[:, 0], opts, True)
        result['grid'] = [dict(pet_id=p['pet_id'], label=self.names.get(p['pet_id'], str(p['pet_id'])), slot=p['slot'], catch_time=p['catch_time'], banned=p['catch_time'] in bans[target]) for p in full[target]]
        if skipped:
            result['notice'] = '没学过 ' + '、'.join(skipped) + '，没算进去'
        if estimated:
            text = '没学过，按相近精灵估'
            result['notice'] = ' · '.join(filter(None, (text, result.get('notice'))))
            result['hints'] = [text]
        if phase != 'ban':
            order = list(np.argsort(draft.chosen[0, 0]))
            current = [opts[i] for i in order if draft.chosen[0, 0, i]]
            step = draft.turn
            best = result['top'][0]
            while len(current) < 6:
                current.append(best)
                draft.chosen[0, 0, pos[0][best['catch_time']]] = len(current)
                draft.turn += 1
                if len(current) == 6:
                    break
                a, m = draft.view()
                m[0, 0, len(bags[0]):] = False
                if not m[0, 0].any():
                    break
                for s in range(2):
                    a[0, 0, 16 + s * 72 + 6 * len(bags[s]):16 + (s + 1) * 72] = 0
                proposal = self.score(a[:, 0], m[:, 0], opts, True)
                result['model_ms'] += proposal['model_ms']
                best = proposal['top'][0]
            result['selection'] = current
            draft.turn = step
        return (result, board, draft.turn + 1)

    def similar(self, pid):
        if pid in self.trained:
            return pid
        if pid in self.estimates:
            return self.estimates[pid]['proxy']
        race = self.race151.get(pid)
        require(race is not None, '官方库缺少精灵种族资料')

        def rank(i):
            other = self.race151[i]
            types = set().union(*(self.components.get(t, ()) for t in race[:2] if t))
            compared = set().union(*(self.components.get(t, ()) for t in other[:2] if t))
            overlap = len(types.intersection(compared))
            return (int(race[:2] != other[:2]), -overlap, int((race[3] >= race[5]) != (other[3] >= other[5])), sum(((a - b) ** 2 for a, b in zip(race[2:], other[2:]))), i)
        proxy = min((i for i in self.trained if i in self.race151), key=rank)
        diff, shared, role, distance, _ = rank(proxy)
        why = ('同系别' if not diff else '部分同系' if shared else '池内无同系') + '、' + ('同主攻方向' if not role else '同系内无同主攻方向') + f'、六维种族值平方差 {distance}'
        self.estimates[pid] = dict(pet_id=pid, name=self.names[pid], proxy=proxy, proxy_name=self.names[proxy], reason=why)
        return proxy

    def entry(self, pid, skills=None):
        if getattr(self, 'known_only', False):
            require(pid in self.index, '本次入场无已训练词号')
        if pid not in self.index:
            pid = self.similar(pid)
        pool = self.pool
        choices = pool.choices[self.index[pid]]

        def rank(pair):
            base, weight = pair
            return (len(set(pool.entries[base]['skills']).intersection(skills or [])), weight)
        return max(choices, key=rank)[0] + pool.tiers.index('280')

    def equipment(self, players, warnings=None):
        cfg = self.pool.cfg
        allowed = [s['id'] for s in cfg['suits']]
        gear = []
        glasses = []
        notes = []
        for side, label in zip(SIDES, ('我方', '对方')):
            data = players[side]
            if 'cloth_ids' in data:
                worn = {k for k in data['cloth_ids'] if type(k) is int and 0 < k <= 2 ** 31 - 1}
                matches = {sid for k in worn if k in self.cloths for sid in (self.cloths[k][1],) if sid in self.suits and self.suits[sid][1] and (self.suits[sid][1] <= worn) and all((self.cloths.get(piece, (None, None))[1] == sid for piece in self.suits[sid][1]))}
                eyes = {k for k in worn if k in self.cloths and str(k) in cfg['goggles']}
                suit = next(iter(matches)) if len(matches) == 1 else None
                eye = next(iter(eyes)) if len(eyes) == 1 else None
            else:
                suit = (data.get('suit') or {}).get('id')
                eye = data.get('goggles')
            if side == 'enemy':
                eye = None
            gear.append(allowed.index(suit) if suit in allowed else -1)
            glasses.append(eye if str(eye) in cfg['goggles'] else 0)
            name = self.suits[suit][0] if suit in self.suits else '没有认出'
            if suit in self.suits and suit not in allowed:
                if warnings is not None and side == 'player':
                    warnings.append('套装 AI 没学过：' + name.removesuffix('套装'))
                name += '（未建模）'
            lens = self.cloths[eye][0] if glasses[-1] else '没有认出'
            choices = self.titles.get(data.get('title_id'), [])
            title = choices[0][1] if len(choices) == 1 else '未知'
            notes.append(f'{label}套装 {name}，目镜 {lens}，称号 {title}')
        return (gear, glasses, notes)

    def versions(self, players):
        self.soul_ids = {}
        self.foe_ev = {}
        for p in players['player']['pets']:
            ids = {e.get('effect_id') for e in p.get('effects') or [] if isinstance(e, dict) and e.get('status') == 5 and (type(e.get('effect_id')) is int) and (0 < e['effect_id'] <= 65535)}
            self.soul_ids[0, p['pet_id']] = next(iter(ids)) if len(ids) == 1 else 0
        for p in players['enemy']['pets']:
            ev = p.get('ev')
            if isinstance(ev, list) and len(ev) == 6 and all((type(v) is int and 0 <= v <= 255 for v in ev)) and (sum(ev) <= 510):
                self.foe_ev[p['pet_id']] = list(ev)
            code = p.get('soul_id')
            self.soul_ids[1, p['pet_id']] = code if type(code) is int and 0 < code <= 65535 else 0

    def soul_notes(self, info):
        for s, pid, used, default, supported in info.get('souls', []):
            if (s, pid) not in self.soul_ids:
                if s == 1 and pid == info['enemy']['pet_id']:
                    yield (f'对方当前 #{pid} 未提供2503魂印，使用默认 {used}' + ('，引擎未实现' if not supported else ''))
                continue
            source = f'2503，原默认 {default}' if self.soul_ids[s, pid] else '2503 未给，使用默认'
            if not supported:
                source += '，引擎未实现'
            if pid == 4503 and pid not in self.index:
                source += '，模型未收录，按满级种族值' + ('和实报学习力估算' if pid in self.foe_ev else '估算')
            yield f"{('对方' if s else '我方')} #{pid} 魂印 {used}（{source}）"

    def enemy_entry(self, pid):
        return self.entry(pid)

    def sync(self, state, live=False, round_no=None):
        request = {}
        for side, p in state.items():
            q = request[side] = dict(p)
            pid = p['pet_id']
            q['align'] = dict(action_type='switch', to_pet_id=pid, arrival=p)
            if side == 'enemy':
                self.match123.attach(q, pid)
                self.match123.attach(q['align'], pid)
                q['align']['entry'] = self.enemy_entry(pid)
                q['align']['soul_id'] = self.soul_ids.get((1, pid), 0)
                if pid in self.foe_ev:
                    q['align']['ev'] = self.foe_ev[pid]
                if pid not in self.known_foe:
                    self.known_foe.append(pid)
            if 'signs' in p:
                q['signs'] = [v for v in p['signs'] if v.get('engine_mark') or self.binding(v, pid)]
                if pid == 4946:
                    lights = [v for v in p['signs'] if v.get('id') == 118 and (not v.get('engine_mark'))]
                    if 'statuses' in p and (not lights) and (not any((v.get('id') == 119 and (not v.get('engine_mark')) for v in p['signs']))):
                        q['public_lei_clear'] = True
                    if len(lights) == 1 and buffs85.lit_awake(p, lights[0]):
                        q['public_lei_lit'] = len(str(lights[0]['sp']))
                    order = buffs85.lit_order(p['signs'])
                    if order is not None:
                        q['public_lei_order'] = order
                if side == 'enemy' and 4732 not in self.known_foe:
                    count = next((v['lv'] for v in q['signs'] if v['id'] == 114 and (not v.get('engine_mark'))), 0)
                    if 0 < count <= 7:
                        if self.feather_hp is None and self.book123 and (4732 in self.index):
                            rows = list(self.book123.templates(self, 4732, side, self.match123.players))
                            if rows:
                                self.feather_hp = panel123.Posterior(rows, '神羽').best[0]
                        hp, cap = (p.get('hp'), p.get('max_hp'))
                        if not live and count + 1 == self.feather_count and (type(hp) is int) and (type(cap) is int) and (0 < hp <= cap):
                            self.feather_hp = hp if hp < cap or not self.feather_hp else max(hp, self.feather_hp)
                        if self.feather_hp:
                            q['feather_hp'] = self.feather_hp
                    self.feather_count = count
        if round_no is not None:
            request['round'] = round_no
        return self.call(state=request, live=live)

    @staticmethod
    def binding(v, pid):
        if v['id'] == 226 and v.get('lv') not in (1, 3, 7, 15):
            return False
        if v['id'] == 100 and (not 0 < v.get('lv', 0) < 2 ** 31):
            return False
        if v['id'] == 102 and (not 0 < v.get('lv', 0) <= 12):
            return False
        if v['id'] == 117 and (not 0 < v.get('lv', 0) <= 3):
            return False
        r = RULES.get(v['id'])
        return r and (r['owner'] in (0, pid) or (v['id'] == 119 and pid == 4946)) and (v['id'] != 101 or v['lv'] <= 3)

    def read_trait(self, pet):
        ids = []
        try:
            eid, args = panel123.trait(pet, 1)
            size = 2 if 'panel_effects' in pet else 8
            if type(eid) is int and panel123.vector(args, size, 0, 65535):
                ids = [i for (e, params), rows in self.trait_rows.items() if e == eid and params[:size] == tuple(args) for i in rows]
        except (KeyError, TypeError, ValueError):
            pass
        return ids[0] if len(ids) == 1 else None

    def trait_notes(self, b):
        try:
            shown = panel123.revealed(b)
        except (KeyError, IndexError, TypeError):
            shown = set()
        for side, who in zip(SIDES, ('我方', '对方')):
            for pet in b['players'][side]['pets']:
                pid = pet.get('pet_id')
                if not pid or (side == 'enemy' and pid not in shown):
                    continue
                idx = self.read_trait(pet)
                if idx is None:
                    detail = '未唯一识别，' + ('保留预设' if side == 'player' else '不装特性')
                else:
                    detail = f' {self.trait_names[idx]}（{idx}）'
                yield f'{who} #{pid} 特性{detail}'

    def open(self, b):
        begin = next((e for e in b['events'] if e['type'] == 'battle_begin'))
        players = b['players']
        self.versions(players)
        own = players['player']['pets']
        lead = number(begin['player_pet'])
        require(len(own) == 6 and len({p['pet_id'] for p in own}) == 6, '缺己方六只')
        own = sorted(own, key=lambda p: p['pet_id'] != lead)
        require(own[0]['pet_id'] == lead, '首发不符')
        self.mine = [number(p['pet_id']) for p in own]
        self.known_foe = [number(begin['enemy_pet'])]
        self.feather_count = None
        self.feather_hp = None
        self.skill_ids = []
        for p in own:
            ids = [number(h['id']) for h in p.get('skills', [])]
            require(len(ids) <= 5, '缺己方配招')
            self.skill_ids.append(ids)
        self.tiers = [self.levels[0, self.index[self.similar(p)]] for p in self.mine]
        cfg = self.pool.cfg
        self.wear_warnings = []
        self.gear = self.equipment(players, self.wear_warnings)
        gear, glasses, _ = self.gear
        stock = [cfg['medicines'][str(k)] for k in self.pool.items]
        panels = []
        self.panel_sources = {}
        self.match123 = panel123.Match(self, b)
        worn = set(cfg['suits'][gear[0]]['parts']) if gear[0] >= 0 else set()
        if glasses[0]:
            worn.add(glasses[0])
        for p in own:
            raw = p.get('stats')
            measured = isinstance(raw, list) and len(raw) == 5 and all((type(v) is int and 0 < v < 10000 for v in raw)) and (type(p.get('max_hp')) is int) and (0 < p['max_hp'] < 100000)
            panel = None
            if measured:
                panel = [raw[i] for i in (0, 2, 1, 3, 4)] + [p['max_hp']]
                source = self.match123.own_defense(p, panel)
                flat = [0] * 6
                pct = [0] * 6
                for item, i, value, way, target in self.wear_stats:
                    if item in worn and target in (0, p['pet_id']):
                        (pct if way else flat)[i] += value
                panel = [(v * 100 + 99 + pct[i]) // (100 + pct[i]) - flat[i] for i, v in enumerate(panel)]
                if min(panel) <= 0:
                    panel = None
                    measured = False
            panels.append(panel)
            self.panel_sources[p['pet_id']] = source if measured else '280档估计'
        titles = []
        for side in SIDES:
            choices = self.titles.get(players[side].get('title_id'), [])
            titles.append([choices[0][0], choices[0][2]] if len(choices) == 1 else None)
        options = dict(panels=panels, titles=titles, own_real=self.mine, real_lead=self.known_foe[0], own=[self.entry(p, ids) for p, ids in zip(self.mine, self.skill_ids)], foe=self.enemy_entry(self.known_foe[0]), souls=[self.soul_ids[0, p] for p in self.mine], lead_soul=self.soul_ids.get((1, self.known_foe[0]), 0), size=players['enemy'].get('team_size', 0), skills=self.skill_ids, bindings=[{k: v for k, v in r.items() if k != 'basis'} for r in RULES.values()], suit=gear, glasses=glasses, stock=[stock, stock], seed=b['battle_id'] % 2 ** 32)
        if self.known_foe[0] in self.foe_ev:
            options['lead_ev'] = self.foe_ev[self.known_foe[0]]
        self.match123.attach(options, self.known_foe[0], lead=True)
        options['own_traits'] = [self.read_trait(p) for p in own]
        from resist_own import common
        guess = common(self.pool.cfg)
        self.resist_own = {p['pet_id']: p.get('own_resistance', guess) for p in own}
        options['own_resist'] = [self.resist_own[k] for k in self.mine]
        started = self.call(start=options)
        opening = {'player': own[0]}
        other = next((p for p in players['enemy']['pets'] if p['pet_id'] == self.known_foe[0]), None)
        if other:
            opening['enemy'] = {k: other[k] for k in ('pet_id', 'hp', 'max_hp') if k in other}
        if b.get('turns'):
            for side, pet in list(opening.items()):
                if pet.get('max_hp') == 0:
                    opening[side] = {k: v for k, v in pet.items() if k not in ('hp', 'max_hp')}
        # Opening effects can put a different reserve on stage in the simulator.
        # Align to battle_begin before the first bench HP correction.
        initial = dict(pet_id=lead, bench_hp=own)
        if started['player']['pet_id'] != lead:
            initial['align'] = dict(action_type='switch', to_pet_id=lead, arrival=opening['player'])
        self.call(state={'player': initial})
        return self.call(state=opening)

    def play(self, actions, speed_candidates=None, switchable=None):
        actual = {s: action(a) for s, a in actions.items()}
        for side, a in actual.items():
            raw = actions[side]
            arrival = raw.get('arrival')
            if 'to_pet_id' in a and isinstance(arrival, dict) and (arrival.get('pet_id') == a['to_pet_id']):
                hp, mx = (arrival.get('hp'), arrival.get('max_hp'))
                if type(hp) is int and type(mx) is int and (0 < hp <= mx < 100000):
                    known = a['arrival'] = dict(hp=hp, max_hp=mx)
                    res = arrival.get('damage_resist')
                    if isinstance(res, list) and len(res) == 3 and all((type(v) is int and 0 <= v <= 35 for v in res)):
                        known['damage_resist'] = res
                    if a['to_pet_id'] == 3788 and type(arrival.get('xin_hp')) is int and (type(arrival.get('xin_max')) is int) and (0 <= arrival['xin_hp'] <= arrival['xin_max'] < 100000):
                        known['xin_hp'] = arrival['xin_hp']
            elif 'to_pet_id' in a and 'entry_resist' in raw:
                a['arrival'] = {'damage_resist': raw['entry_resist']}
            if a.get('skill_id') == 13749 and raw.get('original_skill_id') in self.moves:
                a['skill_id'] = raw['original_skill_id']
            if 'item_id' in a and a['item_id'] not in self.pool.items or ('skill_id' in a and a['skill_id'] not in self.moves):
                a['unmodelled'] = True
            if a.get('to_pet_id') == 3788 and 'arrival' not in raw and (raw.get('xin_spent') is True):
                a.setdefault('arrival', {})['xin_hp'] = 0
        enemy = actual.get('enemy', {})
        if enemy.get('action_type') == 'switch':
            pid = enemy['to_pet_id']
            if 'entry_skill' in actions['enemy']:
                enemy['entry_skill'] = number(actions['enemy']['entry_skill'])
            self.match123.attach(enemy, pid)
            enemy['entry'] = self.enemy_entry(pid)
            enemy['soul_id'] = self.soul_ids.get((1, pid), 0)
            if pid in self.foe_ev:
                enemy['ev'] = self.foe_ev[pid]
            if pid not in self.known_foe:
                self.known_foe.append(pid)
        known = {} if switchable is None else dict(switchable=switchable)
        if speed_candidates and all((actual.get(s, {}).get('skill_id') for s in SIDES)):
            return self.call(play=actual, speed_candidates=speed_candidates, **known)
        return self.call(play=actual, **known)

    def observe_live(self, b):
        self.missing_live = []

        def missing(cols, pid, reason):
            self.missing_live.append(dict(columns=cols, pet_id=pid, why=reason))

        def likely(pid):
            idx = self.index[pid if pid in self.index else self.similar(pid)]
            options = self.pool.choices[idx]
            return self.pool.entries[max(options, key=lambda pair: pair[1])[0]]

        def trait(p, cols):
            tid = self.read_trait(p)
            if tid is not None:
                return (tid, self.stars_live[tid])
            try:
                if not any((e['status'] == 1 for e in panel123.effects(p))):
                    return (0, 0)
            except (KeyError, TypeError, ValueError):
                pass
            tid = likely(p['pet_id'])['traitId']
            missing(cols, p['pet_id'], '公开特性不能唯一匹配，采用训练最高权重配置')
            return (tid, self.stars_live[tid] if tid else 0)
        own = []
        shown = []
        for i, pid in enumerate(self.mine):
            p = self.match123.own[pid]
            start = 2660 + 6 * i
            dv = p.get('dv')
            if not panel123.integer(dv, 0, 31):
                missing([start], pid, '己方个体缺失，采用训练最高权重配置')
                dv = likely(pid)['cultivate']['dv']
            own.append([pid, dv, trait(p, [start + 1])[1]])
        for j, pid in enumerate(self.known_foe):
            p = self.match123.shown.get(pid, {'pet_id': pid})
            start = 2696 + j * 17
            row = dict(id=pid)
            row['trait'], row['star'] = trait(p, [start + 14, start + 16])
            for key, alias, lo, hi, k in (('level', 'level', 1, 100, 0), ('dv', 'dv', 0, 31, 15), ('nature', 'natureId', 0, 24, 13)):
                value = p.get(key)
                if not panel123.integer(value, lo, hi):
                    missing([*range(start + 1, start + 7)] + ([start + k] if k else []), pid, key + ' 未收到，按训练最高权重配置')
                    value = likely(pid)['cultivate'][alias]
                row[key] = value
            ev = p.get('ev')
            if panel123.vector(ev, 6, 0, 255) and sum(ev) <= 510:
                row['ev'] = panel123.engine(ev)
            else:
                missing(list(range(start + 1, start + 13)), pid, '学习力无有效公开回执，按训练最高权重配置')
                row['ev'] = likely(pid)['cultivate']['ev']
            if pid not in self.index:
                post = self.match123.estimate(pid)
                if post:
                    row['public_estimate'] = panel123.strip(self.match123.rt, pid, post.best)
                else:
                    row['public_estimate'] = None
                if not row['public_estimate']:
                    proxy = self.similar(pid)
                    row['public_estimate'] = panel123.engine(self.book123.templates(self, proxy, 'enemy', b['players'])[0][0])
                missing(list(range(start + 1, start + 7)), pid, '训练无该物种，使用公开面板估计')
            shown.append(row)
        self.profiles_live = dict(own=own, shown=shown)
        self.used_live = [0 for _ in self.pool.items]
        for rec in b['turns']:
            for hit in rec.get('actions', []):
                if hit.get('side') == 'enemy' and hit.get('action_type') == 'item' and (not hit.get('not_executed')) and (hit.get('item_id') in self.pool.items):
                    self.used_live[self.pool.items.index(hit['item_id'])] += 1
        self.turn_live = completed_rounds(b['turns'])
        if self.turn_live > len(b['turns']) or any(rec.get('turn') != n for n, rec in enumerate(b['turns'], 1)):
            missing(list(range(2652, 2660)), None, '历史缺回执，仅计已公开的阵亡和用药')

    def frame(self, state, live, board):
        current = self.call(view=True, profiles_live=self.profiles_live, used_live=self.used_live, pending_enemy=state['enemy'].get('hp') == 0, visible_buffs=[state[s].get('buffs', {}) for s in SIDES])
        a = self.arena
        x = a.x
        x[:, :D] = a.base
        cap = current['max_rounds']
        x[0, 2651] = max(0, cap - self.turn_live) / 49.0
        x[:, D:] = self.public
        if board:
            x[:, BOARD:BOARD + 19] = [board[0], *(self.similar(pid) if pid else 0 for pid in board[1:])]
        level = np.asarray(self.tiers)
        x[:, 174:992:144] = level / 12
        x[:, 175:992:144] = level < 0
        foe = state['enemy']
        pid = foe['pet_id']
        if pid not in self.trained:
            x[0, 9] = self.similar(pid) / 5000
        for j, own in enumerate(self.mine):
            if own not in self.trained:
                x[0, 128 + 144 * j] = self.similar(own) / 5000
        if 'hp_ratio' in foe and 'hp' not in foe:
            ratio = foe['hp_ratio']
            require(0 <= ratio <= 1, '血条无效')
            x[0, 12] = ratio
            for k in range(1088, 1376, 48):
                if x[0, k + 3]:
                    x[0, k + 4] = ratio
        opts = [dict(action_type='skill', skill_id=h['id'], label=self.moves.get(h['id'], f"技能 #{h['id']}")) for h in current['player']['skills']]
        if len({o['skill_id'] for o in opts}) < len(opts):
            for o, h in zip(opts, current['player']['skills']):
                o['label'] += f"（剩 {h['pp']} 次）"
        opts.extend((dict(action_type='switch', to_pet_id=p, label='换 ' + self.names[p]) for p in self.mine))
        opts.extend((dict(action_type='item', item_id=i, label=self.items[i]) for i in self.pool.items))
        opts.append(dict(action_type='pass', label='空过'))
        provided = [action(v) for v in live['legal_actions']]
        dead = state['player']['hp'] == 0
        legal = np.array([[v.get('skill_id', 1) > 0 and action(v) in provided and ('skill_id' not in v or ((v['skill_id'] in self.learned or state['player']['pet_id'] not in self.index) and v['skill_id'] in self.moves)) and (not dead or v['action_type'] == 'switch') and (v.get('to_pet_id') != state['player']['pet_id']) for v in opts]], dtype=bool)
        return (x, buffs85.guard(state, opts, legal, self.buff_moves), opts)

    def waiting(self, state, live, board):
        x, legal, opts = self.frame(state, live, board)
        v = x[0]
        v[0] += 1 / self.pool.cfg['rounds']
        v[1] = 0
        for k in range(5):
            y = v[ACTION + 10 * k:ACTION + 10 * k + 10]
            y[1] = legal[0, k]
            y[2] = 0
            y[9] = not legal[0, k] and (not y[3:6].any())
        clocks = [CLOCK, CLOCK + 45] + [KNOWN + 55 * k + 4 for k in range(6) if v[1088 + 48 * k + 3]]
        for i in clocks:
            left = v[i:i + 45]
            left[left > 0] -= 1
        v[32:122][v[CLOCK:ACTION] <= 0] = 0
        rows = v[ROWS:BOARD].reshape(-1, WIDTH)
        kept = [r for r in rows.copy() if r[0] and (r[4] != 1 or r[0] == 8) and (not (r[3] == 1 and r[0] in (2, 3, 8)))]
        rows[:] = 0
        for i, r in enumerate(kept):
            if r[4] > 1 and r[0] != 8:
                r[4] -= 1
            rows[i] = r
        v[TOTAL] = len(kept)
        return (x, legal, opts)

    def decide(self, state, live, board, prior=None):
        x, legal, opts = self.frame(state, live, board)
        if prior and prior.get('top') and (not prior.get('simulated')) and (prior.get('legal') == [opts[i] for i in np.flatnonzero(legal[0])]):
            return prior
        return self.score(x, legal, opts)

    def blind(self, state, live, board, foes, prior=None):
        t = perf_counter()
        foes = dict(foes)
        for pid in list(foes):
            if pid and pid not in self.match123.shown:
                foes[0] = foes.get(0, 0.0) + foes.pop(pid)
        frames = []
        try:
            for pid, weight in foes.items():
                if not pid:
                    continue
                self.restore()
                branch = self.branch()
                try:
                    seen = branch.play({'enemy': dict(action_type='switch', to_pet_id=pid)})
                    foe = dict(pet_id=seen['enemy']['pet_id'], hp=seen['enemy']['hp'], incoming=True)
                    x, legal, opts = branch.frame({**state, 'enemy': foe}, live, board)
                    frames.append((weight, x.copy(), legal.copy(), opts))
                except Exception as ex:
                    print('BLIND', pid, str(ex.args[:2]), file=sys.stderr, flush=True)
        finally:
            self.restore()
        if foes.get(0):
            gone = dict(pet_id=state['enemy']['pet_id'], hp=0)
            frames.append((foes[0], *self.waiting({**state, 'enemy': gone}, live, board)))
        require(frames, '对方换谁都没能模拟')
        weight = np.array([f[0] for f in frames], float)
        weight /= weight.sum()
        legal = frames[0][2]
        opts = frames[0][3]
        require(legal.any() and all(((f[2] == legal).all() for f in frames)), '没有可确认的动作')
        if prior and prior.get('top') and prior.get('simulated') and (prior.get('legal') == [opts[i] for i in np.flatnonzero(legal[0])]):
            return prior
        p, v = self.net(np.concatenate([f[1] for f in frames]), np.concatenate([f[2] for f in frames]), bp=False)
        probs = weight @ p
        require(np.isfinite(probs).all() and abs(probs.sum() - 1) < 0.001, '模型输出无效')
        top = [dict(opts[i], confidence=float(probs[i])) for i in (-probs).argsort() if legal[0, i]]
        return dict(top=top[:3], raw_policy=top, win_prob=float(1 + weight @ v.reshape(-1)) / 2, model_ms=elapsed(t), legal=[opts[i] for i in np.flatnonzero(legal[0])], simulated=len(frames))
