import re

CATEGORIES = {
    "裤装": ("裤", "牛仔", "阔腿", "西裤"),
    "外套": ("外套", "西装", "风衣", "夹克", "开衫"),
    "上衣": ("上衣", "衬衫", "t恤", "短袖", "针织"),
    "裙装": ("裙",),
}
COLORS = ("黑", "白", "米", "蓝", "灰", "粉", "绿", "咖", "棕")
STYLES = ("通勤", "上班", "夏天", "夏季", "轻薄", "显瘦", "梨形", "小个子", "高腰", "宽松", "垂感", "休闲", "防晒")


def parse_query(query, previous=None, dify=None):
    state = dict(previous or {})
    q = query.strip().lower()
    number = re.search(r"(?:预算|价格|不超过|低于|以内|以下|最多|至多|少于)\s*[¥￥]?\s*(\d{2,5})|[¥￥]?\s*(\d{2,5})\s*元?\s*(?:以内|以下|以下的|以下就行)", q)
    if number:
        state["max_price"] = int(number.group(1) or number.group(2))
    elif "不限预算" in q or "不限制预算" in q:
        state.pop("max_price", None)
    if "更便宜" in q and previous and previous.get("last_price"):
        state["max_price"] = previous["last_price"] - 1
    for category, words in CATEGORIES.items():
        if any(word in q for word in words):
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
    for size in ("XS", "S", "M", "L", "XL", "XXL"):
        if re.search(r"(?<![a-z])" + size.lower() + r"(?:码|号|\b)", q):
            state["size"] = size
            break
    if "尺码不限" in q:
        state.pop("size", None)
    terms = list(state.get("terms", []))
    for term in STYLES:
        if term in q and term not in terms:
            terms.append(term)
    if "风格不限" in q or "清除偏好" in q:
        terms = []
    state["terms"] = terms
    # Dify only supplies soft semantic labels and explicit fields. The local parser
    # retains authority over numeric constraints and product eligibility.
    if isinstance(dify, dict):
        allowed = {"category": CATEGORIES, "color": COLORS, "color_group": ("浅色", "深色"), "size": ("XS", "S", "M", "L", "XL", "XXL")}
        for key, values in allowed.items():
            value = dify.get(key)
            if value in values and key not in state:
                state[key] = value
        for term in dify.get("terms", []) if isinstance(dify.get("terms"), list) else []:
            if term in STYLES and term not in state["terms"]:
                state["terms"].append(term)
    return state


def search(products, state, limit=3):
    eligible = []
    for p in products:
        if p["room_id"] != "demo-room" or not p["on_sale"] or p["stock"] <= 0:
            continue
        if state.get("max_price") is not None and p["price"] > state["max_price"]:
            continue
        if state.get("category") and p["category"] != state["category"]:
            continue
        if state.get("color") and not any(state["color"] in c for c in p["colors"]):
            continue
        if state.get("color_group") == "浅色" and not any(c in ("白", "米", "粉", "浅蓝", "浅灰") for c in p["colors"]):
            continue
        if state.get("color_group") == "深色" and not any(c in ("黑", "深蓝", "咖", "棕", "深灰") for c in p["colors"]):
            continue
        if state.get("size") and state["size"] not in p["sizes"]:
            continue
        terms = state.get("terms", [])
        hay = " ".join([p["name"], p["description"], *p["tags"]])
        score = sum(2 if t in p["tags"] else 1 if t in hay else 0 for t in terms)
        eligible.append((score, p))
    eligible.sort(key=lambda item: (-item[0], item[1]["price"], item[1]["id"]))
    return [p for _, p in eligible[:limit]]


def recommend(products, query, previous=None, dify=None):
    state = parse_query(query, previous, dify)
    matches = search(products, state)
    if matches:
        state["last_price"] = matches[0]["price"]
        state["last_ids"] = [p["id"] for p in matches]
        return {"reply": f"在当前直播间找到 {len(matches)} 件优先匹配的商品。价格、库存和在售状态已按演示快照校验。", "products": [card(p, state) for p in matches], "state": state, "no_result": False}
    state["last_ids"] = []
    return {"reply": "当前直播间没有同时满足这些条件的在售商品。可以放宽预算、颜色或尺码后再试。", "products": [], "state": state, "no_result": True}


def card(p, state):
    reasons = [t for t in state.get("terms", []) if t in p["tags"] or t in p["description"]]
    if not reasons:
        reasons = [p["category"], p["material"]]
    return {**p, "reason": "依据商品资料匹配：" + "、".join(reasons[:3]) + "。"}


def compare(products, ids):
    index = {p["id"]: p for p in products}
    picks = [index[i] for i in ids if i in index and index[i]["on_sale"] and index[i]["stock"] > 0]
    return {"products": picks, "reply": "对比当前直播间商品的价格、材质、颜色和尺码。主观穿着效果请以实物为准。"}
