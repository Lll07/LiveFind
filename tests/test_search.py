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
        first = recommend(self.products, "150元以内的上衣")
        second = recommend(self.products, "有没有白色的？", first["state"])
        self.assertEqual(second["state"]["max_price"], 150)
        self.assertEqual(second["state"]["category"], "上衣")
        self.assertTrue(second["products"])
        self.assertTrue(all(p["price"] <= 150 and "白" in p["colors"] for p in second["products"]))

    def test_no_result_never_invents_product(self):
        result = recommend(self.products, "20元以内的外套")
        self.assertTrue(result["no_result"])
        self.assertEqual(result["products"], [])

    def test_implicit_sun_protection_requires_sourced_product_claim(self):
        result = recommend(self.products, "200元以内在太阳底下排队不容易晒着的外套")
        self.assertIn("防晒", result["state"]["terms"])
        self.assertEqual([p["number"] for p in result["products"]], [6, 8, 9])
        for product in result["products"]:
            self.assertLessEqual(product["price"], 200)
            self.assertTrue(product["reason_source_url"])

    def test_sun_protection_does_not_fill_empty_results_with_ordinary_coats(self):
        result = recommend(self.products, "100元以内的防晒外套")
        self.assertTrue(result["no_result"])
        self.assertEqual(result["products"], [])
        self.assertIn("商品资料注明防晒", result["reply"])

    def test_sunny_scene_prefers_sourced_protection_without_requiring_it(self):
        result = recommend(self.products, "200元以内，大太阳下面穿的外套")
        self.assertTrue(result["state"]["sun_protection_preferred"])
        self.assertEqual([p["number"] for p in result["products"]], [6, 8, 9])
        self.assertTrue(all(p["reason_source_url"] for p in result["products"]))

        fallback = recommend(self.products, "200元以内，大太阳穿的运动上衣")
        self.assertEqual([p["number"] for p in fallback["products"]], [12, 13])
        self.assertIn("防晒能力待确认", fallback["reply"])
        strict = recommend(self.products, "但必须防晒", fallback["state"])
        self.assertTrue(strict["no_result"])
        self.assertNotIn("sun_protection_preferred", strict["state"])

    def test_explicitly_waiving_sun_protection_clears_the_filter(self):
        first = recommend(self.products, "200元以内的防晒外套")
        result = recommend(self.products, "不用防晒", first["state"], {"terms": ["防晒"]})
        self.assertNotIn("防晒", result["state"]["terms"])
        self.assertEqual(result["state"]["max_price"], 200)
        self.assertEqual(result["state"]["category"], "外套")
        self.assertEqual(result["products"][0]["number"], 5)

    def test_compare_rejects_off_sale(self):
        result = compare(self.products, ["uniqlo-485671", "vvc-fitted-uv", "unknown"])
        self.assertEqual([p["id"] for p in result["products"]], ["uniqlo-485671"])

    def test_dify_cannot_override_explicit_budget(self):
        result = recommend(self.products, "100元以内的裤子", dify={"max_price": 9999, "category": "外套"})
        self.assertEqual(result["state"]["max_price"], 100)
        self.assertEqual(result["state"]["category"], "裤装")


if __name__ == "__main__":
    unittest.main()
