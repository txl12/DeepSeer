"""Read the current lobby only. The selected one-game launcher rechecks it."""
from pathlib import Path
import sys
import time

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from action_reload import Halt, ordinary_user
from controller import Desktop, F9, pixels
from vision import competitive, draft_dialog, practice_banner, ranked_button, timeout_draft_geometry


PRACTICE, RANKED = 10, 20


def detect(desk):
    bound = desk.target()
    if not bound:
        return None

    def guard():
        if desk.down(F9) or desk.target() != bound:
            raise Halt()

    previous = None
    for _ in range(2):
        guard()
        image = desk.frame(guard)
        rgb = pixels(image)
        if not competitive(rgb) or draft_dialog(rgb) or timeout_draft_geometry(rgb):
            return None
        practice, ranked = practice_banner(rgb), ranked_button(rgb)
        if practice == ranked:
            return None
        if not (desk.practice_text(image) if practice else desk.ranked_text(image)):
            return None
        guard()
        selected = PRACTICE if practice else RANKED
        if previous is not None:
            return selected if selected == previous else None
        previous = selected
        time.sleep(.35)


def main():
    if len(sys.argv) != 1 or not ordinary_user():
        return 1
    desk = Desktop(mouse=False)
    try:
        # A visible launcher can take focus on startup. Never activate the game.
        deadline = time.monotonic() + 30
        while not desk.target():
            if desk.down(F9) or time.monotonic() >= deadline:
                return 1
            time.sleep(.15)
        return detect(desk) or 1
    except Halt:
        return 1
    finally:
        desk.close()


if __name__ == '__main__':
    raise SystemExit(main())
