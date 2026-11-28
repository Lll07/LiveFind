import json
import re


def main(retrieved: list, eligible_json: str) -> dict:
    eligible = {item["product_id"]: item for item in json.loads(eligible_json)}
    retrieved_ids = []
    seen = set()
    for chunk in retrieved or []:
        for product_id in re.findall(r"(?m)^product_id:\s*([a-z0-9-]+)\s*$", chunk.get("content", "")):
            if product_id not in seen:
                retrieved_ids.append(product_id)
                seen.add(product_id)

    candidates = [eligible[product_id] for product_id in retrieved_ids if product_id in eligible]
    return {
        "retrieved_ids_json": json.dumps(retrieved_ids[:20], ensure_ascii=False),
        "candidates_json": json.dumps(candidates[:8], ensure_ascii=False),
    }
