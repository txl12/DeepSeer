# SeerAPI 与 OpenSeer 选型

助手使用 [SeerAPI v2](https://github.com/txl12/seerapi/tree/v2) 的公开资料校验零 PP 第五技能。[OpenSeer](https://github.com/txl12/OpenSeer) 保留为独立的离线模拟候选。两者均已 Fork，当前助手继续使用原有模型。

| 要解决的问题 | 项目 | 边界 |
| --- | --- | --- |
| 查询名称、技能与 PP 上限 | [SeerAPI/seerapi](https://github.com/SeerAPI/seerapi) | 包含数据模型、SDK 和 Solaris 解析工具。单独 Fork 主仓不会得到完整的离线资料库。 |
| 固定版本、离线重建 | [config-sources](https://github.com/SeerAPI/config-sources) 与 [patch-sources](https://github.com/SeerAPI/patch-sources) | 分别记录配置和社区修订的版本。先列出和本地库的差异。 |
| 确认本局谁上场、哪个技能能用 | [DeepSeer 的识别流程](../assistant/RECOGNITION.md) | 当前槽位、剩余 PP 和结果需要实况快照及回执。图鉴不能补回缺失的回合。 |
| 离线 6 对 6 对战、比较策略和训练 | [hmty-CHEN/OpenSeer](https://github.com/hmty-CHEN/OpenSeer) | 作者标明一次性发布，后续机制可能变化。建议独立运行并记录数据版本。 |

## SeerAPI 可以提供什么

SeerAPI 保持独立仓库。本次核对时 Fork 与上游的默认分支 `main` 均为 `793003e`，本地检出的 `v2` 与两端的 `fcc2739` 一致。以下能力按 v2 核对。

| 组件 | 可用于 DeepSeer 的工作 |
| --- | --- |
| [Python SDK](https://github.com/txl12/seerapi/blob/fcc27395330c5504777377570348e56dbef2f5bf/sdks/python/README.md) | 局外批量查精灵、技能、属性、魂印、道具及素材，按公开编号生成本地索引 |
| [TypeScript SDK](https://github.com/txl12/seerapi/blob/fcc27395330c5504777377570348e56dbef2f5bf/sdks/ts/README.md) | 在图鉴或回放界面使用类型化查询，或用 Drizzle 读取匹配版本的 SQLite 数据 |
| [Solaris](https://github.com/txl12/seerapi/blob/fcc27395330c5504777377570348e56dbef2f5bf/packages/solaris/README.md) | 需要完整离线库时，按固定版本的配置和补丁重建 SQLite 快照 |
| [独立 api-data 仓库](https://github.com/SeerAPI/api-data) | 作为预生成资料来源。读取 `data/v1` 前先转换字段并校验版本，避免覆盖 v2 缓存 |

本次请求 [v2 OpenAPI](https://api.seerapi.com/docs/v2/openapi.json) 得到 115 条路径，公开操作均为 GET。未发现账号库存、实时回合、出招、用药、确认或结算接口。[高级活力药剂 300018](https://api.seerapi.com/v2/item/300018) 可恢复 20 次技能使用次数，[龙的振奋药水 300750](https://api.seerapi.com/v2/item/300750) 可解除能力下降并恢复 5 点 PP。本次两个单条查询和[双条查询](https://api.seerapi.com/v2/item?ids=300018&ids=300750&limit=2)均返回 200。遇到 522、缺条目或快照切换时应保留旧缓存，不能把查询失败解释成没有药。

当前助手实际接入的是下文的第五技能索引。扩展药品索引时，应分开记录静态效果、实况允许使用的药、模型首选、画面定位、选择回执和执行回执。即使药品图标匹配，也不能据此推断当前背包有库存或本回合已经恢复 PP。游戏不在前台时沿用[窗口输入保护](../assistant/AUTO_BATTLE.md#游戏窗口在后台时)。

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

本次评估核对了公开文档、源码、接口定义和上述数据查询。没有编译 OpenSeer、下载权重或比较模型胜率。

## SeerAPI 公开仓库参考

本次核对了 [SeerAPI 组织](https://github.com/SeerAPI)的 14 个公开仓库。下表按 DeepSeer 的接入需求标注优先级。

| 优先级 | 仓库 | 用途 |
| --- | --- | --- |
| 主库 | [seerapi](https://github.com/SeerAPI/seerapi) · [个人 Fork](https://github.com/txl12/seerapi) | 数据模型、Python 和 TypeScript SDK、Solaris |
| 极高 | [api-data](https://github.com/SeerAPI/api-data) | 预生成的离线数据和分片索引 |
| 极高 | [seer-unity-assets](https://github.com/SeerAPI/seer-unity-assets) | 按需取用药剂、精灵头像、属性、魂印和 Buff 图标 |
| 高 | [albi0](https://github.com/SeerAPI/albi0) | 提取和增量更新 Unity 资源 |
| 高 | [config-sources](https://github.com/SeerAPI/config-sources) | Flash、H5 和 Unity 原始配置 |
| 高 | [patch-sources](https://github.com/SeerAPI/patch-sources) | 数据纠错和补丁 |
| 中高 | [data-update-workflows](https://github.com/SeerAPI/data-update-workflows) | 数据更新流水线 |
| 中 | [eo-seerapi](https://github.com/SeerAPI/eo-seerapi) | 自建只读 REST 数据服务 |
| 低 | [seer-unity-assets-pet_anim_part](https://github.com/SeerAPI/seer-unity-assets-pet_anim_part) | 精灵动画资源，避免全量下载 |
| 低 | [.github](https://github.com/SeerAPI/.github) | 组织配置 |

另外四个仓库 [solaris](https://github.com/SeerAPI/solaris)、[seerapi-python](https://github.com/SeerAPI/seerapi-python)、[seerapi-models](https://github.com/SeerAPI/seerapi-models) 和 [seerapi-ts](https://github.com/SeerAPI/seerapi-ts) 均已迁入主库并归档，无需重复 Fork。

- 根据 `api-data/data/v1/sharded_data/index.json`、各资源的 `id-index.json` 和 `metadata.json`，**2026-12-25 离线快照**共有 88 类资源，其中精灵 4,967 个、技能 27,516 个、魂印 2,178 个、道具 12,825 个、Buff 3,580 个。
- GitHub 的仓库 `size` 字段显示，`seer-unity-assets` 约 6.2 GB，动画分库约 4.7 GB。实际下载量取决于筛选范围。**静态资源版权归游戏方**，仅按需使用。
- v1 OpenAPI 有 239 条路径，[v2 OpenAPI](https://api.seerapi.com/docs/v2/openapi.json) 有 115 条路径。两个版本均**只提供 GET 查询**，无法控制游戏客户端。

离线模拟器另见 [OpenSeer 上游](https://github.com/hmty-CHEN/OpenSeer) 和 [个人 Fork](https://github.com/txl12/OpenSeer)。
