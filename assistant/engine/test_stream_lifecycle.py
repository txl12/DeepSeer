"""Exercise the advisor's JSON stream without loading release tables or a model."""
import ast
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import Mock, call

from autobattle import display_round


def stream_code():
    # Importing advise loads hud110's release-only CSVs. Run just the real
    # service function and its try/finally call site, never worker startup.
    path = Path(__file__).with_name('advise.py')
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    service = next(n for n in tree.body
                   if isinstance(n, ast.FunctionDef) and n.name == 'serve_requests')
    wrapper = next(n for n in ast.walk(tree) if isinstance(n, ast.Try)
                   and any(isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call)
                           and isinstance(stmt.value.func, ast.Name)
                           and stmt.value.func.id == service.name for stmt in n.body))
    return compile(ast.Module(body=[service, wrapper], type_ignores=[]), str(path), 'exec')


STREAM = stream_code()


class StreamLifecycle(unittest.TestCase):
    def setUp(self):
        self.session = Mock(history=[])
        self.session.rt.version = 'offline'
        self.session.process.return_value = dict(type='advice', phase='replace', battle_id=2,
                                                 turn=1, top=[dict(action_type='switch')])
        self.own = Mock()
        self.pilot = Mock()
        self.pilot.stale.side_effect = lambda obj: (
            obj.get('battle', {}).get('battle_id') == 1 or obj.get('bp', {}).get('session_id') == 1)
        self.pilot.present.side_effect = lambda obj, reply: reply
        self.look = Mock(replies=0)
        self.look.skip.return_value = 'offline'
        self.tickets = []

        def follow(line, response):
            self.look.replies += 1
            self.tickets.append(self.look.replies)
        self.look.follow.side_effect = follow
        self.current = dict(type='battle_snapshot', battle=dict(battle_id=2, turns=[]))
        self.old = dict(battle_id=1, turns=[], result=dict(winner='draw'))

    def stream(self, *frames):
        lines = [f if isinstance(f, str) else json.dumps(f) for f in frames]
        output = io.StringIO()
        with redirect_stdout(output):
            exec(STREAM, dict(args=SimpleNamespace(replay=None, progress=False),
                              sys=SimpleNamespace(stdin=lines), json=json, perf_counter=perf_counter,
                              session=self.session, own_resistance=self.own, look=self.look,
                              unavailable='offline', pilot=self.pilot, display_round=display_round))
        rows = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(rows[0]['type'], 'ready')
        self.assertEqual(len(rows), len(lines) + 1)
        return rows[1:]

    def test_old_frames_get_one_stop_without_touching_new_session(self):
        old_bp = dict(type='bp_snapshot', bp=dict(session_id=1))
        replies = self.stream(self.current, self.old, old_bp,
                              dict(type='battle_snapshot', battle=self.old), self.current)
        self.assertEqual([r['type'] for r in replies], ['advice', 'stop', 'stop', 'stop', 'advice'])
        self.assertTrue(all('top' not in r for r in replies[1:4]))
        self.assertEqual(self.tickets, [1, 5])
        self.assertEqual(self.look.cancel.call_count, 2)
        for fn in (self.pilot.before, self.own.feed, self.session.process):
            self.assertEqual(fn.call_args_list, [call(self.current)] * 2)
        self.assertEqual(self.pilot.observe.call_count, 2)
        self.assertEqual(self.session.flush.call_count, 2)
        self.pilot.pause.assert_not_called()
        self.pilot.close.assert_called_once_with()

    def test_no_pilot_keeps_original_stream_and_phase_translation(self):
        self.pilot = None
        replies = self.stream(self.old, self.current)
        self.assertEqual(self.tickets, [1, 2])
        self.assertEqual(self.session.process.call_count, 2)
        self.assertEqual(self.own.feed.call_count, 2)
        self.assertEqual(replies[1]['phase'], 'fight')
        self.assertEqual(self.look.follow.call_args.args[1]['phase'], 'replace')

    def test_invalid_frame_pauses_and_preserves_next_reply_number(self):
        replies = self.stream('{bad json', self.current)
        self.pilot.pause.assert_called_once()
        self.assertEqual([r['type'] for r in replies], ['stop', 'advice'])
        self.assertEqual(self.tickets, [2])
        self.session.process.assert_called_once_with(self.current)

    def test_stale_frame_without_forecast(self):
        self.look = None
        self.assertEqual(self.stream(self.old)[0]['type'], 'stop')
        self.session.process.assert_not_called()
        self.pilot.before.assert_not_called()

    def test_empty_eof_stops_input(self):
        self.assertEqual(self.stream(), [])
        self.pilot.close.assert_called_once_with()

    def test_unhandled_failure_stops_input(self):
        self.session.process.side_effect = RuntimeError('worker failed')
        with self.assertRaisesRegex(RuntimeError, 'worker failed'):
            self.stream(self.current)
        self.pilot.close.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
