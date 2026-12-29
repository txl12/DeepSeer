import hashlib, math, json, os, queue, subprocess, sys, threading, time
from pathlib import Path
from journal import append
HERE = Path(__file__).resolve().parent
HUNG = 30

def key(a):
    return tuple((a.get(k) for k in ('action_type', 'skill_id', 'item_id', 'to_pet_id')))

def roster_skip(session, *, single=False):
    rt = session.rt
    pid = session.pre['enemy']['pet_id']
    if pid not in rt.trained:
        return f'{rt.names.get(pid, pid)}没学过，这手不推演'
    if single:
        return '只剩一招'
    unlearned = [k for k in rt.mine if k not in rt.trained]
    if unlearned:
        names = '、'.join((str(rt.names.get(k, k)) for k in unlearned))
        return f'我方{names}没学过，不推演'
    suits, _, notes = rt.gear
    for index, note in zip(suits, notes):
        if index < 0:
            suit = note.partition('，')[0].replace('套装 ', '', 1).removesuffix('（未建模）')
            if suit.endswith('没有认出'):
                return note.partition('套装')[0] + '没穿成套装备，这手不推演'
            return suit.removesuffix('套装') + '未建模，不推演'
    if session.board and session.candidates:
        public = session.candidates.get('other', ())
        unknown = [k for k in public if k not in rt.trained]
        missing = 6 - len(set(public) & rt.trained)
        if missing > 0:
            names = '、'.join((str(rt.names.get(k, k)) for k in unknown))
            return (names + '没学过，' if names else '对方名单') + f'差{missing}只不推演'

class Ticket:

    def __init__(self, number, reply, limit):
        self.number = number
        self.reply = reply
        self.sent = time.monotonic()
        self.until = self.sent + limit
        self.first = None
        self.verdict = None
        self.row = None

class Look:

    def __init__(self, logs, config):
        self.logs = Path(logs)
        self.config = config
        self.limit = float(config['seconds'])
        if not math.isfinite(self.limit) or self.limit <= 0:
            raise ValueError('推演时限无效')
        self.lock = threading.Lock()
        self.disk = threading.Lock()
        self.jobs = queue.Queue()
        self.current = None
        self.push_guard = None
        self.replies = 0
        self.proc = None
        self.dead = None
        self.up = False
        self.asked = None
        self.battle = None
        self.drafts = []
        self.latest = None
        self.retried = False
        self.thread = threading.Thread(target=self.loop, name='reviewer', daemon=True)
        self.thread.start()
        self.jobs.put(('open', None))

    def bind(self, session):
        flush = session.flush

        def locked():
            with self.disk:
                flush()
        session.flush = locked

    def cancel(self):
        with self.lock:
            self.current = None

    def skip(self, reply, session):
        if self.dead or not self.thread.is_alive():
            return '后台异常'
        reason = roster_skip(session, single=len(reply['legal']) < 2)
        if reason:
            return reason
        bag = (session.candidates or {}).get('own')
        if not session.board or not bag or len(bag) != 12:
            return '盲补' if reply.get('simulated') else '缺名单'
        return None

    def follow(self, line, reply):
        self.replies += 1
        since = self.asked
        if self.up and since and (time.monotonic() - since > HUNG):
            self.proc.kill()
        self.jobs.put(('frame', line))
        if reply.get('forecast_skip'):
            return
        if reply.get('type') != 'advice' or 'battle_id' not in reply or reply.get('phase') not in ('fight', 'replace') or (not reply.get('top')):
            return
        ticket = Ticket(self.replies, reply, self.limit)
        with self.lock:
            self.current = ticket
        self.jobs.put(('ask', ticket))

    def close(self):
        self.cancel()
        self.jobs.put(('close', None))
        self.thread.join(0.5)
        p = self.proc
        if p and p.poll() is None:
            try:
                p.stdin.close()
            except (OSError, ValueError):
                pass
            try:
                p.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                p.kill()

    def open(self):
        self.dead = self.asked = None
        self.up = False
        env = dict(os.environ, OMP_WAIT_POLICY='PASSIVE', OPENBLAS_NUM_THREADS='1')
        self.logs.mkdir(parents=True, exist_ok=True)
        with (self.logs / 'forecast.log').open('ab') as err:
            p = subprocess.Popen([sys.executable, '-X', 'utf8', '-Bu', str(HERE / 'simulate.py'), '--logs', str(self.logs), '--config', json.dumps(self.config)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=err, env=env, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NO_WINDOW)
        self.proc = p

        def listen():
            try:
                for line in p.stdout:
                    self.jobs.put(('row', (p, json.loads(line))))
                why = '后台退出'
            except ValueError:
                why = '后台回信损坏'
            self.jobs.put(('gone', (p, why)))
        threading.Thread(target=listen, name='reviewer-read', daemon=True).start()

    def send(self, line):
        try:
            self.proc.stdin.write(line.rstrip('\n').encode() + b'\n')
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass

    def loop(self):
        ticket = None
        while True:
            wait = max(0, ticket.until - time.monotonic()) if ticket and ticket.verdict is None else None
            try:
                kind, data = self.jobs.get(timeout=wait)
            except queue.Empty:
                self.settle(ticket, ticket.first, '超时' if self.up else '后台还在载入')
                continue
            try:
                if kind == 'close':
                    if ticket:
                        self.finish(ticket, '小窗关了')
                    return
                if kind == 'open':
                    self.open()
                elif kind == 'frame':
                    if ticket:
                        self.finish(ticket, '局面变了')
                    ticket = None
                    self.keep(data)
                    if not self.dead:
                        self.send(data)
                elif kind == 'ask':
                    ticket = data
                    if self.dead:
                        self.finish(ticket, self.dead)
                        ticket = None
                        continue
                    self.asked = self.asked or time.monotonic()
                    self.send(json.dumps(dict(type='reviewer', token=ticket.number, top=ticket.reply['top'][0], legal=ticket.reply['legal'])))
                elif kind == 'gone':
                    p, why = data
                    if p is not self.proc:
                        continue
                    p.kill()
                    why = f'{why} {p.wait()}'
                    if ticket:
                        self.finish(ticket, why)
                    ticket = None
                    if self.retried:
                        self.dead = why + '，本局重开过一次，不再推演'
                    else:
                        self.retried = True
                        self.open()
                        for line in [*self.drafts, self.latest]:
                            if line:
                                self.send(line)
                    self.note(why, '本局不再推演' if self.dead else '已重开')
                elif kind == 'row':
                    p, row = data
                    if p is not self.proc:
                        continue
                    self.up = True
                    if row.get('stage') != 1:
                        self.asked = None
                    if not ticket or row.get('token') != ticket.number:
                        continue
                    if 'error' in row:
                        self.finish(ticket, row['error'], row)
                        ticket = None
                    elif row['stage'] == 1:
                        ticket.first = row
                    else:
                        self.settle(ticket, row, '超时')
                        ticket.row = row
                        self.finish(ticket, None)
                        ticket = None
            except Exception as e:
                print('reviewer', repr(e), file=sys.stderr, flush=True)
                self.dead = self.dead or repr(e)
                if kind in ('open', 'frame', 'gone'):
                    self.note(self.dead, '本局不再推演')
                ticket = None

    def keep(self, line):
        message = json.loads(line)
        battle = (message.get('battle') or {}).get('battle_id') or (message.get('bp') or {}).get('session_id')
        if battle is not None and battle != self.battle:
            self.battle = battle
            self.drafts = []
            self.latest = None
            self.retried = False
            if self.dead:
                self.note(self.dead, '换局，重开')
                self.open()
        if 'bp' in message:
            self.drafts.append(line)
        elif 'battle' in message:
            self.latest = line

    def note(self, why, then):
        with (self.logs / 'forecast.log').open('a', encoding='utf-8') as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} 局 {self.battle} {why}，{then}\n")

    def settle(self, ticket, row, late):
        if ticket.verdict is not None:
            return
        now = time.monotonic()
        if row and row['stage'] == 2 and (now > ticket.until):
            row = ticket.first
        if row is None:
            old = ticket.reply['top']
            self.push(ticket, [dict(old[0], late=True), *old[1:]], '超时' if late == '超时' else '载入中')
            ticket.verdict = (False, late, None)
            return
        if not row['change']:
            self.push(ticket, ticket.reply['top'], '维持原推')
            ticket.verdict = (False, row['why'], row)
            return
        old = ticket.reply['top']
        top = [dict(row['move'], forecast=True), *[a for a in old if key(a) != key(row['move'])]][:len(old)]
        ticket.verdict = (True, None, row) if self.push(ticket, top, '改推') else (False, '局面变了', row)

    def push(self, ticket, top, result):
        message = dict(type='forecast', reply=ticket.number, battle_id=ticket.reply['battle_id'], turn=ticket.reply['turn'], top=top, forecast_result=result)
        with self.lock:
            if self.current is not ticket:
                return False
            payload = json.dumps(message, ensure_ascii=False, separators=(',', ':'))
            # OCR can advance even when the recorder sends no new frame
            # to cancel this ticket. Check again at the last output boundary.
            if self.push_guard is not None and not self.push_guard(ticket.reply):
                self.current = None
                return False
            print(payload, flush=True)
        return True

    def finish(self, ticket, why, row=None):
        if ticket.verdict is None:
            if why not in ('局面变了', '小窗关了'):
                note = '对方没学过' if '没学过' in str(why) else '后台异常'
                self.push(ticket, ticket.reply['top'], note)
            ticket.verdict = (False, why, ticket.first)
        changed, reason, used = ticket.verdict
        last = ticket.row or row or used or {}
        top = ticket.reply['top'][0]
        record = dict(kind='forecast', turn=ticket.reply['turn'], phase=ticket.reply['phase'], original=top, final=used['move'] if changed else top, changed=changed, reason=reason, used_stage=used.get('stage') if used else None, seconds=last.get('at') - ticket.sent if last.get('at') else None, first_seconds=ticket.first['at'] - ticket.sent if ticket.first else None, **{k: last[k] for k in ('stage', 'sim_seconds', 'scores', 'raw', 'delta', 'se', 'paired', 'particles', 'branches', 'mix', 'blind') if k in last})
        if ticket.first is not None:
            record['first_scores'] = ticket.first['scores']
        with self.disk:
            append(self.logs, ticket.reply['battle_id'], [record])
