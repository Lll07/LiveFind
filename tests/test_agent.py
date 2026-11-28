import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from livefind import server
from livefind.catalog_db import CatalogDB
from livefind.dify import Extraction
from test_catalog_db import call_api


class AgentTests(unittest.TestCase):
    def test_agent_keeps_the_search_counts_when_rag_has_no_evidence(self):
        with TemporaryDirectory() as directory:
            catalog = CatalogDB(Path(directory) / "agent.sqlite3")
            decision = {"action": "search_products", "product_ids": [], "done": True}
            with patch.object(server, "CATALOG", catalog), patch.object(server, "SESSIONS", {}), \
                    patch.object(server, "extract", return_value=Extraction("invalid_response")), \
                    patch.object(server, "run_workflow", side_effect=lambda query, state, eligible, sid:
                                 (eligible, {"status": "no_eligible_retrieval", "evidence": {}})), \
                    patch("livefind.agent.decide", return_value=(decision, "ok")), \
                    patch.dict("os.environ", {"DIFY_AGENT_API_KEY": "fake", "DIFY_RAG_API_KEY": "fake"}):
                result, status = call_api("/api/chat", {"query": "200 元以内、能折起来塞进包的外套"})
            self.assertEqual(status, 200)
            self.assertEqual((result["verified_count"], result["candidate_count"]), (1, 2))
            self.assertIn("1 件已核实，2 件待确认", result["reply"])
            step = result["agent"]["steps"][0]
            self.assertEqual((step["verified_count"], step["candidate_count"]), (1, 2))
            self.assertEqual(step["matches"][1]["missing_evidence"], ["折叠收纳"])

    def test_model_uses_search_observation_to_choose_a_second_tool(self):
        with TemporaryDirectory() as directory:
            catalog = CatalogDB(Path(directory) / "agent.sqlite3")
            contexts = []

            def reply(request, timeout):
                self.assertTrue(request.full_url.endswith("/workflows/run"))
                context = json.loads(json.loads(request.data)["inputs"]["context_json"])
                contexts.append(context)
                if len(contexts) == 1:
                    decision = {"action": "search_products", "product_ids": [], "done": False}
                else:
                    first_step = context["observations"][0]
                    self.assertEqual(first_step["action"], "search_products")
                    ids = [item["product_id"] for item in context["previous_results"][:2]]
                    self.assertEqual(ids, first_step["result_ids"][:2])
                    decision = {"action": "compare_products", "product_ids": ids, "done": True}
                return io.BytesIO(json.dumps({"data": {"status": "succeeded", "outputs": {
                    "decision_json": json.dumps(decision),
                }}}).encode())

            with patch.object(server, "CATALOG", catalog), patch.object(server, "SESSIONS", {}), \
                    patch.object(server, "extract", return_value=Extraction("not_configured")), \
                    patch("livefind.agent.urllib.request.urlopen", side_effect=reply), \
                    patch.dict("os.environ", {"DIFY_BASE_URL": "https://dify.example/v1", "DIFY_AGENT_API_KEY": "fake",
                                             "DIFY_RAG_API_KEY": ""}):
                result, status = call_api("/api/chat", {"query": "先帮我找150元以内的上衣，再对比前两件"})
                self.assertEqual(status, 200)
                self.assertEqual(result["agent"]["status"], "ok")
                self.assertEqual([step["action"] for step in result["agent"]["steps"]], ["search_products", "compare_products"])
                self.assertEqual([p["id"] for p in result["products"]], result["state"]["last_ids"][:2])
                self.assertTrue(all(p["category"] == "上衣" and p["price"] <= 150 for p in result["products"]))

    def test_fabricated_or_unavailable_references_cannot_be_returned(self):
        with TemporaryDirectory() as directory:
            catalog = CatalogDB(Path(directory) / "agent.sqlite3")
            cases = (("这个商品详情", "invented-id", "invalid_reference"), ("7号详情", "vvc-fitted-uv", "unavailable"))
            for query, pid, expected in cases:
                decision = {"action": "read_product", "product_ids": [pid], "done": True}
                with patch("livefind.agent.decide", return_value=(decision, "ok")):
                    answer, trace = server.run_agent(query, {}, catalog, None, "test")
                self.assertEqual(trace["status"], expected)
                self.assertEqual(answer["products"], [])

    def test_repeated_search_stops_after_one_real_search(self):
        with TemporaryDirectory() as directory:
            catalog = CatalogDB(Path(directory) / "agent.sqlite3")
            decision = {"action": "search_products", "product_ids": [], "done": False}
            search_result = {"reply": "已查询", "state": {}, "products": [], "no_result": True}
            with patch("livefind.agent.decide", return_value=(decision, "ok")), \
                    patch("livefind.server.find_products", return_value=search_result) as search:
                answer, trace = server.run_agent("找外套", {}, catalog, search, "test")
            search.assert_called_once()
            self.assertEqual(trace["status"], "repeated_action")
            self.assertEqual(answer, search_result)
