# Windows 单局托管（实验功能）

单局托管集成在助手的推理进程中。专用启动器才会启用，使用原始的第一推荐，不等后台推演。游戏和数据都在本机，脚本不上传对局、不修改游戏程序。

## 使用方式

建议先启动助手，等小窗就绪再登录游戏并进入 6v6 竞技池。在竞技池里才重启助手，录制器可能会错过己方 12 只精灵的名单，导致整段禁选没有建议。此时请手动选人。进入战斗后，收到完整快照即可自动出招。

| 运行包内的启动方式 | 行为 |
| --- | --- |
| `启动助手.bat` | 原版建议模式 |
| `AutoBattle-1600.cmd` 或带参数 `practice` | 识别竞技池和练习赛倒计时后，自动发起一次练习赛匹配 |
| `AutoBattle-1600.cmd watch` | 手动匹配，由助手接手本局 |
| `AutoBattle-1600.cmd ranked` | 显式选择排位。会影响段位 |

仅支持标题为“赛尔号”的 Unity 客户端，游戏内容区需为 1600×900，保持前台且不要遮挡按钮。助手使用真实鼠标。按 F9 暂停，切走游戏也会暂停对局。回到游戏后按住 F8 片刻，等下一条建议恢复。结束、断线或切换到另一局时停止。不会自动匹配第二局。

模型直接读取本局快照和合法动作。禁选按候选编号对应双方格子，按弹窗正文确认禁用、首发和出战。技能按当前精灵的技能 ID 与 PP 对应技能格。换宠按六只精灵的顺序和体力确认头像位置。使用道具前，在 Windows 本机识别与药品 ID 对应的唯一名称。不会在商店买药。

换宠先双击头像。如果同一回合的精灵栏一直可操作，且没有收到等待或结算事件，依次再尝试上滑和双击。药品上滑后只在同一药品仍出现在同一位置时补滑一次。收到新快照、窗口失焦或用户暂停后撤销旧动作。

## 怎样核对是否成功

运行包中的 `.autobattle/sports.log` 记录当前托管过程，`previous.log` 保留上次启动的日志。

- “已点击”“已双击”“已上滑”表示发出了输入。游戏端的确认要看后续回执。
- “选择及执行一致”表示游戏收到目标 ID，且结算记录出现了对应动作。“选择一致，未按建议结算”表示动作受到回合内效果等因素影响，不能当成操作未发送。
- 预览窗口和日志使用上一条服务器结算的回合号推算下一回合。模型内部保留原来连续的快照序号。收到跳号结算时，日志标注缺失的回合，画面回合和建议不符时跳过该动作。没有新快照期间，助手无法得知最新完整状态。
- 遇到恢复精灵、换号或其他非禁选确认框，请手动处理。录制器断线或缺少名单时，建议先启动助手再登录。关闭当前助手后才能开始新一次托管。

## 本地测试

仓库根目录运行 `python -X utf8 -m unittest discover -s assistant/engine -p test_autobattle.py`。这些测试使用模拟快照和窗口，不操作游戏。运行包的 exercise 模式和回放不会取得单局启动请求。

## 从仓库部署

适用于 Windows 版巴鲁斯 3304 thinking-preview-rev2，以及 64 位 Python 3.12 运行包。需要 Windows 简体中文 OCR。仓库没有完整的模型、录制器和小窗。请使用关闭助手后的原版运行包副本。在仓库根目录的 PowerShell 中执行以下命令。

```powershell
$package = Read-Host '输入运行包副本的根目录'
$original = Join-Path $package 'engine\advise.py'
$expected = 'f545232bc2ecc4297b71a13910291cc4999fbca3'
if ((git -c core.autocrlf=true hash-object --path=assistant/engine/advise.py -- $original) -ne $expected) {
    throw '原文件不匹配，请检查版本或换行符，不要覆盖其他版本'
}
foreach ($file in 'engine/policy.py','app/worker.py') {
    $expected = git rev-parse "0d0c7338:assistant/$file"
    if (!$expected -or (git -c core.autocrlf=true hash-object --path="assistant/$file" -- (Join-Path $package $file)) -ne $expected) {
        throw "版本不匹配 $file"
    }
}
python -m pip install --no-user --only-binary=:all: --python-version 3.12 --target (Join-Path $package '.vision312') -r assistant\requirements-vision.txt
if ($LASTEXITCODE -ne 0) { throw '识别组件未装好' }
foreach ($name in 'advise','autobattle','controller','vision','policy') {
    Copy-Item -LiteralPath "assistant\engine\$name.py" -Destination (Join-Path $package 'engine')
}
Copy-Item -LiteralPath assistant\app\worker.py -Destination (Join-Path $package 'app')
Copy-Item -LiteralPath assistant\AutoBattle-1600.cmd -Destination $package
```
