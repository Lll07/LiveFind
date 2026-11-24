import unittest
from livefind.catalog import load_catalog
from livefind.search import recommend, compare


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.products = load_catalog()

    def test_hard_constraints_and_recommendation_truth(self):
        result = recommend(self.products, "150元以内适合梨形身材、显瘦的裤子")
        self.assertTrue(result["products"])
        for p in result["products"]:
            self.assertEqual(p["category"], "裤装")
            self.assertLessEqual(p["price"], 150)
            self.assertGreater(p["stock"], 0)
            self.assertTrue(p["on_sale"])
            self.assertIn(p["id"], {item["id"] for item in self.products})

    def test_followup_keeps_budget_and_category(self):
        first = recommend(self.products, "150元以内的裤子")
        second = recommend(self.products, "有没有浅色适合夏天的？", first["state"])
        self.assertEqual(second["state"]["max_price"], 150)
        self.assertEqual(second["state"]["category"], "裤装")
        self.assertTrue(all(p["price"] <= 150 for p in second["products"]))

    def test_no_result_never_invents_product(self):
        result = recommend(self.products, "20元以内的外套")
        self.assertTrue(result["no_result"])
        self.assertEqual(result["products"], [])

    def test_compare_rejects_off_sale(self):
        result = compare(self.products, ["demo-001", "demo-018", "demo-035"])
        self.assertEqual([p["id"] for p in result["products"]], ["demo-001"])

    def test_dify_cannot_override_explicit_budget(self):
        result = recommend(self.products, "100元以内的裤子", dify={"max_price": 9999, "category": "外套"})
        self.assertEqual(result["state"]["max_price"], 100)
        self.assertEqual(result["state"]["category"], "裤装")


if __name__ == "__main__":
    unittest.main()
