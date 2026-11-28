"""Import H&M articles.csv metadata into a clearly simulated live room snapshot."""
import argparse
import csv
import json
from pathlib import Path


def convert(source, target, count=80):
    products = []
    with Path(source).open(encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            group = row.get("product_group_name", "")
            category = "裤装" if "Trousers" in group or "Jeans" in group else "裙装" if "Skirt" in group or "Dress" in group else "外套" if "Jacket" in group or "Blazer" in group else "上衣"
            name = row.get("prod_name", "").strip()
            if not name:
                continue
            n = len(products) + 1
            products.append({"id": f"hm-{row['article_id']}", "room_id": "demo-room", "number": n,
                "name": name, "category": category, "price": 59 + (n * 17) % 240,
                "stock": 3 + n % 20, "on_sale": True, "colors": [row.get("colour_group_name", "未知")],
                "sizes": ["S", "M", "L"], "material": "未提供", "tags": [row.get("index_group_name", "")],
                "description": row.get("detail_desc", "") or name,
                "source": "H&M articles.csv 商品元数据；价格/库存/直播间/尺码为模拟值"})
            if len(products) >= count:
                break
    Path(target).write_text(json.dumps(products, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(products)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("articles_csv")
    parser.add_argument("--output", default="data/products.hm.json")
    parser.add_argument("--count", type=int, default=80)
    args = parser.parse_args()
    print(f"Imported {convert(args.articles_csv, args.output, args.count)} products")
