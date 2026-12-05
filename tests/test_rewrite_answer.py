"""改写问法的端到端回归：走真实入口 ``answer()``，而不是只测 ``Lexicon.candidates()`` 单测。

背景（评审要求）：只测 ``candidates()`` 不能证明用户实际提问能答对——真实链路里
``answer()`` 先做 ``extract()``，命中后再决定要不要用 ``candidates()`` 兜底。这里
直接跑 ``answer()``，断言「结论里出现预期关系」，覆盖真实入口。

数据与 D11 复跑脚本同源：``docs/defense/audit-study/fixtures.json`` 的 policy 组
（6 条法规 + 6 条改写问法）。5 题改写问法应命中预期关系；第 2 题（领导关系）当前
仍未修，用 ``xfail`` 如实保留失败并写清根因，等后续修好会自动 xpass 提醒更新。
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os

import pytest

from app.pipeline import answer
from medpal_core.assets.card import ingest_file
from medpal_core.assets.entity import Lexicon
from medpal_core.ontology import store, version
from medpal_core.storage.db import connect

from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def _load_audit_run():
    """按文件路径加载复跑脚本，复用它的 fixtures 解析与建库逻辑，保证与审计口径一致。"""
    path = REPO / "docs" / "defense" / "audit-study" / "run.py"
    spec = importlib.util.spec_from_file_location("audit_run_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def policy_answer(tmp_path_factory):
    """灌一个独立的 policy 库，返回 (conn, lexicon, 改写问句, 每条三元组的预期边)。"""
    tmp = tmp_path_factory.mktemp("d11_policy")
    old_report = os.environ.get("MEDPAL_REPORT_DIR")
    os.environ["MEDPAL_REPORT_DIR"] = str(tmp / "reports")

    run = _load_audit_run()
    fixtures = json.loads((run.HERE / "fixtures.json").read_text("utf-8"))
    source, triples, _questions, terms = run.prepare_domain("policy", fixtures, REPO, tmp)
    lexicon = Lexicon(terms)

    conn = connect(tmp / "policy.db")
    card = ingest_file(conn, source, lexicon=lexicon)
    assert card["ok"], card
    asset, anchors = card["asset_id"], card["anchors"]
    for triple in triples:
        t = copy.deepcopy(triple)
        anchor = run.find_anchor(anchors, t.pop("anchor_term"))
        t["provenance"] = {"asset_id": asset, "anchor_id": anchor}
        store.add_triple(conn, t)
    version.snapshot(conn, "v1.0", note="d11 answer regression")

    expected = [f"{t['head']['label']} -[{t['rel']}]-> {t['tail']['label']}" for t in triples]
    try:
        yield conn, lexicon, fixtures["paraphrases"], expected
    finally:
        conn.close()
        if old_report is None:
            os.environ.pop("MEDPAL_REPORT_DIR", None)
        else:
            os.environ["MEDPAL_REPORT_DIR"] = old_report


@pytest.mark.parametrize("idx", [0, 2, 3, 4, 5])
def test_paraphrase_answer_recovers_expected_relation(policy_answer, idx):
    """这 5 条改写问法走真实 answer() 应能命中预期关系（candidates + 关系线索兜底生效）。"""
    conn, lexicon, paraphrases, expected = policy_answer
    resp = answer(conn, paraphrases[idx], lexicon=lexicon)
    assert expected[idx] in resp["conclusion"]["statement"]


@pytest.mark.xfail(
    reason=(
        "Q2 领导关系未修：answer() 里 extract() 已命中短词『献血工作』(非空)，"
        "`if not entities` 短路导致 candidates() 的长邻居『本行政区域内的献血工作』"
        "没并进种子；kg_query 只拿到短节点，只找到红十字会『参与和推动』那条边。"
        "修复方式=种子改为 extract() + candidates() 合并去重（候选集里长节点已在，"
        "由 _best_path 的『领导』线索挑出即可）。"
    ),
    strict=True,
)
def test_paraphrase_q2_leader_relation(policy_answer):
    """第 2 题期望答出政府『领导』关系；当前实际给红十字会，如实保留为失败。"""
    conn, lexicon, paraphrases, expected = policy_answer
    resp = answer(conn, paraphrases[1], lexicon=lexicon)
    assert expected[1] in resp["conclusion"]["statement"]
