# D12 独立改写题集与冻结版本对照复跑

> #114 · 候选 `9710988` · 基线 `46d12a9` · **本 PR 不直接合并**，等队长核对后统一引用。

## 方法

另写 12 条**未参与调参**的问法（《献血法》第二至六条，与基线 fixtures 同源），同一知识快照分别跑基线与候选，逐题保留原始结果。6 类关系 × 2 条，覆盖同义改写 6 / 多实体干扰 3 / 被动或反向 3。本地 SQLite + BM25 + 离线，未开通收费资源。

题集与 SHA-256 于 **2026-12-04 23:52 +08:00** 先提交到 #114，双版本运行晚于该时间。

## 独立性

| 项 | 内容 |
| --- | --- |
| 写题时看过模型输出？ | **没有**，只读条文原文 |
| 与已调参 6 条 | 逐字比对**零重复**（`questions.json` 的 `excluded_tuning_questions`） |
| 冻结 | 提交 issue 后冻结；此后若用于调参，本批降级为开发集 |
| 不宣称 | 同领域小规模独立测试；不代表医疗泛化、随机抽样或临床验证 |

## 结果（分母固定 12）

| 版本 | commit | hit | wrong_relation | refused |
| --- | --- | --- | --- | --- |
| 基线 | `46d12a9` | 5 | 2 | 5 |
| **候选** | **`9710988`** | **11** | **1** | **0** |

| 关系 | 基线 h/w/r | 候选 h/w/r |
| --- | --- | --- |
| 实行主体 | 1/0/1 | 2/0/0 |
| 领导 | 1/1/0 | 1/1/0 |
| 依法参与和推动 | 1/0/1 | 2/0/0 |
| 应当开展 | 1/0/1 | 2/0/0 |
| 制定主体 | 1/1/0 | 2/0/0 |
| 制作主体 | 0/0/2 | 2/0/0 |

基线命中集中在问句里**直接出现实体原词**的被动/多实体变体（Q02/Q04/Q06/Q08/Q12），5 条同义改写全部拒答；候选全部拉回，仅 Q03 失败。

## 唯一失败案例（保留）

| 项 | 内容 |
| --- | --- |
| 题 | Q03「谁统筹规划本辖区内的献血工作？」（领导 / 同义改写） |
| 预期 / 实得 | 地方各级人民政府 →领导→ 本行政区域内的献血工作 ／ 各级红十字会 →依法参与和推动→ 献血工作 |
| 实得依据 | 实体仅 `献血工作`；`kg_query {"hops":1,"paths":1}` 只有一条出边 |
| 判断 | 与 #109 的 Q2 同类：种子只命中宽泛尾节点，`领导` 边以种子为 tail 未进候选，动词线索无从生效。需反向扩展或入边遍历，属算法侧下一轮 |

## 复跑

```bash
git worktree add <dir> <commit> --detach     # 基线 46d12a9 / 候选 9710988 各一个

D12_SOURCE_COMMIT=<commit> python d12/run.py \
  --source <checkout> --questions d12/questions.json \
  --fixtures docs/defense/audit-study/fixtures.json --output <新目录> --label <baseline|candidate>
```

环境：Windows 11 · 仓库 `.venv`（Python 3.12）· `MEDPAL_LLM=offline` · `MEDPAL_DATA_DIR`/`MEDPAL_REPORT_DIR` 指向临时目录。

## 文件哈希（SHA-256）

| 文件 | 字节 | SHA-256 |
| --- | --- | --- |
| `questions.json` | 8,988 | `8a522128230253024c4e3de715a6ff1e33c58c4a40fa7851d12338941b6a9b78` |
| `docs/defense/audit-study/fixtures.json`（仓库现有，未复制） \| 2,445 \| `d0b83456d8f79b52614bddc205b271cf3dbd2976c33fb42b2183331304a749cf` \|
| `run.py` | 6,704 | `1d3ff1771aa4fe2c…`（完整值见 #114 评论） |
| `results/baseline.jsonl` | 19,335 | `4ce33ca3a85fc8c7…` |
| `results/candidate.jsonl` | 18,553 | `3f00e2fbcb58fead…` |

逐题记录含 request（question/top_k/max_hops）、response（trace_id/statement/refusal/gaps/完整率/sources）、召回锚点与原句、实体抽取、图查询输出、`conclude.evidence`、判定结果。

## #114 验收对照

- [x] 题集、预期与哈希可核对；12 题均有条文号与原句
- [x] 基线/候选 commit、知识快照、命令清楚；两组逐题结果齐全
- [x] 汇总可由 JSONL 重算（分母 12），失败与拒答全部保留
- [x] 不改算法、不改正式 Word/PPT/视频
- [x] 本 PR 不直接合并
