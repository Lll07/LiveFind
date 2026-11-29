import io
import json
import runpy
import unittest
from unittest.mock import patch

from export_rag_catalog import product_document
from livefind.catalog import ROOT, load_catalog
from livefind.rag import run_workflow, verify_workflow_output
from livefind.search import recommend


QUERY = "200元以内的外套，想能叠起来塞进包里方便带走"
ID = "uniqlo-485671"
EVIDENCE = "带帽檐的连帽轻便款，可折叠收纳。"


class RagTests(unittest.TestCase):
    def setUp(self):
        self.products = load_catalog()

    @patch.dict("os.environ", {"DIFY_RAG_API_KEY": "fake-key", "DIFY_BASE_URL": "https://dify.example/v1"})
    @patch("livefind.rag.urllib.request.urlopen")
    def test_workflow_ranks_retrieved_and_eligible_item_with_verified_quote(self, open_url):
        target = next(p for p in self.products if p["id"] == ID)
        prepare = runpy.run_path(str(ROOT / "docs" / "dify-rag-code.py"))["main"]

        def respond(request, timeout):
            self.assertTrue(request.full_url.endswith("/workflows/run"))
            inputs = json.loads(request.data)["inputs"]
            eligible = json.loads(inputs["eligible_json"])
            self.assertNotIn("vvc-fitted-uv", [p["product_id"] for p in eligible])
            chunk = {"content": product_document(target)}
            prepared = prepare([chunk, {"content": "product_id: vvc-fitted-uv"}], inputs["eligible_json"])
            self.assertEqual([p["product_id"] for p in json.loads(prepared["candidates_json"])], [ID])
            return io.BytesIO(json.dumps({"data": {"status": "succeeded", "outputs": {
                "retrieved_ids_json": prepared["retrieved_ids_json"],
                "recommendations_json": json.dumps([
                    {"product_id": "vvc-fitted-uv", "evidence": "修身版型，春夏款"},
                    {"product_id": ID, "evidence": "可折叠收纳"},
                ]),
            }}}).encode())

        open_url.side_effect = respond
        baseline = recommend(self.products, QUERY)
        self.assertNotIn(ID, [p["id"] for p in baseline["products"]])
        answer = recommend(self.products, QUERY, rerank=lambda state, eligible: run_workflow(QUERY, state, eligible, "test"))
        self.assertEqual(answer["rag"]["status"], "ok")
        self.assertEqual(answer["rag"]["rejected_count"], 1)
        self.assertEqual(answer["rag"]["expanded_evidence_count"], 1)
        self.assertEqual(answer["rag"]["evidence"], {ID: EVIDENCE})
        self.assertEqual(answer["products"][0]["id"], ID)
        self.assertEqual(answer["products"][0]["reason_source_url"], target["detail_source_url"])
        self.assertTrue(all(p["price"] <= 200 and p["stock"] > 0 for p in answer["products"]))

    def test_ranking_rejects_invented_attributes_and_keeps_baseline(self):
        outputs = {"retrieved_ids_json": json.dumps([ID]), "recommendations_json": json.dumps([
            {"product_id": ID, "evidence": "经过认证可在暴雨条件下全天防水"},
        ])}
        ordered, trace = verify_workflow_output(self.products, outputs)
        self.assertEqual(trace["status"], "no_verified_evidence")
        self.assertEqual(trace["rejected_count"], 1)
        self.assertEqual(ordered, self.products)

    def test_short_quote_must_have_one_unambiguous_source_location(self):
        target = next(p for p in self.products if p["id"] == ID)
        cases = [
            (target["description"], "可塞进小包"),
            ("商品可折叠收纳。配套袋也可折叠收纳。", "可折叠收纳"),
            ("这件外套没有口袋。", "有口袋"),
            ("本款不可以折叠。", "折叠"),
            ("这件外套无内衬和口袋。", "口袋"),
            (target["description"], "。"),
        ]
        for description, quote in cases:
            with self.subTest(quote=quote):
                outputs = {"retrieved_ids_json": json.dumps([ID]), "recommendations_json": json.dumps([
                    {"product_id": ID, "evidence": quote},
                ])}
                _, trace = verify_workflow_output([{**target, "description": description}], outputs)
                self.assertEqual(trace["status"], "no_verified_evidence")
                self.assertEqual(trace["rejected_count"], 1)
                self.assertEqual(trace["expanded_evidence_count"], 0)

    def test_synthetic_quote_needs_test_allowlist_and_retrieved_product_marker(self):
        quote = "折叠后约 21 × 13 × 7 厘米"
        facts = {ID: quote}
        outputs = {"retrieved_ids_json": json.dumps([ID]), "retrieved_synthetic_ids_json": "[]",
                   "recommendations_json": json.dumps([{"product_id": ID, "evidence": quote}])}
        _, trace = verify_workflow_output(self.products, outputs, synthetic_facts=facts)
        self.assertEqual(trace["status"], "no_verified_evidence")
        outputs["retrieved_synthetic_ids_json"] = json.dumps([ID])
        _, trace = verify_workflow_output(self.products, outputs)
        self.assertEqual(trace["status"], "no_verified_evidence")
        result = recommend(self.products, "200 元以内能折起来塞进包的外套", rerank=lambda state, eligible:
                           verify_workflow_output(eligible, outputs, synthetic_facts=facts))
        first = result["products"][0]
        self.assertEqual(first["id"], ID)
        self.assertTrue(first["reason_is_demo"])
        self.assertNotIn("reason_source_url", first)
        self.assertIn(quote, first["reason"])

    @patch("livefind.rag.urllib.request.urlopen")
    def test_no_eligible_products_does_not_call_model(self, open_url):
        items, trace = run_workflow("20元以内的外套", {}, [], "test")
        self.assertEqual(items, [])
        self.assertEqual(trace["status"], "no_eligible_products")
        open_url.assert_not_called()
