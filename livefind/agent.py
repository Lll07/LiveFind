"""A bounded, model-directed loop over read-only shopping tools."""
import json
import os
import re
import urllib.request
from time import perf_counter
from urllib.error import HTTPError

from .pricing import price_fields


MAX_DECISIONS = 3
ACTIONS = {"search_products", "read_product", "compare_products", "clarify", "finish"}
CLARIFICATION = "你想找哪类商品，或者想看、对比哪几件？可以告诉我编号。"


def decide(context, session_id):
    """Dify picks the next action. It never executes shopping tools itself."""
    base = os.getenv("DIFY_BASE_URL")
    key = os.getenv("DIFY_AGENT_API_KEY")
    if not base or not key:
        return None, "not_configured"
    payload = json.dumps({
        "inputs": {"context_json": json.dumps(context, ensure_ascii=False)},
        "user": session_id, "response_mode": "blocking",
    }, ensure_ascii=False).encode()
    try:
        request = urllib.request.Request(base.rstrip("/") + "/workflows/run", payload, {
            "Authorization": f"Bearer {key}", "Content-Type": "application/json",
        })
        with urllib.request.urlopen(request, timeout=12) as response:
            result = json.load(response)
        run = result.get("data") if isinstance(result, dict) else None
        if not isinstance(run, dict) or run.get("status") != "succeeded":
            return None, "workflow_failed"
        outputs = run.get("outputs")
        if not isinstance(outputs, dict):
            return None, "invalid_decision"
        return parse_decision(outputs.get("decision_json")), "ok"
    except HTTPError as error:
        error.close()
        return None, f"http_{error.code}"
    except OSError:
        return None, "network_error"
    except (ValueError, TypeError):
        return None, "invalid_decision"


def parse_decision(value):
    if not isinstance(value, str):
        raise ValueError("Agent decision must be text")
    value = value.strip()
    if value.startswith("```json\n") and value.endswith("```"):
        value = value[len("```json\n"):-3]
    action = json.loads(value)
    if not isinstance(action, dict) or set(action) != {"action", "product_ids", "done"}:
        raise ValueError("Invalid agent decision shape")
    name = action["action"]
    ids = action["product_ids"]
    if not isinstance(name, str) or name not in ACTIONS or type(action["done"]) is not bool:
        raise ValueError("Invalid agent action")
    if (not isinstance(ids, list) or len(ids) > 3
            or any(not isinstance(pid, str) or not pid or len(pid) > 100 for pid in ids)
            or len(ids) != len(set(ids))):
        raise ValueError("Invalid selected product IDs")
    if (name == "read_product" and len(ids) != 1 or name == "compare_products" and len(ids) < 2
            or name not in {"read_product", "compare_products"} and ids):
        raise ValueError("Product ID count does not match action")
    return action


def product_refs(catalog, ids):
    products = {p["id"]: p for p in catalog.list_products(ids=ids)}
    return [
        {"position": index + 1, "product_id": pid, "number": products[pid]["number"], "name": products[pid]["name"]}
        for index, pid in enumerate(ids) if pid in products
    ]


def empty_answer(state, reply, *, no_result=False):
    return {"reply": reply, "products": [], "state": state, "no_result": no_result}


def read_or_compare(catalog, name, ids, allowed_ids, state):
    if not set(ids).issubset(allowed_ids):
        return empty_answer(state, "请用上一轮商品的顺序或购物车编号指定商品。", no_result=True), "invalid_reference"
    by_id = {p["id"]: p for p in catalog.list_products(ids=ids) if p["on_sale"] and p["stock"] > 0}
    if len(by_id) != len(ids):
        return empty_answer(state, "你指定的商品中有款式已不可售。请重新找货或换一件。", no_result=True), "unavailable"
    cards = []
    for pid in ids:
        p = by_id[pid]
        simulated = p.get("simulated_fields", [])
        attributes = [
            f"{label}：{value or '未收录'}" + ("（演示）" if key in simulated else "")
            for key, label, value in (("material", "材质", p["material"]), ("colors", "颜色", "、".join(p["colors"])),
                                      ("sizes", "尺码", "、".join(p["sizes"])))
        ]
        if name == "read_product":
            attributes.insert(0, p["description"])
        item = {**p, **price_fields(p), "reason": "｜".join(attributes)}
        if p.get("source_url"):
            item["reason_source_url"] = p["source_url"]
        cards.append(item)
    reply = "以下是这几件商品的规格和价格资料。" if name == "compare_products" else "这是该商品已收录的资料。"
    return {"reply": reply, "products": cards, "state": state, "no_result": False}, "ok"


def run_agent(query, previous, catalog, search, session_id):
    started = perf_counter()
    state = dict(previous)
    last = product_refs(catalog, state.get("last_ids", []))
    numbers = {int(number) for number in re.findall(r"(?<!\d)(\d{1,4})\s*号", query)}
    mentioned = [{"product_id": p["id"], "number": p["number"], "name": p["name"]}
                 for p in catalog.list_products() if p["number"] in numbers] if numbers else []
    trace = []
    calls = set()
    answer = None
    search_diagnostics = {}
    status = "decision_limit"
    for _ in range(MAX_DECISIONS):
        action, status = decide({
            "query": query,
            "current_filters": {k: state[k] for k in ("category", "max_price", "color", "color_group", "size", "terms") if k in state},
            "previous_results": last,
            "explicitly_mentioned_products": mentioned,
            "observations": trace,
        }, session_id)
        if action is None:
            break
        name = action["action"]
        ids = action["product_ids"]
        if name == "finish":
            if answer is None:
                answer = empty_answer(state, CLARIFICATION)
                status = "clarification_needed"
            else:
                status = trace[-1]["status"]
            break
        if name == "clarify":
            answer = empty_answer(state, CLARIFICATION)
            status = "clarification_needed"
            trace.append({"action": name, "status": status, "result_ids": []})
            break
        call = (name, tuple(ids))
        if call in calls:
            status = "repeated_action"
            break
        calls.add(call)
        if name == "search_products":
            answer = search(state)
            state = answer["state"]
            last = product_refs(catalog, state.get("last_ids", []))
            search_diagnostics = {key: answer[key] for key in ("dify", "rag") if key in answer}
            outcome = "no_products" if answer["no_result"] else "ok"
        else:
            allowed = {p["product_id"] for p in last + mentioned}
            answer, outcome = read_or_compare(catalog, name, ids, allowed, state)
        step = {"action": name, "status": outcome, "requested_ids": ids,
                "result_ids": [p["id"] for p in answer["products"]]}
        if name == "search_products" and "verified_count" in answer:
            step.update(verified_count=answer["verified_count"], candidate_count=answer["candidate_count"],
                        matches=[{"product_id": p["id"], "match_status": p["match_status"],
                                  "missing_evidence": p["missing_evidence"]} for p in answer["products"]])
        trace.append(step)
        if action["done"]:
            status = "ok" if outcome == "ok" else outcome
            break
        status = "decision_limit"
    if answer is not None:
        answer = {**search_diagnostics, **answer}
    return answer, {"status": status, "steps": trace, "elapsed_ms": round((perf_counter() - started) * 1000)}
