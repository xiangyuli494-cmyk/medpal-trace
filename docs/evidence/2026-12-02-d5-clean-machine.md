# D5 干净机器复现

**日期**: 2026-12-02 · **人**: t3 (zincumyu) · **依赖**: 全部

## 环境

- Windows 11 (10.0.26200), Git Bash
- Python 3.13.13 (Conda 解释器, 但依赖装进全新 venv `.venv-d5`, 不污染全局)
- 从 `chore/D5-clean-machine` 分支 (基线 commit ebf84a0) 新建空 venv, 按 README 五条命令跑

## 命令与结果

| # | 命令 | 结果 | 耗时 |
| --- | --- | --- | --- |
| 1 | `python -m venv .venv-d5` + `.venv-d5/Scripts/python -m pip install -e ".[dev]"` | 成功 | 2m03s |
| 2 | `bash tools/dev.sh seed` | ok (asset AST-2026-704dea, 7 anchors) | 约 3s |
| 3 | `bash tools/dev.sh all` | 全流程跑完, n=60 dept_acc=0.967 completeness=1.0 zero_evidence=0 | 24.1s |
| 4 | `bash scripts/verify.sh` | PASS (lint / 边界 / 禁用语 / pytest / seed / smoke / smoke_llm / 指标门槛 全绿) | 29.2s |
| 5 | `python -m pytest` | 97 passed, 2 skipped, 0 failed | 含在上面 |

`bash tools/dev.sh api` 是长驻服务, 未纳入计时; 启动后 `curl /health` 见 smoke 项已覆盖 200.

## 关键输出

```
$ bash scripts/verify.sh
     ok   lint (ruff)
     ok   边界 BND1-BND3
     ok   禁用语
     ok   单元测试 (pytest)
     ok   灌演示数据 (seed)
     ok   端到端冒烟 (smoke)
     ok   模型连通性 (smoke_llm)
     ok   指标门槛  n=60 dept_acc=0.967 completeness=1.0 zero_evidence=0
PASS
```

```
$ python -m pytest
97 passed, 2 skipped
```

## 说明

- 依赖安装耗时 (2m03s) 是唯一超过 40 秒的一步, 属 pip 下载 wheel, 与仓库代码无关.
- 首跑前删掉 `data/medpal.db`, 确认是空库起. 全流程无外部云依赖 (SQLite + BM25 + FakeLLM), 与 README「离线默认零外部服务」一致.
- 未在真 Linux 容器内跑 (本机无 Docker); 如需 Docker 版复现, 以 `Dockerfile` 为准另跑一次.
- **本记录只有文本，未附终端截图；issue #39 的「截图 + 真 Linux 容器复现」两项仍未达成，本 PR 仅交付「记录」部分。**
