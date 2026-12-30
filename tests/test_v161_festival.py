import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import festival_cards


class FestivalCardsTest(unittest.TestCase):
    def test_catalog_licensed_and_complete(self):
        for name in festival_cards.PREVIEW_FESTIVALS:
            meta = festival_cards.card_for(name)
            self.assertTrue(meta["image"].startswith("https://thumb.wikimedia.org/"), name)
            self.assertTrue(meta["page"].startswith("https://commons.wikimedia.org/"), name)
            self.assertTrue(meta["author"], name)
            self.assertIn(meta["license"],
                          ("Public domain", "CC0", "CC BY 2.0", "CC BY 3.0", "CC BY 4.0",
                           "CC BY-SA 2.0", "CC BY-SA 3.0", "CC BY-SA 4.0"), name)
            self.assertIn(meta["effect"],
                          ("fireworks", "snow", "petals", "lanterns", "stars", "leaves", "dew"))

    def test_card_for_alias_and_unknown(self):
        self.assertEqual(festival_cards.card_for("国庆节、中秋节")["name"], "中秋节")
        self.assertEqual(festival_cards.card_for("春节")["effect"], "lanterns")
        unknown = festival_cards.card_for("某某节")
        self.assertEqual(unknown["image"], "")
        self.assertIn("Wikimedia Commons",
                      festival_cards.attribution(festival_cards.card_for("圣诞节")))

    def test_ensure_image_cache_and_fallback(self):
        jpeg = b"\xff\xd8\xff" + b"x" * 2048
        calls = []

        def opener(req, timeout=0):
            calls.append(req.full_url)
            return io.BytesIO(jpeg)

        with tempfile.TemporaryDirectory() as td:
            path = festival_cards.ensure_image("春节", td, opener=opener)
            self.assertTrue(path and os.path.isfile(path))
            again = festival_cards.ensure_image("春节", td, opener=opener)
            self.assertEqual(path, again)
            self.assertEqual(len(calls), 1)  # cached, offline second time

            def bad(req, timeout=0):
                raise OSError("offline")
            self.assertIsNone(festival_cards.ensure_image("中秋节", td, opener=bad))
            self.assertIsNone(festival_cards.ensure_image("某某节", td, opener=opener))

    def test_ensure_image_rejects_non_image(self):
        with tempfile.TemporaryDirectory() as td:
            path = festival_cards.ensure_image(
                "元旦", td, opener=lambda req, timeout=0: io.BytesIO(b"<html>nope</html>" * 200))
            self.assertIsNone(path)


class DesktopV161Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "desktop_app.py"), encoding="utf-8") as f:
            cls.src = f.read()

    def test_version_and_card_wiring(self):
        self.assertIn('APP_VERSION = "1.6.4"', self.src)
        self.assertIn("def show_festival_card", self.src)
        self.assertIn("def festival_preview_dialog", self.src)
        self.assertIn("festival_fx", self.src)          # 特效可关
        self.assertIn("festival_shown", self.src)       # 当天只弹一次保留
        self.assertIn("不再弹出", self.src)

    def test_planner_theme_unified(self):
        self.assertIn("_theme_listeners", self.src)     # 子窗口主题即时跟随
        self.assertIn("scope_btns", self.src)           # 待办范围分段按钮
        self.assertIn("todo_count", self.src)           # 完成计数徽标
        self.assertIn("sched_sb", self.src)             # 日程区滚动条
        self.assertIn("lb_sb", self.src)                # 待办列表滚动条


if __name__ == "__main__":
    unittest.main()
