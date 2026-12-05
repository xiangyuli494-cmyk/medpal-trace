"""D12 双版本复跑 v2：引用链（T-ID→边→asset/anchor→原句）+ 自动关系表 + 起止时间。

不改算法，只调各版本自带的 app.pipeline.answer。
"""

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

TZ = timezone(timedelta(hours=8))


def node(label):
    return {"id": "E-" + hashlib.sha256(label.encode()).hexdigest()[:10], "label": label, "type": "concept"}


def build_policy(conn, fixtures):
    """与 audit-study/run.py 的 policy 分支一致：6 条法规句建库 + 6 条三元组。"""
    from medpal_core.assets.card import ingest_file
    from medpal_core.assets.entity import Lexicon
    from medpal_core.ontology import store, version

    rows = fixtures["policy"]
    lex = Lexicon(sorted({t for _, _, s, _, o, _ in rows for t in (s, o)}))
    scratch = Path(os.environ["MEDPAL_DATA_DIR"])
    src = scratch / "献血法条文节选.txt"
    src.write_text("\n".join(f"{a} {s}" for a, s, *_ in rows), "utf-8")
    card = ingest_file(conn, src, lexicon=lex)
    if not card["ok"]:
        raise RuntimeError(card)
    anchors = {a["anchor_id"]: a["text"] for a in card["anchors"]}
    for _, sentence, subj, rel, obj, _ in rows:
        refs = [aid for aid, text in anchors.items() if sentence.rstrip("。") in text]
        if len(refs) != 1:
            raise RuntimeError(f"锚点不唯一: {sentence[:24]} -> {refs}")
        store.add_triple(conn, {"head": node(subj), "rel": rel, "tail": node(obj),
                                "provenance": {"asset_id": card["asset_id"], "anchor_id": refs[0]}})
    version.snapshot(conn, "v1.0", note="D12 independent evaluation")
    return lex, anchors


def resolve_citations(conn, tids, anchors):
    """T-ID -> 边 + provenance + 原句。"""
    if not tids:
        return []
    marks = ",".join("?" * len(tids))
    rows = conn.execute("SELECT triple_id,head_label,rel,tail_label,asset_id,anchor_id FROM triple "
                        f"WHERE triple_id IN ({marks})", tuple(tids)).fetchall()
    return [{"t_id": r["triple_id"], "edge": f"{r['head_label']} -[{r['rel']}]-> {r['tail_label']}",
             "head": r["head_label"], "rel": r["rel"], "tail": r["tail_label"],
             "asset_id": r["asset_id"], "anchor_id": r["anchor_id"],
             "anchor_text": anchors.get(r["anchor_id"], "")} for r in rows]


def run(source, questions_path, fixtures_path, output, label):
    sys.path[:0] = [str(source / "apps/api"), str(source / "packages/core")]
    from app.pipeline import answer
    from medpal_core.storage.db import connect
    from medpal_core.trace.writer import get_trace

    questions = json.loads(questions_path.read_text("utf-8"))
    fixtures = json.loads(fixtures_path.read_text("utf-8"))
    output.mkdir(parents=True, exist_ok=False)
    started = datetime.now(TZ)
    records = []

    with TemporaryDirectory() as tmp:
        os.environ["MEDPAL_DATA_DIR"] = os.environ["MEDPAL_REPORT_DIR"] = tmp
        conn = connect(Path(tmp) / "d12.db")
        try:
            lex, anchors = build_policy(conn, fixtures)
            for item in questions["questions"]:
                trace = get_trace(conn, answer(conn, item["question"], lexicon=lex)["trace_id"])
                steps = {s["op"]: s for s in trace["steps"]}
                statement = (trace.get("conclusion") or {}).get("statement", "")
                exp = item["expected"]
                expected_edge = f"{exp['head']} -[{exp['rel']}]-> {exp['tail']}"
                cited = resolve_citations(conn, (steps.get("conclude", {}).get("evidence") or []), anchors)
                triple_match = expected_edge in statement
                citation_supports = expected_edge in {c["edge"] for c in cited}
                if triple_match and citation_supports:
                    verdict = "hit"
                elif triple_match:
                    verdict = "triple_only"
                elif "证据不足" in statement or "无法给出结论" in statement:
                    verdict = "refused"
                else:
                    verdict = "wrong_relation"
                records.append({
                    "label": label, "id": item["id"], "relation_key": item["relation_key"],
                    "transformation": item["transformation"],
                    "request": {"question": item["question"], "top_k": 8, "max_hops": 2},
                    "response": {"trace_id": trace["trace_id"], "statement": statement,
                                 "refusal": trace.get("refusal"), "gaps": trace.get("gaps") or [],
                                 "trace_completeness": trace.get("trace_completeness"),
                                 "sources": trace.get("sources")},
                    "expected": exp, "expected_edge": expected_edge,
                    "recalled_anchors": steps.get("retrieve", {}).get("evidence") or [],
                    "entities": steps.get("entity_extract", {}).get("out"),
                    "actual_paths": steps.get("kg_query", {}).get("out"),
                    "conclude_evidence": steps.get("conclude", {}).get("evidence") or [],
                    "citation_chain": cited, "triple_match": triple_match,
                    "citation_supports": citation_supports,
                    "cited_anchor_supports": any(exp["tail"] in c["anchor_text"] for c in cited),
                    "verdict": verdict,
                })
        finally:
            conn.close()

    finished = datetime.now(TZ)
    with open(output / "d12-results.jsonl", "w", encoding="utf-8") as fp:
        for r in records:
            fp.write(json.dumps(r, ensure_ascii=False) + "\n")

    keys = ("hit", "triple_only", "wrong_relation", "refused")
    by_relation = {rel["key"]: dict.fromkeys(keys, 0) for rel in questions["relations"]}
    for r in records:
        by_relation[r["relation_key"]][r["verdict"]] += 1
    summary = {
        "label": label, "source_commit": os.environ.get("D12_SOURCE_COMMIT", ""),
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": finished.isoformat(timespec="seconds"),
        "n": len(records), "denominator": 12,
        "counts": {k: sum(1 for r in records if r["verdict"] == k) for k in keys},
        "triple_match_total": sum(1 for r in records if r["triple_match"]),
        "citation_supports_total": sum(1 for r in records if r["citation_supports"]),
        "by_relation": by_relation,
        "failures": [{"id": r["id"], "question": r["request"]["question"],
                      "expected_edge": r["expected_edge"], "statement": r["response"]["statement"],
                      "verdict": r["verdict"]} for r in records if r["verdict"] != "hit"],
    }
    (output / "d12-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", "utf-8")
    c = summary["counts"]
    print(f"[{label}] {started:%H:%M:%S}->{finished:%H:%M:%S} n=12 " +
          " ".join(f"{k}={c[k]}" for k in keys) +
          f" triple_match={summary['triple_match_total']} citation_ok={summary['citation_supports_total']}")
    for r in records:
        print(f"  {'OK' if r['verdict'] == 'hit' else '!!'} {r['id']} {r['verdict']} cited={len(r['citation_chain'])}")
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "questions", "fixtures", "output"):
        cli.add_argument("--" + name, type=Path, required=True)
    cli.add_argument("--label", required=True)
    o = cli.parse_args()
    run(o.source.resolve(), o.questions.resolve(), o.fixtures.resolve(), o.output.resolve(), o.label)
