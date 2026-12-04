"""D12 独立题集双版本复跑：同一知识快照 + 同一题集，分别跑基线与候选。

不修改算法；只调用各版本自带的 app.pipeline.answer。
输出：逐题 JSONL + 汇总 JSON + 控制台结果表。
"""

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent


def node(label: str) -> dict:
    return {"id": "E-" + hashlib.sha256(label.encode()).hexdigest()[:10], "label": label, "type": "concept"}


def build_policy(conn, fixtures: dict):
    """与 docs/defense/audit-study/run.py 的 policy 分支一致：6 条法规句建库 + 6 条三元组。"""
    from medpal_core.assets.card import ingest_file
    from medpal_core.assets.entity import Lexicon
    from medpal_core.ontology import store, version

    rows = fixtures["policy"]
    terms = sorted({t for _, _, subj, _, obj, _ in rows for t in (subj, obj)})
    lexicon = Lexicon(terms)
    scratch = Path(os.environ["MEDPAL_DATA_DIR"])
    source = scratch / "献血法条文节选.txt"
    source.write_text("\n".join(f"{a} {s}" for a, s, *_ in rows), "utf-8")
    card = ingest_file(conn, source, lexicon=lexicon)
    if not card["ok"]:
        raise RuntimeError(card)
    asset, anchors = card["asset_id"], card["anchors"]
    for _, sentence, subj, rel, obj, _ in rows:
        refs = [a["anchor_id"] for a in anchors if sentence.rstrip("。") in a["text"]]
        if len(refs) != 1:
            raise RuntimeError(f"锚点不唯一: {sentence[:24]} -> {refs}")
        store.add_triple(conn, {"head": node(subj), "rel": rel, "tail": node(obj),
                                "provenance": {"asset_id": asset, "anchor_id": refs[0]}})
    version.snapshot(conn, "v1.0", note="D12 independent evaluation")
    return lexicon, {a["anchor_id"]: a["text"] for a in anchors}


def verdict(expected: dict, statement: str, gaps) -> str:
    edge = f"{expected['head']} -[{expected['rel']}]-> {expected['tail']}"
    text = statement or ""
    if edge in text:
        return "hit"
    if "证据不足" in text or "无法给出结论" in text:
        return "refused"
    return "wrong_relation"


def run(source: Path, questions_path: Path, fixtures_path: Path, output: Path, label: str) -> dict:
    sys.path[:0] = [str(source / "apps/api"), str(source / "packages/core")]
    from app.pipeline import answer
    from medpal_core.storage.db import connect
    from medpal_core.trace.writer import get_trace

    questions = json.loads(questions_path.read_text("utf-8"))
    fixtures = json.loads(fixtures_path.read_text("utf-8"))
    output.mkdir(parents=True, exist_ok=False)

    records = []
    with TemporaryDirectory() as tmp:
        os.environ["MEDPAL_DATA_DIR"] = tmp
        os.environ["MEDPAL_REPORT_DIR"] = tmp
        conn = connect(Path(tmp) / "d12.db")
        try:
            lexicon, anchor_text = build_policy(conn, fixtures)
            for item in questions["questions"]:
                response = answer(conn, item["question"], lexicon=lexicon)
                trace = get_trace(conn, response["trace_id"])
                steps = {step["op"]: step for step in trace["steps"]}
                retrieve = steps.get("retrieve", {})
                kg = steps.get("kg_query", {})
                recalled = [anchor_text.get(ref, ref) for ref in (retrieve.get("evidence") or [])]
                statement = (trace.get("conclusion") or {}).get("statement", "")
                gaps = trace.get("gaps") or []
                got = verdict(item["expected"], statement, gaps)
                records.append({
                    "label": label,
                    "id": item["id"],
                    "relation_key": item["relation_key"],
                    "transformation": item["transformation"],
                    "request": {"question": item["question"], "top_k": 8, "max_hops": 2},
                    "response": {
                        "trace_id": trace["trace_id"],
                        "statement": statement,
                        "refusal": trace.get("refusal"),
                        "gaps": gaps,
                        "trace_completeness": trace.get("trace_completeness"),
                        "sources": trace.get("sources"),
                    },
                    "expected": item["expected"],
                    "recalled_anchors": retrieve.get("evidence") or [],
                    "recalled_paragraphs": recalled[:8],
                    "entities": steps.get("entity_extract", {}).get("out"),
                    "actual_paths": kg.get("out"),
                    "conclude_evidence": (steps.get("conclude", {}) or {}).get("evidence"),
                    "verdict": got,
                })
        finally:
            conn.close()

    with open(output / "d12-results.jsonl", "w", encoding="utf-8") as fp:
        for r in records:
            fp.write(json.dumps(r, ensure_ascii=False) + "\n")

    counts = {"hit": 0, "wrong_relation": 0, "refused": 0}
    for r in records:
        counts[r["verdict"]] += 1
    summary = {
        "label": label,
        "source_commit": os.environ.get("D12_SOURCE_COMMIT", ""),
        "n": len(records),
        "denominator": 12,
        "counts": counts,
        "by_relation": {},
        "failures": [{"id": r["id"], "question": r["request"]["question"],
                      "expected": r["expected"], "statement": r["response"]["statement"],
                      "verdict": r["verdict"]} for r in records if r["verdict"] != "hit"],
    }
    for r in records:
        key = r["relation_key"]
        slot = summary["by_relation"].setdefault(key, {"hit": 0, "wrong_relation": 0, "refused": 0})
        slot[r["verdict"]] += 1
    (output / "d12-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", "utf-8")

    print(f"[{label}] n={len(records)}  hit={counts['hit']}  wrong_relation={counts['wrong_relation']}  refused={counts['refused']}")
    for r in records:
        print(f"  {r['id']} {r['verdict']:<15} {r['request']['question'][:28]:<30} -> {r['response']['statement'][:44]}")
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source", type=Path, required=True, help="待测源码 checkout")
    cli.add_argument("--questions", type=Path, required=True)
    cli.add_argument("--fixtures", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--label", required=True)
    opts = cli.parse_args()
    run(opts.source.resolve(), opts.questions.resolve(), opts.fixtures.resolve(), opts.output.resolve(), opts.label)
