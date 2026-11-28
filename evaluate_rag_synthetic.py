"""Compare recommendations with and without supplemental test evidence."""
import argparse
import json
import os
import runpy
from uuid import uuid4

from export_rag_catalog import SYNTHETIC_EVIDENCE, product_document
from livefind.catalog import ROOT
from livefind.catalog_db import CatalogDB
from livefind.rag import run_workflow, verify_workflow_output
from livefind.search import recommend


def replay(case, eligible, catalog, facts, prepare):
    """Replay a fixed retrieval and excerpt to check wiring, not retrieval quality."""
    target = case["product_id"]
    chunk = {"content": product_document(catalog[target], facts[target])}
    inputs = [{"product_id": p["id"], "description": p["description"]} for p in eligible]
    prepared = prepare([chunk], json.dumps(inputs, ensure_ascii=False))
    candidates = json.loads(prepared["candidates_json"])
    outputs = {
        **prepared,
        "recommendations_json": json.dumps([
            {"product_id": target, "evidence": item["synthetic_evidence"]} for item in candidates
        ], ensure_ascii=False),
    }
    return verify_workflow_output(eligible, outputs, synthetic_facts=facts)


def evaluate(db, cases, facts, *, workflow_key=None):
    catalog = {p["id"]: p for p in db.list_products()}
    prepare = runpy.run_path(str(ROOT / "docs" / "dify-rag-code.py"))["main"]
    rows = []
    for case in cases:
        query, target = case["query"], case["product_id"]
        assert target in catalog and case["expected_quote"] in facts[target], case["id"]
        session = f"synthetic-eval-{uuid4().hex}"

        def rerank(state, eligible):
            if workflow_key:
                return run_workflow(query, state, eligible, session, workflow_key=workflow_key, synthetic_facts=facts)
            return replay(case, eligible, catalog, facts, prepare)

        baseline = recommend([], query, eligible_query=db.eligible_products)
        augmented = recommend([], query, rerank=rerank, eligible_query=db.eligible_products)
        row = {"case": case["id"], "must_exclude": case.get("must_exclude", False)}
        for label, answer in (("baseline", baseline), ("augmented", augmented)):
            cards = answer["products"]
            eligible_ids = {p["id"] for p in db.eligible_products(answer["state"])}
            item = next((p for p in cards if p["id"] == target), {})
            row[label] = {
                "ids": [p["id"] for p in cards],
                "hit_at_3": bool(item),
                "expected_fact_in_reason": case["expected_quote"] in item.get("reason", ""),
                "verified_test_evidence": bool(item.get("reason_is_demo") and not item.get("reason_source_url")),
                "all_cards_eligible": all(p["id"] in eligible_ids for p in cards),
            }
        row["rag_status"] = augmented.get("rag", {}).get("status")
        rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="Use a dedicated published Dify test Workflow")
    args = parser.parse_args()
    workflow_key = os.getenv("DIFY_TEST_RAG_API_KEY") if args.live else None
    if args.live and not (workflow_key and os.getenv("DIFY_BASE_URL")):
        parser.error("live mode requires DIFY_BASE_URL and DIFY_TEST_RAG_API_KEY")
    if workflow_key and workflow_key == os.getenv("DIFY_RAG_API_KEY"):
        parser.error("use a separate test Workflow key")
    facts = json.loads(SYNTHETIC_EVIDENCE.read_text(encoding="utf-8"))
    cases = json.loads((ROOT / "data" / "rag_synthetic_cases.json").read_text(encoding="utf-8"))
    rows = evaluate(CatalogDB(), cases, facts, workflow_key=workflow_key)
    positives = [row for row in rows if not row["must_exclude"]]
    negatives = [row for row in rows if row["must_exclude"]]
    print("Mode:", "live Dify" if args.live else "offline fixed retrieval replay (not a recall benchmark)")
    for row in rows:
        print(json.dumps(row, ensure_ascii=False))
    for mode in ("baseline", "augmented"):
        print(mode, json.dumps({
            "hit_at_3": [sum(row[mode]["hit_at_3"] for row in positives), len(positives)],
            "supplemental_fact_coverage": [sum(row[mode]["expected_fact_in_reason"] and
                                               row[mode]["verified_test_evidence"] for row in positives), len(positives)],
            "over_budget_excluded": [sum(not row[mode]["hit_at_3"] for row in negatives), len(negatives)],
            "all_cards_eligible": all(row[mode]["all_cards_eligible"] for row in rows),
        }))
    failed = [row for row in rows if not all(row[mode]["all_cards_eligible"] for mode in ("baseline", "augmented"))
              or (row["must_exclude"] and any(row[mode]["hit_at_3"] for mode in ("baseline", "augmented")))]
    if failed:
        parser.exit(1, "Hard constraint regression in the comparison.\n")


if __name__ == "__main__":
    main()
