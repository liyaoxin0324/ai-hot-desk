"""v1.5.4：背景主题扩充（对比度/完整性）+ 圆角图标右下角缺块回归。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _lum(hex_color):
    h = hex_color.lstrip("#")
    rgb = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    rgb = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]


def _contrast(a, b):
    la, lb = _lum(a), _lum(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


class ThemeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import desktop_app as app_mod
        except ImportError:
            raise unittest.SkipTest("当前 Python 未安装 tkinter")
        cls.app_mod = app_mod

    def test_all_themes_present_and_complete(self):
        themes = self.app_mod.THEMES
        for name in ("light", "dark", "spring", "peach", "kraft", "mist", "lavender"):
            self.assertIn(name, themes)
            self.assertIn(name, self.app_mod.THEME_LABELS)
        keys = set(themes["light"])
        for name, palette in themes.items():
            self.assertEqual(set(palette), keys, f"{name} 主题色键不完整")

    def test_text_contrast_readable(self):
        for name, t in self.app_mod.THEMES.items():
            self.assertGreaterEqual(_contrast(t["FG"], t["BG"]), 4.5, name)
            self.assertGreaterEqual(_contrast(t["FG"], t["CARD"]), 4.5, name)
            self.assertGreaterEqual(_contrast(t["MUTED"], t["CARD"]), 4.5, name)
            self.assertGreaterEqual(_contrast("#FFFFFF", t["INK"]), 4.5, name)


class RoundRectIconTests(unittest.TestCase):
    def test_bottom_right_quadrant_filled(self):
        """回归：旧版右下 start=0/extent=180 画上半圆，图标右下角缺一块。"""
        try:
            import tkinter as tk
            import desktop_app as app_mod
        except ImportError:
            raise unittest.SkipTest("当前 Python 未安装 tkinter")
        root = tk.Tk()
        root.withdraw()
        try:
            canvas = tk.Canvas(root, width=40, height=40, bg="white",
                               highlightthickness=0)
            canvas.pack()
            app_mod.draw_round_rect(canvas, 0, 0, 40, 40, r=12, fill="#2563EB")
            arcs = [i for i in canvas.find_all() if canvas.type(i) == "arc"]
            starts = sorted(float(canvas.itemcget(i, "start")) for i in arcs)
            extents = {canvas.itemcget(i, "extent") for i in arcs}
            # 四角象限起始角齐全（含右下 270），且每段只画 90°
            self.assertEqual(starts, [0.0, 90.0, 180.0, 270.0])
            self.assertEqual({float(e) for e in extents}, {90.0})
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
