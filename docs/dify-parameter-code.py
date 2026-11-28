import json


def main(is_success: int, max_price: float, category: str, color: str,
         color_group: str, size: str, terms: list, reason: str = "", price_operator: str = "") -> dict:
    if is_success != 1:
        detail = " ".join((reason or "Check Parameter Extractor __reason in the run trace").split())[:240]
        raise ValueError(f"Parameter Extractor failed (is_success={is_success!r}): {detail}")

    values = {}
    if price_operator and price_operator not in ("<", "<="):
        raise ValueError("price_operator must be '<' or '<='")
    # Zero with an empty operator is the extractor's omitted budget sentinel.
    if max_price is not None and (max_price > 0 or max_price == 0 and price_operator):
        values["max_price"] = max_price
        if price_operator:
            values["price_operator"] = price_operator
    for key, value in (("category", category), ("color", color), ("size", size)):
        if value:
            values[key] = value
    if color_group and not color:
        values["color_group"] = color_group
    if terms:
        values["terms"] = terms
    return {"answer": json.dumps(values, ensure_ascii=False)}
