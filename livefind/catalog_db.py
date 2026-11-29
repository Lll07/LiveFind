"""SQLite source for room catalog, availability, and hard search constraints."""
import argparse
from contextlib import closing
from decimal import InvalidOperation, ROUND_CEILING, ROUND_FLOOR, Decimal
import json
import os
from pathlib import Path
import sqlite3
from threading import Lock

from .catalog import ROOT, load_catalog
from .search import COLOR_GROUPS, ROOM_ID

DEFAULT_DB_PATH = ROOT / "data" / "livefind.sqlite3"
DEFAULT_SKUS_PATH = ROOT / "data" / "sku_inventory.json"
SKU_SEED_VERSION = 4
PRIOR_DEMO_SKUS = {
    ("uniqlo-485671", "白", "M"): 1,
    ("easysafe-yp20b177", "深灰", "4XL"): 2,
    ("uniqlo-485671", "绿", "M"): 3,
    ("uniqlo-474404", "白", "S"): 3,
    ("uniqlo-455688", "黑", "M"): 3,
    ("uniqlo-458117", "黑", "S"): 3,
    ("uniqlo-457823", "黑", "XL"): 3,
}
# Match the previous material and evidence URL together before updating a deployed snapshot.
AUDITED_PRIOR_MATERIALS = {
    "uniqlo-436176": (None, None),
    "uniqlo-485671": ("聚酯类纤维，品牌目录资料", "https://www.uniqlo.com/customize/tairyo/assets/catalog-2026-spring-summer.pdf"),
    "uniqlo-483576": ("棉", None),
    "uniqlo-474408": ("SUPIMA 棉", None),
    "uniqlo-479000": (None, None),
    "uniqlo-461327": (None, None),
    "uniqlo-455688": ("棉混纺", None),
    "uniqlo-459246": (None, None),
    "uniqlo-458117": (None, None),
    "uniqlo-457823": (None, None),
    "uniqlo-433622": ("麻", None),
    "uniqlo-440529": (None, None),
}
BASE_FIELDS = ("id", "room_id", "number", "name", "category", "stock", "on_sale", "material", "description")
EFFECTIVE_PRICE_CENTS = "COALESCE(p.demo_live_price_cents, p.price_cents)"
SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    room_id TEXT NOT NULL,
    number INTEGER NOT NULL CHECK (number > 0),
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    stock INTEGER NOT NULL CHECK (stock >= 0),
    on_sale INTEGER NOT NULL CHECK (on_sale IN (0, 1)),
    material TEXT,
    description TEXT NOT NULL,
    price_cents INTEGER NOT NULL CHECK (price_cents >= 0),
    demo_live_price_cents INTEGER CHECK (demo_live_price_cents >= 0),
    tags_json TEXT NOT NULL,
    extra_json TEXT NOT NULL,
    UNIQUE (room_id, number)
);
CREATE INDEX IF NOT EXISTS products_eligibility ON products (room_id, on_sale, category, price_cents);
CREATE TABLE IF NOT EXISTS product_options (
    product_id TEXT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('colors', 'sizes')),
    value TEXT NOT NULL,
    position INTEGER NOT NULL,
    PRIMARY KEY (product_id, kind, value)
);
CREATE TABLE IF NOT EXISTS sku_inventory (
    product_id TEXT NOT NULL REFERENCES products(id) ON DELETE CASCADE,
    color TEXT NOT NULL,
    size TEXT NOT NULL,
    stock INTEGER NOT NULL CHECK (stock >= 0),
    is_demo INTEGER NOT NULL CHECK (is_demo IN (0, 1)),
    PRIMARY KEY (product_id, color, size)
);
CREATE TABLE IF NOT EXISTS catalog_metadata (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def _price_cents(value, product_id):
    try:
        cents = Decimal(str(value)) * 100
        if cents.is_finite() and cents == cents.to_integral_value() and cents >= 0:
            return int(cents)
    except InvalidOperation:
        pass
    raise ValueError(f"Invalid price for {product_id}: expected nonnegative yuan to two decimal places")


def _yuan(cents):
    return cents / 100 if cents % 100 else cents // 100


class CatalogDB:
    def __init__(self, path=None):
        self.path = Path(path or os.getenv("LIVEFIND_DB_PATH") or DEFAULT_DB_PATH).expanduser()
        self._initialized = False
        self._init_lock = Lock()

    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def initialize(self):
        with self._init_lock:
            if self._initialized:
                return
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with closing(self._connect()) as conn, conn:
                conn.executescript(SCHEMA)
                conn.execute("BEGIN IMMEDIATE")
                if "demo_live_price_cents" not in {column["name"] for column in conn.execute("PRAGMA table_info(products)")}:
                    conn.execute("ALTER TABLE products ADD COLUMN demo_live_price_cents INTEGER CHECK (demo_live_price_cents >= 0)")
                seeded = conn.execute("SELECT 1 FROM catalog_metadata WHERE key = 'initialized'").fetchone()
                if not seeded:
                    self._write(conn, load_catalog())
                    conn.execute("INSERT INTO catalog_metadata VALUES ('initialized', '1')")
                elif not conn.execute("SELECT 1 FROM catalog_metadata WHERE key = 'catalog_audit_20261129'").fetchone():
                    self._apply_catalog_audit(conn)
                conn.execute("INSERT OR IGNORE INTO catalog_metadata VALUES ('catalog_audit_20261129', '1')")
                if seeded and not conn.execute("SELECT 1 FROM catalog_metadata WHERE key = 'catalog_demo_specs'").fetchone():
                    self._backfill_demo_specs(conn)
                conn.execute("INSERT OR IGNORE INTO catalog_metadata VALUES ('catalog_demo_specs', '1')")
                if seeded and not conn.execute("SELECT 1 FROM catalog_metadata WHERE key = 'catalog_demo_live_prices'").fetchone():
                    self._backfill_demo_prices(conn)
                conn.execute("INSERT OR IGNORE INTO catalog_metadata VALUES ('catalog_demo_live_prices', '1')")
                sku_seed = conn.execute("SELECT value FROM catalog_metadata WHERE key = 'sku_demo_seeded'").fetchone()
                version = int(sku_seed["value"]) if sku_seed else 0
                if version < SKU_SEED_VERSION:
                    records = json.loads(DEFAULT_SKUS_PATH.read_text(encoding="utf-8"))
                    records = [row for row in records if version < PRIOR_DEMO_SKUS.get(
                        (row["product_id"], row["color"], row["size"]), SKU_SEED_VERSION)]
                    self._write_skus(conn, records, skip_missing_products=True, preserve_existing=True)
                    conn.execute(
                        "INSERT INTO catalog_metadata VALUES ('sku_demo_seeded', ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (SKU_SEED_VERSION,),
                    )
            self._initialized = True

    @staticmethod
    def _backfill_demo_prices(conn):
        for product in load_catalog():
            if product.get("demo_live_price") is None:
                continue
            pid = product["id"]
            conn.execute(
                """UPDATE products SET demo_live_price_cents = ? WHERE id = ? AND room_id = ?
                   AND price_cents = ? AND demo_live_price_cents IS NULL""",
                (_price_cents(product["demo_live_price"], pid), pid, product["room_id"], _price_cents(product["price"], pid)),
            )

    @staticmethod
    def _backfill_demo_specs(conn):
        for product in load_catalog():
            fields = product.get("simulated_fields", [])
            if not fields:
                continue
            pid = product["id"]
            row = conn.execute("SELECT material, extra_json FROM products WHERE id = ?", (pid,)).fetchone()
            if row is None:
                continue

            filled = []
            if "material" in fields and not row["material"]:
                conn.execute("UPDATE products SET material = ? WHERE id = ?", (product["material"], pid))
                filled.append("material")
            for kind in ("colors", "sizes"):
                if kind not in fields or conn.execute(
                    "SELECT 1 FROM product_options WHERE product_id = ? AND kind = ?", (pid, kind),
                ).fetchone():
                    continue
                conn.executemany("INSERT INTO product_options VALUES (?, ?, ?, ?)",
                                 ((pid, kind, value, pos) for pos, value in enumerate(product[kind])))
                filled.append(kind)
            if filled:
                extra = json.loads(row["extra_json"])
                extra["simulated_fields"] = list(dict.fromkeys(
                    [*extra.get("simulated_fields", []), *(field for field in fields if field in filled)]))
                conn.execute("UPDATE products SET extra_json = ? WHERE id = ?",
                             (json.dumps(extra, ensure_ascii=False), pid))

    @staticmethod
    def _apply_catalog_audit(conn):
        updated = {p["id"]: p for p in load_catalog()}
        for pid, prior in AUDITED_PRIOR_MATERIALS.items():
            row = conn.execute("SELECT material, extra_json FROM products WHERE id = ?", (pid,)).fetchone()
            if row is None:
                continue
            extra = json.loads(row["extra_json"])
            if (row["material"], extra.get("detail_source_url")) != prior:
                continue
            extra["detail_source_url"] = updated[pid]["detail_source_url"]
            conn.execute("UPDATE products SET material = ?, extra_json = ? WHERE id = ?",
                         (updated[pid]["material"], json.dumps(extra, ensure_ascii=False), pid))

        pid = "camel-a33ba6b049"
        colors = conn.execute("SELECT value FROM product_options WHERE product_id = ? AND kind = 'colors' ORDER BY position",
                              (pid,)).fetchall()
        if [row["value"] for row in colors] == ["绿", "灰"]:
            conn.execute("DELETE FROM product_options WHERE product_id = ? AND kind = 'colors'", (pid,))
            conn.execute("INSERT INTO product_options VALUES (?, 'colors', ?, 0)", (pid, updated[pid]["colors"][0]))

    def replace(self, products):
        """Replace the snapshot atomically. A failed import leaves it unchanged."""
        self.initialize()
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM products")
            self._write(conn, products)
            self._write_skus(conn, json.loads(DEFAULT_SKUS_PATH.read_text(encoding="utf-8")), skip_missing_products=True)

    def replace_skus(self, records):
        """Replace SKU inventory atomically, without changing product stock."""
        self.initialize()
        with closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM sku_inventory")
            self._write_skus(conn, records)

    @staticmethod
    def _write_skus(conn, records, skip_missing_products=False, *, preserve_existing=False):
        insert = "INSERT INTO sku_inventory (product_id, color, size, stock, is_demo) VALUES (?, ?, ?, ?, ?)"
        if preserve_existing:
            insert += " ON CONFLICT(product_id, color, size) DO NOTHING"
        for record in records:
            product_id = record["product_id"]
            if any(not isinstance(record[key], str) or not record[key].strip()
                   for key in ("product_id", "color", "size")):
                raise ValueError("SKU product_id, color and size must be nonempty strings")
            if type(record["stock"]) is not int or record["stock"] < 0 or type(record["is_demo"]) is not bool:
                raise ValueError("SKU stock must be a nonnegative integer and is_demo must be boolean")
            if skip_missing_products and not conn.execute("SELECT 1 FROM products WHERE id = ?", (product_id,)).fetchone():
                continue
            conn.execute(
                insert,
                (product_id, record["color"], record["size"], record["stock"], int(record["is_demo"])),
            )

    def check_stock(self, product_id, color, size):
        self.initialize()
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT stock, is_demo FROM sku_inventory WHERE product_id = ? AND color = ? AND size = ?",
                (product_id, color, size),
            ).fetchone()
        if row is None:
            return {"stock_status": "unknown", "is_demo": False}
        return {"stock_status": "in_stock" if row["stock"] > 0 else "out_of_stock",
                "is_demo": bool(row["is_demo"])}

    @staticmethod
    def _write(conn, products):
        base_keys = set(BASE_FIELDS) | {"price", "demo_live_price", "colors", "sizes", "tags"}
        for p in products:
            cents = _price_cents(p["price"], p["id"])
            demo = p.get("demo_live_price")
            demo_cents = None if demo is None else _price_cents(demo, p["id"])
            base = [p.get(key) if key == "material" else p[key] for key in BASE_FIELDS]
            extra = {key: value for key, value in p.items() if key not in base_keys}
            conn.execute(
                """INSERT INTO products (id, room_id, number, name, category, stock, on_sale, material,
                   description, price_cents, demo_live_price_cents, tags_json, extra_json)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (*base, cents, demo_cents, json.dumps(p["tags"], ensure_ascii=False), json.dumps(extra, ensure_ascii=False)),
            )
            for kind in ("colors", "sizes"):
                conn.executemany(
                    "INSERT INTO product_options (product_id, kind, value, position) VALUES (?, ?, ?, ?)",
                    ((p["id"], kind, value, pos) for pos, value in enumerate(dict.fromkeys(p[kind]))),
                )

    def _select(self, conditions, values):
        self.initialize()
        where = " AND ".join(conditions)
        with closing(self._connect()) as conn:
            conn.execute("BEGIN")
            rows = conn.execute(f"SELECT p.* FROM products p WHERE {where} ORDER BY p.number", values)
            products = {}
            for row in rows:
                product = json.loads(row["extra_json"])
                product.update({key: row[key] for key in BASE_FIELDS})
                if row["demo_live_price_cents"] is not None:
                    product["demo_live_price"] = _yuan(row["demo_live_price_cents"])
                product.update(price=_yuan(row["price_cents"]),
                               on_sale=bool(row["on_sale"]), tags=json.loads(row["tags_json"]), colors=[], sizes=[])
                products[row["id"]] = product
            options = conn.execute(
                f"""SELECT o.product_id, o.kind, o.value FROM product_options o
                    JOIN products p ON p.id = o.product_id WHERE {where} ORDER BY o.position""", values,
            )
            for option in options:
                products[option["product_id"]][option["kind"]].append(option["value"])
        return list(products.values())

    def list_products(self, room_id=ROOM_ID, ids=None):
        if ids is not None:
            if not ids:
                return []
            placeholders = ", ".join("?" for _ in ids)
            return self._select(["p.room_id = ?", f"p.id IN ({placeholders})"], [room_id, *ids])
        return self._select(["p.room_id = ?"], [room_id])

    def eligible_products(self, state, room_id=ROOM_ID):
        clauses = ["p.room_id = ?", "p.on_sale = 1", "p.stock > 0"]
        params = [room_id]
        budget = state.get("max_price")
        if budget is not None:
            cents = Decimal(str(budget)) * 100
            if state.get("price_exclusive"):
                clauses.append(f"{EFFECTIVE_PRICE_CENTS} < ?")
                params.append(int(cents.to_integral_value(rounding=ROUND_CEILING)))
            else:
                clauses.append(f"{EFFECTIVE_PRICE_CENTS} <= ?")
                params.append(int(cents.to_integral_value(rounding=ROUND_FLOOR)))
        if state.get("category"):
            clauses.append("p.category = ?")
            params.append(state["category"])
        if state.get("size"):
            clauses.append("EXISTS (SELECT 1 FROM product_options v WHERE v.product_id = p.id AND v.kind = 'sizes' AND v.value = ?)")
            params.append(state["size"])
        if state.get("color"):
            clauses.append("EXISTS (SELECT 1 FROM product_options v WHERE v.product_id = p.id AND v.kind = 'colors' AND instr(v.value, ?) > 0)")
            params.append(state["color"])
        colors = COLOR_GROUPS.get(state.get("color_group"))
        if colors:
            placeholders = ", ".join("?" for _ in colors)
            clauses.append(f"EXISTS (SELECT 1 FROM product_options v WHERE v.product_id = p.id AND v.kind = 'colors' AND v.value IN ({placeholders}))")
            params.extend(colors)
        return self._select(clauses, params)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, help="Database path. Defaults to data/livefind.sqlite3.")
    parser.add_argument("--replace-from", type=Path, metavar="JSON", help="Explicitly replace the snapshot with this JSON file.")
    parser.add_argument("--replace-skus-from", type=Path, metavar="JSON", help="Replace SKU inventory with a JSON array.")
    args = parser.parse_args()
    catalog = CatalogDB(args.db)
    if args.replace_from:
        catalog.replace(load_catalog(args.replace_from))
    if args.replace_skus_from:
        catalog.replace_skus(json.loads(args.replace_skus_from.read_text(encoding="utf-8")))
    print(f"SQLite catalog {catalog.path}: {len(catalog.list_products())} products in {ROOM_ID}")


if __name__ == "__main__":
    main()
