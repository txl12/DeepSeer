# Windows 单局托管（实验功能）

本分支在原助手之外提供可选控制器。原助手仍按原流程显示建议。控制器使用本机前台鼠标，按推理进程首次可执行的第一推荐操作，不等待后台推演改推。它不会启动游戏、匹配下一局、处理断线重连或关闭弹窗。

## 准备

需要完整巴鲁斯 3304 thinking-preview-rev2 运行包。预设启动器使用包内 Python，手工录制示例使用系统 Python 3.11。仓库缺少权重、录制器和小窗，不能单独实战。请用一份新的运行包副本操作，关闭该副本的助手。以同时包含 active、app、engine 的文件夹为根目录。在仓库根目录打开 PowerShell，先核对运行包原始文件与分支修改前一致。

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
Copy-Item assistant\engine\advise.py,assistant\engine\autobattle.py,assistant\engine\controller.py,assistant\engine\policy.py -Destination (Join-Path $package 'engine')
Copy-Item assistant\app\worker.py -Destination (Join-Path $package 'app')
Copy-Item assistant\AutoBattle-1600.cmd -Destination $package
Set-Location $package
```

如果安装包校验拒绝启动，恢复原副本。后续命令均在运行包根目录执行。只在允许自动操作的场景使用，先做预览。

## 1600×900 预设

关闭旧助手和预览进程，双击运行包副本里的 `AutoBattle-1600.cmd`。保留控制台窗口，等助手显示等待对局。切到标题为「赛尔号」、游戏内容区恰好 1600×900 的窗口，在进入禁选前按 F8，控制台应显示「已启用」。F9 停止。切走游戏会暂停。若已单独启动修改过的助手，可用 `python engine/controller.py --seer1600` 单独启动预设控制器。

预设按 4 列 3 行处理禁选和后排，按 1 至 4、最左侧第五技能映射招式。主动换宠先打开精灵面板，补位直接选择。换宠要求出战名单与当前六个血量槽位顺序一致。预设不含道具与空过。颜色检查可能受遮挡、动画和画面设置影响，不能确认游戏一定接受操作。此预设已用本机对局离线回放验证动作顺序，实际点击与面板颜色仍需实测。

## 预览与录制

1. 正常启动助手，在单独的 PowerShell 窗口运行 `python engine/controller.py`。默认只打印新建议、回合和动作键，不点击。回放和助手的 exercise 模式不会发出控制事件。记下动作键，Ctrl+C 退出预览。
2. 例如运行 `python engine/controller.py --record slot:2`，切回游戏。鼠标移到该技能按钮上按 F6，再按 F7 保存。录制时控制器不代点。多步操作可先按 F6 记下打开菜单的位置，手动打开菜单，再按 F6 记下目标，最后按 F7。F9 放弃录制。重复录制同一键会覆盖该键。
3. 建议为每一步设置颜色校验。按 F6 前，将鼠标移到能识别当前菜单的稳定色块，按 F5 记录，再移到要点击的位置按 F6。避开动画和悬停高亮区域。各 RGB 分量允许相差 18。未设 F5 的步骤只核对窗口与坐标，可能误点同一窗口内的弹窗。
4. 每个动作键都要分别录制。窗口标题、类型和客户区尺寸必须与首次录制一致。游戏布局、缩放、技能顺序或阵容变化后重新核对。录制结果保存在本地 `.autobattle/buttons.json`，可在关闭控制器后备份并移走此文件重新校准。

| 动作键示例 | 点击内容 |
| --- | --- |
| `skill:5:12` | 精灵 5 的技能 12，优先于通用槽位 |
| `slot:2` | 当前快照技能列表的第 2 项，从 1 开始。仅在核实与画面位置一致时使用 |
| `switch:8` | 主动换上精灵 8，可含菜单和确认步骤 |
| `replace:8` | 阵亡后补位到精灵 8，需要单独录制 |
| `ban:0`、`starter:0`、`lineup:0` | 禁选、首发、后排，直接使用预览显示的原始格号 |
| `item:21`、`pass` | 使用道具 21 或空过 |

数字仅作示例。换宠按目标精灵编号映射，目标位置随队伍顺序变化时，固定坐标可能不再有效。建议使用目标头像的稳定颜色校验。不要录入跨回合操作。

## 启用与停止

运行 `python engine/controller.py --live`，切到已校准的游戏窗口，**按 F8 启用，按 F9 停止**。热键采用轮询，按住约半秒，游戏也可能收到相同按键。只处理启用后新收到的建议。不要同时手动操作鼠标。控制器不会识别游戏是否实际接受点击。

- 每一步先等待 350 毫秒并核对前台窗口、建议有效性与遮挡。超过 4 秒、切换窗口、未录制动作或执行中建议变化会暂停。先手动确认当前界面，再按 F8 等下一条建议。
- 同一进程内同局、同阶段、同回合只尝试一次，中途停止也不自动重试。补位和正常出招分别计数。缺少合法动作、当前状态缺失、重复技能编号等情况跳过。若唯一缺失标记为「网络数据缺了一段」，仅在核对当前双方状态、我方队伍顺序、体力和合法动作后允许技能或换宠。控制台会提示历史缺段，模型判断仍可能受影响。
- 收到对局结束或数据源断开事件会解除托管。只开一个助手和一个控制器。Ctrl+C 退出控制器。若异常退出，确认旧控制器已关闭后可移走 `.autobattle/listening`。运行期间 `.autobattle/latest.json` 仅保存最近一条动作事件，正常退出会清理。不要分享本地配置或日志。

## 离线测试

从 Git 仓库根目录运行 `python -m unittest discover -s assistant/engine -p test_autobattle.py`。测试使用合成快照和模拟鼠标，不连接游戏。
