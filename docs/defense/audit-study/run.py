"""Reproduce the controlled citation and transfer checks using fresh SQLite databases."""

import argparse
import copy
import hashlib
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def node(label):
    return {
        "id": "E-" + hashlib.sha256(label.encode()).hexdigest()[:10],
        "label": label,
        "type": "concept",
    }


def find_anchor(anchors, term):
    refs = [ref["anchor_id"] for ref in anchors if term in ref["text"]]
    if len(refs) != 1:
        raise ValueError(f"Expected unique anchor for {term!r}, got {refs}")
    return refs[0]


def prepare_domain(domain, fixtures, repo, scratch):
    source = repo / "data/samples/peptic_ulcer_pathway.md"
    if domain == "medical":
        triples = [
            json.loads(line)
            for line in (repo / "data/ontology/seed.jsonl").read_text("utf-8").splitlines()
            if line.strip()
        ]
        return source, triples, fixtures[domain], None

    rows = fixtures[domain]
    source = scratch / "献血法条文节选.txt"
    source.write_text("\n".join(f"{article} {sentence}" for article, sentence, *_ in rows), "utf-8")
    triples = [
        {
            "head": node(subject),
            "rel": relation,
            "tail": node(obj),
            "anchor_term": sentence.rstrip("。"),
        }
        for _, sentence, subject, relation, obj, _ in rows
    ]
    questions = [
        (
            query,
            f"{subject}的{relation}为{obj}。"
            if relation in ("制作主体", "制定主体", "实行主体")
            else f"{subject}{relation}{obj}。",
            sentence.rstrip("。"),
        )
        for _, sentence, subject, relation, obj, query in rows
    ]
    terms = sorted(
        {term for triple in triples for term in (triple["head"]["label"], triple["tail"]["label"])}
    )
    return source, triples, questions, terms


def run(repo, scratch, output):
    sys.path[:0] = [str(repo / "apps/api"), str(repo / "packages/core")]
    from app.pipeline import answer
    from medpal_core.assets.card import ingest_file
    from medpal_core.assets.entity import Lexicon
    from medpal_core.ontology import store, version
    from medpal_core.storage.db import connect
    from medpal_core.trace.writer import get_trace, write_trace

    fixtures = json.loads((HERE / "fixtures.json").read_text("utf-8"))
    variants = []
    transfer = {}
    for domain in ("medical", "policy"):
        source, triples, questions, terms = prepare_domain(domain, fixtures, repo, scratch)
        lexicon = Lexicon(terms) if terms else Lexicon.load(repo / "data/lexicon/medical.json")
        conn = connect(scratch / (domain + ".db"))
        try:
            card = ingest_file(conn, source, lexicon=lexicon)
            if not card["ok"]:
                raise RuntimeError(card)
            asset = card["asset_id"]
            anchors = card["anchors"]

            for triple in triples:
                anchor = find_anchor(anchors, triple.pop("anchor_term"))
                triple["provenance"] = {"asset_id": asset, "anchor_id": anchor}
                store.add_triple(conn, triple)
            version.snapshot(conn, "v1.0", note="controlled citation study")
            targets = [find_anchor(anchors, term) for _, _, term in questions]
            direct = []
            for index, (question, claim, _) in enumerate(questions):
                response = answer(conn, question, lexicon=lexicon)
                native = get_trace(conn, response["trace_id"])
                direct.append(native)
                refs = (
                    targets[index],
                    targets[(index + 1) % len(targets)],
                    f"{asset}#s9.p{index + 1}.c3",
                )
                for label, ref in zip(("支持", "错引", "缺失"), refs, strict=True):
                    steps = copy.deepcopy(native["steps"])
                    conclusion = steps[-1]
                    assert conclusion["op"] == "conclude"
                    conclusion["evidence"] = [ref]
                    unique_refs = {item for step in steps for item in step.get("evidence", [])}
                    conclusion["out"] = {"statement": claim, "evidence_count": len(unique_refs)}
                    tid = write_trace(conn, question, steps)["trace_id"]
                    trace = get_trace(conn, tid)
                    variants.append(
                        {"domain": domain, "label": label, "target": ref, "trace": trace}
                    )
            if domain == "policy":
                reformulated = [
                    get_trace(conn, answer(conn, question, lexicon=lexicon)["trace_id"])
                    for question in fixtures["paraphrases"]
                ]
                expected = [
                    f"{t['head']['label']} -[{t['rel']}]-> {t['tail']['label']}" for t in triples
                ]
                for name, traces in (("direct", direct), ("paraphrase", reformulated)):
                    transfer[name] = [
                        {
                            "expected": edge,
                            "match": edge in trace["conclusion"]["statement"],
                            "trace": trace,
                        }
                        for edge, trace in zip(expected, traces, strict=True)
                    ]
        finally:
            conn.close()

    write_json(output / "citation-results.json", variants)
    write_json(output / "transfer-results.json", transfer)
    for label in ("支持", "错引", "缺失"):
        rows = [row for row in variants if row["label"] == label]
        missing = sum(row["target"] in row["trace"]["unresolved"] for row in rows)
        full = sum(row["trace"]["trace_completeness"] == 1 for row in rows)
        print(
            f"{label}: {len(rows)} cases, {missing} listed as unresolved, {full} with completeness 1.0"
        )
    for name, rows in transfer.items():
        print(f"{name}: {sum(row['match'] for row in rows)}/{len(rows)} expected relationships")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument(
        "--source", type=Path, default=HERE.parents[2], help="MedPal Trace checkout to test"
    )
    cli.add_argument("--output", type=Path, required=True, help="Fresh output directory")
    options = cli.parse_args()
    options.output.mkdir(parents=True, exist_ok=False)
    with TemporaryDirectory() as tmp:
        os.environ["MEDPAL_DATA_DIR"] = tmp
        os.environ["MEDPAL_REPORT_DIR"] = tmp
        run(options.source.resolve(), Path(tmp), options.output.resolve())
