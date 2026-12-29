# -*- coding: utf-8 -*-
"""v1.6.0 集成回归：自定义主题/稍后读/来源质量/归档/分页常量。"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AIHOT_DESK_HOME", tempfile.mkdtemp(prefix="aihot-v160-"))

import desk_core as core  # noqa: E402


class TestV160Core(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._old_db = core.DB_PATH
        cls._tmp = tempfile.mkdtemp(prefix="aihot-v160-db-")
        core.DB_PATH = os.path.join(cls._tmp, "desk.db")
        core.init_db()
        import sqlite3
        conn = sqlite3.connect(core.DB_PATH)
        conn.execute("DELETE FROM articles")
        for i in range(6):
            conn.execute(
                "INSERT INTO articles(id,source,source_type,title,url,score,selected,"
                "favorite,created_at,collected_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (f"a{i}", "好源" if i < 3 else "差源", "rss", f"标题{i}", "https://x",
                 9.0 if i < 3 else 2.0, 1 if i < 3 else 0, 1 if i == 0 else 0,
                 "2020-01-01", "2020-01-01"))
        conn.commit(); conn.close()

    @classmethod
    def tearDownClass(cls):
        core.DB_PATH = cls._old_db

    def test_read_later_and_progress(self):
        core.set_article_flag("a1", read_later=True, progress=150)
        import sqlite3
        conn = sqlite3.connect(core.DB_PATH)
        row = conn.execute("SELECT read_later, read_progress FROM articles WHERE id='a1'").fetchone()
        conn.close()
        self.assertEqual(row, (1, 100))

    def test_source_quality_weights(self):
        q = {x["source"]: x for x in core.source_quality()}
        self.assertGreater(q["好源"]["quality"], q["差源"]["quality"])
        self.assertLess(q["差源"]["weight"], 1.0)
        self.assertLessEqual(q["好源"]["weight"], 1.0)

    def test_z_archive_keeps_favorite_and_read_later(self):
        n = core.archive_old_articles(90)
        self.assertEqual(n, 4)  # 6 - 收藏a0 - 稍后读a1
        import sqlite3
        conn = sqlite3.connect(core.DB_PATH)
        ids = [r[0] for r in conn.execute("SELECT id FROM articles ORDER BY id")]
        conn.close()
        self.assertEqual(ids, ["a0", "a1"])

    def test_data_dir_usage(self):
        u = core.data_dir_usage()
        self.assertGreater(u["total_bytes"], 0)

    def test_custom_theme_derivation(self):
        import desktop_app as app
        pal = app.derive_custom_theme("#101828", "#FF8800")
        self.assertEqual(pal["BG"], "#101828")
        self.assertEqual(pal["ACCENT"], "#FF8800")
        self.assertIn("custom", app.THEMES)
        light = app.derive_custom_theme("#F5F5F0", "#2266CC")
        self.assertNotEqual(light["FG"], pal["FG"])


if __name__ == "__main__":
    unittest.main()
