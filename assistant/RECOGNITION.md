# 对局数据从哪里来，建议怎样变成操作

**可以直接复用助手的首选动作。** [assistant/engine/advise.py](engine/advise.py) 的 `serve_requests` 把快照和模型答复一起交给 `Pilot.observe`，无需另写脚本识别整支队伍。当前分支通过游戏界面执行动作。[assistant/engine/policy.py](engine/policy.py) 的 `Runtime.play` 经 `Runtime.send` 调用本地模拟引擎，仓库里未见可直接向游戏提交招式的接口。

| 核对对象 | 数据与代码入口 |
| --- | --- |
| 实况来源 | [assistant/app/worker.py](app/worker.py) 的 `main` 启动推理脚本。[assistant/engine/advise.py](engine/advise.py) 的 `serve_requests` 在实况模式逐行读取标准输入中的 JSON。按[仓库说明](../README.md#怎么用)，录制器监听本机战斗通信。当前仓库缺少录制器与小窗的 C# 源码，无法核实底层采集、解码和漏报原因。 |
| 精灵背包与阵容 | [assistant/engine/policy.py](engine/policy.py) 的 `Runtime.bp` 使用禁选快照的 `my_bag` 和 `opponent_pool`。[assistant/engine/autobattle.py](engine/autobattle.py) 的 `draft_plan` 按 `catch_time` 和槽位核对双方各 12 只候选。开战后 `team_slots` 核对己方六只出战精灵与 `bench_hp` 的顺序、体力。 |
| 技能与合法动作 | [assistant/engine/advise.py](engine/advise.py) 的 `Session.handle` 从 `battle._live` 读取当前状态和 `legal_actions`。[assistant/engine/autobattle.py](engine/autobattle.py) 的 `battle_plan` 要求首选目标在实况和模型的合法列表中各出现一次，再按 `current.player.skills` 的 ID、槽位与 PP 校验。灰色本身不能判定禁用，宁界之律和零 PP 第五技能的例外见[操作说明](AUTO_BATTLE.md#如何核对操作)。 |
| 药品与余量 | [assistant/engine/buffs85.py](engine/buffs85.py) 的 `rescue` 对三种救援药按每种 5 次起算，扣除已记录的己方使用次数。缺回合会影响估计，无法据此知道账号全部库存。[assistant/engine/vision.py](engine/vision.py) 的 `medicine` 用药品 ID 查中文名，在药品栏 OCR 结果中只接受唯一匹配，遇购买提示则跳过。 |
| 点击与回执 | [assistant/engine/controller.py](engine/controller.py) 的 `Desktop.ready_turn` 核对画面回合与面板，`Desktop.play` 按计划选择技能、换宠或用药，`MouseInput.press` 操作系统鼠标。[assistant/engine/autobattle.py](engine/autobattle.py) 的 `receipt` 用后续快照区分选择与实际执行。缺少回执时，单凭点击日志无法确认游戏收到了动作。 |
