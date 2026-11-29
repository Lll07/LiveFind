import json
import re


def main(retrieved: list, eligible_json: str) -> dict:
    eligible = {item["product_id"]: item for item in json.loads(eligible_json)}
    retrieved_ids = {}
    synthetic = {}
    anchor = {}
    for chunk in retrieved or []:
        sections = re.split(r"(?m)^product_id:[ \t]*([a-z0-9-]+)[ \t]*$", chunk.get("content", ""))
        for product_id, text in zip(sections[1::2], sections[2::2]):
            retrieved_ids[product_id] = None
            supplement = re.search(r"(?m)^模拟补充规格（仅测试）:[ \t]*(\S[^\r\n]*)", text)
            if supplement and product_id in eligible:
                synthetic[product_id] = supplement.group(1).strip()
            evidence_id = re.search(r"(?m)^evidence_id:[ \t]*([a-z0-9-]+)[ \t]*$", text)
            excerpt = re.search(r"(?m)^讲解原文 JSON:[ \t]*(.+)$", text)
            if evidence_id and excerpt and product_id in eligible:
                try:
                    quote = json.loads(excerpt.group(1))
                except ValueError:
                    continue
                if isinstance(quote, str) and quote.strip():
                    anchor.setdefault(product_id, {})[evidence_id.group(1)] = quote

    ids = [product_id for product_id in retrieved_ids if product_id in eligible][:8]
    candidates = []
    evidence_refs = []
    for pid in ids:
        item = dict(eligible[pid])
        if pid in synthetic:
            item["synthetic_evidence"] = synthetic[pid]
        if pid in anchor:
            item["anchor_evidence"] = [{"evidence_id": eid, "text": quote} for eid, quote in anchor[pid].items()]
            evidence_refs.extend({"product_id": pid, "evidence_id": eid} for eid in anchor[pid])
        candidates.append(item)
    return {
        "retrieved_ids_json": json.dumps(list(retrieved_ids)[:20], ensure_ascii=False),
        "retrieved_synthetic_ids_json": json.dumps([item["product_id"] for item in candidates
                                                   if item["product_id"] in synthetic], ensure_ascii=False),
        "retrieved_evidence_refs_json": json.dumps(evidence_refs, ensure_ascii=False),
        "candidates_json": json.dumps(candidates, ensure_ascii=False),
    }
