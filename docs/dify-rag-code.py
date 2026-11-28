import json
import re


def main(retrieved: list, eligible_json: str) -> dict:
    eligible = {item["product_id"]: item for item in json.loads(eligible_json)}
    retrieved_ids = {}
    synthetic = {}
    for chunk in retrieved or []:
        sections = re.split(r"(?m)^product_id:[ \t]*([a-z0-9-]+)[ \t]*$", chunk.get("content", ""))
        for product_id, text in zip(sections[1::2], sections[2::2]):
            retrieved_ids[product_id] = None
            supplement = re.search(r"(?m)^模拟补充规格（仅测试）:[ \t]*(\S[^\r\n]*)", text)
            if supplement and product_id in eligible:
                synthetic[product_id] = supplement.group(1).strip()

    candidates = [eligible[product_id] for product_id in retrieved_ids if product_id in eligible]
    candidates = [
        {**item, "synthetic_evidence": synthetic[item["product_id"]]} if item["product_id"] in synthetic else item
        for item in candidates[:8]
    ]
    return {
        "retrieved_ids_json": json.dumps(list(retrieved_ids)[:20], ensure_ascii=False),
        "retrieved_synthetic_ids_json": json.dumps([item["product_id"] for item in candidates
                                                   if item["product_id"] in synthetic], ensure_ascii=False),
        "candidates_json": json.dumps(candidates, ensure_ascii=False),
    }
