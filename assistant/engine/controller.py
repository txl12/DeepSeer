"""One cancellable input thread inside the assistant's own inference worker."""
import ctypes as c
from ctypes import wintypes as w
import time
import threading
from pathlib import Path

from action_reload import Halt, DraftNotice, BlockedInput, MouseBusy, ReloadGate, ordinary_user

# A staged input generation has its own imports. The inference process keeps
# the original modules, session, input thread and C# protocol bindings.
if __package__:
    from . import client_scale
    from .control_panel import dock_if_covering
    from .occlusion import fold_draft_panel, occluded
    from .autobattle import DRAFT, RoundSync, display_round, plan_for, receipt
    from .medicine_icons import RECOMMENDED, TAB_X, medicine_tab, tab_point, locate_icon, load_cache
    from .seer_catalog import load_fifths

    from .vision import (SIZE, SKILLS, View, bar, competitive, countdown, draft_board,
                        draft_slot, medicine, draft_dialog, draft_question, draft_observation, practice_banner,
                        practice_label, ranked_button, ranked_label, result_dialog, result_panel, visible_round)
    from . import vision
else:
    import client_scale
    from control_panel import dock_if_covering
    from occlusion import fold_draft_panel, occluded
    from autobattle import DRAFT, RoundSync, display_round, plan_for, receipt
    from medicine_icons import RECOMMENDED, TAB_X, medicine_tab, tab_point, locate_icon, load_cache
    from seer_catalog import load_fifths

    from vision import (SIZE, SKILLS, View, bar, competitive, countdown, draft_board,
                        draft_slot, medicine, draft_dialog, draft_question, draft_observation, practice_banner,
                        practice_label, ranked_button, ranked_label, result_dialog, result_panel, visible_round)
    import vision

F8, F9 = 0x77, 0x78
ROUND_POLL = .32
ROUND_RECT = (737, 74, 860, 112)
IDLE_RECHECK = 1.6
FOCUS_STABLE = .25
MOUSE_STABLE = .25


# The sequence is scoped to one recorder-confirmed result, never to an
# arbitrary generic modal. Later verified screens retire earlier ones.
SETTLE_PAGES = ('战斗结果', '结算提示', '匹配大厅')
SETTLE_RETRY_AFTER = 1.2


def same_button(first, second):
    return max(abs(a - b) for a, b in zip(first, second)) <= 5


class SettlementProgress:
    def __init__(self, *, ranked=False, retry=True):
        self.ranked = ranked
        self.retry = retry
        self.clear()

    def clear(self):
        self.stage = -1
        self.attempts = {}
        self.acknowledged = set()
        self.visual_card = None
        self.ranked_lobby = False

    def advance(self, page, note):
        stage = SETTLE_PAGES.index(page)
        if stage < self.stage:
            return False
        self.stage = stage
        for prior in SETTLE_PAGES[:stage]:
            if prior in self.attempts and prior not in self.acknowledged:
                self.acknowledged.add(prior)
                note(f'{prior}已由后续页面确认通过')
        return True


class Pilot:
    def __init__(self, root, queue_match=False, *, desktop=None, threaded=True, pp_caps=None,
                 pet_names=None, move_names=None):
        self.root = Path(root) / '.autobattle'
        self.root.mkdir(exist_ok=True)
        self.lobby_only = queue_match == 'lobby-only'
        self.logfile = self.root / ('lobby.log' if self.lobby_only else 'sports.log')
        if self.logfile.exists() and not self.lobby_only:
            self.logfile.replace(self.root / 'previous.log')
        self.logfile.write_text('', encoding='utf-8')
        self.lock = threading.Lock()
        self.pause_lock = threading.RLock()
        self.stop = threading.Event()
        self.pending = None
        self.sent = {}
        self.confirmed = set()
        self.unverified = {}
        self.status = ''
        self.bound = None
        self.paused = False
        self.focus_suspended = False
        self.focus_since = None
        self.mouse_wait = False
        self.mouse_since = None
        self.mouse_position = None
        self.practice_panel = queue_match in ('practice-panel', 'practice-panel-manual')
        self.manual_first = queue_match in ('panel', 'practice-panel-manual')
        self.panel_mode = queue_match == 'panel' or self.practice_panel
        self.single_game = queue_match in ('ranked-one', 'practice-one')
        self.ranked_loop = queue_match in ('ranked-loop', 'ranked-two', 'ranked-one')
        self.limited_mode = {'practice-one': 'practice-match', 'practice-two': 'practice-match',
                             'ranked-one': 'ranked-loop', 'ranked-two': 'ranked-loop'}.get(queue_match)
        self.queue_limit = 1 if self.single_game else 2 if self.limited_mode else None
        self.queue_claims = 0
        self.restore_sent_at = 0
        self.restore_seen_lobby = False
        self.single_practice = queue_match == 'practice-match'
        self.match_name = '排位赛' if self.ranked_loop else '练习赛'
        self.loop_name = '连续排位' if self.ranked_loop else '连续练习'
        self.next_mode = 'ranked-loop' if self.ranked_loop else 'practice-match'
        practice_loop = queue_match in ('practice-loop', 'practice-one', 'practice-two')
        self.loop = self.ranked_loop or practice_loop or self.panel_mode
        self.auto_play = queue_match != 'panel' and not self.lobby_only
        self.auto_next = ((self.ranked_loop or practice_loop) and not self.single_game) or self.practice_panel
        self.queue_match = False if self.manual_first or self.lobby_only else self.next_mode if self.loop else queue_match
        self.play_after = 0
        self.next_after = 0
        self.menu_epoch = 0
        self.next_card_check = 0
        self.menu_lock = threading.RLock()
        self.resume_held = False
        self.pet_names, self.move_names = pet_names or {}, move_names or {}
        self.info = ('等待选人或战斗数据', '', '')
        self.finished = set()
        self.queued_until = 0
        self.settle_until = 0
        self.winner = None
        self.settled_pages = SettlementProgress(ranked=self.ranked_loop, retry=not self.lobby_only)
        self.planner = plan_for
        self.check_receipt = receipt
        self.pp_caps = pp_caps
        self.fifths = load_fifths(self.root)
        self.started = False
        self.session = None
        self.practice_bid = None
        self.timeout_context = None
        self.timeout_sent = set()
        self.timeout_acknowledged = set()
        self.timeout_poll = 0
        self.next_notice_check = 0
        self.notice_blocking = False
        self.notice_epoch = None
        self.draft_stage = -1
        self.timeout_seq = 0
        self.timeout_waiting = False
        self.sync = RoundSync()
        self.next_read = 0
        self.idle_frame = None
        self.idle_until = 0
        self.reported_gap = ''
        self.notice_enabled = True
        self.blocked = ''
        self.desk = desktop if desktop is not None else Desktop(mouse=True)
        self.desk.sample_round = self.sync.sample
        self.desk.on_cover = self.suspend_cover
        self.cover_count = 0
        mode = (f'{self.loop_name}赛，F9 暂停' if self.loop else '练习赛匹配' if queue_match == 'practice-match'
                else '竞技匹配' if queue_match else '手动开局')
        self.note('仅退出已核实的积分页，不匹配、不出招，F9 取消' if self.lobby_only else
                  '排位赛限一局 · 影响段位和积分，自动下一局已关，F9 暂停' if queue_match == 'ranked-one' else
                  '练习赛限一局 · 不匹配排位，自动下一局已关，F9 暂停' if queue_match == 'practice-one' else
                  '排位赛限两局 · 影响段位和积分，F9 暂停' if self.queue_limit and self.ranked_loop else
                  '练习赛限两局 · 仅清理启动时的旧排位积分页，不匹配排位，F9 暂停' if self.queue_limit else
                  '练习赛专用面板，请手动开始首局练习赛' if self.practice_panel and self.manual_first else
                  '练习赛专用自动面板，等待游戏窗口' if self.practice_panel else
                  '只显示建议，首局请手动开始' if self.panel_mode else '助手已就绪，使用鼠标点击，等待' + mode)
        self.thread = None
        if threaded:
            self.thread = threading.Thread(target=self.run, daemon=True, name='DeepSeer input')
            self.thread.start()
            if self.panel_mode:
                threading.Thread(target=self.open_panel, daemon=True, name='DeepSeer controls').start()

    def open_panel(self):
        try:
            from control_panel import show
            show(self)
        except Exception as exc:
            self.note('控制面板异常，自动操作停止 · ' + type(exc).__name__)
        finally:
            self.close()

    def configure(self, *, play=None, next_game=None):
        """Only the in-process panel changes these flags. Neither switch resumes F9."""
        if not self.panel_mode or self.stop.is_set():
            return
        if play is not None and self.auto_play != play:
            self.play_after = time.perf_counter()
            self.cancel()
            self.auto_play = bool(play)
            if not self.paused:
                self.note('自动出招已开，等待新建议' if play else '自动出招已关')
        with self.menu_lock:
            if next_game is not None and self.auto_next != next_game:
                self.next_after = time.perf_counter()
                self.auto_next = bool(next_game)
                self.menu_epoch += 1
                # Do not forget a matching click that already went out.
                self.queue_match = ('practice-match' if self.practice_panel and not self.manual_first and self.auto_next
                                    and not self.started and not self.session and not self.finished
                                    and not self.queued_until else False)
                self.settle_until = 0
                if not self.paused:
                    self.note('本局结束后仅续练习赛' if next_game else '自动下一局已关')

    def note(self, text):
        # stdout is reserved for the JSON protocol used by the C# assistant.
        with self.lock:
            if text == self.status:
                return
            self.status = text
            try:
                with self.logfile.open('a', encoding='utf-8') as out:
                    out.write(time.strftime('%H:%M:%S ') + text + '\n')
            except OSError:
                pass

    def cancel(self):
        self.pending = None
        self.blocked = ''

    def duplicate_group(self, msg):
        # The recorder can repeat the whole 12-pet snapshot while the group
        # is being clicked. Interrupt the group only if its board changed.
        job = self.pending
        if not job or job[0].phase not in DRAFT or msg.get('type') != 'bp_snapshot':
            return False
        plan = job[0]
        bp = msg.get('bp') or {}
        if (msg.get('source') == 'screen' or bp.get('rule_mode') != 'sports'
                or bp.get('partial') or bp.get('missing')
                or bp.get('session_id') != plan.battle or bp.get('phase') != plan.phase):
            return False
        bag = bp.get('opponent_pool' if plan.phase == 'ban' else 'my_bag', [])
        grid = {p.get('slot'): p.get('catch_time') for p in bag}
        picked = set(bp.get('my_bans' if plan.phase == 'ban' else 'my_lineup') or [])
        if plan.phase == 'starter' and bp.get('my_starter'):
            return False
        return (len(grid) == 12 and picked.isdisjoint(plan.ids)
                and all(grid.get(s) == key for s, key in zip(plan.slots, plan.ids)))

    def stale(self, msg):
        if not self.finished:
            return False
        if msg.get('type') == 'bp_snapshot':
            return msg['bp'].get('session_id') in self.finished
        if msg.get('type') == 'battle_snapshot':
            return msg['battle'].get('battle_id') in self.finished
        return False

    def before(self, msg):
        if self.stale(msg):
            return
        # Revoke menu input before inference, including in-flight OCR.
        if msg.get('type') in ('bp_snapshot', 'battle_snapshot', 'source_lost'):
            with self.menu_lock:
                if self.stale(msg):  # A score check may have retired this match.
                    return
                self.menu_epoch += 1
                self.next_card_check = time.perf_counter() + 5
                self.queue_match = False
                self.settle_until = 0
                self.started = True
                self.timeout_context = None  # revoke before any inference
        if not self.duplicate_group(msg):
            self.cancel()

    def pause(self, reason):
        with self.pause_lock:
            # Manual pause or error is latched. Regaining focus cannot clear it.
            self.resume_held = self.desk.down(F8)
            self.focus_suspended = False
            self.focus_since = None
            self.mouse_wait = False
            self.mouse_since = self.mouse_position = None
            self.paused = True
            if not self.loop:
                self.queue_match = False
            self.cancel()
            self.note('暂停 · ' + reason)

    def suspend_cover(self):
        if not self.paused:
            self.cover_count += 1
            self.suspend_focus(f'游戏客户区被遮挡或可见性未核实（第 {self.cover_count} 次）')

    def suspend_focus(self, reason=None):
        with self.pause_lock:
            # Temporary interruption only. Revoke pending input immediately; keep
            # the original HWND, sent receipts and session/queue ownership.
            if self.paused:
                return
            self.paused = True
            self.focus_suspended = True
            self.focus_since = None
            self.resume_held = self.desk.down(F8)
            self.cancel()
            describe = getattr(self.desk, 'suspension_reason', None)
            reason = reason or (describe(self.bound) if describe else '游戏失焦或尺寸改变')
            self.idle_frame = None
            self.sync.candidate = None
            self.note(f'临时暂停 · {reason}，返回原窗口后自动恢复')

    def resume(self, current, *, manual=False):
        with self.pause_lock:
            # A UI/error pause can appear after _tick selected auto-resume.
            # Recheck the kind of pause inside the same lock as pause().
            if not self.paused or (not manual and not self.focus_suspended):
                return
            if manual and self.resume_held:
                return
            # Only fresh inference acquired after this boundary may dispatch.
            self.cancel()
            self.play_after = time.perf_counter()
            self.focus_suspended = False
            self.focus_since = None
            self.paused = False
            self.bound = current
            # Result was previously verified by the recorder. Re-open the
            # bounded visual observation window; do not extend queue receipt.
            if self.settle_until and self.winner in ('player','enemy','draw'):
                self.settle_until = time.perf_counter() + 45
            prefix = '已恢复' if manual else '原游戏窗口已恢复'
            self.note(prefix + ('，等待新建议' if self.auto_play else '，仅显示建议'))

    def defer_mouse(self, reason):
        with self.pause_lock:
            if self.paused or self.stop.is_set():
                return
            self.mouse_wait = True
            self.mouse_since = self.mouse_position = None
            self.note(str(reason) + '，空闲后重新验证')

    def mouse_ready(self):
        if not self.mouse_wait:
            return True
        sample = self.desk.mouse_idle_sample()
        now = time.perf_counter()
        if sample is None or sample != self.mouse_position:
            self.mouse_position = sample
            self.mouse_since = now if sample is not None else None
            return False
        if self.mouse_since is None or now - self.mouse_since < MOUSE_STABLE:
            return False
        self.mouse_wait = False
        self.mouse_since = self.mouse_position = None
        self.note('鼠标已空闲，重新验证当前操作')
        return True

    def close(self):
        self.stop.set()
        self.cancel()
        if self.thread and self.thread != threading.current_thread():
            self.thread.join(timeout=1)

    def observe(self, msg, result, received):
        # Synchronous, small and fail-closed. No Windows calls on the model thread.
        try:
            if self.stale(msg):
                return
            if self.duplicate_group(msg):
                self.capture_draft_timeout(msg)
                self.notice_epoch = self.menu_epoch
                return
            self.cancel()
            if self.panel_mode and msg.get('type') in ('bp_snapshot', 'battle_snapshot'):
                from panel_info import describe
                self.info = describe(msg, result, self.pet_names, self.move_names)
            self._observe(msg, result, received)
        except Exception as error:
            self.pause('自动操作异常 · ' + type(error).__name__)

    def present(self, msg, result):
        shown = display_round(msg, result)
        if (msg.get('type') == 'battle_snapshot' and shown.get('type') == 'advice'
                and self.session == (False, shown.get('battle_id'))):
            latest = max(self.sync.data, self.sync.screen)
            if shown.get('turn', 0) < latest:
                return dict(type='stop', turn=latest, battle_id=shown['battle_id'],
                            status=self.sync.gap or f'第 {latest} 回合，已忽略旧建议', curve=[])
        return shown

    def forecast_current(self, reply):
        if self.loop and (self.stop.is_set() or self.session != (False, reply.get('battle_id'))):
            return False
        # Look receives the displayed server turn. Never compare its dense
        # record_turn to OCR or carry this single match's clock into later games.
        if self.session != (False, reply.get('battle_id')):
            return True
        return (not self.stop.is_set()
                and reply.get('turn', 0) >= max(self.sync.data, self.sync.screen))

    def finish_match(self, msg, result, received):
        battle = msg.get('battle') or {}
        bid = battle.get('battle_id')
        outcome = battle.get('result')
        if not self.loop:
            self.note('通信中断，托管停止' if msg.get('type') == 'source_lost' else '本局结束，托管停止')
            self.stop.set()
            return
        reason = None
        if msg.get('type') == 'source_lost':
            if self.session:
                stage = '选人中' if self.session[0] else '对局中'
            else:
                stage = '结算后' if self.finished and not self.queued_until else '等待开局时'
            reason = stage + '通信中断'
        elif (msg.get('type') != 'battle_snapshot' or msg.get('source') == 'screen'
              or battle.get('rule_mode') != 'sports'):
            reason = '结算来源或模式未核实'
        elif not self.session or self.session[0]:
            reason = '未绑定本局战斗，无法核实结算'
        elif bid != self.session[1] or (result.get('type') == 'end' and result.get('battle_id') != bid):
            reason = '结算局号不一致'
        elif not isinstance(outcome, dict) or outcome.get('winner') not in ('player', 'enemy', 'draw'):
            reason = '缺少有效胜负结果'
        elif result.get('type') != 'end':
            reason = '缺少结束回执'
        if reason:
            self.note(reason + f'，{self.loop_name}已停止')
            self.stop.set()
            return
        self.retire_match(bid, outcome['winner'])
        if not (self.auto_next or self.single_game) or received < self.next_after:
            self.settle_until = 0
            self.note('本局已结束，等待手动开局' if not self.paused else '暂停 · 本局已结束')
            return
        if self.focus_suspended:
            self.note(f'临时暂停 · {self.match_name}第 {len(self.finished)} 局已结算，返回原窗口后自动恢复')
        elif self.paused:
            self.note(f'暂停 · {self.match_name}第 {len(self.finished)} 局已结算，保持暂停，按 F8 恢复')
        else:
            self.note(f'{self.match_name}第 {len(self.finished)} 局已结算，等待结果画面')
        self.settle_until = time.perf_counter() + 45

    def retire_match(self, bid, winner):
        """Under menu_lock, discard old action state before enabling settlement."""
        if bid is not None:
            self.finished.add(bid)
        self.cancel()
        self.session = None
        self.practice_bid = None
        self.timeout_context = None
        self.timeout_sent.clear()
        self.timeout_acknowledged.clear()
        self.draft_stage = -1
        self.timeout_seq = 0
        self.timeout_waiting = False
        self.next_notice_check = 0
        self.notice_blocking = False
        self.started = False
        self.queue_match = False
        self.queued_until = 0
        self.restore_sent_at = 0
        self.restore_seen_lobby = False
        self.sent = {}
        self.confirmed.clear()
        self.unverified.clear()
        self.sync = RoundSync()
        self.desk.sample_round = self.sync.sample
        self.next_read = 0
        self.winner = winner
        self.settled_pages.clear()
        self.info = ('本局已结束', '', '')

    def recover_ranked_card(self):
        """Detect a stranded final score. Do not manufacture a server receipt."""
        cleanup = (self.queue_limit and not self.queue_claims and self.session is None)
        if self.single_game and not self.queue_claims:
            return False  # Never accept an old score as the authorized single game.
        if (not (self.ranked_loop or cleanup or self.lobby_only)
                or not (self.auto_next or self.lobby_only or self.single_game) or self.queued_until
                or self.pending or self.settle_until or time.perf_counter() < self.next_card_check):
            return False
        session, epoch = self.session, self.menu_epoch
        if session is None:
            if self.started or self.finished or (not self.lobby_only and self.queue_match != self.next_mode):
                return False
        elif self.lobby_only or session[0] or not self.started or not self.sync.gap:
            return False
        self.next_card_check = time.perf_counter() + .75

        def verify():
            self.check_window()
            if (self.session != session or self.menu_epoch != epoch or self.pending
                    or not (self.auto_next or self.lobby_only or self.single_game)
                    or self.queued_until or self.settle_until):
                raise Halt()

        verify()
        card = self.desk.ranked_card_evidence(self.desk.frame(verify))
        if not card or (session and card[2] != self.sync.screen):
            return False
        for _ in range(2):
            time.sleep(.45)
            verify()
            if self.desk.ranked_card_evidence(self.desk.frame(verify)) != card:
                return True  # Reobserve from scratch, no input on this tick.
        with self.menu_lock:
            verify()
            self.retire_match(session[1] if session else None, card[0])
            self.settled_pages.visual_card = card
            self.settle_until = time.perf_counter() + 45
        self.note(('缺结束回执' if session else '启动时检测到上局积分页')
                  + f'，已核实第 {card[2]} 回合排位积分页三帧，等待结算复核')
        return True

    def _observe(self, msg, result, received):
        if self.stop.is_set():
            return
        kind = msg.get('type')
        if kind in ('bp_snapshot', 'battle_snapshot') and msg.get('source') != 'screen':
            for key, plan in self.sent.copy().items():
                if key not in self.confirmed:
                    verdict = self.check_receipt(plan, msg)
                    if verdict:
                        # Missing a receipt is NOT an acknowledgement. Keep the
                        # sent key (never send it again), but accept a later
                        # corrected history row. Deduplicate repeated gap notes.
                        if verdict.endswith('，未核实'):
                            if key in self.unverified:
                                continue
                            self.unverified[key] = verdict
                        else:
                            self.confirmed.add(key)
                            self.unverified.pop(key, None)
                        self.note(f'{plan.phase} {plan.server_round or plan.turn} {plan.label} · {verdict}')
        if kind == 'source_lost' or result.get('type') == 'end' or (msg.get('battle') or {}).get('result'):
            with self.menu_lock:
                self.finish_match(msg, result, received)
            return
        if kind not in ('bp_snapshot', 'battle_snapshot'):
            return
        # Any actual draft or battle rules out starting a second match.
        self.started = True
        self.queue_match = False
        draft = kind == 'bp_snapshot'
        data = msg['bp' if draft else 'battle']
        if data.get('rule_mode') != 'sports' or msg.get('source') == 'screen':
            if self.loop:
                self.stop.set()
                self.note(f'模式或来源不明确，{self.loop_name}已停止')
            else:
                self.note('模式未确认为竞技，跳过')
            return
        bid = data.get('session_id' if draft else 'battle_id')
        if not bid:
            if self.loop:
                self.stop.set()
                self.note(f'缺少局号，{self.loop_name}已停止')
            return
        if (self.loop or self.single_practice) and self.session is None:
            manual = (self.panel_mode and not self.queued_until and
                      (not self.practice_panel or (self.manual_first and not self.finished)))
            if not manual and (not self.queued_until or received > self.queued_until):
                self.stop.set()
                self.note(f'未核实本次{self.match_name}匹配，托管已停止')
                return
            # Automatic entry is certified by our own practice queue claim.
            # Explicit manual-practice mode is the user's practice-only opt-in,
            # not inferred from the ambiguous sports field of a generic panel.
            if not self.ranked_loop and (not manual or (self.practice_panel and self.manual_first)):
                self.practice_bid = bid
            self.queued_until = 0
            self.next_notice_check = 0  # The first in-match prompt can appear immediately.
            if self.restore_sent_at:
                self.note('精灵恢复确认后收到本局数据，不再重复本局匹配')
            if not self.paused:
                self.note('已收到手动开局数据' if manual else f'已收到{self.match_name}第 {len(self.finished) + 1} 局数据')
        if self.session is not None:
            was_draft, old_id = self.session
            if bid != old_id or (draft and not was_draft):
                if self.loop:
                    reason = '对局局号变化' if bid != old_id else '战斗中收到选人数据'
                    self.note(reason + f'，未收到本局结束回执，{self.loop_name}已停止')
                else:
                    self.note('对局已变化，托管停止')
                self.stop.set()
                return
        self.session = (draft, bid)
        self.capture_draft_timeout(msg)
        self.notice_epoch = self.menu_epoch
        if not draft:
            if not self.sync.snapshot(data):
                self.note('回合数据倒退或不完整，忽略本次建议')
                return
            if self.sync.gap:
                # Preserve a genuinely new, valid, unsent recommendation at
                # its original receive time. OCR may have been wrong; only the
                # input thread can prove the screen has recovered.
                self.note(self.sync.gap)
        if self.paused or not self.auto_play or received < self.play_after:
            return
        if result.get('type') != 'advice':
            self.note(result.get('status', '等待决策'))
            return
        if (not draft and result.get('top') and result['top'][0].get('action_type') == 'pass'):
            self.note(f'fight {self.sync.data} · 模型建议空过，等待结算')
            return
        reasons = []
        plan = self.planner(msg, result, pp_caps=self.pp_caps, fifths=self.fifths, reasons=reasons)
        if not plan:
            stage = '选人' if draft else f'第 {self.sync.data} 回合'
            reason = reasons[0] if reasons else '快照、合法动作或槽位不完整'
            self.note(f'{stage} 跳过 · {reason}')
            return
        if plan.key in self.sent:
            return
        if plan.phase == 'starter' and self.draft_stage != DRAFT.index('starter'):
            self.note('首发阶段已推进，忽略迟到的建议')
            return
        self.pending = (plan, received, bool(self.sync.gap) and not draft)

    def capture_draft_timeout(self, msg):
        # An informational notice is independent of a model choice. The
        # recorder must still establish the phase and session, but a missing
        # roster is not an invitation to select anything behind the modal.
        bp = msg.get('bp') or {}
        source = msg.get('source')
        bid = bp.get('session_id')
        phase = bp.get('phase')
        self.timeout_context = None
        if (msg.get('type') != 'bp_snapshot' or phase not in DRAFT
                or bp.get('rule_mode') != 'sports' or not bid
                or self.session != (True, bid)):
            return
        stage = DRAFT.index(phase)
        seq = source.get('seq') if isinstance(source, dict) else None
        if stage < self.draft_stage or (type(seq) is int and seq < self.timeout_seq):
            return  # delayed earlier phases cannot reopen the notice scope
        self.draft_stage = stage
        if type(seq) is not int or seq <= 0:
            return
        self.timeout_seq = seq
        if phase == 'starter' and self.practice_bid == bid:
            self.timeout_context = (bid, seq)
            self.timeout_poll = 0

    def poll_draft_timeout(self):
        context = self.timeout_context
        if not context or not self.auto_play:
            return False
        if time.perf_counter() < self.timeout_poll and (not self.pending or self.timeout_waiting):
            return self.timeout_waiting
        self.timeout_poll = time.perf_counter() + ROUND_POLL
        bid = context[0]

        def verify():
            self.check_window()
            if (not self.auto_play or self.timeout_context is not context
                    or self.session != (True, bid) or self.practice_bid != bid):
                raise Halt()

        def claim():
            if bid in self.timeout_sent:
                raise Halt()
            self.timeout_sent.add(bid)

        def acknowledge():
            verify()
            self.timeout_acknowledged.add(bid)

        try:
            self.timeout_waiting = self.desk.draft_timeout_once(
                verify, self.note, bid in self.timeout_sent,
                bid in self.timeout_acknowledged, claim, acknowledge)
        except MouseBusy as reason:
            self.defer_mouse(reason)
            self.timeout_waiting = True
        except BlockedInput as reason:
            self.pause(str(reason) or '选人超时提示被遮挡')
            self.timeout_waiting = True
        return self.timeout_waiting

    def check_window(self):
        if self.stop.is_set() or self.paused:
            raise Halt()
        if self.desk.down(F9):
            self.pause('F9')
            raise Halt()
        if self.bound != self.desk.window():
            self.suspend_focus()
            raise Halt()

    def poll_notice(self):
        """Inspect blocked screens on the input thread, even without a plan."""
        observe = getattr(self.desk, 'priority_notice', None)
        scope, epoch = self.session, self.menu_epoch
        if (not observe or not scope or not self.auto_play or not self.started
                or self.notice_epoch != epoch
                or not (self.ranked_loop or self.practice_bid == scope[1])
                or self.lobby_only or self.timeout_context is not None):
            return False
        if scope[0] and self.draft_stage < DRAFT.index('starter'):
            return False
        now = time.perf_counter()
        if now < self.next_notice_check and (self.notice_blocking or not self.pending):
            return self.notice_blocking

        def verify():
            self.check_window()
            if (self.menu_epoch != epoch or self.session is not scope
                    or not self.auto_play or not self.started):
                raise Halt()
            return True

        verify()
        try:
            self.notice_blocking = observe(verify, self.note, scope)
            verify()
            self.next_notice_check = now + ROUND_POLL
            return self.notice_blocking
        except MouseBusy as reason:
            self.defer_mouse(reason)
        except BlockedInput as reason:
            self.pause(str(reason) or '游戏提示被遮挡')
        return True

    def queue_blocked(self):
        # Both the menu entry and the final guard before DOWN must agree
        # with the original launch mode and unspent matching budget.
        return self.queue_limit is not None and (
            len(self.finished) >= self.queue_limit or self.queue_claims >= self.queue_limit
            or self.queue_match != self.limited_mode
            or self.next_mode != self.limited_mode)

    def guard(self, job=None):
        self.check_window()
        if self.lobby_only:
            raise Halt()
        if job is None:
            if (self.root / 'hold-match').exists():
                raise Halt()
            if self.queue_blocked():
                raise Halt()
            if self.started or not self.queue_match or (self.panel_mode and not self.auto_next):
                raise Halt()
        elif (not self.auto_play or job is not self.pending or self.sync.gap
              or job[1] < self.play_after or time.perf_counter()-job[1] > 20
              or (job[0].phase == 'starter' and
                  (self.draft_stage != DRAFT.index('starter')
                   or self.session != (True, job[0].battle)))):
            raise Halt()
        return True

    def monitor(self, expected=None):
        # The recorder may be silent for a whole turn. Keep checking on the
        # input thread without writing extra responses into the model protocol.
        if not self.session or self.session[0] or not self.sync.data:
            return
        now = time.perf_counter()
        if now < self.next_read:
            return
        self.next_read = now + ROUND_POLL

        clock = self.sync

        def idle():
            self.check_window()
            if self.pending is not expected or self.sync is not clock:
                raise Halt()

        image = self.desk.frame(idle)
        # Only skip idle OCR after two actual samples agree with the recorder.
        # Never fabricate a sample or reuse a reading to authorize input.
        stamp = None
        if expected is None and hasattr(image, 'crop'):
            stamp = (clock, clock.data, image.crop(ROUND_RECT).tobytes())
            if (clock.screen == clock.candidate == clock.data and
                    stamp == self.idle_frame and now < self.idle_until):
                return
        self.idle_frame = None
        shown = self.desk.read_turn(image, idle)
        if stamp and shown == clock.screen == clock.candidate == clock.data:
            self.idle_frame = stamp
            self.idle_until = now + IDLE_RECHECK

    def show_gap(self):
        active = self.bound and not self.paused and not self.stop.is_set()
        gap = (self.sync.gap or self.blocked) if active else ''
        if gap and self.desk.window() != self.bound:
            gap = ''
        if not gap and not self.reported_gap:
            return
        if gap != self.reported_gap:
            self.reported_gap = gap
            if gap:
                self.note(gap)
        if self.notice_enabled:
            try:
                self.desk.show_gap(self.bound, gap)
            except OSError:
                self.notice_enabled = False
                self.note('无法显示回合提示，仍在核对画面')

    def claim(self, job):
        # Called after DOWN. A switch can cancel subsequent clicks but cannot
        # undo this one. Record it even if the pending job was just revoked.
        plan = job[0]
        if plan.battle in self.finished or plan.key in self.sent:
            raise Halt()
        self.sent[plan.key] = plan

    def claim_queue(self):
        # DOWN was sent. Record it even if the user disabled requeue during
        # the mouse release. All pre-DOWN checks run in the gesture guard.
        # Count the actual DOWN, even if no subsequent receipt ever arrives.
        self.queue_claims += 1
        self.next_notice_check = 0
        self.queued_until = time.perf_counter() + 150
        self.queue_match = False
        if self.queue_limit:
            self.note(f'{self.match_name}匹配已发送 {self.queue_claims}/{self.queue_limit}，等待回执')

    def try_practice_restore(self, guard):
        restore = getattr(self.desk, 'restore_practice', None)
        if (self.ranked_loop or self.restore_sent_at or not self.pet_names or not restore
                or self.next_mode != 'practice-match'):
            return False

        def claim():
            # A previous timed-out launch may have left this exact prompt up.
            # Its confirmation can itself start the draft. Wait for the result
            # before permitting the new launch's only matching click.
            self.restore_sent_at = time.perf_counter()
            if not self.queued_until:
                self.queue_match = False
                self.queued_until = self.restore_sent_at + 150
            self.note('练习赛精灵恢复已发送一次确认，等待核实大厅或选人')

        return restore(guard, claim, self.pet_names)

    def poll_queue_notice(self):
        """Observe a claimed queue or the outcome of a pre-existing restore prompt."""
        if not self.queue_claims and not self.restore_sent_at:
            return
        now = time.perf_counter()
        if now < self.next_notice_check:
            return
        self.next_notice_check = now + ROUND_POLL
        deadline, epoch = self.queued_until, self.menu_epoch
        sent = False

        def verify():
            self.check_window()
            if (self.started or self.session or self.queue_match or self.menu_epoch != epoch
                    or self.queued_until != deadline or time.perf_counter() >= deadline):
                raise Halt()

        def claim():
            nonlocal sent
            sent = True
            self.note('6V6 排位未开放，已发送一次确认，等待核实大厅')

        lobby = False
        try:
            verify()
            if self.ranked_loop:
                dismiss = getattr(self.desk, 'dismiss_ranked_closed', None)
                if dismiss:
                    lobby = dismiss(verify, claim)
            elif self.restore_sent_at:
                if (not self.restore_seen_lobby and now - self.restore_sent_at >= 5
                        and self.desk.restored_lobby(verify)):
                    with self.menu_lock:
                        verify()
                        self.restore_seen_lobby = True
                        if not self.queue_claims and self.single_game:
                            self.queued_until = 0
                            self.queue_match = self.next_mode
                            self.note('恢复提示已消失，双帧核实练习赛大厅，重新核对唯一匹配入口')
                        elif (self.limited_mode == 'practice-match' and self.queue_limit == 2
                              and self.queue_claims == 1 and not self.finished and self.auto_next):
                            # A verified restore-only attempt still costs one DOWN.
                            # Spend only the remaining request, never refund the first.
                            self.queued_until = 0
                            self.queue_match = self.next_mode
                            self.note('已核实恢复后仍在练习赛大厅，仅余一次匹配，重新核对入口')
                        else:
                            self.note('恢复提示已消失，已核实练习赛大厅，等待原匹配回执，不重复匹配')
            elif not self.try_practice_restore(verify):
                observe = getattr(self.desk, 'practice_queue_notice', None)
                if observe and observe(verify):
                    verify()
                    self.note('练习赛被精灵状态恢复提示挡住，等待人工决定，不自动确认或重排')
        except MouseBusy as reason:
            self.defer_mouse(reason)
        except BlockedInput as reason:
            self.pause(str(reason) or '排位提示被遮挡')
        finally:
            # DOWN consumes this dismissal even if focus or OCR is lost. A
            # rejected queue is never refunded and never counts as a result.
            if sent:
                with self.menu_lock:
                    self.queued_until = 0
                    self.queue_match = self.auto_next = False
                    self.stop.set()
                self.note('6V6 排位未开放，' + ('已核实返回大厅' if lobby else '未核实返回大厅')
                          + '，停止托管，不再匹配')

    def settle(self):
        deadline = self.settle_until
        epoch = self.menu_epoch

        def verify():
            self.check_window()
            if (self.started or self.settle_until != deadline
                    or self.menu_epoch != epoch or not (self.auto_next or self.lobby_only or self.single_game)
                    or (self.lobby_only and not self.settled_pages.visual_card)):
                raise Halt()
            if time.perf_counter() >= deadline:
                self.pause(f'未能确认结算或{self.match_name}大厅，检查画面后按 F8 重试')
                raise Halt()

        verify()
        try:
            if self.desk.settle_once(verify, self.note, self.winner, self.settled_pages):
                with self.menu_lock:
                    verify()
                    self.settle_until = 0
                    if self.lobby_only:
                        mode = '排位' if self.settled_pages.ranked_lobby else '练习赛'
                        self.note(f'已核实{mode}大厅，结束恢复，未匹配')
                        self.stop.set()
                        return
                    if self.single_game or (self.queue_limit and (
                            self.queue_claims >= self.queue_limit or len(self.finished) >= self.queue_limit)):
                        self.auto_next = self.queue_match = False
                        self.stop.set()
                        self.note(f'单局{self.match_name}结算完成，已返回大厅，不再匹配' if self.single_game
                                  else f'两局{self.match_name}结算完成，停止自动下一局' if len(self.finished) == 2
                                  else f'已结算 {len(self.finished)} 局{self.match_name}，匹配次数已用完，停止自动下一局')
                        return
                    self.queue_match = self.next_mode
                if self.limited_mode == 'practice-match' and self.settled_pages.ranked_lobby:
                    self.pause('已退出旧排位积分页，大厅只有排位，出现练习赛匹配后按 F8')
                    return
                self.note(f'已返回{self.match_name}大厅，重新核对匹配按钮')
        except MouseBusy as reason:
            self.defer_mouse(reason)
        except BlockedInput as reason:
            self.pause(str(reason) or '结算画面被遮挡')

    def tick(self):
        try:
            self._tick()
        finally:
            self.show_gap()

    def _tick(self):
        if self.stop.is_set():
            return
        if self.desk.down(F9):
            self.pause('F9')
            return
        if self.paused:
            with self.pause_lock:
                if not self.paused:
                    return
                request = self.desk.down(F8)
                if not request:
                    self.resume_held = False
                manual = request and not self.resume_held
                if self.focus_suspended or manual:
                    current = self.desk.target()
                    if not current or (self.bound and current != self.bound):
                        self.focus_since = None
                        if manual and current:
                            self.note('窗口已改变，不会接管其他窗口')
                        return
                    covered = getattr(self.desk, 'cover_probe', None)
                    if covered and covered(current):
                        self.focus_since = None
                        return
                    if manual:
                        self.resume(current, manual=True)
                    elif self.focus_suspended:
                        now = time.perf_counter()
                        if self.focus_since is None:
                            self.focus_since = now
                        elif now - self.focus_since >= FOCUS_STABLE:
                            self.resume(current)
                return
        if self.queue_match and not self.started and (self.root / 'hold-match').exists():
            self.note('正在检查游戏尺寸，暂不匹配')
            return
        if not self.bound:
            self.bound = self.desk.target()
            if not self.bound:
                return
        if self.desk.window() != self.bound:
            if self.started or self.loop:
                self.suspend_focus()
            else:
                self.bound = None
            return
        covered = getattr(self.desk, 'cover_probe', None)
        if covered and covered(self.bound):
            self.suspend_cover()
            return
        if not self.mouse_ready():
            return
        if self.settle_until:
            self.settle()
            return
        if self.lobby_only:
            if not self.recover_ranked_card() or not self.settle_until:
                self.note('未核实稳定的排位积分页，结束恢复')
                self.stop.set()
            return
        if self.queued_until and not self.started:
            if time.perf_counter() > self.queued_until:
                self.stop.set()
                self.note('未收到匹配回执，停止托管，不重复点击')
            else:
                self.poll_queue_notice()
            return
        if self.poll_notice():
            return
        if self.recover_ranked_card():
            return
        if self.queue_match and not self.started:
            if self.queue_blocked():
                self.queue_match = self.auto_next = False
                self.stop.set()
                self.note(f'{self.match_name}次数或模式不符，已停止匹配')
                return
            try:
                if self.loop:
                    epoch = self.menu_epoch

                    def check_menu():
                        self.guard()
                        if self.menu_epoch != epoch or not (self.auto_next or self.single_game):
                            raise Halt()
                    if (self.single_game and not self.ranked_loop and not self.queue_claims
                            and self.try_practice_restore(check_menu)):
                        return
                    self.desk.queue_once(check_menu, self.note, self.next_mode, claim=self.claim_queue)
                elif self.single_practice:
                    self.desk.queue_once(self.guard, self.note, 'practice-match', claim=self.claim_queue)
                elif self.desk.queue_once(self.guard, self.note, self.queue_match):
                    self.queue_match = False
            except MouseBusy as reason:
                self.defer_mouse(reason)
                if reason.sent and not self.queued_until:
                    self.queue_match = False
                return
            except BlockedInput as reason:
                if self.loop:
                    self.pause(str(reason) or '匹配按钮被遮挡')
                    return
                self.queue_match = False
                self.blocked = str(reason) or '无法确认窗口点击位置，已取消自动匹配'
                self.note(self.blocked)
            return
        if self.timeout_context and self.poll_draft_timeout():
            return
        job = self.pending
        if not job:
            self.monitor()
            return
        plan = job[0]
        # A gap prohibits input, not read-only monitoring. A job created
        # during it must see two samples of its exact recorder round before
        # it can re-enter the normal screen/slot/age/identity checks.
        deferred = len(job) > 2 and job[2]
        if self.sync.gap or (deferred and
                (self.sync.screen != plan.server_round or self.sync.candidate != plan.server_round)):
            if (not self.auto_play or plan.key in self.sent or job[1] < self.play_after
                    or time.perf_counter() - job[1] > 20):
                if self.pending is job:
                    self.pending = None
                self.monitor()
            else:
                self.monitor(expected=job)
            return
        retry_job = False
        try:
            self.guard(job)
            if self.reported_gap:
                self.show_gap()
            if plan.key in self.sent:
                return
            self.note(f'{plan.phase} {plan.server_round or plan.turn} · {plan.label} · 等待面板')
            self.desk.play(plan, lambda: self.guard(job), lambda: self.claim(job), self.note)
        except DraftNotice:
            # Do not click through a newly opened modal. The authorized
            # starter-notice observer runs on the next tick.
            retry_job = ((self.timeout_context is not None or hasattr(self.desk, 'priority_notice'))
                         and job is self.pending
                         and plan.key not in self.sent)
            if not retry_job:
                self.note('选人提示尚未核实，请手动确认')
        except MouseBusy as reason:
            self.defer_mouse(reason)
            # Do not re-date or re-send a claimed action. Only a still-current
            # unsent plan can be rechecked by the existing frame/snapshot guard.
            retry_job = (not reason.sent and plan.key not in self.sent and job is self.pending)
        except BlockedInput as reason:
            if job is self.pending:
                prefix = f'第 {plan.server_round} 回合 · ' if plan.server_round else ''
                self.blocked = f'{prefix}{reason}，请手动操作'
                self.note(self.blocked)
        except Halt:
            if job is self.pending and not self.paused:
                self.note(self.sync.gap or '本回合面板未就绪或已超时')
        finally:
            if job is self.pending and not retry_job:
                self.pending = None

    def reload_idle(self):
        # Queue claims and match sessions outlive individual gestures. Never
        # switch code during a draft, a match, or an unacknowledged queue.
        return (not self.stop.is_set() and self.pending is None and not self.started
                and self.session is None and not self.queued_until and not self.settle_until)

    def reload_actions(self, load):
        """Input thread only. No mode changes, thread restarts or replayed clicks."""
        epoch = self.menu_epoch
        actions = load()
        planner, check = actions.plan_for, actions.receipt
        fifths = actions.load_fifths(self.root)
        new = actions.Desktop(mouse=True)
        with self.menu_lock:
            if self.menu_epoch != epoch or not self.reload_idle():
                new.close()
                return False
            old = self.desk
            new.sample_round = self.sync.sample
            new.on_cover = self.suspend_cover
            self.desk, self.planner, self.check_receipt, self.fifths = new, planner, check, fifths
            self.idle_frame = None
            self.reported_gap = ''
        try:
            old.close()
        except Exception:
            self.note('旧识别资源未完全释放')
        self.note('出招模块已重载，保持暂停' if self.paused else '出招模块已重载，保留当前模式')
        return True

    def run(self):
        gate = None
        try:
            try:
                if ordinary_user():
                    gate = ReloadGate(self.root)
            except OSError:
                self.note('无法启用出招重载，原有功能继续运行')
            while not self.stop.wait(.04):
                try:
                    if gate:
                        gate.poll(self)
                    self.tick()
                except Halt:
                    continue
                except Exception as exc:
                    self.pause(str(exc)[:55] or type(exc).__name__)
        finally:
            self.stop.set()
            self.cancel()
            if gate:
                gate.close()
            self.desk.close()


def pixels(image):
    data = image.load()
    return lambda x, y: data[x, y]


class WindowInput:
    """Send client-area messages only to the bound HWND. No system input."""
    MOVE, DOWN, UP, LEFT = 0x200, 0x201, 0x202, 1

    def __init__(self, user32):
        self.post = user32.PostMessageW
        self.post.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        self.post.restype = w.BOOL

    @staticmethod
    def point(size, xy):
        x, y = xy
        if not (0 <= x < size[-2] and 0 <= y < size[-1]):
            raise ValueError('坐标超出游戏客户区')
        return (y << 16) | x

    def send(self, hwnd, message, buttons, point):
        if not self.post(hwnd, message, buttons, point):
            raise c.WinError(c.get_last_error())

    def press(self, bound, xy, guard, claim=None, swipe=False):
        hwnd, size = bound
        point = self.point(size, xy)
        guard()
        self.send(hwnd, self.MOVE, 0, point)
        time.sleep(.045)
        guard()
        self.send(hwnd, self.DOWN, self.LEFT, point)
        try:
            # Never attribute later manual choices to a rejected DOWN.
            if claim:
                claim()
            time.sleep(.075)
            if swipe:
                x, y = xy
                for i in range(1, 21):
                    guard()
                    point = self.point(size, (x, y - min(320, y-100)*i//20))
                    self.send(hwnd, self.MOVE, self.LEFT, point)
                    time.sleep(.018)
        finally:
            # Release the original HWND even if the foreground has changed.
            self.send(hwnd, self.UP, 0, point)


class MouseEvent(c.Structure):
    # INPUT_MOUSE is the largest member of the Win32 INPUT union.
    _fields_ = [('dx', w.LONG), ('dy', w.LONG), ('data', w.DWORD),
                ('flags', w.DWORD), ('time', w.DWORD), ('extra', c.c_size_t)]


class MousePacket(c.Structure):
    _fields_ = [('type', w.DWORD), ('event', MouseEvent)]


class MouseInput:
    """One checked physical gesture. A double click owns just one cursor trip."""
    def __init__(self, u):
        self.u = u
        u.SendInput.argtypes = [w.UINT, c.POINTER(MousePacket), c.c_int]
        u.SendInput.restype = w.UINT
        u.SetCursorPos.argtypes = [c.c_int, c.c_int]
        u.GetCursorPos.argtypes = [c.POINTER(w.POINT)]
        u.GetClipCursor.argtypes = [c.POINTER(w.RECT)]
        u.GetClipCursor.restype = w.BOOL

    def pointer(self):
        p = w.POINT()
        if not self.u.GetCursorPos(c.byref(p)):
            raise BlockedInput('无法读取光标')
        return p.x, p.y

    def move(self, point):
        if not self.u.SetCursorPos(*point):
            raise BlockedInput('无法定位光标')

    def button(self, pressed):
        packet = MousePacket(0, MouseEvent(flags=2 if pressed else 4))
        if self.u.SendInput(1, c.byref(packet), c.sizeof(packet)) != 1:
            raise OSError('系统拒绝鼠标输入')

    def project(self, bound, xy):
        hwnd, size = bound
        try:
            xy = client_scale.physical_point(tuple(size[-2:]), xy)
        except ValueError as exc:
            raise BlockedInput('无效的游戏尺寸或目标坐标') from exc
        WindowInput.point(size, xy)
        p = w.POINT(*xy)
        if (not self.u.ClientToScreen(hwnd, c.byref(p))
                or self.u.WindowFromPoint(p) != hwnd):
            raise BlockedInput('游戏按钮被遮挡')
        clip = w.RECT()
        if (not self.u.GetClipCursor(c.byref(clip)) or not
                (clip.left <= p.x < clip.right and clip.top <= p.y < clip.bottom)):
            raise BlockedInput('目标在鼠标限制范围之外')
        return p.x, p.y

    def busy(self, held):
        keys = (2, 4, 16, 17, 18) if held else (1, 2, 4, 16, 17, 18)
        return any(self.u.GetAsyncKeyState(k) & 0x8000 for k in keys)

    def press(self, bound, xy, guard, claim=None, swipe=False, *, double=False, restore_guard=None):
        guard()
        sent = False
        aborted = False
        if self.busy(False):
            raise MouseBusy('按键占用/移动前')
        original = self.pointer()
        start = self.project(bound, xy)
        last = start

        def verify(held=False):
            guard()
            phase = '拖动中' if held else '两次点击之间' if sent else '按下前'
            if self.busy(held):
                raise MouseBusy('按键占用/' + phase, sent=sent)
            if self.pointer() != last:
                raise MouseBusy('光标位置变化/' + phase, sent=sent)
            if self.project(bound, xy) != start:
                raise BlockedInput('游戏位置改变')

        guard()
        if self.busy(False):
            raise MouseBusy('按键占用/移动前')
        if self.pointer() != original:
            raise MouseBusy('光标位置变化/移动前')
        self.move(start)
        try:
            time.sleep(.045)
            for i in range(2 if double else 1):
                verify()
                self.button(True)
                sent = True
                try:
                    if claim and not i:
                        claim()
                    time.sleep(.075)
                    if swipe:
                        x, y = xy
                        for step in range(1, 21):
                            verify(held=True)
                            point = self.project(bound, (x, y - min(320, y-100)*step//20))
                            self.move(point)
                            last = point
                            time.sleep(.018)
                finally:
                    self.button(False)
                if double and not i:
                    time.sleep(.06)
            # Give Unity a frame to consume the release before restoring.
            time.sleep(.045)
        except Halt:
            aborted = True
            raise
        finally:
            # Only restore after normal completion or an unsent OS failure,
            # never after a revoked gesture or into a different foreground app.
            try:
                if (not aborted and (restore_guard() if restore_guard else guard())
                        and last != original and self.pointer() == last and not self.busy(False)):
                    self.move(original)
            except Halt:
                pass


class GapNotice:
    """A click-through status line, owned and pumped by the input thread."""
    def __init__(self, u):
        self.u, self.hwnd, self.last = u, None, None
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
                                      c.c_int, c.c_int, c.c_int, c.c_int,
                                      w.HWND, w.HMENU, w.HINSTANCE, c.c_void_p]
        u.CreateWindowExW.restype = w.HWND
        u.SetLayeredWindowAttributes.argtypes = [w.HWND, w.DWORD, w.BYTE, w.DWORD]
        u.ShowWindow.argtypes = [w.HWND, c.c_int]
        u.DestroyWindow.argtypes = [w.HWND]
        u.PeekMessageW.argtypes = [c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]
        u.DispatchMessageW.argtypes = [c.POINTER(w.MSG)]
        u.DispatchMessageW.restype = w.LPARAM

    def close(self):
        if self.hwnd:
            self.u.DestroyWindow(self.hwnd)
            self.hwnd = self.last = None

    def update(self, bound, text):
        u, p = self.u, w.POINT()
        if not text or not bound or not u.ClientToScreen(bound[0], c.byref(p)):
            self.close()
            return
        if self.last != (p.x, p.y, text):
            self.close()
            # NOACTIVATE | LAYERED | TOOLWINDOW | TRANSPARENT | TOPMOST
            flags = 0x08000000 | 0x80000 | 0x80 | 0x20 | 0x8
            # Popup STATIC, centered below the round label, outside all OCR boxes.
            self.hwnd = u.CreateWindowExW(flags, 'STATIC', text, 0x80800281,
                                          p.x+610, p.y+124, 380, 28, None, None, None, None)
            if not self.hwnd or not u.SetLayeredWindowAttributes(self.hwnd, 0, 238, 2):
                error = c.WinError(c.get_last_error())
                self.close()
                raise error
            u.ShowWindow(self.hwnd, 4)  # SW_SHOWNOACTIVATE
            self.last = p.x, p.y, text
        msg = w.MSG()
        while u.PeekMessageW(c.byref(msg), self.hwnd, 0, 0, 1):
            u.DispatchMessageW(c.byref(msg))


class Desktop:
    cover_probe = None
    on_cover = None
    sample_round = None
    can_swipe = False
    mouse = None

    def __init__(self, *, mouse=False):
        u = self.u = c.WinDLL('user32', use_last_error=True)
        u.GetForegroundWindow.restype = w.HWND
        u.FindWindowExW.argtypes = [w.HWND, w.HWND, w.LPCWSTR, w.LPCWSTR]
        u.FindWindowExW.restype = w.HWND
        u.IsHungAppWindow.argtypes = u.IsIconic.argtypes = u.IsWindowVisible.argtypes = [w.HWND]
        u.WindowFromPoint.argtypes = [w.POINT]
        u.WindowFromPoint.restype = w.HWND
        self.input = WindowInput(u)
        self.mouse = MouseInput(u) if mouse else None
        self.can_swipe = bool(self.mouse)
        u.GetWindowTextW.argtypes = u.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
        u.GetClientRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
        u.ClientToScreen.argtypes = [w.HWND, c.POINTER(w.POINT)]
        u.SetProcessDPIAware()
        self.view = View()
        self.medicine_cache = load_cache(Path(__file__).resolve().parents[1] / '.autobattle' / 'medicine-icons.json')
        self.notice = GapNotice(u)
        self.next_fold = 0
        self.cover_probe = self.check_cover

    def check_cover(self, bound):
        if not occluded(bound[0], self.notice.hwnd):
            return False
        # An expanded WinForms draft panel can be taller than the free space
        # above the game. Discard the frame even if minimization succeeds.
        now = time.monotonic()
        if self.mouse and now >= self.next_fold and self.target() == bound:
            self.next_fold = now + 2
            if not dock_if_covering(self.u, bound[0]):
                fold_draft_panel(bound[0])
        return True

    def down(self, vk):
        # Pause samples F8 once to discard pre-pause edges. A new short press
        # between ticks can then resume only the same foreground game window.
        return bool(self.u.GetAsyncKeyState(vk) & (0x8001 if vk in (F8, F9) else 0x8000))

    def suspension_reason(self, bound):
        # Never record the title or identity of the app that gained focus.
        hwnd = bound[0]
        if self.u.IsIconic(hwnd):
            return '游戏已最小化'
        if not self.u.IsWindowVisible(hwnd):
            return '游戏窗口已隐藏或关闭'
        if self.u.GetForegroundWindow() != hwnd:
            return '游戏不在前台'
        return '游戏窗口信息已变化'

    def window(self):
        u = self.u
        hwnd = u.GetForegroundWindow()
        title, cls, rect = c.create_unicode_buffer(1024), c.create_unicode_buffer(256), w.RECT()
        if not (hwnd and not u.IsIconic(hwnd) and u.IsWindowVisible(hwnd)
                and u.GetWindowTextW(hwnd, title, len(title))
                and u.GetClassNameW(hwnd, cls, len(cls)) and u.GetClientRect(hwnd, c.byref(rect))):
            return None, None
        return hwnd, [title.value, cls.value, rect.right, rect.bottom]

    def target(self):
        hwnd, size = self.window()
        if (not size or size[:2] != ['赛尔号', 'UnityWndClass']
                or not client_scale.supported(tuple(size[-2:]))):
            return None
        find = self.u.FindWindowExW
        if (find(None, None, size[1], size[0]) != hwnd
                or find(None, hwnd, size[1], size[0]) or self.u.IsHungAppWindow(hwnd)):
            return None
        return hwnd, size

    def close(self):
        self.notice.close()
        self.view.close()

    def show_gap(self, bound, text):
        self.notice.update(bound, text)

    def require_clear(self, bound):
        if self.cover_probe and self.cover_probe(bound):
            if self.on_cover:
                self.on_cover()
            raise Halt()

    def frame(self, guard):
        guard()
        bound = self.target()
        point = w.POINT()
        if not bound or not self.u.ClientToScreen(bound[0], c.byref(point)):
            raise Halt()
        self.require_clear(bound)
        dimensions = tuple(bound[1][-2:])
        image = self.view.crop(point.x, point.y, dimensions)
        guard()
        after = w.POINT()
        if (self.target() != bound or image.size != dimensions
                or not self.u.ClientToScreen(bound[0], c.byref(after))
                or (point.x, point.y) != (after.x, after.y)):
            raise Halt()
        self.require_clear(bound)
        try:
            return client_scale.normalize_frame(image)
        except ValueError as exc:
            raise BlockedInput('无法核实游戏画面边界，停止操作') from exc

    def mouse_idle_sample(self):
        if not self.mouse or self.mouse.busy(False):
            return None
        return self.mouse.pointer()

    def press(self, bound, xy, guard, claim=None, swipe=False, *, double=False):
        def check_target():
            guard()
            if self.target() != bound:
                raise Halt()
            self.require_clear(bound)

        if self.mouse:
            return self.mouse.press(bound, xy, check_target, claim, swipe, double=double,
                                    restore_guard=lambda: self.target() == bound and
                                    not (self.cover_probe and self.cover_probe(bound)))
        if tuple(bound[1][-2:]) != SIZE:
            raise BlockedInput('缩放窗口不使用句柄消息')
        # This Unity client consumes button messages at the OS pointer, even
        # when their LPARAM and a preceding WM_MOUSEMOVE specify another point.
        # Never send an unverified click or a drag through this path.
        def check():
            check_target()
            if any(self.down(k) for k in (1, 2, 16, 17, 18)):
                raise BlockedInput('检测到手动输入')
            origin, pointer = w.POINT(), w.POINT()
            if ((swipe and not self.can_swipe) or not self.u.ClientToScreen(bound[0], c.byref(origin))
                    or not self.u.GetCursorPos(c.byref(pointer))
                    or self.u.WindowFromPoint(pointer) != bound[0]
                    or (pointer.x - origin.x, pointer.y - origin.y) != xy):
                raise BlockedInput('窗口坐标未命中，已阻止误点')
        self.input.press(bound, xy, check, claim, swipe)

    def tap(self, xy, guard, claim=None, swipe=False):
        guard()
        bound = self.target()
        if not bound:
            raise Halt()
        self.press(bound, xy, guard, claim, swipe)

    def ranked_card_evidence(self, image):
        rgb = pixels(image)
        if competitive(rgb) or draft_dialog(rgb) or vision.timeout_draft_geometry(rgb):
            return None
        card = vision.ranked_card(self.view, image)
        if not card:
            return None
        turn = visible_round(self.view.read(image, ROUND_RECT, 4))
        return (card[0], card[1], turn, card[2]) if turn else None

    def settle_once(self, guard, note, winner, progress):
        if winner not in ('player', 'enemy', 'draw'):
            raise BlockedInput('结算胜负未核实')
        # A hot-reloaded Desktop may still be paired with an older Pilot.
        visual_card = getattr(progress, 'visual_card', None)
        lobby_mode = None
        previous = None
        for _ in range(2):
            image = self.frame(guard)
            rgb = pixels(image)
            if not visual_card and vision.timeout_draft_geometry(rgb) and self.handle_starter_notice(image, guard, note):
                time.sleep(.18)
                return False
            if competitive(rgb):
                if progress.ranked:
                    if practice_banner(rgb):
                        raise BlockedInput('出现练习赛按钮，暂停连续排位')
                    lobby = ranked_button(rgb) and self.ranked_text(image)
                elif visual_card:
                    # Startup cleanup in the bounded practice run. Returning
                    # to a ranked lobby is a reason to pause, never to queue it.
                    ranked, practice = ranked_button(rgb), practice_banner(rgb)
                    if ranked == practice or (lobby_mode is not None and lobby_mode != ranked):
                        return False
                    lobby_mode = ranked
                    lobby = self.ranked_text(image) if ranked else self.practice_text(image)
                else:
                    if ranked_button(rgb):
                        raise BlockedInput('出现排位按钮，停止续局')
                    lobby = practice_banner(rgb) and self.practice_text(image)
                page = SETTLE_PAGES[2] if lobby else None
                xy = None
            elif visual_card:
                # Recovery only authorizes this exact card. An unknown dialog
                # or another result must never inherit the permission.
                card = self.ranked_card_evidence(image)
                if not card or card != visual_card or card[0] != winner:
                    return False
                page, xy = SETTLE_PAGES[1], card[3]
            else:
                # Re-read even previously sent pages; sending DOWN is not an
                # acknowledgement. Ambiguous screens never authorize input.
                if progress.ranked and winner in ('player', 'enemy'):
                    first = result_dialog(self.view, image, rgb, winner, ranked=True)
                    second = vision.ranked_score(self.view, image, winner)
                else:
                    first = result_panel(self.view, image, rgb, winner)
                    second = result_dialog(self.view, image, rgb, winner)
                if bool(first) == bool(second):
                    page = xy = None
                elif first:
                    page, xy = SETTLE_PAGES[0], first
                else:
                    page, xy = SETTLE_PAGES[1], second
            guard()
            if not page:
                time.sleep(.20)
                return False
            if previous:
                name, pos = previous
                if name != page or (xy is not None and not same_button(pos, xy)):
                    return False
                if not progress.advance(page, note):
                    return False  # Page already retired; never press it again.
                self.notice_passed(note, page)
                if xy is None:
                    progress.ranked_lobby = bool(lobby_mode)
                    self.reset_notices()
                    return True  # Both frames verified lobby; queue rechecks OCR.
                attempt = progress.attempts.get(page)
                if attempt:
                    if not getattr(progress, 'retry', True):
                        return False
                    old_winner, old_xy, sent_at, count = attempt
                    if (old_winner != winner or not same_button(old_xy, xy)
                            or not same_button(old_xy, pos)):
                        raise BlockedInput(f'{page}仍在，但胜负或按钮位置不一致；请手动处理')
                    if time.perf_counter() - sent_at < SETTLE_RETRY_AFTER:
                        return False
                    if count >= 2:
                        raise BlockedInput(f'{page}两次发送后仍未通过；请手动确认后按 F8')
                else:
                    count = 0

                def claim():
                    # Keep the first verified center even if OCR jitters slightly.
                    first_xy = attempt[1] if attempt else xy
                    progress.attempts[page] = (winner, first_xy, time.perf_counter(), count + 1)

                self.tap(xy, guard, claim)
                note(f'{page}已发送第 {count + 1} 次点击（客户区 {xy}），尚待后续页面确认')
                return False
            previous = page, xy
            time.sleep(.22)


    def practice_text(self, image):
        # Separate the bright label from the much darker countdown ribbon.
        # The latter must be readable, even if the title alone is unambiguous.
        label = self.view.read(image, (1320, 578, 1472, 716), 2, 236, preserve_text=True)
        timer = self.view.read(image, (1342, 677, 1453, 712), 2, preserve_text=True)
        return (len(timer) == 1 and any(c in timer[0][0] for c in ':：')
                and practice_label(label + timer))

    def ranked_text(self, image):
        # White and luminous gold are close in luminance. Blue separates them.
        # Keep the entire two-line label. Do not retry around a conflicting word.
        box = (1340, 594, 1456, 697)
        self.ranked_reading = ''
        # Lower cutoffs added the diagonal gold rim to the last OCR line.
        for scale in (.75, 1.5):
            lines = self.view.read(image, box, scale, 182, preserve_text=True, blue=True)
            if ranked_label(lines):
                return True
            if lines:
                text = ''.join(''.join(t.split()) for t, _ in lines)
                self.ranked_reading = ''.join(c if c in '开始匹配练习赛购买' else '?' for c in text[:8])
                if text and text not in '开始匹配':
                    return False
        return False

    def queue_once(self, guard, note, mode, *, claim=None):
        if mode not in ('practice-match', 'sports-match', 'ranked-loop'):
            raise BlockedInput('未知匹配模式')
        if (claim and mode == 'sports-match') or (not claim and mode == 'ranked-loop'):
            raise BlockedInput('排位入口与匹配回执设置不符')
        practice = mode == 'practice-match'
        name = '练习赛' if practice else '排位'
        detect = practice_banner if practice else ranked_button
        for _ in range(2):
            image = self.frame(guard)
            rgb = pixels(image)
            if practice and competitive(rgb) and ranked_button(rgb):
                raise BlockedInput('出现排位按钮，已取消匹配')
            if not practice and competitive(rgb) and practice_banner(rgb):
                raise BlockedInput('出现练习赛按钮，已取消排位匹配')
            if not (competitive(rgb) and detect(rgb)):
                note(f'等待{name}匹配按钮，其他模式不点击')
                time.sleep(.28)
                return False
            if practice and not self.practice_text(image):
                note('无法确认练习赛按钮文字或开放时间，不点击')
                time.sleep(.28)
                return False
            if mode == 'ranked-loop' and not self.ranked_text(image):
                note(f'未核实排位按钮“开始匹配”，不点击 · 识别为 {self.ranked_reading or "空白"}')
                time.sleep(.28)
                return False
            if _ == 0:
                note(f'已识别{name}，准备单次匹配')
                for step in range(17):
                    time.sleep(.05)
                    guard()
        self.tap((1398, 645), guard, claim)
        note(f'已点击{name}匹配，等待选人数据')
        return True

    def restore_practice(self, guard, claim, names):
        previous = None
        for _ in range(2):
            image = self.frame(guard)
            evidence = vision.practice_restore_target(self.view, image, pixels(image), names)
            guard()
            if not evidence:
                return False
            roster, xy = evidence
            if previous:
                if previous[0] != roster or not same_button(previous[1], xy):
                    return False
                self.tap(xy, guard, claim)
                return True
            previous = evidence
            time.sleep(.16)

    def restored_lobby(self, guard):
        for attempt in range(2):
            if attempt:
                time.sleep(.35)
            image = self.frame(guard)
            rgb = pixels(image)
            if (draft_dialog(rgb) or vision.timeout_draft_geometry(rgb) or not competitive(rgb)
                    or ranked_button(rgb) or not practice_banner(rgb) or not self.practice_text(image)):
                return False
            guard()
        return True

    def practice_queue_notice(self, guard):
        for attempt in range(2):
            if attempt:
                time.sleep(.16)
            image = self.frame(guard)
            if not vision.restore_prompt_visible(self.view, image, pixels(image)):
                return False
            guard()
        return True

    def dismiss_ranked_closed(self, guard, claim):
        """Confirm only the opening-hours rejection, then observe without retry."""
        previous = None
        for _ in range(2):
            image = self.frame(guard)
            xy = vision.ranked_closed_dialog(self.view, image, pixels(image))
            guard()
            if not xy or (previous and not same_button(previous, xy)):
                return False
            if not previous:
                previous = xy
                time.sleep(.16)
        self.tap(xy, guard, claim)
        stable = False
        for _ in range(8):
            time.sleep(.18)
            image = self.frame(guard)
            rgb = pixels(image)
            lobby = (not vision.timeout_draft_geometry(rgb) and competitive(rgb)
                     and not practice_banner(rgb) and ranked_button(rgb) and self.ranked_text(image))
            guard()
            if lobby and stable:
                return True
            stable = lobby
        return False

    def wait_panel(self, guard, detect, timeout=18, *, obsolete=None):
        start = time.perf_counter()
        deadline = start + timeout
        next_read = start + ROUND_POLL
        previous = None
        while time.perf_counter() < deadline:
            image = self.frame(guard)
            found = detect(image)
            if found and found == previous:
                return image, found
            # Keep sampling while the controls are absent or flickering.
            # Reuse this frame and leave the two-frame fast path untouched.
            if obsolete and time.perf_counter() >= next_read:
                next_read = time.perf_counter() + ROUND_POLL
                if obsolete(image):
                    return image, None
            previous = found
            time.sleep(.055)
        raise Halt()

    starter_notice_sent = False
    ban_notice_sent = False
    notice_bid = None
    awaiting_notice = None
    notice_retry = None
    notice_next_page = None

    def reset_notices(self, bid=None):
        self.notice_bid = bid
        self.starter_notice_sent = self.ban_notice_sent = False
        self.awaiting_notice = self.notice_retry = self.notice_next_page = None

    def priority_notice(self, guard, note, scope):
        draft, bid = scope
        if self.notice_bid != bid:
            self.reset_notices(bid)
        image = self.frame(guard)
        rgb = pixels(image)
        if vision.timeout_draft_geometry(rgb):
            self.notice_next_page = None
            if not self.handle_starter_notice(image, guard, note):
                self.notice_retry = None
                note('单按钮提示正文未核实，暂停面板操作')
            return True
        if not self.awaiting_notice:
            return False
        self.notice_retry = None
        # Absence alone (including a transition to a black frame) is not
        # proof. Verify a live, unobscured board twice before resuming.
        if draft:
            page = '选人' if draft_board(rgb) and not draft_dialog(rgb) else None
        else:
            page = self.battle_bar(image, rgb)
        guard()
        if page and page == self.notice_next_page:
            self.notice_passed(note, '选人' if draft else '战斗')
            return False
        self.notice_next_page = page
        return True

    def notice_passed(self, note, page):
        if self.awaiting_notice:
            name = '禁用' if self.awaiting_notice == 'ban' else '首发'
            note(f'{name}超时提示已消失，双帧核实{page}页面')
            self.awaiting_notice = self.notice_retry = self.notice_next_page = None

    def handle_starter_notice(self, image, guard, note):
        """A previous phase's informational modal may survive into combat."""
        return (self.acknowledge_notice(image, guard, note, 'starter')
                or self.acknowledge_notice(image, guard, note, 'ban'))

    def acknowledge_notice(self, image, guard, note, phase):
        detect, field, label = {
            'starter': (vision.starter_timeout_dialog, 'starter_notice_sent', '首发'),
            'ban': (vision.late_ban_dialog, 'ban_notice_sent', '禁用'),
        }[phase]
        first = detect(self.view, image, pixels(image))
        guard()
        if not first:
            return False
        retry = getattr(self, field)
        if retry:
            if self.awaiting_notice != phase or not self.notice_retry:
                return True
            original, sent_at = self.notice_retry
            if time.perf_counter() - sent_at < 1.2 or not same_button(first, original):
                return True
        time.sleep(.12)
        current = self.frame(guard)
        second = detect(self.view, current, pixels(current))
        guard()
        if (not second or not same_button(first, second)
                or (retry and not same_button(original, second))):
            return True

        def claim():
            setattr(self, field, True)
            self.awaiting_notice = phase
            self.notice_next_page = None
            self.notice_retry = None if retry else (second, time.perf_counter())

        if self.awaiting_notice and self.awaiting_notice != phase:
            self.notice_passed(note, f'下一条{label}提示')
        self.tap(second, guard, claim)
        action = '已重试一次确认' if retry else '已发送一次确认'
        note(f'{label}超时提示{action}，重新核实当前页面')
        return True

    def starter_board(self, image):
        # A generic twelve-pet board also appears during lineup. Require the
        # actual starter heading, not merely the shared card-grid geometry.
        rgb = pixels(image)
        if vision.timeout_draft_geometry(rgb) or draft_dialog(rgb) or not draft_board(rgb):
            return False
        header = self.view.read(image, (670, 90, 930, 239), preserve_text=True)
        headings = [''.join(t.split()) for t, _ in header]
        if any('出战' in t or '禁用' in t for t in headings):
            return False
        return (''.join(headings) in ('首发', '首发精灵', '选择首发精灵')
                or vision.starter_heading(rgb))

    def draft_timeout_once(self, guard, note, sent, acknowledged, claim, acknowledge):
        # Only the exact user-observed, single-button notice is actionable.
        # Keep sending and post-action visual evidence as distinct operations.
        previous = None
        for _ in range(2):
            image = self.frame(guard)
            rgb = pixels(image)
            if vision.timeout_draft_geometry(rgb):
                xy = vision.timeout_draft_dialog(self.view, image, rgb, 'starter')
                guard()
                if xy is None:
                    note('选人超时提示正文未核实，等待手动确认')
                    return True
                if sent:
                    note('选人超时提示已发送一次，仍待实际页面通过')
                    return True
                state = 'notice', xy
            elif sent and not acknowledged:
                # The absence of the dialog alone is not success; black or
                # ambiguous animation frames cannot certify the starter board.
                if not self.starter_board(image):
                    return True
                state = 'board', None
            else:
                return previous is not None
            if previous is not None:
                if state[0] != previous[0]:
                    return True
                if state[0] == 'notice':
                    if not same_button(state[1], previous[1]):
                        return True
                    def record_ban():
                        self.ban_notice_sent = True
                        claim()
                    self.tap(state[1], guard, record_ban)
                    note('已发送一次禁用超时通知确认，等待真实首发棋盘')
                    return True
                acknowledge()
                note('禁用超时通知已通过双帧首发棋盘核实')
                return False
            previous = state
            time.sleep(.18)
        return True

    def draft(self, plan, guard, claim, note):
        expected = {'ban': '禁止', 'starter': '首发', 'lineup': '出战'}[plan.phase]

        def ready(image):
            rgb = pixels(image)
            if vision.timeout_draft_geometry(rgb):
                if plan.phase == 'starter':
                    raise DraftNotice()
                if plan.phase == 'lineup':
                    self.handle_starter_notice(image, guard, note)
                return False
            if draft_dialog(rgb):
                return False
            if plan.phase == 'starter':
                return self.starter_board(image)
            if draft_board(rgb):
                return True
            header = self.view.read(image, (670, 90, 930, 239))
            return expected in ''.join(t for t, _ in header)

        try:
            self.wait_panel(guard, ready)
            self.notice_passed(note, '选人')
        except DraftNotice:
            raise
        except Halt:
            guard()
            note(f'{plan.phase} 未连续核实选人面板，未点槽位')
            return
        # Allow the phase transition to finish before selecting a group.
        time.sleep(.24)
        for i, slot in enumerate(plan.slots):
            # A prompt appearing part way through a group must not receive
            # a slot click. No repeated selection after the first claim.
            image = self.frame(guard)
            if not ready(image):
                raise Halt()
            xy = draft_slot(plan.phase, slot)
            self.tap(xy, guard, claim if i == 0 else None)
            note(f'{plan.phase} 已点击第 {slot} 格')
            time.sleep(.105)
        # Geometry and actual OCR must agree on two frames. Unknown text
        # is captured only as local evidence, never learned as click authority.
        time.sleep(.21)
        previous = None
        observed = None
        for _ in range(16):
            image = self.frame(guard)
            question = candidate = None
            if draft_dialog(pixels(image)):
                lines = self.view.read(image, (467, 397, 1133, 508), 2, preserve_text=True)
                text = ''.join(t for t, _ in lines)
                question = draft_question(plan.phase,text)
                if plan.phase == 'lineup' and len(set(plan.slots)) != 5:
                    question = None
                candidate = draft_observation(plan.phase,text)
                guard()
            if previous is not None:
                if question != previous:
                    note(f'{plan.phase} 确认页连续两帧不一致；未点确认，请手动确认，等待阶段回执')
                    return
                self.tap((937, 609), guard)
                note(f'{plan.phase} 已发送一次确认，等待阶段回执（尚未证明执行成功）')
                return
            if candidate and candidate == observed and not question:
                note(f'{plan.phase} 观察到同一未核实确认文案：{candidate}；未点确认，请手动确认，等待阶段回执')
                return
            previous,observed = question,candidate
            time.sleep(.11)
        note(f'{plan.phase} 未核实完整确认问句；未点确认，请手动确认，等待阶段回执')

    def read_turn(self, image, guard, *, strict=False):
        for scale in ((4, 3) if strict else (4,)):
            shown = visible_round(self.view.read(image, ROUND_RECT, scale))
            guard()
            if shown:
                break
        if self.sample_round:
            self.sample_round(shown)
        return shown

    def same_round(self, image, plan, guard, note):
        shown = self.read_turn(image, guard, strict=True)
        if not shown or shown != plan.server_round:
            note('当前画面无法确认为建议回合，停止重试')
            return False
        return True

    def ready_turn(self, plan, guard, menu, note, *, timeout=18):
        # The server can settle a turn several seconds before Unity finishes
        # playing the animation. Never throw away the upcoming turn for this.
        deadline = time.perf_counter() + timeout
        shown = None

        def obsolete(image, *, strict=False):
            nonlocal shown
            previous = shown
            shown = self.read_turn(image, guard, strict=strict)
            if shown and shown > plan.server_round and shown == previous:
                note(f'画面第 {shown} 回合，已丢弃第 {plan.server_round} 回合旧建议')
                return True
            return False

        while time.perf_counter() < deadline:
            guard()
            image, panel = self.wait_panel(guard, menu, timeout=deadline-time.perf_counter(),
                                           obsolete=obsolete if plan.server_round else None)
            if not panel or not plan.server_round:
                return panel
            if obsolete(image, strict=True):
                return None
            if shown == plan.server_round:
                return panel
            if not shown or shown < plan.server_round:
                note(f'动画还在第 {shown} 回合，等待第 {plan.server_round} 回合'
                     if shown else f'暂未识别回合，等待第 {plan.server_round} 回合')
            time.sleep(.08)
        raise Halt()

    def open_bench(self, plan, panel, guard, note):
        if panel == 'bench':
            return True

        def bench(image):
            return bar(pixels(image)) == 'bench'

        if plan.phase == 'replace':
            return bool(self.ready_turn(plan, guard, bench, note, timeout=3))
        for attempt in range(2):
            self.tap((1380, 818), guard)
            note('重试打开精灵栏' if attempt else '已点击精灵，等待换宠面板')
            # Never toggle a panel that has already started opening.
            consecutive = 0
            for _ in range(7):
                time.sleep(.065)
                image = self.frame(guard)
                panel = bar(pixels(image))
                consecutive = consecutive + 1 if panel == 'bench' else 0
                if consecutive == 2:
                    # The turn may have changed while opening the bench.
                    # Recover from a transient OCR miss without toggling it.
                    if self.read_turn(image, guard, strict=True) == plan.server_round:
                        return True
                    return bool(self.ready_turn(plan, guard, bench, note, timeout=1))
            if panel != 'skills' or not self.same_round(image, plan, guard, note):
                return False
        note('精灵栏未打开，未点击头像')
        return False

    def verify_bench_slot(self, plan, guard, note):
        for frame_index in range(2):
            if frame_index:
                time.sleep(.08)
            image = self.frame(guard)
            rgb = pixels(image)
            if (vision.timeout_draft_geometry(rgb) or bar(rgb) != 'bench'
                    or not self.same_round(image, plan, guard, note)):
                return False
            rows = self.view.read(image, (5, 705, 1318, 869), 2, preserve_text=True)
            guard()
            if vision.bench_name_slot(rows, plan.label) != plan.bench_hint:
                note('精灵栏重排，目标名字或位置未核实，停止本次换宠')
                return False
        return True

    def switch_pet(self, plan, guard, claim, note):
        # Only this job may retry. Waiting, a new snapshot, F9 or lost focus
        # invalidates guard(), even in the middle of a press or drag.
        slot = plan.bench_hint or plan.slots[0]
        xy = (75 + 219 * (slot-1), 773)
        for attempt, gesture in enumerate(('双击', '上滑', '双击')):
            if attempt:
                time.sleep(.46)
            if plan.bench_hint:
                if not self.verify_bench_slot(plan, guard, note):
                    return
            elif attempt:
                image = self.frame(guard)
                if bar(pixels(image)) != 'bench':
                    return
                if not self.same_round(image, plan, guard, note):
                    return
                if bar(pixels(self.frame(guard))) != 'bench':
                    return
            guard()
            if gesture == '双击' and self.mouse:
                bound = self.target()
                if not bound:
                    raise Halt()
                self.press(bound, xy, guard, claim if attempt == 0 else None, double=True)
            elif gesture == '双击':
                self.tap(xy, guard, claim if attempt == 0 else None)
                time.sleep(.04)
                guard()
                self.tap(xy, guard)
            else:
                try:
                    self.tap(xy, guard, swipe=True)
                except BlockedInput:
                    if self.mouse:
                        raise
                    note('纯句柄无法确认上滑，等待复核后重试双击')
                    continue
            prefix = f'重试 {attempt}/2 · ' if attempt else ''
            note(f'{prefix}已{gesture} {plan.label} 第 {slot} 格头像，等待回执')
        time.sleep(.55)
        if bar(pixels(self.frame(guard))) == 'bench':
            note('换宠重试已达上限，未确认切换，等待新建议')

    def battle_bar(self, image, rgb):
        panel = bar(rgb)
        if panel in ('skills', 'bench'):
            return panel
        if panel == 'other':
            # Keep the same check when the item is revalidated on a grey
            # skill bar or an alternate skin, before opening the tray.
            labels = ''.join(t for t, _ in self.view.read(image, (1320, 690, 1578, 862)))
            if '精灵' in labels and '道具' in labels:
                return 'skills'
        return None

    def medicine_label(self, image, category):
        # Read one tab at a time. Try a second scale only when the first
        # is incomplete. Do not ignore unrelated words or a purchase prompt.
        for scale in (2, 1):
            labels = []
            for cx in TAB_X:
                labels.extend(self.view.read(image, (cx-102, 685, cx+102, 732),
                                             scale, preserve_text=True))
            point = tab_point(labels, category)
            if point:
                return point
            if any(any(ch not in 'HPph药剂状态ＨＰｐｈ' for ch in text if not ch.isspace())
                   for text, _ in labels):
                return None
        return None

    def use_item(self, plan, guard, claim, note, *, panel=None):
        target = plan.ids[0]
        category = RECOMMENDED.get(target)
        if not category:
            note('未核实药剂类别，未发送药剂动作')
            return
        cache = getattr(self, 'medicine_cache', None)
        if not cache:
            note('缺少或过期的官方药剂图标缓存，未发送药剂动作')
            return
        image = self.frame(guard)
        rgb = pixels(image)
        active = medicine_tab(rgb)
        if not countdown(rgb):
            note(f'{category} 药剂 · 未核实本回合倒计时')
            return
        if not self.same_round(image, plan, guard, note):
            return
        if not active:
            if panel not in ('skills', 'bench') or self.battle_bar(image, rgb) != panel:
                note('无法核实药剂栏当前状态，未发送药剂动作')
                return
            point = (1500, 736)
            if panel == 'bench':
                # A switch attempt can leave the bench open into the next turn.
                rows = self.view.read(image, (1444, 692, 1578, 780), 2, preserve_text=True)
                if (len(rows) != 1 or ''.join(rows[0][0].split()) != '道具'
                        or not vision._inside(rows[0][1], (1444, 692, 1578, 780))):
                    note(f'{category} 药剂 · 精灵栏上未核实道具按钮')
                    return
                point = rows[0][1]
            self.tap(point, guard)
            note(f'{category} 药剂 · 已发送打开道具栏请求')
        previous = None
        last_tab = None
        tab_tries = 0
        reached = False
        reason = '未识别药剂页'
        for frame_no in range(18):
            time.sleep(.09)
            image = self.frame(guard)
            rgb = pixels(image)
            if not countdown(rgb):
                previous = None
                reason = '未核实本回合倒计时'
                continue
            active = medicine_tab(rgb)
            if not active:
                previous = None
                reason = '未识别药剂页'
                continue
            if active != category:
                reason = f'仍在 {active} 页，切页未生效' if tab_tries else '未核实三个药剂页签'
                # Wait through the transition. At most one retry on the
                # original page, with fresh OCR and round checks both times.
                if reached or (last_tab and (tab_tries >= 2 or active != last_tab[0]
                                             or frame_no - last_tab[1] < 6)):
                    previous = None
                    continue
                xy = self.medicine_label(image, category)
                stage = ('tab', active, xy) if xy else None
                if not xy:
                    reason = '未核实三个药剂页签'
            else:
                if not reached:
                    note(f'{category} 药剂 · 已识别目标页，核对药瓶')
                reached = True
                xy = locate_icon(rgb, cache, target, category)
                stage = ('item', active, xy) if xy else None
                reason = '未连续两帧定位同一药瓶' if xy else '目标药瓶缺失、相似或位置不明'
            guard()
            if (stage and previous and stage[:2] == previous[:2]
                    and same_button(stage[2], previous[2])):
                if not self.same_round(image, plan, guard, note):
                    return
                if stage[0] == 'tab':
                    if last_tab and not same_button(xy, last_tab[2]):
                        note(f'{category} 药剂 · 页签坐标改变，停止重试')
                        return
                    self.tap(xy, guard)
                    tab_tries += 1
                    last_tab = (active, frame_no, xy)
                    previous = None
                    note(f'{category} 药剂 · 已发送第 {tab_tries} 次切页请求，等待目标页')
                    continue
                self.tap(xy, guard, claim, swipe=True)
                note(f'已发送一次 {plan.label} 上滑（{category}页，客户区 {xy}），尚待游戏回执')
                return
            previous = stage
        note(f'{category} 药剂 · {reason}，未发送药剂动作')

    def play(self, plan, guard, claim, note):
        if plan.phase in DRAFT:
            return self.draft(plan, guard, claim, note)

        def menu(image):
            rgb = pixels(image)
            if vision.timeout_draft_geometry(rgb):
                self.handle_starter_notice(image, guard, note)
                return None
            if medicine_tab(rgb) and countdown(rgb):
                return 'medicine'
            return self.battle_bar(image, rgb)

        panel = self.ready_turn(plan, guard, menu, note)
        if not panel:
            return
        self.notice_passed(note, '战斗')
        # A failed item can leave the medicine tray open into the next turn.
        # Never mistake its generic blue controls for the skill bar.
        if plan.kind == 'skill' and panel == 'medicine':
            image = self.frame(guard)
            rgb = pixels(image)
            if not medicine_tab(rgb) or not countdown(rgb) or not self.same_round(image, plan, guard, note):
                return
            labels = self.view.read(image, (1320, 700, 1442, 780), 2, preserve_text=True)
            hits = [xy for t, xy in labels if ''.join(t.split()) == '战斗'
                    and 1320 <= xy[0] < 1442 and 700 <= xy[1] < 780]
            if len(hits) != 1:
                note('药剂栏尚未关闭，未发送技能')
                return
            self.tap(hits[0], guard)
            panel = self.ready_turn(plan, guard,
                                    lambda image: 'skills' if menu(image) == 'skills' else None,
                                    note, timeout=2.0)
            if panel != 'skills':
                return
        if plan.kind == 'switch':
            if self.open_bench(plan, panel, guard, note):
                self.switch_pet(plan, guard, claim, note)
            return
        elif plan.kind == 'skill' and panel == 'skills':
            xy = (SKILLS[plan.slots[0]-1], 794)
            self.tap(xy, guard, claim)
        elif plan.kind == 'item' and panel in ('skills', 'bench', 'medicine'):
            if not self.can_swipe:
                raise BlockedInput('纯句柄无法确认药品上滑')
            return self.use_item(plan, guard, claim, note, panel=panel)
        else:
            raise Halt()
        note(f'已点击 {plan.label} 第 {plan.slots[0]} 格，等待回执')
