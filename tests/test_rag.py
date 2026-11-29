import io
import json
import runpy
import unittest
from unittest.mock import patch

from export_rag_catalog import anchor_document, product_document
from livefind.catalog import ROOT, load_catalog
from livefind.rag import run_workflow, verify_workflow_output
from livefind.rag_sources import load_anchor_evidence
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

    @patch.dict("os.environ", {"DIFY_RAG_API_KEY": "fake-key", "DIFY_BASE_URL": "https://dify.example/v1"})
    @patch("livefind.rag.urllib.request.urlopen")
    def test_host_transcript_supplies_a_fact_missing_from_catalog(self, open_url):
        pid = "uniqlo-447411"
        source = load_anchor_evidence()["host-demo-447411-buttons"]
        product = next(p for p in self.products if p["id"] == pid)
        quote = "纽扣都可以解开"
        self.assertNotIn(quote, product["description"])
        prepare = runpy.run_path(str(ROOT / "docs" / "dify-rag-code.py"))["main"]

        def respond(request, timeout):
            inputs = json.loads(request.data)["inputs"]
            prepared = prepare([{"content": anchor_document(product, source)}], inputs["eligible_json"])
            candidate = json.loads(prepared["candidates_json"])[0]
            self.assertEqual(candidate["anchor_evidence"], [{"evidence_id": source["evidence_id"], "text": source["text"]}])
            prepared["recommendations_json"] = json.dumps([
                {"product_id": pid, "evidence_id": source["evidence_id"], "evidence": quote},
            ])
            return io.BytesIO(json.dumps({"data": {"status": "succeeded", "outputs": prepared}}).encode())

        open_url.side_effect = respond
        query = "160 元以内找外套，纽扣能从领口到下摆都解开"
        self.assertNotIn(pid, [p["id"] for p in recommend(self.products, query)["products"]])
        answer = recommend(self.products, query, rerank=lambda state, eligible: run_workflow(query, state, eligible, "test"))
        self.assertEqual(answer["rag"]["status"], "ok")
        self.assertEqual(answer["rag"]["evidence"], {pid: source["text"].split("。", 1)[0] + "。"})
        top = answer["products"][0]
        self.assertEqual(top["id"], pid)
        self.assertEqual(top["reason_evidence_id"], source["evidence_id"])
        self.assertEqual(top["reason_source_type"], "host_transcript")
        self.assertTrue(top["reason_is_demo"])
        self.assertNotIn("reason_source_url", top)
        self.assertEqual(top["price"], product["price"])
        self.assertEqual(top["stock"], product["stock"])

    def test_host_transcript_requires_a_retrieved_id_tied_to_the_same_product(self):
        sources = load_anchor_evidence()
        eid = "host-demo-447411-buttons"
        correct = sources[eid]["product_id"]
        other = "jiazhuli-blazer"
        for pid, refs, quote in (
            (correct, [], "纽扣都可以解开"),
            (other, [{"product_id": other, "evidence_id": eid}], "纽扣都可以解开"),
            (correct, [{"product_id": correct, "evidence_id": eid}], "纽扣一共有十颗"),
        ):
            with self.subTest(product_id=pid, refs=refs, quote=quote):
                outputs = {"retrieved_ids_json": json.dumps([correct, other]),
                           "retrieved_evidence_refs_json": json.dumps(refs),
                           "recommendations_json": json.dumps([
                               {"product_id": pid, "evidence_id": eid, "evidence": quote},
                           ])}
                _, trace = verify_workflow_output(self.products, outputs, anchor_sources=sources)
                self.assertEqual(trace["rejected_count"], 1)
                self.assertEqual(trace["evidence"], {})
                self.assertNotIn("source_evidence", trace)

    def test_missing_host_evidence_id_is_inferred_from_a_unique_retrieved_source(self):
        sources = load_anchor_evidence()
        eid = "host-demo-485671-packing"
        other_eid = "host-demo-jiazhuli-pockets"
        other_pid = sources[other_eid]["product_id"]
        duplicate_eid = "test-duplicate-packing"
        sources[duplicate_eid] = {**sources[eid], "evidence_id": duplicate_eid}
        quote = "我把衣服折好装进附带的收纳小袋，装好以后长边大约二十一厘米。"
        for refs, expected in (
            ([(ID, eid), (other_pid, other_eid)], eid),
            ([(other_pid, eid)], None),
            ([(ID, eid), (ID, duplicate_eid)], None),
            ([], None),
        ):
            with self.subTest(refs=refs):
                outputs = {
                    "retrieved_ids_json": json.dumps([ID, other_pid]),
                    "retrieved_evidence_refs_json": json.dumps([
                        {"product_id": pid, "evidence_id": ref} for pid, ref in refs
                    ]),
                    "recommendations_json": json.dumps([{"product_id": ID, "evidence": quote}]),
                }
                _, trace = verify_workflow_output(self.products, outputs, anchor_sources=sources)
                if expected:
                    self.assertEqual(trace["status"], "ok")
                    self.assertEqual(trace["evidence"], {ID: quote})
                    self.assertEqual(trace["source_evidence"][ID]["evidence_id"], expected)
                    self.assertTrue(trace["source_evidence"][ID]["is_demo"])
                else:
                    self.assertEqual(trace["status"], "no_verified_evidence")
                    self.assertEqual(trace["rejected_count"], 1)

    def test_verified_host_quote_takes_priority_over_a_duplicate_catalog_quote(self):
        sources = load_anchor_evidence()
        eid = "host-demo-485671-packing"
        catalog_quote = {"product_id": ID, "evidence": "可折叠收纳"}
        host_quote = {"product_id": ID, "evidence": sources[eid]["text"]}
        for recommendations in ([catalog_quote, host_quote], [host_quote, catalog_quote]):
            with self.subTest(recommendations=recommendations):
                outputs = {
                    "retrieved_ids_json": json.dumps([ID, "uniqlo-440529", "uniqlo-458117", "bbab-red-hood"]),
                    "retrieved_evidence_refs_json": json.dumps([
                        {"product_id": ID, "evidence_id": eid},
                        {"product_id": "uniqlo-440529", "evidence_id": "host-demo-uniqlo-440529-live"},
                    ]),
                    "recommendations_json": json.dumps(recommendations),
                }
                answer = recommend(self.products, "120 元以内、可折叠收纳的外套", rerank=lambda state, eligible:
                                   verify_workflow_output(eligible, outputs, anchor_sources=sources))
                matching = [p for p in answer["products"] if p["id"] == ID]
                self.assertEqual(len(matching), 1)
                self.assertEqual(matching[0]["reason_evidence_id"], eid)
                self.assertIn("二十一厘米", matching[0]["reason"])
                self.assertTrue(matching[0]["reason_is_demo"])
                self.assertEqual(answer["rag"]["expanded_evidence_count"], 0)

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
