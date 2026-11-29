"""Historical reference and simulated live prices, both in yuan."""
from decimal import Decimal, ROUND_HALF_UP


def effective_price(product):
    demo = product.get("demo_live_price")
    return product["price"] if demo is None else demo


def price_fields(product):
    demo = product.get("demo_live_price")
    if demo is None:
        return {"effective_price": product["price"], "effective_price_type": "historical_reference"}

    reference = Decimal(str(product["price"]))
    difference = reference - Decimal(str(demo))
    percent = (difference * 100 / reference).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP) if reference else None
    return {
        "effective_price": demo,
        "effective_price_type": "demo_live",
        "price_comparison": {
            "baseline_price": product["price"],
            "baseline_type": "historical_reference",
            "savings_amount": float(difference),
            "savings_percent": float(percent) if percent is not None else None,
            "is_demo": True,
        },
    }


def price_reply(product):
    name = f"{product['number']} 号{product['name']}"
    fields = price_fields(product)
    comparison = fields.get("price_comparison")
    if comparison is None:
        return f"{name}的历史参考价是 {product['price']:g} 元。当前直播价无法核验。"
    demo = fields["effective_price"]
    amount = comparison["savings_amount"]
    percent = comparison["savings_percent"]
    reply = f"{name}本场模拟价 {demo:g} 元，已收录的历史参考价 {product['price']:g} 元。"
    if not amount:
        return reply + "两者价格相同。"
    detail = f"比这条历史参考价{'低' if amount > 0 else '高'} {abs(amount):g} 元"
    if percent is not None:
        detail += f"，约 {abs(percent):g}%"
    return reply + detail + "。"
