import math
import re

from .pricing import effective_price, price_fields

ROOM_ID = "demo-room"
CATEGORIES = {
    "裤装": ("裤", "阔腿", "西裤"),
    "外套": ("外套", "西装", "风衣", "夹克", "开衫"),
    "上衣": ("上衣", "衬衫", "t恤", "短袖", "针织"),
    "裙装": ("裙",),
}
COLORS = ("黑", "白", "米", "蓝", "灰", "粉", "绿", "咖", "棕", "红", "紫", "黄")
COLOR_GROUPS = {"浅色": ("白", "米", "粉", "浅蓝", "浅灰"), "深色": ("黑", "深蓝", "咖", "棕", "深灰")}
STYLES = ("通勤", "上班", "夏天", "夏季", "轻薄", "显瘦", "梨形", "小个子", "高腰", "宽松", "垂感", "休闲", "防晒", "运动", "户外", "折叠")
TERM_ALIASES = {"上班": "通勤", "夏季": "夏天", "折起来": "折叠"}
SIZE_PATTERN = r"(?:\d{3}/\d{2}[A-Z]|[2-9]XL|X{1,3}L|XS|S|M|L)"
PRICE_PATTERN = r"\d{1,5}(?:\.\d{1,2})?"
BUDGET_OPERATORS = ("<", "<=")
STRICT_BUDGET_WORDS = ("低于", "少于", "小于", "不到")
INCLUSIVE_BUDGET_WORDS = ("不超过", "以内", "以下", "最多", "至多")
BUDGET_PREFIX = "|".join((*STRICT_BUDGET_WORDS, *INCLUSIVE_BUDGET_WORDS))
BUDGET_CLEAR = ("不限预算", "不限制预算", "预算不限", "价格不限")
SUN_PROTECTION_REQUEST = r"(?:防晒|防紫外线|不(?:容易|想|要)?晒(?:着|到|伤|黑)|[挡遮](?:住)?(?:太阳|阳光))"
SUN_PROTECTION_OPTIONAL = re.compile(
    rf"(?:不用|不需要|不要求|不必|无需|不要){SUN_PROTECTION_REQUEST}|{SUN_PROTECTION_REQUEST}(?:不限|无所谓|不重要)"
)
SUN_EXPOSURE_SCENE = re.compile(r"大太阳|烈日|太阳底?下|阳光(?:下|很强|强烈)")
SUN_PROTECTION_CLAIM = re.compile(r"(?<![不无])防(?:晒|紫外线)")


def valid_budget(value):
    return type(value) in (int, float) and 0 <= value <= 99999.99 and math.isfinite(value)


def parse_query(query, previous=None, dify=None):
    state = dict(previous or {})
    q = query.strip().lower()
    number = re.search(
        r"(?:(?:预算|价格)\s*(?:(?:改成|改为|调整到)\s*)?)?"
        rf"(?P<operator>{BUDGET_PREFIX})\s*[¥￥]?\s*(?P<prefix>{PRICE_PATTERN})(?![\d.])"
        rf"|(?:预算|价格)\s*(?:(?:改成|改为|调整到)\s*)?[¥￥]?\s*(?P<budget>{PRICE_PATTERN})(?![\d.])"
        rf"|(?<![\d.])[¥￥]?\s*(?P<suffix>{PRICE_PATTERN})\s*元?\s*(?:以内|以下)", q)
    budget_cleared = any(phrase in q for phrase in BUDGET_CLEAR)
    if budget_cleared:
        state.pop("max_price", None)
        state.pop("price_exclusive", None)
    elif number:
        state["max_price"] = float(number.group("prefix") or number.group("budget") or number.group("suffix"))
        state["price_exclusive"] = number.group("operator") in STRICT_BUDGET_WORDS
    elif "更便宜" in q and previous and previous.get("last_price"):
        state["max_price"] = previous["last_price"]
        state["price_exclusive"] = True
    categories = ("裙装", "裤装", "外套", "上衣")  # Prefer the final garment type in 衬衫连衣裙.
    for category in categories:
        words = CATEGORIES[category]
        if any(word in q for word in words):
            previous_category = state.get("category")
            if previous_category and previous_category != category:
                for key in ("color", "color_group", "size", "terms", "sun_protection_preferred"):
                    state.pop(key, None)
            state["category"] = category
            break
    if "浅色" in q or "颜色浅" in q:
        state["color_group"] = "浅色"
        state.pop("color", None)
    if "深色" in q or "颜色深" in q:
        state["color_group"] = "深色"
        state.pop("color", None)
    for color in COLORS:
        if color + "色" in q or (color in ("黑", "白", "蓝") and color + "的" in q):
            state["color"] = color
            state.pop("color_group", None)
            break
    if "颜色不限" in q:
        state.pop("color", None)
        state.pop("color_group", None)
    size = re.search(rf"(?<![a-z0-9])({SIZE_PATTERN})(?:码|号|\b)", q, re.IGNORECASE)
    if size:
        state["size"] = size.group(1).upper()
    if "尺码不限" in q:
        state.pop("size", None)
    terms = list(state.get("terms", []))
    for term in (*STYLES, "折起来"):
        canonical_term = TERM_ALIASES.get(term, term)
        if term in q and canonical_term not in terms:
            terms.append(canonical_term)
    sun_protection_optional = SUN_PROTECTION_OPTIONAL.search(q)
    sun_protection_requested = re.search(SUN_PROTECTION_REQUEST, q)
    if sun_protection_optional:
        terms = [term for term in terms if term != "防晒"]
        state.pop("sun_protection_preferred", None)
    elif sun_protection_requested:
        if "防晒" not in terms:
            terms.append("防晒")
        state.pop("sun_protection_preferred", None)
    elif SUN_EXPOSURE_SCENE.search(q):
        if "防晒" not in terms:
            terms.append("防晒")
        state["sun_protection_preferred"] = True
    if "风格不限" in q or "清除偏好" in q:
        terms = []
        state.pop("sun_protection_preferred", None)
    state["terms"] = terms
    # The model supplements the rule parser. Do not overwrite an explicit or saved cap.
    if isinstance(dify, dict):
        model_budget = dify.get("max_price")
        strict = any(word in q for word in STRICT_BUDGET_WORDS)
        inclusive = any(word in q for word in INCLUSIVE_BUDGET_WORDS)
        if (not budget_cleared and "max_price" not in state and valid_budget(model_budget)
                and (strict or inclusive or "预算" in q or "价格" in q)):
            state["max_price"] = model_budget
            state["price_exclusive"] = strict or (not inclusive and dify.get("price_operator") == "<")
        allowed = {"category": CATEGORIES, "color": COLORS, "color_group": ("浅色", "深色")}
        for key, values in allowed.items():
            if key in ("color", "color_group") and ("颜色不限" in q or "color" in state or "color_group" in state):
                continue
            value = dify.get(key)
            if isinstance(value, str) and value in values and key not in state:
                state[key] = value
        size = dify.get("size")
        if "尺码不限" not in q and "size" not in state and isinstance(size, str) and re.fullmatch(SIZE_PATTERN, size):
            state["size"] = size
        if "风格不限" not in q and "清除偏好" not in q and isinstance(dify.get("terms"), list):
            for term in dify["terms"]:
                if term in STYLES and not (term == "防晒" and sun_protection_optional):
                    canonical_term = TERM_ALIASES.get(term, term)
                    if canonical_term not in state["terms"]:
                        state["terms"].append(canonical_term)
    return state


def search(products, state, limit=3, *, require_sun_evidence=True):
    eligible = []
    budget = state.get("max_price")
    color_group = COLOR_GROUPS.get(state.get("color_group"))
    for p in products:
        if p["room_id"] != ROOM_ID or not p["on_sale"] or p["stock"] <= 0:
            continue
        price = effective_price(p)
        if budget is not None and (price > budget or (state.get("price_exclusive") and price == budget)):
            continue
        if state.get("category") and p["category"] != state["category"]:
            continue
        if state.get("color") and not any(state["color"] in c for c in p["colors"]):
            continue
        if color_group and not any(c in color_group for c in p["colors"]):
            continue
        if state.get("size") and state["size"] not in p["sizes"]:
            continue
        eligible.append(p)
    return rank_products(eligible, state, limit, require_sun_evidence=require_sun_evidence)


def sun_protection_evidence(product):
    detail_source = product.get("detail_source_url") or product.get("source_url")
    if detail_source:
        for sentence in re.split(r"(?<=[。！？；])", product["description"]):
            if SUN_PROTECTION_CLAIM.search(sentence):
                return sentence.strip(), detail_source
    source = product.get("source_url")
    if source and SUN_PROTECTION_CLAIM.search(product["name"]):
        return product["name"], source
    return None


def rank_products(products, state, limit=3, *, require_sun_evidence=True):
    terms = state.get("terms", [])
    scores = []
    for p in products:
        if require_sun_evidence and requires_sun_protection(state) and not sun_protection_evidence(p):
            continue
        hay = " ".join([p["name"], p["description"], *p["tags"]])
        score = sum(2 if t in p["tags"] else 1 if t in hay else 0 for t in terms)
        scores.append((score, p))
    scores.sort(key=lambda item: (-item[0], effective_price(item[1]), item[1]["id"]))
    return [p for _, p in scores[:limit]]


def requires_sun_protection(state):
    return "防晒" in state.get("terms", []) and not state.get("sun_protection_preferred")


def recommend(products, query, previous=None, dify=None, rerank=None, *, eligible_query=None):
    state = parse_query(query, previous, dify)
    sun_preferred = state.get("sun_protection_preferred", False)
    limit = None if rerank or sun_preferred else 3
    if eligible_query:
        matches = rank_products(eligible_query(state), state, limit, require_sun_evidence=rerank is None)
    else:
        matches = search(products, state, limit, require_sun_evidence=rerank is None)
    diagnostics = {}
    if rerank:
        matches, trace = rerank(state, matches)
        diagnostics["rag"] = trace
        if requires_sun_protection(state):
            sources = trace.get("source_evidence", {})
            matches = [p for p in matches if sun_protection_evidence(p)
                       or "防晒" in sources.get(p["id"], {}).get("supported_terms", [])]
        if not sun_preferred:
            matches = matches[:3]
    if matches:
        cards = [card(p, state) for p in matches]
        rag = diagnostics.get("rag", {})
        for item in cards:
            source = rag.get("source_evidence", {}).get(item["id"])
            if source:
                apply_transcript_evidence(item, rag["evidence"][item["id"]], source)
                continue
            synthetic_quote = rag.get("synthetic_evidence", {}).get(item["id"])
            if synthetic_quote:
                item["reason"] = f"模拟补充规格（仅测试）：{synthetic_quote}"
                item["reason_is_demo"] = True
                item.pop("reason_source_url", None)
                continue
            if item.get("reason_source_url") or item["missing_evidence"]:
                continue
            quote = rag.get("evidence", {}).get(item["id"])
            if quote:
                item["reason"] = f"资料依据：{quote}"
                item["reason_source_url"] = item["detail_source_url"] if item.get("detail_source_url") else item["source_url"]
        sun_fallback = False
        if sun_preferred:
            relevant = [item for item in cards if set(item["missing_evidence"]) <= {"防晒"}]
            sun_fallback = bool(relevant) and all("防晒" in item["missing_evidence"] for item in relevant)
            cards = sorted(relevant or cards, key=lambda item: "防晒" in item["missing_evidence"])[:3]
        state["last_price"] = cards[0]["effective_price"]
        state["last_ids"] = [item["id"] for item in cards]
        verified_count = sum(item["match_status"] == "verified_match" for item in cards)
        state["last_verified_ids"] = [item["id"] for item in cards if item["match_status"] == "verified_match"]
        candidate_count = len(cards) - verified_count
        if sun_fallback:
            reply = f"没有核实到符合其余条件的防晒款。以下 {candidate_count} 件符合其余条件，防晒能力待确认。"
        elif candidate_count:
            reply = f"按已识别条件，{verified_count} 件已核实，{candidate_count} 件待确认。"
        else:
            reply = f"找到 {verified_count} 件符合已识别条件的商品。"
        reply += "预算优先按本场模拟价筛选，其余按历史参考价。库存与在售状态采用演示设置。"
        if any(item["match_uses_demo_specs"] for item in cards):
            reply += "部分商品按演示颜色或尺码匹配。"
        return {"reply": reply, "products": cards, "verified_count": verified_count,
                "candidate_count": candidate_count, "state": state, "no_result": False, **diagnostics}
    state["last_ids"] = []
    state["last_verified_ids"] = []
    reply = "当前直播间没有同时满足这些条件的在售商品。可以放宽预算、颜色或尺码后再试。"
    if requires_sun_protection(state):
        reply = "当前直播间没有找到符合这些条件、且商品资料注明防晒的在售商品。可以调整预算或规格后再试。"
    return {"reply": reply, "products": [], "verified_count": 0, "candidate_count": 0,
            "state": state, "no_result": True, **diagnostics}


def apply_transcript_evidence(item, quote, source):
    supported = {"折叠收纳" if term == "折叠" else term for term in source["supported_terms"]}
    missing = [label for label in item["missing_evidence"] if label not in supported]
    reason = f"主播讲解{'（演示）' if source['is_demo'] else ''}：{quote}"
    if missing:
        reason += " 待核实：" + "、".join(missing) + "。"
    item.update(reason=reason, reason_source_type=source["type"], reason_source_label=source["label"],
                reason_evidence_id=source["evidence_id"], reason_is_demo=source["is_demo"],
                missing_evidence=missing, match_status="unverified_candidate" if missing else "verified_match")
    if source["source_url"]:
        item["reason_source_url"] = source["source_url"]
    else:
        item.pop("reason_source_url", None)


def card(p, state):
    terms = state.get("terms", [])
    known = []
    missing = []
    evidence = []
    for term in terms:
        label = "折叠收纳" if term == "折叠" else term
        if term == "防晒":
            claim = sun_protection_evidence(p)
        elif term == "折叠":
            claim = folding_evidence(p)
        else:
            claim = None
            if term in p["tags"] or term in p["description"]:
                known.append(label)
                continue
        if claim:
            known.append(label)
            evidence.append(claim)
        else:
            missing.append(label)

    simulated = p.get("simulated_fields", [])
    demo_match = (("colors" in simulated and bool(state.get("color") or state.get("color_group")))
                  or ("sizes" in simulated and bool(state.get("size"))))
    item = {**p, **price_fields(p), "match_status": "unverified_candidate" if missing else "verified_match",
            "missing_evidence": missing, "match_uses_demo_specs": demo_match}
    if evidence:
        quote, source_url = evidence[0]
        item.update(reason=f"商品资料：{quote}", reason_source_url=source_url)
    elif known:
        item["reason"] = "资料匹配：" + "、".join(known[:3]) + "。"
    else:
        item["reason"] = "符合预算、品类等已识别的筛选条件。" if missing else "符合已识别的筛选条件。"
    if missing:
        item["reason"] += " 补充候选，待核实：" + "、".join(missing) + "。"
    return item


def folding_evidence(product):
    source_url = product.get("detail_source_url") or product.get("source_url")
    if source_url:
        for sentence in re.split(r"(?<=[。！？；])", product["description"]):
            if re.search(r"(?<![不无])可(?:以)?折叠", sentence):
                return sentence.strip(), source_url
    return None


def compare(products, ids):
    index = {p["id"]: p for p in products}
    picks = [{**index[i], **price_fields(index[i])} for i in ids
             if i in index and index[i]["on_sale"] and index[i]["stock"] > 0]
    return {"products": picks, "reply": "对比当前直播间商品的价格、材质、颜色和尺码。主观穿着效果请以实物为准。"}
