# -*- coding: utf-8 -*-
"""v1.6.4：已看移出主页/主题按钮/粘贴解析/图标/收藏空洞/周报HTML/二维码按钮/启动骨架。"""
import os
import sqlite3
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
SRC = open(os.path.join(ROOT, "desktop_app.py"), encoding="utf-8").read()


class TestSourceWiring(unittest.TestCase):
    def test_version(self):
        self.assertIn('APP_VERSION = "1.6.5"', SRC)

    def test_hide_viewed(self):
        self.assertIn("hide_viewed", SRC)
        self.assertIn("打开原文/一键已读后移出主页", SRC)
        self.assertIn('("✓ 已读", "已读内容")', SRC)
        self.assertIn("恢复到主页（标为未读）", SRC)
        self.assertIn("_mark_viewed", SRC)
        self.assertIn("on_select(mark_viewed=False)", SRC)  # 自动选中不算看过

    def test_theme_buttons_notebook(self):
        self.assertIn('style.map("TNotebook.Tab"', SRC)
        self.assertIn('background=[("selected", CARD)', SRC)
        self.assertIn('nb.add(tab_search, text="搜索公众号")', SRC)  # 页签不截断

    def test_paste_parse_button_visible(self):
        self.assertIn("btn_parse = ttk.Button(link_bar", SRC)
        self.assertIn("v_link_status", SRC)
        self.assertIn('text="解析中…"', SRC)
        # 按钮在结果区之前创建（紧贴输入框，不被预览框吞掉）
        self.assertLess(SRC.index("btn_parse = ttk.Button"),
                        SRC.index("res_head = tk.Frame(tab_link"))

    def test_qr_buttons_pinned_bottom(self):
        self.assertIn('btn_qr.pack(side="bottom"', SRC)

    def test_cards_reset_scroll(self):
        self.assertIn("yview_moveto(0)", SRC)

    def test_splash(self):
        self.assertIn("_show_splash", SRC)
        self.assertIn("_animate_skeleton", SRC)
        self.assertIn("_hide_splash", SRC)

    def test_weekly_window_no_md_body(self):
        self.assertIn("费用 / 去重摘要（周报全文在浏览器 HTML 中查看）", SRC)
        self.assertNotIn('txt.insert("end", md_text)', SRC)

    def test_icon_multisize(self):
        from PIL import Image
        ico = Image.open(os.path.join(ROOT, "app.ico"))
        sizes = ico.ico.sizes()
        for s in [(16, 16), (32, 32), (48, 48), (256, 256)]:
            self.assertIn(s, sizes)
        self.assertGreater(os.path.getsize(os.path.join(ROOT, "app.ico")), 5000)


class TestWeeklyHtmlDistinct(unittest.TestCase):
    def test_weekly_variant(self):
        import report_html
        h = report_html.render_weekly_html("# 周报\n\n- [t](https://example.com)", "2026-12-30")
        self.assertIn('data-variant="weekly"', h)
        self.assertIn("weekly-flow", h)
        self.assertIn("prefers-reduced-motion", h)
        d = report_html.render_daily_html("# 日报", "2026-12-30")
        self.assertNotIn("weekly-flow", d)

    def test_social_supplement_when_short(self):
        import search_trends
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        conn = sqlite3.connect(path)
        conn.execute("""CREATE TABLE articles (id TEXT, title TEXT, url TEXT,
            source TEXT, source_type TEXT, score REAL, heat REAL,
            published TEXT, created_at TEXT, selected INTEGER, favorite INTEGER,
            read_at TEXT)""")
        conn.execute("INSERT INTO articles VALUES ('1','社会热点甲','https://example.com/1',"
                     "'微博','social',8,999,'2026-12-29','2026-12-29',0,0,NULL)")
        conn.commit(); conn.close()
        from datetime import datetime, timezone, timedelta
        now = datetime(2026, 12, 30, 10, tzinfo=timezone(timedelta(hours=8)))
        text = search_trends.weekly_report_text(path, days=7, now=now)
        self.assertIn("近 7 天社会热点（数据补齐）", text)
        self.assertIn("社会热点甲", text)
        os.unlink(path)


if __name__ == "__main__":
    unittest.main()
