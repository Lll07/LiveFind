"""Export sourced catalog text for Dify Classic Knowledge."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from livefind.catalog_db import CatalogDB

SEPARATOR = "===LIVEFIND_PRODUCT==="


def product_document(product):
    fields = {
        "product_id": product["id"],
        "room_id": product["room_id"],
        "商品": product["name"],
        "品类": product["category"],
        "标签": "、".join(product["tags"]),
        "商品描述": product["description"],
        "材质": product.get("material"),
        "已收录颜色": "、".join(product["colors"]),
        "已收录尺码": "、".join(product["sizes"]),
        "商品资料来源": product.get("source_url"),
        "品牌规格来源": product.get("detail_source_url"),
    }
    return "\n".join(f"{key}: {value}" for key, value in fields.items() if value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help=".zip for one file per item, or .txt for a combined file")
    args = parser.parse_args()
    products = [p for p in CatalogDB().list_products() if p.get("source_url")]
    if args.output.suffix == ".zip":
        with ZipFile(args.output, "w", compression=ZIP_DEFLATED) as archive:
            for product in products:
                archive.writestr(f"{product['id']}.txt", product_document(product) + "\n")
    elif args.output.suffix == ".txt":
        args.output.write_text(f"\n{SEPARATOR}\n".join(map(product_document, products)) + "\n", encoding="utf-8")
    else:
        parser.error("output extension must be .zip or .txt")
    print(f"Exported {len(products)} products to {args.output}")


if __name__ == "__main__":
    main()
