"""Small reproducible offline constraint audit, not a user study."""
from livefind.catalog_db import CatalogDB
from livefind.search import recommend

CASES = [
    ("150元以内适合梨形身材的裤子", "裤装", 150),
    ("200元以内适合上班穿的外套", "外套", 200),
    ("120元以内的裙子", "裙装", 120),
    ("20元以内的外套", "外套", 20),
]


def main():
    catalog = CatalogDB().list_products()
    total = valid = 0
    for query, category, budget in CASES:
        result = recommend(catalog, query)
        for p in result["products"]:
            total += 1
            valid += p["category"] == category and p["effective_price"] <= budget and p["stock"] > 0 and p["on_sale"]
        print(f"{query}: {len(result['products'])} results")
    print(f"Constraint compliance: {valid}/{total} ({valid / total if total else 0:.0%})")
    print("This audit does not measure relevance, user speed, or conversion.")


if __name__ == "__main__":
    main()
