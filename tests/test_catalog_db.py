import io
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from livefind import server
from livefind.catalog import load_catalog
from livefind.catalog_db import CatalogDB
from livefind.dify import Extraction


def call_api(path, payload=None):
    handler = server.Handler.__new__(server.Handler)
    handler.path = path
    replies = []
    handler.send_json = lambda body, status=200: replies.append((body, status))
    if payload is None:
        handler.do_GET()
    else:
        request = json.dumps(payload).encode()
        handler.headers = {"Content-Length": str(len(request))}
        handler.rfile = io.BytesIO(request)
        handler.do_POST()
    return replies[0]


class DatabaseCatalogTests(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.catalog = CatalogDB(Path(self.directory.name) / "catalog.sqlite3")

    def test_sql_combines_room_price_color_size_and_stock_filters(self):
        seed = load_catalog()
        variant = next(p for p in seed if p["id"] == "easysafe-yp20b177")
        other_room = {**variant, "id": "other-room-skirt", "room_id": "other-room"}
        self.catalog.replace([*seed, other_room])
        self.assertEqual(self.catalog.list_products(), seed)

        constraints = {"category": "裙装", "size": "4XL", "color": "灰", "max_price": 53.5}
        self.assertEqual(self.catalog.eligible_products(constraints), [variant])
        self.assertEqual(self.catalog.eligible_products({**constraints, "price_exclusive": True}), [])
        self.assertEqual(self.catalog.eligible_products({**constraints, "color": "白"}), [])
        self.assertNotIn("vvc-fitted-uv", [p["id"] for p in self.catalog.eligible_products({})])

    def test_failed_snapshot_import_preserves_live_data(self):
        seed = self.catalog.list_products()
        with self.assertRaises(sqlite3.IntegrityError):
            self.catalog.replace([seed[0], seed[0]])
        self.assertEqual(self.catalog.list_products(), seed)

    def test_search_tool_returns_catalog_evidence_without_a_chat_session(self):
        with patch.object(server, "CATALOG", self.catalog), \
                patch.object(server, "SESSIONS", {}) as sessions, patch.dict("os.environ", {}, clear=True):
            response, status = call_api("/api/tools/search-products", {
                "query": "200 元以内、能折起来塞进包的外套",
            })
            self.assertEqual(status, 200)
            result = response["search_result"]
            products = result["products"]
            self.assertTrue(all(p["category"] == "外套" and p["price"] <= 200 for p in products))
            self.assertEqual(products[0]["id"], "uniqlo-485671")
            self.assertIn("可折叠收纳", products[0]["reason"])
            self.assertEqual(products[0]["reason_source_url"], products[0]["detail_source_url"])
            self.assertEqual((result["verified_count"], result["candidate_count"]), (1, 2))
            self.assertIn("1 件已核实，2 件待确认", result["reply"])
            self.assertEqual(products[0]["match_status"], "verified_match")
            self.assertEqual(products[0]["missing_evidence"], [])
            self.assertEqual(len(products[1:]), 2)
            for candidate in products[1:]:
                self.assertEqual(candidate["match_status"], "unverified_candidate")
                self.assertEqual(candidate["missing_evidence"], ["折叠收纳"])
            self.assertEqual(sessions, {})

    def test_search_tool_rejects_invalid_query(self):
        for payload in ({}, {"query": " "}, {"query": 123}, {"query": "外" * 501}, []):
            with self.subTest(payload=payload):
                _, status = call_api("/api/tools/search-products", payload)
                self.assertEqual(status, 400)

    def test_chat_switches_category_without_inheriting_old_product_filters(self):
        with patch.object(server, "CATALOG", self.catalog), patch.object(server, "SESSIONS", {}), \
                patch.dict("os.environ", {}, clear=True):
            for query in ("200 元以内有货的防晒外套", "53.50 元以内的深灰色 4XL 半身裙"):
                with self.subTest(previous_query=query):
                    first, _ = call_api("/api/chat", {"query": query})
                    answer, status = call_api("/api/chat", {
                        "query": "我要运动的上衣，200元以内",
                        "session_id": first["session_id"],
                    })
                    self.assertEqual(status, 200)
                    self.assertEqual(answer["state"]["category"], "上衣")
                    self.assertEqual(answer["state"]["max_price"], 200)
                    self.assertEqual(answer["state"]["terms"], ["运动"])
                    self.assertTrue({"color", "color_group", "size"}.isdisjoint(answer["state"]))
                    self.assertEqual(answer["state"]["last_verified_ids"], ["anta-run", "anta-land-t"])

    def test_search_tool_applies_strict_and_inclusive_budget_at_sqlite_boundary(self):
        coat = next(p for p in load_catalog() if p["id"] == "uniqlo-485671")
        self.catalog.replace([{**coat, "price": 210, "demo_live_price": 200},
                              {**coat, "id": "coat-below", "number": 60, "price": 199.99, "demo_live_price": None}])
        with patch.object(server, "CATALOG", self.catalog), patch.dict("os.environ", {}, clear=True):
            for query, expected in (("找一件不到 200 元的外套", ["coat-below"]),
                                    ("找一件 200 元以内的外套", ["coat-below", coat["id"]])):
                with self.subTest(query=query):
                    result, status = call_api("/api/tools/search-products", {"query": query})
                    self.assertEqual(status, 200)
                    self.assertEqual([p["id"] for p in result["search_result"]["products"]], expected)

    def test_chat_returns_sports_tops_when_sun_is_a_scene_and_rag_has_no_sun_evidence(self):
        def workflow(query, state, eligible, sid):
            # Even a RAG-promoted shirt must fit the other preferences to be a fallback.
            ranked = sorted(eligible, key=lambda p: p["id"] != "easysafe-yp16c078")
            return ranked, {"status": "ok", "evidence": {}}

        with patch.object(server, "CATALOG", self.catalog), patch.object(server, "SESSIONS", {}), \
                patch.object(server, "extract", return_value=Extraction("ok", conditions={"terms": ["防晒"]})), \
                patch.object(server, "run_workflow", side_effect=workflow), \
                patch.dict("os.environ", {"DIFY_RAG_API_KEY": "local-test"}, clear=True):
            result, status = call_api("/api/chat", {"query": "要运动的上衣，200元以内，大太阳穿，女生"})
        self.assertEqual(status, 200)
        self.assertFalse(result["no_result"])
        self.assertEqual([p["number"] for p in result["products"]], [12, 13])
        self.assertEqual((result["verified_count"], result["candidate_count"]), (0, 2))
        self.assertTrue(all(p["missing_evidence"] == ["防晒"] for p in result["products"]))
        self.assertIn("防晒能力待确认", result["reply"])

    def test_live_price_budget_and_followup_use_same_product(self):
        with patch.object(server, "CATALOG", self.catalog), patch.object(server, "SESSIONS", {}), \
                patch.dict("os.environ", {}, clear=True):
            query = "120 元以内、能折起来塞进包的外套"
            tool, status = call_api("/api/tools/search-products", {"query": query})
            self.assertEqual(status, 200)
            item = tool["search_result"]["products"][0]
            self.assertEqual((item["id"], item["price"], item["effective_price"]), ("uniqlo-485671", 137, 119))
            self.assertEqual(item["price_comparison"], {"baseline_price": 137, "baseline_type": "historical_reference",
                             "savings_amount": 18, "savings_percent": 13.1, "is_demo": True})
            chat, _ = call_api("/api/chat", {"query": query})
            followup, status = call_api("/api/chat", {"query": "这件比平时便宜多少？",
                                                     "session_id": chat["session_id"]})
            self.assertEqual(status, 200)
            self.assertEqual([p["id"] for p in followup["products"]], [item["id"]])
            self.assertIn("历史参考价低 18 元，约 13.1%", followup["reply"])

    def test_demo_price_migration_backfills_unmodified_catalog_prices(self):
        self.catalog.initialize()
        conn = sqlite3.connect(self.catalog.path)
        self.addCleanup(conn.close)
        with conn:
            conn.execute("ALTER TABLE products DROP COLUMN demo_live_price_cents")
            conn.execute("DELETE FROM catalog_metadata WHERE key = 'catalog_demo_live_prices'")
            conn.execute("UPDATE products SET price_cents = 15500 WHERE id = 'uniqlo-473791'")
        products = {p["id"]: p for p in CatalogDB(self.catalog.path).list_products()}
        self.assertEqual((products["uniqlo-485671"]["price"], products["uniqlo-485671"]["demo_live_price"]), (137, 119))
        self.assertEqual(products["uniqlo-473791"]["price"], 155)
        self.assertNotIn("demo_live_price", products["uniqlo-473791"])

    def test_existing_sku_seed_backfills_skirt_and_preserves_managed_stock(self):
        skirt_id = "easysafe-yp20b177"
        self.catalog.initialize()
        conn = sqlite3.connect(self.catalog.path)
        self.addCleanup(conn.close)
        with conn:
            conn.execute("DELETE FROM sku_inventory WHERE product_id = ?", (skirt_id,))
            conn.execute("UPDATE catalog_metadata SET value = '1' WHERE key = 'sku_demo_seeded'")
        with patch.object(server, "CATALOG", CatalogDB(self.catalog.path)):
            sku = {"product_id": skirt_id, "color": "深灰", "size": "4XL"}
            self.assertEqual(call_api("/api/tools/check-stock", sku),
                             ({"stock_status": "in_stock", "is_demo": True}, 200))
            self.assertEqual(call_api("/api/tools/check-stock", {**sku, "size": "XL"}),
                             ({"stock_status": "unknown", "is_demo": False}, 200))
        with conn:
            conn.execute("UPDATE sku_inventory SET stock = 0, is_demo = 0 WHERE product_id = ?", (skirt_id,))
            conn.execute("UPDATE catalog_metadata SET value = '1' WHERE key = 'sku_demo_seeded'")
        reopened = CatalogDB(self.catalog.path)
        self.assertEqual(reopened.check_stock(skirt_id, "深灰", "4XL"),
                         {"stock_status": "out_of_stock", "is_demo": False})

    def test_catalog_audit_updates_old_metadata_without_overwriting_custom_values(self):
        self.catalog.initialize()
        conn = sqlite3.connect(self.catalog.path)
        self.addCleanup(conn.close)
        with conn:
            conn.execute("DELETE FROM catalog_metadata WHERE key = 'catalog_audit_20261129'")
            conn.execute("UPDATE products SET material = NULL, extra_json = '{}' WHERE id = 'uniqlo-461327'")
            conn.execute("UPDATE products SET material = '商家核实材质' WHERE id = 'uniqlo-458117'")
            conn.execute("UPDATE catalog_metadata SET value = '2' WHERE key = 'sku_demo_seeded'")
            conn.execute("DELETE FROM sku_inventory WHERE product_id = 'uniqlo-455688'")
        reopened = CatalogDB(self.catalog.path)
        products = {p["id"]: p for p in reopened.list_products()}
        self.assertIn("棉 98%", products["uniqlo-461327"]["material"])
        self.assertIn("E461327", products["uniqlo-461327"]["detail_source_url"])
        self.assertEqual(products["uniqlo-458117"]["material"], "商家核实材质")
        self.assertEqual(reopened.check_stock("uniqlo-455688", "黑", "M"),
                         {"stock_status": "in_stock", "is_demo": True})
        self.assertEqual(reopened.check_stock("uniqlo-455688", "黑", "L"),
                         {"stock_status": "unknown", "is_demo": False})

    def test_live_api_and_rag_candidates_share_database_state(self):
        target = "uniqlo-485671"
        candidates = []

        def workflow(query, state, eligible, sid):
            candidates.extend(product["id"] for product in eligible)
            return eligible, {"status": "test_fallback"}

        seed = self.catalog.list_products()
        self.catalog.replace([{**p, "stock": 0} if p["id"] == target else p for p in seed])
        with patch.object(server, "CATALOG", self.catalog), patch.object(server, "SESSIONS", {}), \
                patch.object(server, "extract", return_value=Extraction("not_configured")), \
                patch.object(server, "run_workflow", side_effect=workflow), \
                patch.dict("os.environ", {"DIFY_RAG_API_KEY": "local-test"}):
            listing, status = call_api("/api/products")
            self.assertEqual(status, 200)
            self.assertEqual(next(p for p in listing["products"] if p["id"] == target)["stock"], 0)
            result, status = call_api("/api/chat", {"query": "200元以内的防晒外套"})
            self.assertEqual(status, 200)
            self.assertTrue(candidates)
            self.assertNotIn(target, candidates)
            self.assertNotIn(target, [p["id"] for p in result["products"]])
            comparison, status = call_api("/api/compare", {"ids": [target, "camel-a33ba6b049"]})
            self.assertEqual(status, 200)
            self.assertEqual([p["id"] for p in comparison["products"]], ["camel-a33ba6b049"])

    def test_demo_profiles_cover_the_catalog_and_preserve_sku_stock_totals(self):
        products = {p["id"]: p for p in self.catalog.list_products()}
        conn = sqlite3.connect(self.catalog.path)
        self.addCleanup(conn.close)
        stock = {}
        for pid, color, size, amount, demo in conn.execute("SELECT * FROM sku_inventory"):
            self.assertIn(color, products[pid]["colors"])
            self.assertIn(size, products[pid]["sizes"])
            self.assertEqual(demo, 1)
            stock[pid] = stock.get(pid, 0) + amount
        self.assertEqual(stock, {pid: p["stock"] for pid, p in products.items()})
        self.assertTrue(all(p["material"] and p["colors"] and p["sizes"] for p in products.values()))

    def test_demo_backfill_labels_only_fields_it_adds(self):
        self.catalog.initialize()
        pid = "jiazhuli-blazer"
        conn = sqlite3.connect(self.catalog.path)
        self.addCleanup(conn.close)
        with conn:
            extra = json.loads(conn.execute("SELECT extra_json FROM products WHERE id = ?", (pid,)).fetchone()[0])
            extra.pop("simulated_fields")
            conn.execute("UPDATE products SET material = '商家确认的面料', extra_json = ? WHERE id = ?",
                         (json.dumps(extra, ensure_ascii=False), pid))
            conn.execute("DELETE FROM product_options WHERE product_id = ? AND kind = 'sizes'", (pid,))
            conn.execute("DELETE FROM catalog_metadata WHERE key = 'catalog_demo_specs'")
        result = CatalogDB(self.catalog.path).list_products(ids=[pid])[0]
        self.assertEqual(result["material"], "商家确认的面料")
        self.assertEqual(result["simulated_fields"], ["sizes"])
        self.assertIn("M", result["sizes"])
