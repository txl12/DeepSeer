# SeerAPI 与 OpenSeer 选型

助手使用 [SeerAPI v2](https://github.com/txl12/seerapi/tree/v2) 的公开资料校验零 PP 第五技能。[OpenSeer](https://github.com/txl12/OpenSeer) 保留为独立的离线模拟候选。两者均已 Fork，当前助手继续使用原有模型。

| 要解决的问题 | 项目 | 边界 |
| --- | --- | --- |
| 查询名称、技能与 PP 上限 | [SeerAPI/seerapi](https://github.com/SeerAPI/seerapi) | 包含数据模型、SDK 和 Solaris 解析工具。单独 Fork 主仓不会得到完整的离线资料库。 |
| 固定版本、离线重建 | [config-sources](https://github.com/SeerAPI/config-sources) 与 [patch-sources](https://github.com/SeerAPI/patch-sources) | 分别记录配置和社区修订的版本。先列出和本地库的差异。 |
| 确认本局谁上场、哪个技能能用 | [DeepSeer 的识别流程](../assistant/RECOGNITION.md) | 当前槽位、剩余 PP 和结果需要实况快照及回执。图鉴不能补回缺失的回合。 |
| 离线 6 对 6 对战、比较策略和训练 | [hmty-CHEN/OpenSeer](https://github.com/hmty-CHEN/OpenSeer) | 作者标明一次性发布，后续机制可能变化。建议独立运行并记录数据版本。 |

## SeerAPI v2 的更新与核对

[更新脚本](../assistant/Refresh-Catalog.cmd)调用[本地索引模块](../assistant/engine/seer_catalog.py)。先从安装包的 `moves` 表取出所有零上限技能，再加入三个已知候选编号，兼容尚未收录它们的老版本。范围之外的新技能需要更新本地库后再次刷新。

1. 更新前后核对[快照版本](https://api.seerapi.com/v2/metadata)，跨版本、批次不完整或请求失败时保留旧文件。
2. 在[技能数据](https://api.seerapi.com/v2/skill?ids=37460&ids=38319&ids=38387&limit=3)中核对 `max_pp` 和 `learned_by_pets`，再由[精灵数据](https://api.seerapi.com/v2/pet?ids=3711&ids=4661&ids=4901&limit=3)核对技能编号和 `is_fifth`。[v2 模型](https://github.com/SeerAPI/seerapi/blob/fcc27395330c5504777377570348e56dbef2f5bf/packages/seerapi-models/seerapi_models/pet/pet.py)使用 `skills`，线上测试版返回 `skill`，两种字段均可读取。
3. 助手启动时读取缓存。匹配到的记录只用于核对技能归属和上限，实际决策仍需本局槽位、剩余 PP、双方合法动作列表及画面回合。执行结果由[后续回执](../assistant/AUTO_BATTLE.md#如何核对操作)核实。

快照 `002ef500bf54` 中，本地 12 个零上限候选有 3 组通过双向核对。

| 精灵 | 第五技能 |
| --- | --- |
| 圣光莫妮卡 3711 | 王·圣语空心 38319 |
| 无为觉者 4661 | 无相谛 37460 |
| 特维耶 4901 | 枪火革命 38387 |

圣光莫妮卡的另一个第五技能 32519 不在此表内。普通技能 PP 用尽不能按此规则放行。更新器只查询公开技能和精灵编号，不读取对局、队伍或账号数据。

## OpenSeer 的最小评估

1. 按[数据说明](https://github.com/hmty-CHEN/OpenSeer/blob/main/ASSET_AUDIT.md)固定配置及补丁版本。上游推荐 Linux x86-64、Python 3.12 和 C++20。单局查询另需版本匹配的 NPZ 权重，不能直接替换 [DeepSeer 的 Torch 存档](../assistant/model/see/model.py)。
2. 用[单局查询示例](https://github.com/hmty-CHEN/OpenSeer/blob/main/docs/decision.md)输入合成阵容和动作，保留阶段、决策步、合法动作、建议、概率及结算差异。补位也推进决策步，需另存游戏回合号。
3. 对照[引擎动作表](https://github.com/hmty-CHEN/OpenSeer/blob/main/docs/engine.md)，将动作 0–4 映射到当时的五个技能槽，5–10 映射到当时的队伍顺序。先比较合法动作集合，再比较同一局面下的选择。优先覆盖零上限第五技能、对方换宠、倒下补位和药品耗尽。
4. 可视化可沿用 [Replay.html](../assistant/Replay.html)，需要先做输出格式转换。模拟建议不能标成实战执行回执。

本次评估核对了公开文档、源码和上述两个 API 条目。没有编译 OpenSeer、下载权重或比较模型胜率。
