"""Compare rules, Dify extraction, and evidence-based RAG on annotated tasks."""
import argparse
import json
from collections import Counter
from math import ceil
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from livefind.catalog_db import CatalogDB
from livefind.dify import Extraction, extract
from livefind.pricing import effective_price
from livefind.rag import run_workflow
from livefind.search import recommend

SEED = Path(__file__).resolve().parent / "data" / "dify_eval_seed.json"
COLORS_BY_GROUP = {
    "浅色": {"白", "米", "粉", "浅蓝", "浅灰"},
    "深色": {"黑", "深蓝", "咖", "棕", "深灰"},
}


def check_card(card, expected, catalog):
    p = catalog.get(card["id"])
    if p is None or any(card.get(k) != v for k, v in p.items()):
        return False
    budget = expected.get("max_price")
    price = effective_price(p)
    color = expected.get("color")
    group = expected.get("color_group")
    return (
        p["room_id"] == "demo-room" and p["on_sale"] and p["stock"] > 0
        and (budget is None or price < budget or (price == budget and not expected.get("price_exclusive")))
        and (not expected.get("category") or p["category"] == expected["category"])
        and (not expected.get("size") or expected["size"] in p["sizes"])
        and (not color or any(color in variant for variant in p["colors"]))
        and (not group or bool(COLORS_BY_GROUP[group].intersection(p["colors"])))
    )


def run(products, cases, mode, extractions=None):
    catalog = {p["id"]: p for p in products}
    rows = []
    for case in cases:
        state = None
        session_id = f"eval-{uuid4().hex}"
        for number, turn in enumerate(case["turns"], 1):
            query = turn["query"]
            started = perf_counter()
            cached_ms = 0
            if mode == "rules":
                extraction = Extraction("rules")
            elif extractions is not None and (case["id"], number) in extractions:
                extraction = extractions[(case["id"], number)]
                cached_ms = extraction.elapsed_ms
            else:
                extraction = extract(query, session_id)
                if extractions is not None:
                    extractions[(case["id"], number)] = extraction
            rerank = None
            if mode == "rag":
                rerank = lambda state, eligible: run_workflow(query, state, eligible, session_id)
            answer = recommend(products, query, state, extraction.conditions, rerank=rerank)
            elapsed = round((perf_counter() - started) * 1000 + cached_ms, 2)
            state = answer["state"]
            cards = answer["products"]
            ids = [card["id"] for card in cards]
            expected = turn["state"]
            acceptable = set(turn["acceptable"])
            matched_conditions = all(state.get(k) == v for k, v in expected.items())
            matched_terms = set(turn.get("terms", [])).issubset(state.get("terms", []))
            rag = answer.get("rag", {})
            rows.append({
                "case": case["id"], "turn": number, "group": case["group"], "query": query,
                "expected_state": expected, "matched_conditions": matched_conditions,
                "expected_terms": turn.get("terms", []), "matched_terms": matched_terms,
                "actual_state": state, "acceptable_ids": sorted(acceptable), "returned_ids": ids,
                "hit_at_3": bool(acceptable.intersection(ids[:3])) if acceptable else None,
                "correct_empty": not cards if not acceptable else None,
                "valid_cards": sum(check_card(card, expected, catalog) for card in cards),
                "status": extraction.status, "model_conditions": extraction.conditions,
                "model_ms": extraction.elapsed_ms, "total_ms": elapsed, "tokens": extraction.tokens,
                "rag": rag,
                "retrieval_hit": bool(acceptable.intersection(rag["retrieved_ids"])) if acceptable and "retrieved_ids" in rag else None,
                "eligible_retrieval_hit": bool(acceptable.intersection(rag["eligible_retrieved_ids"])) if acceptable and "eligible_retrieved_ids" in rag else None,
            })
    return rows


def summarize(rows):
    positive = [r for r in rows if r["hit_at_3"] is not None]
    negative = [r for r in rows if r["correct_empty"] is not None]
    semantic = [r for r in rows if r["expected_terms"]]
    times = sorted(r["total_ms"] for r in rows)
    summary = {
        "turns": len(rows),
        "constraint_state_correct": [sum(r["matched_conditions"] for r in rows), len(rows)],
        "expected_terms_present": [sum(r["matched_terms"] for r in semantic), len(semantic)],
        "hit_at_3": [sum(r["hit_at_3"] for r in positive), len(positive)],
        "correct_empty": [sum(r["correct_empty"] for r in negative), len(negative)],
        "valid_cards": [sum(r["valid_cards"] for r in rows), sum(len(r["returned_ids"]) for r in rows)],
        "p95_core_ms": times[ceil(len(times) * 0.95) - 1] if times else None,
        "statuses": dict(Counter(r["status"] for r in rows)),
        "reported_tokens": sum(r["tokens"] or 0 for r in rows) if any(r["tokens"] is not None for r in rows) else None,
    }
    rag_rows = [r for r in rows if r["rag"]]
    if rag_rows:
        measured = [r for r in rag_rows if r["retrieval_hit"] is not None]
        rag_tokens = [r["rag"].get("tokens") for r in rag_rows if type(r["rag"].get("tokens")) is int]
        summary.update({
            "rag_statuses": dict(Counter(r["rag"]["status"] for r in rag_rows)),
            "retrieval_hit": [sum(r["retrieval_hit"] for r in measured), len(measured)],
            "eligible_retrieval_hit": [sum(r["eligible_retrieval_hit"] for r in measured), len(measured)],
            "evidence_cards": sum(len(r["rag"].get("evidence", {})) for r in rag_rows),
            "rejected_recommendations": sum(r["rag"].get("rejected_count", 0) for r in rag_rows),
            "rag_reported_tokens": sum(rag_tokens) if rag_tokens else None,
        })
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("rules", "both", "all"), default="rules")
    parser.add_argument("--cases", type=Path, default=SEED)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    products = CatalogDB().list_products()
    modes = {"rules": ("rules",), "both": ("rules", "dify"), "all": ("rules", "dify", "rag")}[args.mode]
    report = {}
    extractions = {}
    for mode in modes:
        rows = run(products, cases, mode, extractions)
        report[mode] = {"summary": summarize(rows), "rows": rows}
        print(mode, json.dumps(report[mode]["summary"], ensure_ascii=False))
    if args.output:
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if "dify" in report and any(r["status"] != "ok" for r in report["dify"]["rows"]):
        parser.exit(1, "Some Dify turns fell back to rules. Inspect statuses before interpreting the comparison.\n")
    acceptable_rag = {"ok", "no_eligible_products", "no_eligible_retrieval", "no_verified_evidence", "invalid_generation"}
    if "rag" in report and any(r["rag"]["status"] not in acceptable_rag for r in report["rag"]["rows"]):
        parser.exit(1, "Some RAG turns could not run. Inspect rag_statuses before drawing conclusions.\n")


if __name__ == "__main__":
    main()
