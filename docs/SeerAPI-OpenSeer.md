# SeerAPI 与 OpenSeer 选型

优先做静态资料对照，再评估第二套模拟器。第一步不需要训练模型。

| 要解决的问题 | 项目 | 边界 |
| --- | --- | --- |
| 查询名称、技能与 PP 上限 | [SeerAPI/seerapi](https://github.com/SeerAPI/seerapi) | 包含数据模型、SDK 和 Solaris 解析工具。单独 Fork 主仓不会得到完整的离线资料库。 |
| 固定版本、离线重建 | [config-sources](https://github.com/SeerAPI/config-sources) 与 [patch-sources](https://github.com/SeerAPI/patch-sources) | 分别记录配置和社区修订的版本。先列出和本地库的差异。 |
| 确认本局谁上场、哪个技能能用 | [DeepSeer 的识别流程](../assistant/RECOGNITION.md) | 当前槽位、剩余 PP 和结果需要实况快照及回执。图鉴不能补回缺失的回合。 |
| 离线 6 对 6 对战、比较策略和训练 | [hmty-CHEN/OpenSeer](https://github.com/hmty-CHEN/OpenSeer) | 作者标明一次性发布，后续机制可能变化。建议独立运行并记录数据版本。 |

## 实例核对

[圣光莫妮卡](https://api.seerapi.com/v1/pet/3711)的技能表中，编号 38319 的 `is_fifth` 为真。[王·圣语空心](https://api.seerapi.com/v1/skill/38319)的 `max_pp` 为 0，威力为 160。零上限与普通技能 PP 耗尽要分别处理。是否可以使用仍由本局技能栏、两份合法动作和界面回合共同决定。

[DeepSeer 的模拟器建库脚本](../sim/scripts/setup_data.py)已经使用 SeerAPI 的公开资料。[助手](../assistant/engine/policy.py)从配套本地数据库读名称。建议离线按编号核对第五技能和 PP 上限。在确认差异前保留原库，避免对战中等待网络。只查询公开编号，不上传对局信息。

## OpenSeer 的最小评估

1. 按[数据说明](https://github.com/hmty-CHEN/OpenSeer/blob/main/ASSET_AUDIT.md)固定配置及补丁版本。上游推荐 Linux x86-64、Python 3.12 和 C++20。单局查询另需版本匹配的 NPZ 权重，不能直接替换 [DeepSeer 的 Torch 存档](../assistant/model/see/model.py)。
2. 用[单局查询示例](https://github.com/hmty-CHEN/OpenSeer/blob/main/docs/decision.md)输入合成阵容和动作，保留阶段、决策步、合法动作、建议、概率及结算差异。补位也推进决策步，需另存游戏回合号。
3. 对照[引擎动作表](https://github.com/hmty-CHEN/OpenSeer/blob/main/docs/engine.md)，将动作 0–4 映射到当时的五个技能槽，5–10 映射到当时的队伍顺序。先比较合法动作集合，再比较同一局面下的选择。优先覆盖零上限第五技能、对方换宠、倒下补位和药品耗尽。
4. 可视化可沿用 [Replay.html](../assistant/Replay.html)，需要先做输出格式转换。模拟建议不能标成实战执行回执。

本次评估核对了公开文档、源码和上述两个 API 条目。没有编译 OpenSeer、下载权重或比较模型胜率。
