# -*- coding: utf-8 -*-
"""v1.6.5：恢复黑闪/日报双击链接/悬停不已读/每页10条/一键已读/搜索历史全历史。"""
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

    def test_restore_smooth_no_black(self):
        self.assertIn("_restore_window_smooth", SRC)
        self.assertIn("_on_root_map", SRC)
        self.assertIn('self.root.bind("<Map>", self._on_root_map)', SRC)
        self.assertIn("self.root.configure(bg=BG)", SRC)  # 主题底色预填
        # 刷新链单例：refresh_ui 先取消旧定时再排新定时
        self.assertIn("self._refresh_after = self.root.after(2000, self.refresh_ui)", SRC)
        self.assertIn("after_cancel(self._refresh_after)", SRC)

    def test_report_link_single_and_double(self):
        self.assertIn('t.bind("<Button-1>", _on_text_click)', SRC)
        self.assertIn('t.bind("<Double-Button-1>", _on_text_click)', SRC)
        self.assertIn("last_open_ts", SRC)  # 双击去重防开两遍
        self.assertIn("链接单击/双击均可打开原文", SRC)

    def test_hover_not_read(self):
        self.assertIn("HOVER_TIP_DELAY_MS = 800", SRC)
        show = SRC[SRC.index("def _show_tip"):SRC.index("def _hide_tip")]
        self.assertNotIn("self._mark_viewed(", show)
        self.assertIn("只展示摘要总结", show)
        # 单击/键盘/卡片单击都不标已读
        self.assertNotIn('tree.bind("<ButtonRelease-1>"', SRC)
        self.assertNotIn("mark_viewed=True", SRC)
        self.assertIn("悬停看摘要 · 双击开原文", SRC)

    def test_pagination_10(self):
        self.assertIn("PAGE_SIZES = (10, 20, 50)", SRC)
        self.assertIn('core.get_cfg().get("page_size", 10)', SRC)
        self.assertNotIn("page * 100", SRC)
        self.assertIn("每页 {size} 条", SRC)

    def test_one_key_read(self):
        self.assertIn("✓ 一键已读", SRC)
        self.assertIn("def mark_page_read", SRC)
        self.assertIn("def undo_bulk_read", SRC)
        self.assertIn("标为已读（移出主页）", SRC)

    def test_search_history_ui(self):
        self.assertIn("search_history", SRC)
        self.assertIn("<<ComboboxSelected>>", SRC)
        self.assertIn("清历史", SRC)
        self.assertIn("全历史范围", SRC)


class TestCoreHelpers(unittest.TestCase):
    def setUp(self):
        import desk_core
        self.core = desk_core
        fd, self.path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        conn = sqlite3.connect(self.path)
        conn.execute("""CREATE TABLE articles (id TEXT PRIMARY KEY, title TEXT,
            favorite INTEGER DEFAULT 0, read_later INTEGER DEFAULT 0,
            read_at TEXT)""")
        conn.executemany("INSERT INTO articles VALUES (?,?,?,?,NULL)",
                         [("a", "甲", 0, 0), ("b", "乙", 1, 0),
                          ("c", "丙", 0, 1), ("d", "丁", 0, 0)])
        conn.commit(); conn.close()
        self._old_db = desk_core.DB_PATH
        desk_core.DB_PATH = self.path

    def tearDown(self):
        self.core.DB_PATH = self._old_db
        os.unlink(self.path)

    def test_bulk_read_exempts_favorite_and_later(self):
        changed = self.core.set_articles_read(["a", "b", "c", "d"], read=True)
        self.assertEqual(sorted(changed), ["a", "d"])  # 收藏/稍后读豁免
        again = self.core.set_articles_read(["a", "d"], read=True)
        self.assertEqual(again, [])  # 已读不重复计
        back = self.core.set_articles_read(changed, read=False)
        self.assertEqual(sorted(back), ["a", "d"])  # 撤销只恢复本次变更

    def test_search_history_normalize(self):
        h = self.core.normalize_search_history(["芯片", "大模型", "芯片"], "机器人")
        self.assertEqual(h, ["机器人", "芯片", "大模型"])
        self.assertEqual(self.core.normalize_search_history(h, ""), h)
        self.assertEqual(len(self.core.normalize_search_history(
            [str(i) for i in range(30)], "新")), 12)


class TestHtmlLinks(unittest.TestCase):
    def test_daily_html_link_clickable(self):
        import report_html
        h = report_html.render_daily_html(
            "# 日报\n\n- [标题甲](https://example.com/a?x=1&y=2) 9.0 · 来源",
            "2026-12-30")
        self.assertIn('href="https://example.com/a?x=1&amp;y=2"', h)
        self.assertIn('target="_blank"', h)
        self.assertIn("cursor:pointer", h)
        self.assertNotIn("pointer-events:none", h)


if __name__ == "__main__":
    unittest.main()
