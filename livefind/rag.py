"""Dify retrieval and evidence ranking over the current room catalog."""
import json
import os
import re
import urllib.request
from time import perf_counter
from urllib.error import HTTPError

from .rag_sources import load_anchor_evidence


def run_workflow(query, state, products, session_id, *, workflow_key=None, synthetic_facts=None):
    if not products:
        return products, {"status": "no_eligible_products", "elapsed_ms": 0}
    base = os.getenv("DIFY_BASE_URL")
    key = workflow_key or os.getenv("DIFY_RAG_API_KEY")
    if not base or not key:
        return products, {"status": "not_configured", "elapsed_ms": 0}

    preferences = [state.get("category"), *state.get("terms", [])]
    query_context = "、".join(preference for preference in preferences if preference)
    eligible = [{"product_id": p["id"], "name": p["name"], "description": p["description"]} for p in products]
    payload = json.dumps({
        "inputs": {
            "query": f"{query}\n已确认的品类和偏好：{query_context}" if query_context else query,
            "eligible_json": json.dumps(eligible, ensure_ascii=False),
        },
        "response_mode": "blocking",
        "user": session_id,
    }, ensure_ascii=False).encode()
    started = perf_counter()
    try:
        request = urllib.request.Request(base.rstrip("/") + "/workflows/run", payload, {
            "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        })
        with urllib.request.urlopen(request, timeout=18) as response:
            result = json.load(response)
        run = result.get("data") if isinstance(result, dict) else None
        if not isinstance(run, dict):
            raise ValueError("Missing workflow data")
        if run.get("status") != "succeeded":
            return products, {"status": "workflow_failed", "elapsed_ms": elapsed_ms(started)}
        outputs = run.get("outputs")
        sources = load_anchor_evidence() if isinstance(outputs, dict) and "retrieved_evidence_refs_json" in outputs else None
        ranked, trace = verify_workflow_output(products, outputs, synthetic_facts=synthetic_facts, anchor_sources=sources)
        return ranked, {**trace, "elapsed_ms": elapsed_ms(started), "tokens": run.get("total_tokens")}
    except HTTPError as error:
        error.close()
        return products, {"status": f"http_{error.code}", "elapsed_ms": elapsed_ms(started)}
    except OSError:
        return products, {"status": "network_error", "elapsed_ms": elapsed_ms(started)}
    except ValueError:
        return products, {"status": "invalid_response", "elapsed_ms": elapsed_ms(started)}


def elapsed_ms(started):
    return round((perf_counter() - started) * 1000)


def read_array(text):
    if not isinstance(text, str):
        raise ValueError("Expected a JSON array encoded as text")
    text = text.strip()
    if text.startswith("```json\n") and text.endswith("```"):
        text = text[len("```json\n"):-3]
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError("Expected a JSON array")
    return data


def _source_quote(source, quote):
    """Keep long exact quotes; put a unique short quote back in its source sentence."""
    start = source.find(quote)
    if start < 0:
        return None
    if len(quote) >= 8:
        return quote
    if source.find(quote, start + 1) >= 0:
        return None
    for sentence in re.finditer(r"[^。！？；\n]+[。！？；]?", source):
        if sentence.start() <= start and start + len(quote) <= sentence.end():
            before = source[sentence.start():start]
            # A substring such as 「有口袋」 must not discard the 「没」 in 「没有口袋」.
            if re.search(r"(?:无|没(?:有)?|不(?:可|能|支持|含|带|设)?|未(?:见|收录|注明|标注|确认)?|非)[^，、；。！？:：]*$", before):
                return None
            return sentence.group().strip()
    return None


def verify_workflow_output(products, outputs, *, synthetic_facts=None, anchor_sources=None):
    if not isinstance(outputs, dict):
        raise ValueError("Missing workflow outputs")
    retrieved = read_array(outputs.get("retrieved_ids_json"))
    if any(not isinstance(item, str) for item in retrieved):
        raise ValueError("Invalid retrieved product ID")
    retrieved = list(dict.fromkeys(retrieved))[:20]
    eligible = {p["id"]: p for p in products}
    eligible_retrieved_ids = [pid for pid in retrieved if pid in eligible]
    candidate_ids = set(eligible_retrieved_ids[:8])
    trace = {"retrieved_ids": retrieved, "eligible_retrieved_ids": eligible_retrieved_ids}
    anchor_refs = set()
    if "retrieved_evidence_refs_json" in outputs:
        refs = read_array(outputs["retrieved_evidence_refs_json"])
        for ref in refs:
            if (not isinstance(ref, dict) or not isinstance(ref.get("product_id"), str)
                    or not isinstance(ref.get("evidence_id"), str)):
                raise ValueError("Invalid retrieved anchor evidence reference")
            anchor_refs.add((ref["product_id"], ref["evidence_id"]))
    synthetic_ids = set()
    if synthetic_facts is not None:
        ids = read_array(outputs.get("retrieved_synthetic_ids_json"))
        if any(not isinstance(pid, str) for pid in ids):
            raise ValueError("Invalid retrieved synthetic product ID")
        synthetic_ids = set(ids) & candidate_ids
    if "recommendations_json" not in outputs:
        raise ValueError("Missing recommendation output")
    try:
        recommendations = read_array(outputs["recommendations_json"])
    except ValueError:
        return products, {**trace, "status": "invalid_generation"}
    evidence = {}
    synthetic_evidence = {}
    source_evidence = {}
    rejected_count = 0
    expanded_quotes = {}
    for item in recommendations[:3]:
        pid = item.get("product_id") if isinstance(item, dict) else None
        quote = item.get("evidence") if isinstance(item, dict) else None
        if (not isinstance(pid, str) or pid not in candidate_ids or pid in source_evidence
                or not isinstance(quote, str)):
            rejected_count += 1
            continue
        quote = quote.strip()
        if not any(character.isalnum() for character in quote):
            rejected_count += 1
            continue
        product = eligible[pid]
        source = None
        is_synthetic = False
        if "evidence_id" in item:
            evidence_id = item["evidence_id"]
            source = (anchor_sources or {}).get(evidence_id) if isinstance(evidence_id, str) else None
            if not source or source["product_id"] != pid or (pid, evidence_id) not in anchor_refs:
                rejected_count += 1
                continue
            verified_quote = _source_quote(source["text"], quote)
        else:
            verified_quote = _source_quote(product["description"], quote) if product.get("source_url") else None
            if verified_quote is None and pid in synthetic_ids:
                verified_quote = _source_quote(synthetic_facts.get(pid, ""), quote)
                is_synthetic = verified_quote is not None
            if verified_quote is None:
                matches = []
                for ref_pid, evidence_id in anchor_refs:
                    if ref_pid != pid:
                        continue
                    candidate = (anchor_sources or {}).get(evidence_id)
                    if candidate and candidate["product_id"] == pid:
                        match = _source_quote(candidate["text"], quote)
                        if match is not None:
                            matches.append((candidate, match))
                if len(matches) == 1:
                    source, verified_quote = matches[0]
        if verified_quote is None or (pid in evidence and source is None):
            rejected_count += 1
            continue
        if pid in evidence:
            # Keep the product's rank and replace its fallback with the verified transcript.
            rejected_count += 1
            synthetic_evidence.pop(pid, None)
        if source is not None:
            source_evidence[pid] = {"type": "host_transcript", "evidence_id": source["evidence_id"],
                                    "label": source["source_label"], "is_demo": source["is_demo"],
                                    "supported_terms": [term for term, span in source.get("term_evidence", {}).items()
                                                        if span in verified_quote],
                                    "source_url": source.get("source_url")}
        if is_synthetic:
            synthetic_evidence[pid] = verified_quote
        expanded_quotes[pid] = verified_quote != quote
        evidence[pid] = verified_quote
    if not candidate_ids:
        status = "no_eligible_retrieval"
    elif not evidence:
        status = "no_verified_evidence"
    else:
        status = "ok"
    if synthetic_facts is not None:
        trace["synthetic_evidence"] = synthetic_evidence
    if anchor_refs:
        trace["retrieved_evidence_refs"] = [
            {"product_id": pid, "evidence_id": evidence_id} for pid, evidence_id in sorted(anchor_refs)
        ]
    if source_evidence:
        trace["source_evidence"] = source_evidence
    return [eligible[pid] for pid in evidence] + [p for p in products if p["id"] not in evidence], {
        **trace, "status": status,
        "evidence": evidence,
        "rejected_count": rejected_count,
        "expanded_evidence_count": sum(expanded_quotes.values()),
    }
