# Windows 对战助手、连续练习赛与窗口监听

## 鼠标点击

单局和连续练习模式均通过系统鼠标点击游戏。技能、禁选、换宠和药品均使用当前游戏客户区的位置。每组动作前后核对前台窗口、客户区尺寸、光标与目标位置。动作结束时，如果光标仍在助手最后移动到的位置且没有按键占用，就把它移回原处。换宠双击期间只定位和恢复一次。操作会短暂占用鼠标，手动接管前请按 F9。

实测当前客户端在图鉴页面处理窗口消息时，打开了系统光标所在的“皮肤图鉴”，没有打开消息指定的“精灵图鉴”。窗口消息仅保留在诊断与离线测试中。程序不会移动游戏窗口或使用系统触控。

## 选择运行方式

| 运行包内的入口 | 行为 |
| --- | --- |
| `Watch-Window.cmd` | 只读监听 60 秒。可在命令行指定 1 到 300 秒，例如 `Watch-Window.cmd 10` |
| `启动助手.bat` | 普通建议模式，使用服务器回合号显示建议，不执行操作 |
| `AutoBattle-1600.cmd watch` | 手动开局，助手在收到本局建议后操作鼠标 |
| `AutoBattle-1600.cmd` 或带参数 `practice` | 尝试一次练习赛匹配。无法确认点击位置时取消匹配 |
| 双击 `Practice-Loop.cmd` 或运行 `AutoBattle-1600.cmd loop` | 连续匹配练习赛，按 F9 暂停。不会切换到排位赛 |
| `AutoBattle-1600.cmd ranked` | 尝试一次排位匹配，会影响段位 |

只读监听可以单独运行。它检查游戏窗口句柄、前后台、客户区尺寸和系统响应标记，分别汇总历史日志及监听期间新增的操作和回执。不启动游戏、助手或匹配，不发送输入。窗口可响应不能证明游戏收到了某个操作。

建议先启动助手，等小窗就绪再登录游戏。已进入竞技池后才重启助手可能错过己方 12 只精灵的名单，届时需手动选人。请让“赛尔号”Unity 客户端保持前台，游戏内容区为 1600×900。按 **F9** 暂停，失焦也会暂停。回到原游戏窗口后按住 **F8** 片刻恢复，对局中等待下一条新建议。单局模式在本局结束、断线或切换对局后停止。

## 连续练习赛

只有 `Practice-Loop.cmd` 和 `AutoBattle-1600.cmd loop` 会续局。进入练习赛大厅后，助手核对竞技池、练习赛标识、按钮文字和开放时间。若出现排位按钮，助手暂停。直接双击 `AutoBattle-1600.cmd` 仍只尝试匹配一局。

1. 每次点击匹配后，助手会等待选人或战斗数据，最长 **150 秒**。超时未收到回执、通信中断或局号不符时，助手停止连续练习，不会重复点击匹配。停止后需重新启动，F8 只能恢复暂停。
2. 对局结束时，助手先核对当前局号、结算快照和助手返回的结束事件。只有连续两帧的结果页面与继续按钮位置一致时才点击，每种已识别页面最多点击一次。额外的结算弹窗只在单个确认按钮和“恭喜你获得了胜利”或“很遗憾，你战败了”与本局结果一致时通过。平局提示及其他弹窗请手动处理。
3. 结算后 **45 秒**内未确认返回练习赛大厅，助手会暂停。检查画面后，在同一窗口按 F8 重试。确认回到大厅后，助手会再次核验练习赛按钮，再开始下一局。

## 如何核对操作

灰色技能格有时仍可用。助手会核对当前精灵、技能 ID 和槽位，要求该技能在实况和模型的合法动作列表中各出现一次。普通技能 PP 耗尽时不会点击。第五技能若在技能目录中标明 PP 上限为 0，则允许在 PP 为 0 时使用。若目录缺少上限，只有圣光莫妮卡（3711）第五格的技能 38319 可按此例外处理。

- 模型使用当前快照中的精灵、药品、合法动作及技能 PP。每次选人确认前检查弹窗正文。换宠按六只精灵的顺序和体力定位头像。只在回合、面板和目标均核实后尝试双击。如果仍停留在同一回合的精灵栏，且没有收到等待或结算事件，依次重试上滑和双击。药品上滑前需要核实唯一名称，重试前还会核对位置和回合。
- 画面仍在播放上一回合动画时，等待它追上当前建议。等待期间和没有新快照时，助手继续识别画面回合号。连续两帧确认画面领先后，显示画面及数据回合，拦截旧动作和迟到的推演。录制器未补齐信息时，无法仅靠回合号推断状态。
- 使用服务器结算号校正模型剩余回合和模拟器时钟，保留倒下后等待补位的阶段。历史记录补回时，同一回合、同一阶段的动作不会重复发送。补位和普通出招分开核对。
- `.autobattle/sports.log` 记录本次过程，`previous.log` 保留上次日志。“已点击”“已双击”只说明已发出消息。“选择及执行一致”表示选择及结算动作与目标 ID 相符。“选择一致，未按建议结算”只核实了选择。缺失回执的动作不能算作执行成功。手动选择同一动作时，日志无法单独证明操作来源。

## 本地测试

仓库根目录运行 `python -B -X utf8 -m unittest discover -s assistant/engine -p "test_*.py"`。离线测试使用模拟窗口和快照。运行 `python -B -X utf8 assistant/engine/check_mouse.py` 会用隐藏测试窗口检查双击与上滑的消息序列，不会向游戏发送按键。自测期间系统光标位置可能因外部输入发生变化。

在测试运行包根目录执行以下命令，可对传送舱大厅和图鉴之间的切换做单次鼠标测试。先保持游戏在对应页面前台。每条命令只执行一个方向，识别失败时不会补点。使用本机简体中文 OCR 检查页面切换。

```powershell
.\runtime\python.exe -I -X utf8 -Bu -c "import sys;sys.path.insert(0,'engine');import check_mouse;check_mouse.main()" --menu atlas
.\runtime\python.exe -I -X utf8 -Bu -c "import sys;sys.path.insert(0,'engine');import check_mouse;check_mouse.main()" --menu back
```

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
Copy-Item -LiteralPath assistant\AutoBattle-1600.cmd,assistant\Practice-Loop.cmd,assistant\Watch-Window.cmd,assistant\AUTO_BATTLE.md -Destination $package
```
## 2026-12-30: 焦点恢复与练习赛专用面板

- `Control-Panel.cmd`：同以前，默认两个开关都关闭，首局手动开始。
- `Practice-Panel.cmd`：明确选择练习赛专用测试，两开关默认打开，仅通过核实练习赛大厅触发匹配；未收到本次匹配回执的对局不会接管。
- 游戏窗口失焦或尺寸变化：立刻撤销未发送动作，保留原窗口和已发送回执；原 HWND、标题、类名、1600×900 恢复且稳定 250ms 后自动恢复，只使用恢复后收到的新建议，不重放旧点击。
- 用户按 F9 或在面板手动暂停、异常暂停：保持暂停，只有原窗口中的新的 F8 才恢复。错误窗口不接管，用户仍可随时关闭自动出招或自动下一局。
- 回归：166 项测试通过（新增 7 项焦点/练习面板测试）；真实练习赛输入/结算仍需运行验证。

## 练习赛按钮核验

单次练习与连续练习使用相同入口核验：两次读取竞技大厅标记、练习赛标签和可读倒计时（大于 15 秒），任一步骤不符都不点击。练习模式不切排位。

选人可以自动完成，确认另算。BP 可自动确认的完整问句必须先用真实练习画面核实，按禁用、首发、出战分别登记；按钮在连续两帧布局及原始正文一致时最多按一次，随后等阶段回执。当前三个阶段没有带实图依据的完整问句，助手会提示手动确认并继续等回执。历史单测里的“确定禁用吗”和阵容问句只是夹具，不是线上授权或实测记录。胜负结算的既有单按钮流程不变，未知平局二次弹窗仍不点。

## 结算输入回执与限次重试

每个本局胜负匹配且已核实的结果页，分别记录鼠标输入发送次数和后续页面证明的通过状态。发送后至少 1.2 秒仍识别到同一页、同一结果和同一按钮位置，且连续两帧都成立，才允许一次重试；最多发送两次，仍停留时明确提示人工处理。后续页连续两帧确认进展后，之前页面永久退出本局输入候选；未知、遮挡、多个候选和位置改变不再点击。练习赛大厅也由两帧识别证明，排位按钮立即停止。之后仍须通过练习入口及新局号回执，不能仅凭发送结算输入宣布续局成功。

实战 07:45:59 收到本局结果，07:46:05 和 07:46:07 分别记录两页的点击发送，07:46:25 失焦前未观察到大厅或新局回执。历史日志不保存点击前后图，不能确认第二次点击为何没有产生所需进展；本修复的离线验证不等于实机复现。

## 药剂栏视觉定位（本机派生缓存）

旧版直接匹配药名 OCR，但实际底部只显示瓶子图标及库存数字；实际截图 47 回合选中 HP 页，而此前 44/45 回合推荐的高级活力药剂（300018）是 PP+20。药剂类别由发行包的 `seer_unity.sqlite` 官方 `battle_items` 核对，而非固定物品序号。当前支持的药剂均先核对类别，已经打开药栏时不会再次切换道具按钮。单次切换正确类别后必须由后续图像确认进入该页；连续两帧确认本回合唯一图标后，发送一次原有上滑动作并等待对局回执。缺少缓存、页面不明、OCR标签失败、多个相似图标、切换失败均明确不发送药剂动作。不会假定第一瓶对应某物品，也不会自动补发已发送的药剂。

准备本机缓存（例：PowerShell，当前目录为测试运行包，不需要联网）：

```powershell
$db = Get-ChildItem '.\\step-*\\engine\\scripts\\data\\processed\\seer_unity.sqlite' | Select-Object -First 1 -ExpandProperty FullName
.\\runtime\\python.exe -B .\\engine\\medicine_icons.py --game 'D:\\SeerLauncher\\Games\\NewSeer' --db $db --pillow .\\.vision312 --output .\\.autobattle\\medicine-icons.json
````

缓存来源为本机官方 UnityFS petItem 资源及同 ID 的 Texture2D（BC7），仅保留匹配所需的不透明像素样本；不提交缓存或原图到仓库。游戏更新导致 manifest 哈希不符时应重新派生，资源缺失或格式不符停止药剂自动化。当前安装已成功派生 14 个 HP/PP 竞争身份。用户截图像素离线对照：300751（雷诺急救包）23.5/次近73.5、300749（修的神奇药水）36.5/次近73.1；这张 HP 图中推荐的 300018 最佳误差不低于59.6，低置信误识别被拒绝。300861 虽为最接近金瓶，但44.3超过阈值40，暂不滑动。已选 PP 页图和实际药剂上滑回执尚未实测；不得把离线色差对照当成实机施药成功。
