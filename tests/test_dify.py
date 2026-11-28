import io
import json
import unittest
from unittest.mock import patch

from livefind.catalog import load_catalog
from livefind.dify import extract
from livefind.search import recommend


class DifyIntegrationTests(unittest.TestCase):
    @patch.dict("os.environ", {"DIFY_API_KEY": "fake-app-key", "DIFY_BASE_URL": "https://dify.example/v1"})
    @patch("livefind.dify.urllib.request.urlopen")
    def test_model_terms_reach_ranker_without_overriding_budget(self, open_url):
        open_url.return_value = io.BytesIO(json.dumps({
            "answer": '{"category":"外套","terms":["防晒"],"max_price":9999}', "metadata": {"usage": {"total_tokens": 42}},
        }).encode())
        query = "想找件能减少紫外线照射的外套，200元以内"
        result = extract(query, "fake-session")
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "https://dify.example/v1/chat-messages")
        self.assertEqual(json.loads(request.data)["query"], query)
        self.assertEqual(result.status, "ok")
        self.assertEqual(result.tokens, 42)
        products = load_catalog()
        self.assertNotIn("uniqlo-485671", [p["id"] for p in recommend(products, query)["products"]])
        ranked = recommend(products, query, dify=result.conditions)["products"]
        self.assertEqual(ranked[0]["id"], "uniqlo-485671")
        self.assertTrue(all(p["price"] <= 200 for p in ranked))

    @patch.dict("os.environ", {"DIFY_API_KEY": "fake-app-key", "DIFY_BASE_URL": "https://dify.example/v1"})
    @patch("livefind.dify.urllib.request.urlopen")
    def test_rejects_answer_outside_contract(self, open_url):
        open_url.return_value = io.BytesIO(b'{"answer":"{\\"max_price\\":true}"}')
        result = extract("100元以内的裤子", "fake-session")
        self.assertEqual(result.status, "invalid_response")
        self.assertIsNone(result.conditions)

    def test_explicit_followup_cannot_restore_cleared_field(self):
        products = load_catalog()
        prior = recommend(products, "150元以内黑色裤子")["state"]
        answer = recommend(products, "颜色不限，预算改成100", prior, {"color": "黑"})
        self.assertNotIn("color", answer["state"])
        self.assertEqual(answer["state"]["max_price"], 100)
        self.assertEqual(answer["state"]["category"], "裤装")

    def test_strict_price_does_not_accept_the_boundary(self):
        products = load_catalog()
        self.assertTrue(recommend(products, "预算低于53.50元的裙子")["no_result"])
        self.assertEqual(recommend(products, "预算低于53.51元的裙子")["products"][0]["price"], 53.5)

    def test_parameter_extractor_supplies_chinese_budget_and_occasion(self):
        query = "办公室穿的衣服，预算一百以内"
        result = recommend(load_catalog(), query, dify={"max_price": 100, "terms": ["通勤"]})
        self.assertEqual(result["state"]["max_price"], 100)
        self.assertNotIn("category", result["state"])
        self.assertTrue(result["products"])
        self.assertTrue(all(p["price"] <= 100 and "通勤" in p["tags"] for p in result["products"]))


if __name__ == "__main__":
    unittest.main()
