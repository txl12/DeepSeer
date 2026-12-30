"""Reload the ordinary user's action code without restarting the recorder or model.

The control file can request exactly one operation. It never supplies a path,
a Python expression, a battle mode, or authority to resume a paused pilot.
"""
import importlib
import os
from pathlib import Path
import sys
import time
import types
import uuid


class Halt(Exception):
    """A stale snapshot or manual intervention cancelled the pending input."""


class DraftNotice(Halt):
    """A draft notice obscures the board; return to the independent observer."""


class BlockedInput(Halt):
    """The target is obscured, or another input took precedence."""


class MouseBusy(BlockedInput):
    def __init__(self, cause, *, sent=False):
        self.cause, self.sent = cause, sent
        super().__init__(f'鼠标暂忙：{cause}（{"已发送" if sent else "未发送"}）')


def ordinary_user():
    if sys.platform != 'win32':
        return False
    import ctypes
    return not ctypes.WinDLL('shell32').IsUserAnAdmin()


def fresh_actions():
    """Stage the installed modules as a private package. Never mutate live imports."""
    name = '_deepseer_actions_' + uuid.uuid4().hex
    package = types.ModuleType(name)
    package.__path__ = [str(Path(__file__).resolve().parent)]
    sys.modules[name] = package
    try:
        importlib.invalidate_caches()
        return importlib.import_module(name + '.controller')
    finally:
        # All imports within the private package are eager. Instances keep the
        # module globals alive until the last action using this generation ends.
        for key in tuple(sys.modules):
            if key == name or key.startswith(name + '.'):
                del sys.modules[key]


def write(path, value):
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        tmp.write_text(value, encoding='ascii')
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def read(path):
    try:
        with path.open(encoding='ascii') as source:
            return source.read(100)
    except (OSError, UnicodeError):
        return ''


class ReloadGate:
    """Polled only between ticks of the single input thread."""
    def __init__(self, folder):
        self.command = folder / 'reload.request'
        self.status = folder / 'reload.status'
        self.session = uuid.uuid4().hex
        self.pending = ''
        self.reply = ''
        self.was_idle = False
        self.next_check = 0
        self.publish('ready')

    def publish(self, state):
        write(self.status, f'{self.session} {state} {self.pending}'.strip())

    def poll(self, pilot):
        now = time.monotonic()
        idle = pilot.reload_idle()
        became_idle = idle and not self.was_idle
        self.was_idle = idle
        # The first tick back in the lobby can already claim the next match.
        # Throttle empty file checks, never an acknowledged or just-idle job.
        if not self.pending:
            if not became_idle and now < self.next_check:
                return
            self.next_check = now + .4
            request = read(self.command)
            if not request:
                return
            try:
                self.command.unlink(missing_ok=True)
            except OSError:
                return
            session, _, ident = request.partition(' ')
            if (session != self.session or len(ident) != 32
                    or any(c not in '0123456789abcdef' for c in ident)):
                return
            self.pending = ident
            self.reply = 'waiting'
        if idle and self.reply in ('', 'waiting'):
            try:
                loaded = pilot.reload_actions(fresh_actions)
            except Exception as exc:
                pilot.note('出招模块更新失败，保留当前版本 · ' + type(exc).__name__)
                self.reply = 'failed'
            else:
                if loaded:
                    self.reply = 'loaded'
        if self.reply:
            # On Windows the client may still have the old status file open.
            # Retry the acknowledgement only, never the action swap itself.
            try:
                self.publish(self.reply)
            except OSError:
                return
            if self.reply != 'waiting':
                self.pending = ''
            self.reply = ''

    def close(self):
        if read(self.status).split()[:1] == [self.session]:
            try:
                self.status.unlink(missing_ok=True)
            except OSError:
                # A reader can briefly deny deletion. Do not block OCR cleanup.
                pass


def request(folder, timeout=6):
    status = folder / 'reload.status'
    state = read(status).split()
    if len(state) < 2 or len(state[0]) != 32:
        return 'offline'
    if state[1] == 'waiting':
        return 'waiting'
    session, ident = state[0], uuid.uuid4().hex
    write(folder / 'reload.request', session + ' ' + ident)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = read(status).split()
        if (state and state[0] != session) or not status.exists():
            return 'offline'
        if len(state) == 3 and state[0] == session and state[2] == ident:
            if state[1] in ('failed', 'loaded'):
                return state[1]
            if state[1] == 'waiting':
                # The host only publishes waiting after deferring the swap.
                return 'waiting'
        time.sleep(.1)
    return 'unconfirmed'


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    try:
        result = request(root / '.autobattle')
    except OSError:
        result = 'unconfirmed'
    print({
        'loaded': 'Actions reloaded. Recorder and F9 state unchanged.',
        'waiting': 'Request queued until the current action or match finishes. See sports.log.',
        'failed': 'Action reload failed. Previous version retained. See sports.log.',
        'offline': 'No compatible action worker. Start the updated assistant once.',
        'unconfirmed': 'No acknowledgement yet. Check sports.log before retrying.',
    }[result])
    sys.exit(0 if result in ('loaded', 'waiting') else 1)
