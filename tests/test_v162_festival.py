import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import festival_cards
import planner_core


class FestivalV162Test(unittest.TestCase):
    def test_spring_equinox_dew_card(self):
        meta = festival_cards.card_for("春分")
        self.assertEqual(meta["slug"], "spring-equinox")
        self.assertEqual(meta["effect"], "dew")
        self.assertEqual(meta["subject"], "💧")
        self.assertTrue(meta["image"].startswith("https://thumb.wikimedia.org/"))
        self.assertEqual(meta["license"], "CC BY-SA 4.0")
        self.assertIn("春分", festival_cards.PREVIEW_FESTIVALS)

    def test_every_card_has_subject_and_focus(self):
        for name in festival_cards.PREVIEW_FESTIVALS:
            meta = festival_cards.card_for(name)
            self.assertTrue(meta["subject"], name)
            fx, fy = meta["focus"]
            self.assertTrue(0 <= fx <= 1 and 0 <= fy <= 1, name)

    def test_solar_terms_in_calendar(self):
        names = [e["name"] for e in planner_core.holidays_on("2026-03-20")]
        self.assertIn("春分", names)
        self.assertIn("露珠", planner_core.festival_greeting("春分"))
        for d, nm in (("2026-02-04", "立春"), ("2026-06-21", "夏至"),
                      ("2026-09-23", "秋分")):
            self.assertIn(nm, [e["name"] for e in planner_core.holidays_on(d)])

    def test_breakout_design_wiring(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(root, "desktop_app.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('APP_VERSION = "1.6.4"', src)
        self.assertIn("_circle_photo", src)          # 圆形羽化裁切
        self.assertIn("GaussianBlur", src)           # 羽化边缘
        self.assertIn("draw_close", src)             # 大号圆形关闭钮
        self.assertIn('"#D92D20"', src)              # 高对比红底
        self.assertIn("hover_close", src)            # 悬停反馈
        self.assertIn("<Escape>", src)               # Esc 关闭
        self.assertNotIn("知道了", src.split("def show_festival_card")[1]
                         .split("def festival_preview_dialog")[0])


if __name__ == "__main__":
    unittest.main()
