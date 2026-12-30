"""Ordinary-user score recovery. No recorder, battle snapshots or matchmaking."""
from pathlib import Path
import os
import subprocess
import sys
import time

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from action_reload import Halt, ordinary_user
from controller import Pilot, SETTLE_PAGES


def idle(root):
    if (root / '.autobattle' / 'run-once').exists():
        return False
    # Inspect only the two assistant process names. Query failure blocks input.
    tasklist = Path(os.environ['SystemRoot']) / 'System32' / 'tasklist.exe'
    for name in ('SeerAssistant.exe', 'Recorder.exe'):
        result = subprocess.run([str(tasklist), '/NH', '/FO', 'CSV', '/FI', 'IMAGENAME eq ' + name],
                                capture_output=True, timeout=3, check=True)
        if not result.stdout.strip() or name.lower().encode() in result.stdout.lower():
            return False
    return True


def recover(root):
    pilot = Pilot(root, queue_match='lobby-only', threaded=False)
    try:
        deadline = time.monotonic() + 15
        # Bind once. Neither changing applications nor moving the mouse
        # during the initial observation should bring a window to the front.
        pilot.bound = pilot.desk.target()
        if not pilot.bound:
            raise Halt()
        point = pilot.desk.mouse_idle_sample()
        if point is None:
            raise Halt()
        time.sleep(.35)
        while not pilot.stop.is_set() and not pilot.paused and time.monotonic() < deadline:
            if not pilot.settled_pages.attempts and pilot.desk.mouse_idle_sample() != point:
                raise Halt()
            pilot.tick()
            if pilot.mouse_wait:
                raise Halt()
            time.sleep(.12)
        if pilot.settled_pages.stage == len(SETTLE_PAGES) - 1 and pilot.stop.is_set():
            print(pilot.status)
            return 0
    except Halt:
        pilot.note('窗口或输入状态改变，已取消恢复')
    finally:
        pilot.close()
        pilot.desk.close()
    print('未核实返回大厅。', pilot.status)
    return 1


def main():
    if len(sys.argv) != 1 or not ordinary_user():
        return 2
    import msvcrt
    root = Path(__file__).resolve().parents[1]
    folder = root / '.autobattle'
    folder.mkdir(exist_ok=True)
    with (folder / 'lobby.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        if not idle(root):
            print('已有助手、录制器或待执行请求，取消恢复。')
            return 2
        return recover(root)


if __name__ == '__main__':
    raise SystemExit(main())
