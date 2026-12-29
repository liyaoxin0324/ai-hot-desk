#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""search_trends.py 单元测试：临时 SQLite，按 desk_core.init_db 的最终表结构造数据。"""
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import search_trends as st

NOW = "2026-12-29T12:00:00"  # 固定“今天”，避免跨天 flaky

SCHEMA = """
CREATE TABLE articles (
    id TEXT PRIMARY KEY,
    source TEXT, source_type TEXT, title TEXT, url TEXT,
    published TEXT, summary TEXT, body TEXT, score REAL DEFAULT 0,
    ai_related INTEGER DEFAULT 0, selected INTEGER DEFAULT 0,
    created_at TEXT, analyzed INTEGER DEFAULT 0, collected_at TEXT,
    cover TEXT, author TEXT, duration_sec INTEGER DEFAULT 0,
    heat INTEGER DEFAULT 0, kw_hit TEXT,
    favorite INTEGER DEFAULT 0, read_at TEXT
);
CREATE TABLE runs (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, step TEXT, detail TEXT);
"""


class SearchTrendsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "desk.db")
        conn = sqlite3.connect(self.db)
        conn.executescript(SCHEMA)
        conn.commit()
        conn.close()

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, aid, title, source="源A", source_type="rss", summary="",
            body="", score=0, created="2026-12-29T08:00:00", kw_hit="",
            favorite=0, read_at=None, heat=0):
        conn = sqlite3.connect(self.db)
        conn.execute(
            "INSERT INTO articles(id,source,source_type,title,url,published,"
            "summary,body,score,created_at,collected_at,heat,kw_hit,favorite,read_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (aid, source, source_type, title, f"https://example.com/{aid}",
             created[:10], summary, body, score, created, created,
             heat, kw_hit, favorite, read_at))
        conn.commit()
        conn.close()

    def seed_search(self):
        self.add("a1", "国产大模型芯片正式发布", summary="性能翻倍", score=9,
                 kw_hit="大模型,芯片", favorite=1)
        self.add("a2", "大模型应用落地加速", created="2026-12-28T08:00:00",
                 score=7, kw_hit="大模型", read_at="2026-12-28T10:00:00")
        self.add("a3", "芯片价格再度上涨", source="微博", source_type="social",
                 created="2026-12-28T09:00:00")
        self.add("a4", "大模型旧闻一则", source="B站", source_type="video",
                 created="2026-12-20T08:00:00", score=5)
        self.add("a5", "OpenAI releases new model", source="TechDaily",
                 body="quantum computing breakthrough", score=8)

    # ---------------- FTS 同步 ----------------
    def test_sync_fts_add_update_remove_idempotent(self):
        self.seed_search()
        r = st.sync_fts(self.db)
        self.assertTrue(r["available"])
        self.assertIn(r["tokenizer"], ("trigram", "unicode61"))
        self.assertEqual((r["added"], r["updated"], r["removed"], r["total"]),
                         (5, 0, 0, 5))
        r2 = st.sync_fts(self.db)  # 幂等
        self.assertEqual((r2["added"], r2["updated"], r2["removed"]), (0, 0, 0))
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE articles SET summary='大模型摘要更新' WHERE id='a3'")
        conn.execute("DELETE FROM articles WHERE id='a4'")
        conn.commit(); conn.close()
        self.add("a6", "机器人新品发布")
        r3 = st.sync_fts(self.db)
        self.assertEqual((r3["added"], r3["updated"], r3["removed"]), (1, 1, 1))
        self.assertEqual(st.fts_status(self.db)["fts_rows"], 5)

    # ---------------- 搜索 ----------------
    def test_search_fts_chinese_and_filters(self):
        self.seed_search()
        r = st.search(self.db, "大模型")
        self.assertEqual(r["engine"], "fts")  # trigram 可用时
        self.assertEqual({x["id"] for x in r["results"]}, {"a1", "a2", "a4"})
        self.assertEqual(r["total"], 3)
        # 多词 AND
        r = st.search(self.db, "大模型 芯片")
        self.assertEqual([x["id"] for x in r["results"]], ["a1"])
        # 来源类型 + 日期范围（含端点当天）
        r = st.search(self.db, "大模型", {"source_type": "rss",
                                          "date_from": "2026-12-28",
                                          "date_to": "2026-12-29"})
        self.assertEqual({x["id"] for x in r["results"]}, {"a1", "a2"})
        # 收藏 / 未读
        self.assertEqual([x["id"] for x in
                          st.search(self.db, "大模型", favorite_only=True)["results"]],
                         ["a1"])
        unread = st.search(self.db, "大模型", unread_only=True)
        self.assertEqual({x["id"] for x in unread["results"]}, {"a1", "a4"})
        # 分页与 total
        page = st.search(self.db, "大模型", limit=2, offset=2)
        self.assertEqual((page["total"], len(page["results"])), (3, 1))
        # 正文也可搜（英文词）
        r = st.search(self.db, "quantum")
        self.assertEqual([x["id"] for x in r["results"]], ["a5"])

    def test_search_short_query_falls_back_to_like(self):
        self.seed_search()
        r = st.search(self.db, "芯片")  # 2 字，trigram 匹配不到
        self.assertEqual(r["engine"], "like")
        self.assertEqual(r["reason"], "short_query")
        self.assertEqual({x["id"] for x in r["results"]}, {"a1", "a3"})

    def test_search_forced_like_and_wildcard_escape(self):
        self.add("p1", "增长100%达成")
        self.add("p2", "增长1000达成")
        r = st.search(self.db, "100%", engine="like")
        self.assertEqual((r["engine"], r["reason"]), ("like", "forced"))
        self.assertEqual([x["id"] for x in r["results"]], ["p1"])  # % 不当通配符

    def test_search_unicode61_cjk_falls_back(self):
        self.seed_search()
        info = st.rebuild_fts(self.db, tokenizer="unicode61")
        if not info["available"]:
            self.skipTest("FTS5 不可用")
        r = st.search(self.db, "大模型")
        self.assertEqual((r["engine"], r["reason"]), ("like", "cjk_unicode61"))
        self.assertEqual({x["id"] for x in r["results"]}, {"a1", "a2", "a4"})
        # 英文整词在 unicode61 下走 FTS
        r = st.search(self.db, "quantum")
        self.assertEqual(r["engine"], "fts")
        self.assertEqual([x["id"] for x in r["results"]], ["a5"])

    def test_search_no_query_filter_only(self):
        self.seed_search()
        r = st.search(self.db, "", source_type=["social", "video"])
        self.assertEqual(r["engine"], "filter")
        self.assertEqual({x["id"] for x in r["results"]}, {"a3", "a4"})
        # 日期倒序
        self.assertEqual(r["results"][0]["id"], "a3")

    def test_search_auto_sync_picks_up_new_article(self):
        self.add("n1", "具身智能机器人量产")
        r = st.search(self.db, "具身智能")  # 未手动 sync
        self.assertEqual([x["id"] for x in r["results"]], ["n1"])

    # ---------------- 去重 ----------------
    def test_normalize_and_similarity(self):
        self.assertEqual(st.normalize_title("【快讯】大模型 芯片，发布！"),
                         "快讯大模型芯片发布")
        self.assertEqual(st.title_similarity("大模型发布", "大模型发布！"), 1.0)
        self.assertGreater(
            st.title_similarity("国产大模型芯片正式发布", "国产大模型芯片发布"), 0.8)
        self.assertLess(
            st.title_similarity("大模型芯片发布", "今日天气预报晴转多云"), 0.5)

    def test_dedupe_groups(self):
        self.add("d1", "国产大模型芯片正式发布，性能翻倍", score=9, heat=100)
        self.add("d2", "国产大模型芯片正式发布 性能翻倍！", source="微博",
                 source_type="social", score=6)
        self.add("d3", "【快讯】国产大模型芯片正式发布，性能翻倍", source="公众号X",
                 source_type="mp", score=7)
        self.add("d4", "今日天气预报：晴转多云", source="气象台")
        self.add("d5", "新能源汽车销量创新高", source="财经网")
        groups = st.dedupe_groups(self.db, threshold=0.82)
        self.assertEqual(len(groups), 1)
        g = groups[0]
        self.assertEqual(g["size"], 3)
        self.assertEqual({a["id"] for a in g["articles"]}, {"d1", "d2", "d3"})
        self.assertEqual(g["representative_id"], "d1")  # 分最高
        self.assertGreaterEqual(g["max_similarity"], 0.82)
        # 只报告不删数据
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0], 5)
        conn.close()
        with self.assertRaises(ValueError):
            st.dedupe_groups(self.db, threshold=1.5)

    # ---------------- 趋势 / 周报 ----------------
    def seed_trend(self):
        self.add("t1", "大模型芯片发布", score=9, kw_hit="大模型,芯片", favorite=1)
        self.add("t2", "大模型应用", created="2026-12-28T08:00:00", score=7,
                 kw_hit="大模型", read_at="2026-12-28T09:00:00")
        self.add("t3", "芯片涨价", source="微博", source_type="social",
                 created="2026-12-28T09:00:00", score=0, kw_hit="芯片")
        self.add("t4", "窗口外旧文", created="2026-12-20T08:00:00", score=10,
                 kw_hit="大模型")

    def test_trend_stats(self):
        self.seed_trend()
        s = st.trend_stats(self.db, days=7, now=NOW)
        self.assertEqual((s["start_date"], s["end_date"]),
                         ("2026-12-23", "2026-12-29"))
        self.assertEqual(s["total"], 3)  # 窗口外 t4 不计
        self.assertEqual(len(s["daily"]), 7)
        by_date = {d["date"]: d for d in s["daily"]}
        self.assertEqual(by_date["2026-12-29"]["count"], 1)
        self.assertEqual(by_date["2026-12-28"]["count"], 2)
        self.assertEqual(by_date["2026-12-25"]["count"], 0)  # 零填充
        self.assertEqual(s["avg_score"], 8.0)  # (9+7)/2，0 分未评分不计
        self.assertEqual(s["scored_count"], 2)
        self.assertEqual((s["favorite_count"], s["unread_count"]), (1, 2))
        types = {t["source_type"]: t for t in s["by_source_type"]}
        self.assertEqual(types["rss"]["count"], 2)
        self.assertAlmostEqual(types["rss"]["share"], 2 / 3, places=3)
        self.assertEqual(s["top_sources"][0]["source"], "源A")
        self.assertEqual(s["keyword_trend"]["大模型"][-2:], [1, 1])  # 28/29 日
        self.assertEqual(s["keyword_trend"]["芯片"][-2:], [1, 1])

    def test_weekly_report_text(self):
        self.seed_trend()
        text = st.weekly_report_text(self.db, days=7, now=NOW)
        for frag in ("# AI 热点周报（2026-12-23 ~ 2026-12-29）", "共收录 **3** 条",
                     "## 每日条数", "## 来源类型分布", "## Top 来源",
                     "## 关键词命中趋势", "## 高分文章",
                     "[大模型芯片发布](https://example.com/t1)"):
            self.assertIn(frag, text)
        self.assertNotIn("窗口外旧文", text)

    def test_weekly_report_empty_db(self):
        text = st.weekly_report_text(self.db, days=7, now=NOW)
        self.assertIn("共收录 **0** 条", text)
        self.assertIn("（本周无数据）", text)

    # ---------------- 维护 ----------------
    def test_enable_wal_and_maintenance(self):
        self.assertEqual(st.enable_wal(self.db), "wal")
        self.add("m1", "近期文章", created="2026-12-29T08:00:00")
        self.add("m2", "旧的未收藏", created="2026-01-01T08:00:00")
        self.add("m3", "旧的已收藏", created="2026-01-01T08:00:00", favorite=1)
        conn = sqlite3.connect(self.db)
        conn.executemany("INSERT INTO runs(ts,step,detail) VALUES(?,?,?)",
                         [("2026-12-29T08:00:00", "run", "new"),
                          ("2026-01-01T08:00:00", "run", "old")])
        conn.commit(); conn.close()
        st.sync_fts(self.db)

        # 默认维护：只清过期 runs，绝不删 articles
        r = st.db_maintenance(self.db, now=NOW)
        self.assertEqual(r["deleted_runs"], 1)
        self.assertEqual(r["deleted_articles"], 0)
        self.assertGreater(r["size_before"], 0)
        self.assertGreater(r["size_after"], 0)
        conn = sqlite3.connect(self.db)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0], 3)
        conn.close()

        # 明确 retention：只删未收藏旧文，收藏与近期保留，FTS 孤儿同步清掉
        r = st.db_maintenance(self.db, retention_days=30, now=NOW)
        self.assertEqual(r["deleted_articles"], 1)
        conn = sqlite3.connect(self.db)
        ids = {row[0] for row in conn.execute("SELECT id FROM articles")}
        fts_ids = {row[0] for row in
                   conn.execute("SELECT article_id FROM articles_fts")}
        conn.close()
        self.assertEqual(ids, {"m1", "m3"})
        self.assertEqual(fts_ids, {"m1", "m3"})

    def test_old_schema_without_new_columns(self):
        """旧库缺 favorite/read_at/kw_hit/collected_at 时不崩，删文自动跳过。"""
        old_db = os.path.join(self.tmp.name, "old.db")
        conn = sqlite3.connect(old_db)
        conn.execute("""CREATE TABLE articles (id TEXT PRIMARY KEY, source TEXT,
            source_type TEXT, title TEXT, url TEXT, published TEXT, summary TEXT,
            body TEXT, score REAL DEFAULT 0, ai_related INTEGER DEFAULT 0,
            selected INTEGER DEFAULT 0, created_at TEXT)""")
        conn.execute("INSERT INTO articles VALUES('o1','源A','rss','大模型发布',"
                     "'https://e.com','2026-01-01','','',5,0,0,'2026-01-01T08:00:00')")
        conn.commit(); conn.close()
        r = st.search(old_db, "大模型", unread_only=True)
        self.assertEqual([x["id"] for x in r["results"]], ["o1"])
        self.assertEqual(st.search(old_db, "大模型", favorite_only=True)["total"], 0)
        self.assertEqual(st.trend_stats(old_db, days=7, now=NOW)["total"], 0)
        m = st.db_maintenance(old_db, retention_days=30, now=NOW)
        self.assertEqual(m["deleted_articles"], 0)  # 无 favorite 列，安全跳过
        self.assertIn("favorite", m["note"])


if __name__ == "__main__":
    unittest.main()
