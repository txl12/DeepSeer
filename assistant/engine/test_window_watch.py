"""Read-only monitor fixtures. No Windows desktop or game is required."""
import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from check_mouse import ReceiptLog, WindowProbe, classify, main


class WatchTests(unittest.TestCase):
    def test_summary_excludes_baseline_and_separates_sends_from_receipts(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            active = folder / 'sports.log'
            active.write_text('12:00:00 fight 1 目标 · 选择及执行一致\n', encoding='utf-8')
            reader = ReceiptLog(folder)
            reader.poll()
            self.assertIn('没有新增操作回执', reader.summary())
            with active.open('a', encoding='utf-8') as stream:
                stream.write('12:00:01 已双击 目标，等待回执\n')
            reader.poll()
            self.assertIn('尚无执行回执', reader.summary())
            with active.open('a', encoding='utf-8') as stream:
                stream.write('12:00:02 fight 2 目标 · 选择及执行一致\n')
                stream.write('12:00:03 fight 3 目标 · 结算动作不同\n')
                stream.write('12:00:04 第 4 回合 · 已阻止误点，请手动操作\n')
            reader.poll()
            reader.poll()
            self.assertEqual(reader.summary(), '新增相符回执 1 · 回执不符 1 · 阻止误点 1')

    def test_sent_waiting_and_receipts_are_distinct(self):
        for event, label in [
            ('已双击 目标 第 4 格头像，等待回执', '发送记录'),
            ('fight 7 · 目标 · 等待面板', '等待'),
            ('第 7 回合 · 窗口坐标未命中，已阻止误点，请手动操作', '阻止误点'),
            ('画面第 8 回合 · 数据第 7 回合，等待同步', '回合不同步'),
            ('replace 7 目标 · 补位已上场', '补位核实'),
            ('fight 8 目标 · 选择及执行一致', '选择及执行核实'),
            ('fight 8 目标 · 选择一致，未按建议结算', '仅选择相符'),
            ('fight 8 目标 · 执行一致（无选择回执）', '仅执行核实'),
            ('fight 8 目标 · 第 8 回合回执缺失，收到第 9 回合，未核实', '回执缺失'),
            ('lineup 1 目标 · 出战名单或顺序不同', '阵容不符'),
            ('选择及执行一致', '其他'),
        ]:
            self.assertEqual(classify('12:34:56 ' + event), label)

    def test_rotation_partial_lines_and_untrusted_text(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            reader = ReceiptLog(folder)
            self.assertIn('暂无', reader.poll())
            self.assertIsNone(reader.poll())
            previous = folder / 'previous.log'
            previous.write_bytes(b'private-text\n')
            baseline = reader.poll()
            self.assertNotIn('private', baseline)
            self.assertIn('previous.log · 已有记录 1 条', baseline)
            active = folder / 'sports.log'
            data = '12:34:56 fight 1 private · 选择及执行一致\r\n'.encode()
            active.write_bytes(data[:-3])
            self.assertIn('sports.log · 已有记录 0 条', reader.poll())
            with active.open('ab') as stream:
                stream.write(data[-3:])
            change = reader.poll()
            self.assertIn('监听期间新增 1 条', change)
            self.assertIn('选择及执行核实 1', change)
            self.assertNotIn('private', change)
            self.assertIsNone(reader.poll())
            active.write_bytes(b'new\n')
            self.assertIn('已有记录 1 条', reader.poll())

    def test_window_state_is_independent_from_receipts(self):
        probe = object.__new__(WindowProbe)
        u = probe.u = Mock()
        u.FindWindowExW.side_effect = [None, 11, 12, 11, None, 11, None]
        self.assertIn('未找到', probe.status())
        self.assertIn('多个', probe.status())

        def client(hwnd, ptr):
            ptr._obj.right, ptr._obj.bottom = (1600, 900)
            return True

        u.GetClientRect.side_effect = client
        u.IsIconic.return_value = False
        u.GetForegroundWindow.return_value = 11
        u.IsHungAppWindow.return_value = False
        self.assertIn('前台 · 客户区 1600×900 · 尺寸匹配', probe.status())
        u.GetForegroundWindow.return_value = 15
        u.IsHungAppWindow.return_value = True
        status = probe.status()
        self.assertIn('后台', status)
        self.assertIn('系统标记无响应', status)
        u.SendMessageW.assert_not_called()
        u.PostMessageW.assert_not_called()

    def test_watch_cannot_fall_through_to_game_or_synthetic_input(self):
        with patch('check_mouse.watch') as read, patch('check_mouse.Desktop') as desktop, \
                patch('check_mouse.WindowInput') as device:
            with patch('sys.argv', ['check_mouse', '--watch', '--package', 'copy']):
                main()
            read.assert_called_once_with(10, Path('copy'))
            for args in [['--watch', '0'], ['--watch', '301'], ['--watch', '--hover'], ['--package', 'copy']]:
                with patch('sys.argv', ['check_mouse', *args]), contextlib.redirect_stderr(io.StringIO()), \
                        self.assertRaises(SystemExit):
                    main()
            desktop.assert_not_called()
            device.assert_not_called()


if __name__ == '__main__':
    unittest.main()
