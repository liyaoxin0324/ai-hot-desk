import json, os, sqlite3, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import llm_cost

PRICES = {"m1": {"prompt_per_1m": 2.0, "completion_per_1m": 8.0, "currency": "CNY"}}

class EstimateTests(unittest.TestCase):
    def test_known_model_cost(self):
        est = llm_cost.estimate_cost("deepseek", "m1", 500_000, 250_000, prices=PRICES)
        self.assertEqual(est["estimated_cost"], 1.0 + 2.0)
        self.assertTrue(est["price_known"])

    def test_local_model_free(self):
        est = llm_cost.estimate_cost("ollama", "llama3", 10**6, 10**6, is_local=True)
        self.assertEqual(est["estimated_cost"], 0.0)
        self.assertTrue(est["price_known"])

    def test_unknown_model_flagged(self):
        est = llm_cost.estimate_cost("x", "no-such-model", 100, 100, prices=PRICES)
        self.assertEqual(est["estimated_cost"], 0.0)
        self.assertFalse(est["price_known"])

    def test_prefix_match_for_dated_model(self):
        est = llm_cost.estimate_cost("deepseek", "deepseek-chat-20261229",
                                     1_000_000, 0)
        self.assertTrue(est["price_known"])
        self.assertGreater(est["estimated_cost"], 0)

class RecordAndSummaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "desk.db")

    def test_record_and_summary_sqlite(self):
        r1 = llm_cost.record_call(self.db, "deepseek", "m1", 500_000, 250_000,
                                  prices=PRICES, ts="2026-12-29T10:00:00+08:00",
                                  purpose="analyze")
        self.assertEqual(r1["estimated_cost"], 3.0)
        self.assertEqual(r1["total_tokens"], 750_000)
        llm_cost.record_call(self.db, "ollama", "llama3", 1000, 500, is_local=True,
                             ts="2026-12-29T11:00:00+08:00")
        llm_cost.record_call(self.db, "deepseek", "m1", 1_000_000, 0,
                             prices=PRICES, ts="2026-12-20T10:00:00+08:00")
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM llm_usage").fetchone()[0], 3)
        conn.close()

        s = llm_cost.cost_summary(self.db, days=7, end_date="2026-12-29")
        self.assertEqual(s["start_date"], "2026-12-23")
        self.assertEqual(s["total"]["calls"], 2)  # 12-20 的不在 7 天内
        self.assertEqual(s["total"]["estimated_cost"], 3.0)
        self.assertEqual(len(s["by_day"]), 7)
        self.assertEqual(s["by_day"][-1]["calls"], 2)
        self.assertEqual(s["by_day"][0]["calls"], 0)
        models = {(m["provider"], m["model"]): m for m in s["by_model"]}
        self.assertEqual(models[("ollama", "llama3")]["estimated_cost"], 0.0)
        self.assertTrue(models[("ollama", "llama3")]["is_local"])

        s30 = llm_cost.cost_summary(self.db, days=30, end_date="2026-12-29")
        self.assertEqual(s30["total"]["calls"], 3)
        self.assertEqual(s30["total"]["estimated_cost"], 5.0)

    def test_unknown_price_counted_in_summary(self):
        llm_cost.record_call(self.db, "x", "mystery", 100, 100, prices=PRICES,
                             ts="2026-12-29T10:00:00+08:00")
        s = llm_cost.cost_summary(self.db, days=1, end_date="2026-12-29")
        self.assertEqual(s["total"]["unknown_price_calls"], 1)

    def test_negative_tokens_rejected(self):
        with self.assertRaises(ValueError):
            llm_cost.record_call(self.db, "deepseek", "m1", -1, 0)

    def test_json_path_backend(self):
        p = os.path.join(self.tmp.name, "usage.json")
        llm_cost.record_call(p, "deepseek", "m1", 1_000_000, 0, prices=PRICES,
                             ts="2026-12-29T10:00:00+08:00")
        s = llm_cost.cost_summary(p, days=1, end_date="2026-12-29")
        self.assertEqual(s["total"]["calls"], 1)
        self.assertEqual(s["total"]["estimated_cost"], 2.0)
        with open(p, encoding="utf-8") as f:
            self.assertIn("llm_usage", json.load(f))

    def test_summary_empty_db(self):
        s = llm_cost.cost_summary(self.db, days=3, end_date="2026-12-29")
        self.assertEqual(s["total"]["calls"], 0)
        self.assertEqual(len(s["by_day"]), 3)

class AlertTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "desk.db")
        self.art = {"id": "a:1", "title": "OpenCV 边缘检测入门",
                    "summary": "Canny 算子", "body": "", "url": "https://x/1"}

    def test_should_alert_pure(self):
        self.assertTrue(llm_cost.should_alert(self.art, ["opencv"], set()))
        self.assertTrue(llm_cost.should_alert(self.art, "OpenCV, 抖音", []))
        self.assertFalse(llm_cost.should_alert(self.art, ["抖音"], set()))
        self.assertFalse(llm_cost.should_alert(self.art, ["OpenCV"], {"a:1"}))
        self.assertFalse(llm_cost.should_alert(self.art, [], set()))

    def test_evaluate_reasons(self):
        r = llm_cost.evaluate_alert(self.art, ["OpenCV", "Canny"], set())
        self.assertEqual(r["reason"], "matched")
        self.assertEqual(r["matched_keywords"], ["OpenCV", "Canny"])
        r = llm_cost.evaluate_alert({"title": "OpenCV"}, ["OpenCV"], set())
        self.assertEqual(r["reason"], "missing_id")  # 无 id/url 无法防重复
        r = llm_cost.evaluate_alert(self.art, ["OpenCV"], {"a:1"})
        self.assertEqual(r["reason"], "already_alerted")

    def test_url_fallback_id(self):
        art = {"title": "OpenCV 新版", "url": "https://x/9"}
        self.assertTrue(llm_cost.should_alert(art, ["OpenCV"], set()))
        self.assertFalse(llm_cost.should_alert(art, ["OpenCV"], {"https://x/9"}))

    def test_check_and_mark_no_repeat_sqlite(self):
        r1 = llm_cost.check_and_mark_alert(self.db, self.art, ["OpenCV"])
        self.assertTrue(r1["should_alert"])
        r2 = llm_cost.check_and_mark_alert(self.db, self.art, ["OpenCV"])
        self.assertFalse(r2["should_alert"])
        self.assertEqual(r2["reason"], "already_alerted")
        self.assertEqual(llm_cost.load_alerted_ids(self.db), {"a:1"})
        self.assertFalse(llm_cost.mark_alerted(self.db, self.art, ["OpenCV"]))

    def test_alert_storage_json_backend(self):
        p = os.path.join(self.tmp.name, "usage.json")
        self.assertTrue(llm_cost.check_and_mark_alert(p, self.art, ["OpenCV"])["should_alert"])
        self.assertFalse(llm_cost.check_and_mark_alert(p, self.art, ["OpenCV"])["should_alert"])
        self.assertEqual(llm_cost.load_alerted_ids(p), {"a:1"})

    def test_prune_alerts(self):
        llm_cost.mark_alerted(self.db, self.art, ["OpenCV"],
                              ts="2020-01-01T00:00:00+08:00")
        self.assertEqual(llm_cost.prune_alerts(self.db, keep_days=90), 1)
        self.assertEqual(llm_cost.load_alerted_ids(self.db), set())

if __name__ == "__main__":
    unittest.main()
