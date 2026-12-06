# per_doc 文档导航

> **哪份文档回答什么问题** —— 本文件是 docs 目录的入口。

## 快速索引

| 你想知道 | 看哪份 |
|---|---|
| 系统现在长什么样？有哪些模块？做到哪一步了？ | [`ARCHITECTURE.md`](ARCHITECTURE.md) —— 架构总纲 |
| 运行时怎么跑的？（启动序列 / 请求链路 / HTTP 层） | [`../FRAMEWORK.md`](../FRAMEWORK.md) —— 框架逻辑总览 |
| 前后端接口契约、状态码口径、接入陷阱 | [`modules/CONTRACT.md`](modules/CONTRACT.md) |
| 某个后端模块当初怎么设计的？踩过什么坑？ | [`modules/BACKEND.md`](modules/BACKEND.md) |
| 某个前端模块当初怎么设计的？ | [`modules/FRONTEND.md`](modules/FRONTEND.md) |
| 启动脚本 / 白屏 / 卡顿等工程可靠性改造 | [`modules/REFACTORING.md`](modules/REFACTORING.md) |
| 智能体模块怎么做的？做到哪一步了？ | [`modules/AGENT.md`](modules/AGENT.md) |
| **智能体重构现在做到哪一步？下一步做什么？** | **[`AGENT_EXECUTION_PLAN.md`](AGENT_EXECUTION_PLAN.md)** —— ★ 执行计划与进度台账 |
| 智能体的整体方案与决策论证（上一版） | [`history/AGENT_PLAN-v1.md`](history/AGENT_PLAN-v1.md)（只读归档） |
| 智能体重构的 v2 方案（怎么设计、为什么） | [`history/AGENT_REBUILD_PLAN-v2.md`](history/AGENT_REBUILD_PLAN-v2.md)（只读归档） |
| 「B7 为什么这么设计」这类历史决策的原文 | [`history/ARCHITECTURE-2026-12.md`](history/ARCHITECTURE-2026-12.md)（只读归档） |
| 怎么装、怎么跑、怎么配？ | [`../README.md`](../README.md) |
| 代码规范怎么定的？ | [`../RULES.md`](../RULES.md) |

## 目录结构

```text
docs/
├── README.md                 # ★ 本文件：文档导航
├── ARCHITECTURE.md           # ★ 架构总纲（现状 + 进度总表 + 待办）
├── AGENT_EXECUTION_PLAN.md   # ★ 智能体重构执行计划与进度台账（重开对话先读）
├── modules/
│   ├── BACKEND.md            # 后端模块档案（B1–B16）
│   ├── FRONTEND.md           # 前端模块档案（F1–F17）
│   ├── CONTRACT.md           # 前后端接入契约（原 §6.5）
│   ├── REFACTORING.md        # 工程可靠性档案（R1–R6）
│   └── AGENT.md              # ★ 智能体模块档案（AG 系列）
└── history/
    ├── ARCHITECTURE-2026-12.md     # 归档原文（只读，一字未改）
    ├── AGENT_PLAN-v1.md            # 上一版智能体方案原文（只读，一字未改）
    └── AGENT_REBUILD_PLAN-v2.md    # v2 方案原文归档（只读，一字未改）
```

## 分工原则

| 文档 | 回答的问题 | 不写什么 |
|---|---|---|
| `ARCHITECTURE.md` | 系统**现在**长什么样 | 不写「当初为什么这么选」 |
| `AGENT_EXECUTION_PLAN.md` | 智能体重构**现在做到哪一步、下一步做什么** | 不写「为什么这么设计」（那是方案文档的事） |
| `modules/*.md` | 各模块的**设计与决策依据** | 不写「系统现在长什么样」的全局描述 |
| `history/*` | 原文**一字不改**的快照 | 不做任何编辑 |
| `FRAMEWORK.md` | **运行时**怎么跑的 | 不写架构决策的论证 |

## 维护约定

1. **改完模块要回填两处**：`docs/ARCHITECTURE.md` 的 §5 进度总表 + 对应 `docs/modules/*.md` 的模块档案
2. **模块档案统一结构**：状态行 → 设计要点 → 关键决策 → 实现与设计的偏差 → 遗留待办 → 遗留观察
3. **统计口径以脚本为准**：遗留待办的数字跑 `python -m scripts.count_legacy_todos` 取实时输出，不手抄
4. **历史记录只归档不删除**：已完结模块的决策依据留在 `docs/modules/`，原文留在 `docs/history/`
5. **智能体重构额外回填 `docs/AGENT_EXECUTION_PLAN.md`**：每完成一个阶段，更新其 §4「当前进度」与对应阶段任务清单状态
