import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))


class HtmlReportTest(unittest.TestCase):
    def test_escape_and_links(self):
        import report_html as core
        h = core.render_report_html(
            "# 日报\n\n## 必读\n\n1. [<script>x</script>](https://example.com) `9.5分` · 源\n   摘要<>&\n", "2026-12-29")
        self.assertNotIn("<script>x</script>", h)
        self.assertIn('href="https://example.com"', h)
        self.assertIn('class="badge"', h)
        self.assertIn('class="card"', h)

    def test_weekly_unified_style(self):
        import report_html
        h = report_html.render_weekly_html("# AI 热点趋势周报\n\n## 趋势\n\n- [a](https://example.com)\n", "2026-12-29")
        self.assertIn("WEEKLY", h)
        self.assertIn('class="card"', h)
        import desk_core
        self.assertTrue(hasattr(desk_core, "make_weekly_report_html"))

    def test_no_external_resources(self):
        import report_html as core
        h = core.render_report_html("# 日报\n\n- [a](https://example.com)\n")
        self.assertNotIn("<script", h)
        self.assertNotIn("<link", h)
        self.assertNotIn("src=", h)


class UiFixSourceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = os.path.join(os.path.dirname(__file__), "..", "desktop_app.py")
        cls.src = open(path, encoding="utf-8").read()

    def test_no_restart_theme(self):
        self.assertNotIn("重启软件后生效", self.src)
        self.assertIn("def _apply_theme", self.src)
        self.assertIn("def theme_dialog", self.src)

    def test_wheel_binding(self):
        self.assertIn('bind_all("<MouseWheel>"', self.src)
        self.assertIn('"<Button-4>"', self.src)
        self.assertIn("def _on_mousewheel", self.src)

    def test_card_double_click_all_children(self):
        self.assertIn('w.bind("<Double-1>", _open)', self.src)
        self.assertIn("_card_sig", self.src)  # 防重绘闪烁签名缓存

    def test_combobox_checkbutton_styles(self):
        self.assertIn('style.map("TCombobox"', self.src)
        self.assertIn('style.configure("TCheckbutton"', self.src)

    def test_help_scrollable_and_html_button(self):
        self.assertIn("打开 HTML 日报", self.src)
        help_src = self.src[self.src.index("def help_dialog"):]
        self.assertIn("tk.Text", help_src[:3000])
        self.assertIn("Scrollbar", help_src[:3000])


if __name__ == "__main__":
    unittest.main()
