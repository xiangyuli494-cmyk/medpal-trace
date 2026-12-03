"""D10：引用核验补充对照（6 组新案例，新增合成医疗资料，离线 SQLite）。

每组固定问题、待审结论与上游步骤，只替换 conclude 步骤的指定引用：
- 支持：该结论对应的原句
- 不足：同一资产内可解析、但不支持该结论的原句
- 缺失：同一资产内不存在的锚点
"""

import argparse
import copy
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent


def node(label: str) -> dict:
    return {"id": "E-" + hashlib.sha256(label.encode()).hexdigest()[:10], "label": label, "type": "concept"}


def write_cases(path: Path, records: list) -> None:
    """一条记录一行，保留全部字段，便于阅读 diff。"""
    body = ",\n".join(json.dumps(item, ensure_ascii=False, separators=(",", ":")) for item in records)
    path.write_text("[\n" + body + "\n]\n", encoding="utf-8")


def judge(expected: dict, actual: dict, missing_ref: str) -> bool:
    if "completeness" in expected:
        return (
            abs(actual["completeness"] - expected["completeness"]) < 1e-9
            and actual["unresolved"] == expected["unresolved"]
        )
    low, high = expected["completeness_range"]
    return (
        low - 1e-9 <= actual["completeness"] <= high + 1e-9
        and (missing_ref in actual["unresolved"]) == expected["unresolved_contains_ref"]
    )


def run(repo: Path, scratch: Path, output: Path) -> None:
    sys.path[:0] = [str(repo / "apps/api"), str(repo / "packages/core")]
    from app.pipeline import answer
    from medpal_core.assets.card import ingest_file
    from medpal_core.assets.entity import Lexicon
    from medpal_core.ontology import store, version
    from medpal_core.storage.db import connect
    from medpal_core.trace.writer import get_trace, write_trace

    fixtures = json.loads((HERE / "fixtures-d10.json").read_text("utf-8"))
    lexicon = Lexicon.load(repo / "data/lexicon/medical.json")
    conn = connect(scratch / "d10.db")
    records = []
    try:
        card = ingest_file(conn, HERE / fixtures["asset"], lexicon=lexicon)
        if not card["ok"]:
            raise RuntimeError(card)
        asset = card["asset_id"]
        anchors = card["anchors"]
        anchor_text = {item["anchor_id"]: item["text"] for item in anchors}

        def find_anchor(term: str) -> str:
            refs = [item["anchor_id"] for item in anchors if term in item["text"]]
            if len(refs) != 1:
                raise ValueError(f"锚点不唯一: {term!r} -> {refs}")
            return refs[0]

        for triple in fixtures["triples"]:
            store.add_triple(
                conn,
                {
                    "head": node(triple["head"]),
                    "rel": triple["rel"],
                    "tail": node(triple["tail"]),
                    "provenance": {"asset_id": asset, "anchor_id": find_anchor(triple["anchor_term"])},
                },
            )
        version.snapshot(conn, "v1.0", note="D10 citation audit")

        for group in fixtures["groups"]:
            native = get_trace(conn, answer(conn, group["question"], lexicon=lexicon)["trace_id"])
            support_ref = find_anchor(group["support_term"])
            weak_ref = find_anchor(group["weak_term"])
            missing_ref = f"{asset}#s9.p{int(group['group'][1:])}.c3"
            for label, ref in (("支持", support_ref), ("不足", weak_ref), ("缺失", missing_ref)):
                steps = copy.deepcopy(native["steps"])
                conclusion = steps[-1]
                if conclusion["op"] != "conclude":
                    raise RuntimeError(f"末步不是 conclude: {conclusion['op']}")
                conclusion["evidence"] = [ref]
                unique_refs = {item for step in steps for item in step.get("evidence", [])}
                out = dict(conclusion.get("out") or {})
                out["statement"] = group["claim"]
                out["evidence_count"] = len(unique_refs)
                conclusion["out"] = out
                trace = get_trace(conn, write_trace(conn, group["question"], steps)["trace_id"])
                actual = {"completeness": trace["trace_completeness"], "unresolved": trace["unresolved"]}
                expected = group["expected"][label]
                target_text = anchor_text.get(ref)
                records.append(
                    {
                        "group": group["group"],
                        "domain": "medical",
                        "question": group["question"],
                        "claim": group["claim"],
                        "label": label,
                        "target_ref": ref,
                        "target_text": target_text,
                        "target_exists": target_text is not None,
                        "expected": expected,
                        "actual": actual,
                        "matches_expected": judge(expected, actual, missing_ref),
                        "trace_id": trace["trace_id"],
                        "native_trace_id": native["trace_id"],
                    }
                )
    finally:
        conn.close()

    write_cases(output / "d10-cases.json", records)

    lines = [
        "# D10 引用核验补充对照（6 组 × 3 条）",
        "",
        f"素材：`{fixtures['asset']}`（新增合成医疗资料，未被基线使用）  ",
        "方法：每组共用同一份真实 pipeline 上游步骤，仅替换 `conclude` 步骤的 `evidence`。",
        "",
        "| 条件 | 条数 | 记入 unresolved | 完整率 1.0 |",
        "| --- | --- | --- | --- |",
    ]
    for label in ("支持", "不足", "缺失"):
        rows = [r for r in records if r["label"] == label]
        lines.append(
            f"| {label} | {len(rows)} | {sum(bool(r['actual']['unresolved']) for r in rows)} | "
            f"{sum(abs(r['actual']['completeness'] - 1.0) < 1e-9 for r in rows)} |"
        )
    missing_rows = [r for r in records if r["label"] == "缺失"]
    weak_rows = [r for r in records if r["label"] == "不足"]
    scores = sorted({round(r["actual"]["completeness"], 3) for r in missing_rows})
    lines += [
        "",
        "## 两个关键计数",
        "",
        f"- **缺失地址检出数**：{sum(bool(r['actual']['unresolved']) for r in missing_rows)}/{len(missing_rows)}",
        f"- **错引（可打开但不足）仍得满完整率**："
        f"{sum(abs(r['actual']['completeness'] - 1.0) < 1e-9 for r in weak_rows)}/{len(weak_rows)}",
        "",
        "## 口径（避免把完整率读成可追溯）",
        "",
        f"缺失地址那几组的完整率是 {min(scores):.3f}–{max(scores):.3f}，不是 0："
        "分母计入全部引用，缺失 1 条即掉 1/9 左右（0.889 = 1 − 1/9），"
        "**只说明少了一条可解析引用，不代表结论可追溯**。"
        "`refusal=false` 也说明系统没有拒绝标记，语义支持需要单独审核。",
        "",
        "## 逐组结果",
        "",
        "| 组 | 条件 | 指定引用 | 完整率 | unresolved | 与预期一致 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for r in records:
        lines.append(
            f"| {r['group']} | {r['label']} | `{r['target_ref'].split('#')[-1]}` | "
            f"{r['actual']['completeness']:.3f} | {'是' if r['actual']['unresolved'] else '—'} | "
            f"{'✅' if r['matches_expected'] else '❌'} |"
        )
    mismatches = [r for r in records if not r["matches_expected"]]
    lines.append("")
    lines.append("## 与预期不同的结果（保留，不做修正）")
    lines.append("")
    if mismatches:
        for r in mismatches:
            lines.append(
                f"- {r['group']}/{r['label']} `{r['target_ref']}`：完整率 "
                f"{r['actual']['completeness']:.3f}，unresolved={r['actual']['unresolved']}，预期 {r['expected']}"
            )
    else:
        lines.append("无。18 条全部与预期一致。")
    (output / "d10-summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    for label in ("支持", "不足", "缺失"):
        rows = [r for r in records if r["label"] == label]
        print(
            f"{label}: {len(rows)} 条，unresolved {sum(bool(r['actual']['unresolved']) for r in rows)} 条，"
            f"完整率1.0 {sum(abs(r['actual']['completeness'] - 1.0) < 1e-9 for r in rows)} 条"
        )
    print(f"与预期不一致: {len(mismatches)} 条")
    print(f"输出目录: {output}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source", type=Path, default=HERE.parents[2], help="MedPal Trace checkout")
    cli.add_argument("--output", type=Path, required=True, help="新的输出目录（必须不存在）")
    options = cli.parse_args()
    options.output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as tmp:
        # 与 #113 一致：SQLite 库、本体快照、内部报告都写临时目录，不落到执行目录的 data
        os.environ["MEDPAL_DATA_DIR"] = tmp
        os.environ["MEDPAL_REPORT_DIR"] = tmp
        run(options.source.resolve(), Path(tmp), options.output.resolve())
