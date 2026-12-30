# 小窗与模型专用代码

双击 `Control-Panel.cmd` 打开控制面板。首局手动开始，默认只显示建议。可以分别开启**自动出招**和**自动下一局**，后者只匹配练习赛。面板会显示双方上场精灵、体力、技能 PP 和建议。参见[识别逻辑](RECOGNITION.md)及 [SeerAPI 与 OpenSeer 选型](../docs/SeerAPI-OpenSeer.md)。

双击 [Replay.html](Replay.html) 查看本地回放。默认展示合成示例。选择“打开回放文件”可以直接读取运行包的 `.autobattle/sports.log`，按回合查看建议、不同步、跳过原因和回执。日志不含体力，带回合号的事件才会显示。页面不启动游戏，不联网。

需要双方体力和逐回合分析时，在仓库根目录运行 `python -B assistant/engine/trace_replay.py "单局日志目录" -o "本局.trace.json"`，再从页面打开输出文件。输入目录应含 `snapshots.jsonl` 和 `advice.jsonl`，已有输出不会被覆盖。未能唯一配对的记录标成缺数据，离线分析未加载技能库，零 PP 技能可能比实战更保守。请将对局记录和导出文件留在本机。

要自己组队、选择行动和模拟对战，参见 [独立网页对战调试台](../sim/web/README.md)。它需要额外构建引擎、数据库及前端。

本分支提供 [Windows 对战助手、连续练习赛和只读窗口监听](AUTO_BATTLE.md)。双击 `AutoBattle-1600.cmd` 只尝试一次练习赛匹配，`AutoBattle-1600.cmd watch` 可手动开局。自动操作会短暂占用系统鼠标，按 **F9** 暂停，回到原窗口后按 **F8** 恢复。`Watch-Window.cmd` 可独立查看窗口状态和新增回执。

助手按实况与模型的合法动作判断技能能否使用。圣光莫妮卡的第五技能即使显示灰色、PP 为 0，也可在通过校验后使用。带有对应魂印且宁界之律生效时，她也可使用已核实为合法的零 PP 普通技能。详见[操作核验](AUTO_BATTLE.md#如何核对操作)。

这里对应 **DeepSeer V1.5-巴鲁斯-3304-thinking-preview-rev2**。预览版的新版小窗包含在 Windows 压缩包中。这里不含小窗和录制器的 C# 源码，也没有完整构建环境或可直接运行的入口。原版伊优与巴鲁斯的源码见 [balusi-v1.5.0](https://github.com/twangrbag/DeepSeer/tree/balusi-v1.5.0/assistant)。

| 目录 | 作用 |
|---|---|
| [app](app/) | 启动建议进程、开关推演和导出对局 |
| [engine](engine/) | 接收快照、生成建议、读取本机抗性、管理推演进程，含原生接口源码 |
| [engine/ponder](engine/ponder/) | 只按公开信息抽取对方阵容，向后模拟并判断是否改推 |
| [model/see](model/see/) | 特征、推理、模型校验与对战接口 |
| [model/engine](model/engine/) | 安装包中随存档校验的引擎源码与资源定义 |

模型目录由安装包根目录的 active 文件指定，这里统一写作 model。Windows 运行库另含适配代码。生成推演分支的 forecast.cpp 包含 bridge.cpp，读取规则时使用 readonly.cpp 的只读缓存。不能把这里的模型专用代码直接换成 [DeepSeer-Sim](../sim/README.md)。

权重、编码器结构、预测参数、配置库、索引、原生库、解释器、小窗和录制器程序请从[完整压缩包](https://github.com/twangrbag/DeepSeer/releases)获取。请解压到新目录，不要覆盖其他版本。
