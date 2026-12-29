# Windows 单局助手与窗口监听

## 当前客户端的限制

赛尔号 Windows 客户端的图鉴菜单测试中，发送给“精灵图鉴”的窗口消息打开了系统光标所在的“皮肤图鉴”。向大厅空白区域投递和同步发送移动消息时，该区域也没有出现游戏光标。因此，当前版本**不能可靠地在任意位置自动出招或换宠**。

助手只向已绑定的游戏窗口发送客户区消息。它不会移动系统光标、模拟系统鼠标或发送系统触控。光标未恰好位于目标点、窗口被遮挡、发现多个同名游戏窗口或系统标记窗口无响应时，助手会阻止点击。即使发送时光标对准目标，消息处理前移动光标也有误点风险。仅查看建议时请使用普通启动方式。

## 选择运行方式

| 运行包内的入口 | 行为 |
| --- | --- |
| `Watch-Window.cmd` | 只读监听 60 秒。可在命令行指定 1 到 300 秒，例如 `Watch-Window.cmd 10` |
| `启动助手.bat` | 普通建议模式，使用服务器回合号显示建议，不执行操作 |
| `AutoBattle-1600.cmd watch` | 手动开局，启用单局回合监测和受限的窗口输入 |
| `AutoBattle-1600.cmd` 或带参数 `practice` | 尝试一次练习赛匹配。无法确认点击位置时取消匹配 |
| `AutoBattle-1600.cmd ranked` | 尝试一次排位匹配，会影响段位 |

只读监听可以单独运行。它检查游戏窗口句柄、前后台、客户区尺寸和系统响应标记，分别汇总历史日志及监听期间新增的操作和回执。不启动游戏、助手或匹配，不发送输入。窗口可响应不能证明游戏收到了某个操作。

建议先启动助手，等小窗就绪再登录游戏。已进入竞技池后才重启助手可能错过己方 12 只精灵的名单，届时需手动选人。单局模式要求“赛尔号”Unity 客户端保持前台，游戏内容区为 1600×900。按 F9 暂停，失焦也会暂停。回到原游戏窗口后按住 F8 片刻，等下一条新建议。结束、断线或切换对局后停止，不自动开第二局。

## 单局模式如何核对操作

- 模型使用当前快照中的精灵、药品、合法动作及技能 PP。每次选人确认前检查弹窗正文。换宠按六只精灵的顺序和体力定位头像。只在回合、面板和目标均核实后尝试双击。第一次失败时复核后再尝试双击。当前客户端无法核实上滑轨迹，已拦截换宠上滑和自动用药。
- 画面仍在播放上一回合动画时，等待它追上当前建议。等待期间和没有新快照时，助手继续识别画面回合号。连续两帧确认画面领先后，显示画面及数据回合，拦截旧动作和迟到的推演。录制器未补齐信息时，无法仅靠回合号推断状态。
- 使用服务器结算号校正模型剩余回合和模拟器时钟，保留倒下后等待补位的阶段。历史记录补回时，同一回合、同一阶段的动作不会重复发送。补位和普通出招分开核对。
- `.autobattle/sports.log` 记录本次过程，`previous.log` 保留上次日志。“已点击”“已双击”只说明已发出消息。“选择及执行一致”表示选择及结算动作与目标 ID 相符。“选择一致，未按建议结算”只核实了选择。缺失回执的动作不能算作执行成功。手动选择同一动作时，日志无法单独证明操作来源。

## 本地测试

仓库根目录运行 `python -B -X utf8 -m unittest discover -s assistant/engine -p "test_*.py"`。离线测试使用模拟窗口和快照。运行 `python -B -X utf8 assistant/engine/check_mouse.py` 会用隐藏测试窗口检查双击与上滑的消息序列，不会向游戏发送按键。自测期间系统光标位置可能因外部输入发生变化。

## 从仓库部署

适用于 Windows 版巴鲁斯 3304 thinking-preview-rev2，以及 64 位 Python 3.12 运行包。需要 Windows 简体中文 OCR。仓库没有完整的模型、录制器和小窗。请使用关闭助手后的原版运行包副本。在仓库根目录的 PowerShell 中执行以下命令。

```powershell
$package = Read-Host '输入运行包副本的根目录'
$original = Join-Path $package 'engine\advise.py'
$expected = 'f545232bc2ecc4297b71a13910291cc4999fbca3'
if ((git -c core.autocrlf=true hash-object --path=assistant/engine/advise.py -- $original) -ne $expected) {
    throw '原文件不匹配，请检查版本或换行符，不要覆盖其他版本'
}
foreach ($file in 'engine/policy.py','engine/reviewer.py','app/worker.py') {
    $expected = git rev-parse "0d0c7338:assistant/$file"
    if (!$expected -or (git -c core.autocrlf=true hash-object --path="assistant/$file" -- (Join-Path $package $file)) -ne $expected) {
        throw "版本不匹配 $file"
    }
}
python -m pip install --no-user --only-binary=:all: --python-version 3.12 --target (Join-Path $package '.vision312') -r assistant\requirements-vision.txt
if ($LASTEXITCODE -ne 0) { throw '识别组件未装好' }
foreach ($name in 'advise','autobattle','controller','vision','policy','reviewer','check_mouse') {
    Copy-Item -LiteralPath "assistant\engine\$name.py" -Destination (Join-Path $package 'engine')
}
Copy-Item -LiteralPath assistant\app\worker.py -Destination (Join-Path $package 'app')
Copy-Item -LiteralPath assistant\AutoBattle-1600.cmd,assistant\Watch-Window.cmd,assistant\AUTO_BATTLE.md -Destination $package
```
