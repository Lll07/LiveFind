"""Export sourced catalog text for Dify Classic Knowledge."""
import argparse
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from livefind.catalog_db import CatalogDB
from livefind.rag_sources import load_anchor_evidence

SEPARATOR = "===LIVEFIND_PRODUCT==="
SYNTHETIC_EVIDENCE = Path(__file__).resolve().parent / "data" / "rag_synthetic_evidence.json"


def product_document(product, synthetic_evidence=None):
    simulated = product.get("simulated_fields", [])
    fields = {
        "product_id": product["id"],
        "room_id": product["room_id"],
        "商品": product["name"],
        "品类": product["category"],
        "标签": "、".join(product["tags"]),
        "商品描述": product["description"],
        "材质": product.get("material") if "material" not in simulated else None,
        "已收录颜色": "、".join(product["colors"]) if "colors" not in simulated else None,
        "已收录尺码": "、".join(product["sizes"]) if "sizes" not in simulated else None,
        "商品资料来源": product.get("source_url"),
        "品牌规格来源": product.get("detail_source_url"),
        "模拟补充规格（仅测试）": synthetic_evidence,
    }
    return "\n".join(f"{key}: {value}" for key, value in fields.items() if value)


def anchor_document(product, record):
    return "\n".join((
        f"product_id: {product['id']}", f"room_id: {product['room_id']}", f"商品: {product['name']}",
        f"evidence_id: {record['evidence_id']}", f"证据来源: {record['source_label']}",
        f"是否演示: {'是' if record['is_demo'] else '否'}",
        "讲解原文 JSON: " + json.dumps(record["text"], ensure_ascii=False),
    ))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help=".zip for one file per item, or .txt for a combined file")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--include-synthetic", action="store_true", help="Add labeled simulated facts for a test knowledge base")
    mode.add_argument("--anchor-only", action="store_true", help="Export independent host evidence into a separate knowledge base")
    args = parser.parse_args()
    products = {p["id"]: p for p in CatalogDB().list_products()}
    if args.anchor_only:
        records = load_anchor_evidence()
        missing = {record["product_id"] for record in records.values()} - products.keys()
        if missing:
            parser.error(f"unknown product IDs in anchor evidence: {', '.join(sorted(missing))}")
        documents = [(eid, anchor_document(products[record["product_id"]], record))
                     for eid, record in records.items()]
    else:
        synthetic = json.loads(SYNTHETIC_EVIDENCE.read_text(encoding="utf-8")) if args.include_synthetic else {}
        documents = [(p["id"], product_document(p, synthetic.get(p["id"])))
                     for p in products.values() if p.get("source_url")]
    if args.output.suffix == ".zip":
        with ZipFile(args.output, "w", compression=ZIP_DEFLATED) as archive:
            for document_id, document in documents:
                archive.writestr(f"{document_id}.txt", document + "\n")
    elif args.output.suffix == ".txt":
        args.output.write_text(f"\n{SEPARATOR}\n".join(document for _, document in documents) + "\n", encoding="utf-8")
    else:
        parser.error("output extension must be .zip or .txt")
    print(f"Exported {len(documents)} documents to {args.output}")


if __name__ == "__main__":
    main()
