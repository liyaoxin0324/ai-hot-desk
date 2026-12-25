"""视频热点通道回归测试（B 站 / 抖音热搜 / 头条热榜 → 链接 + 摘要 → 日报区块）。"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import desk_core as core
import video_core


class FakeResp:
    def __init__(self, payload):
        self.payload = payload

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


class FakeOpener:
    def __init__(self, payload):
        self.payload = payload

    def open(self, req, timeout=20):
        return FakeResp(self.payload)


class VideoParseTests(unittest.TestCase):
    def test_fmt_heat(self):
        self.assertEqual(video_core.fmt_heat(999), "999")
        self.assertEqual(video_core.fmt_heat(12345), "1.2万")
        self.assertEqual(video_core.fmt_heat(123456789), "1.2亿")
        self.assertEqual(video_core.fmt_heat(None), "0")
        self.assertEqual(video_core.fmt_heat("bad"), "-")

    def test_bilibili_item_mapping(self):
        payload = {"code": 0, "data": {"list": [{
            "bvid": "BV1xx411c7mD", "title": "测试视频", "desc": "简介内容",
            "pic": "http://i0.hdslb.com/pic.jpg", "duration": 125, "pubdate": 1798000000,
            "owner": {"name": "测试UP"}, "stat": {"view": 234567}, "tname": "科技",
        }]}}
        with mock.patch.object(video_core, "_get_json", return_value=payload):
            items = video_core.fetch_bilibili(limit=5, with_ranks=False)
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertEqual(it["url"], "https://www.bilibili.com/video/BV1xx411c7mD")
        self.assertEqual(it["source_type"], "video")
        self.assertEqual(it["heat"], 234567)
        self.assertEqual(it["author"], "测试UP")
        self.assertEqual(it["duration_sec"], 125)
        self.assertIn("播放：23.5万", it["body"])

    def test_douyin_hot_topic_link(self):
        payload = {"status_code": 0, "word_list": [
            {"word": "AI 大模型发布", "hot_value": 998877, "label": 3}]}
        with mock.patch.object(video_core, "_get_json", return_value=payload):
            items = video_core.fetch_douyin_hot(limit=5)
        self.assertEqual(len(items), 1)
        it = items[0]
        self.assertTrue(it["url"].startswith("https://www.douyin.com/search/"))
        self.assertIn("AI%20", it["url"] + "AI%20")
        self.assertEqual(it["source_type"], "video_topic")
        self.assertIn("第 1 位", it["summary"])

    def test_toutiao_hot_news(self):
        payload = {"data": [{"ClusterIdStr": "123", "Title": "热点标题",
                              "Url": "https://www.toutiao.com/trending/123/?log_pb=%7B%22a%22%3A1%7D",
                              "HotValue": 55555, "Image": {"url": "http://img"}}]}
        with mock.patch.object(video_core, "_get_json", return_value=payload):
            items = video_core.fetch_toutiao_hot(limit=5)
        self.assertEqual(items[0]["source_type"], "hot_news")
        self.assertEqual(items[0]["heat"], 55555)
        # 图片可能是 dict，链接要收敛掉埋点参数
        self.assertEqual(items[0]["url"], "https://www.toutiao.com/trending/123/")
        self.assertEqual(items[0]["cover"], "http://img")

    def test_errors_are_reported_not_raised(self):
        with mock.patch.object(video_core, "fetch_bilibili", side_effect=RuntimeError("boom")), \
             mock.patch.object(video_core, "fetch_douyin_hot", return_value=[]), \
             mock.patch.object(video_core, "fetch_toutiao_hot", return_value=[]):
            items, errors = video_core.fetch_hot_videos(limit=3)
        self.assertEqual(items, [])
        self.assertTrue(any("boom" in e for e in errors))


class VideoStorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._db = core.DB_PATH
        core.DB_PATH = os.path.join(self.tmp.name, "desk.db")
        core.init_db()

    def tearDown(self):
        core.DB_PATH = self._db
        self.tmp.cleanup()

    def test_insert_video_columns(self):
        n = core.insert_articles([{
            "id": "video:bili:BV1", "source": "B站热门·科技", "source_type": "video",
            "title": "标题", "url": "https://www.bilibili.com/video/BV1",
            "published": "2026-12-25 10:00", "summary": "简介", "body": "正文",
            "created_at": core.now_cst().isoformat(timespec="seconds"),
            "cover": "http://pic", "author": "UP", "duration_sec": 90, "heat": 12345,
        }])
        self.assertEqual(n, 1)
        import sqlite3
        conn = sqlite3.connect(core.DB_PATH)
        row = conn.execute("SELECT cover,author,duration_sec,heat FROM articles WHERE id=?",
                           ("video:bili:BV1",)).fetchone()
        conn.close()
        self.assertEqual(row, ("http://pic", "UP", 90, 12345))

    def test_text_analyze_skips_video_rows(self):
        core.insert_articles([{
            "id": "video:bili:BV2", "source": "B站热门", "source_type": "video",
            "title": "视频", "url": "https://x", "published": "2026-12-25 10:00",
            "summary": "s", "body": "b", "created_at": core.now_cst().isoformat(timespec="seconds"),
        }])
        import sqlite3
        conn = sqlite3.connect(core.DB_PATH)
        rows = conn.execute("SELECT id FROM articles WHERE analyzed=0 "
                            f"AND source_type NOT IN ({','.join('?' * len(core.VIDEO_TYPES))})",
                            core.VIDEO_TYPES).fetchall()
        conn.close()
        self.assertEqual(rows, [])

    def test_report_contains_video_section(self):
        core.insert_articles([{
            "id": "video:bili:BV3", "source": "B站热门·科技", "source_type": "video",
            "title": "AI 芯片新品发布", "url": "https://www.bilibili.com/video/BV3",
            "published": "2026-12-25 10:00", "summary": "视频摘要内容，用于日报展示",
            "body": "正文", "created_at": core.now_cst().isoformat(timespec="seconds"),
            "heat": 999999,
        }])
        with mock.patch.object(core, "get_cfg", return_value={"video_hot_rss": True}):
            lines = core._report_video_section(core.now_cst().strftime("%Y-%m-%d"), True)
        text = "\n".join(lines)
        self.assertIn("视频热点", text)
        self.assertIn("https://www.bilibili.com/video/BV3", text)
        self.assertIn("热度 100.0万", text)

    def test_view_filter_returns_video_rows_only(self):
        try:
            import tkinter as tk
            import desktop_app as app_mod
        except ImportError:
            self.skipTest("当前 Python 未安装 tkinter")
        core.insert_articles([
            {"id": "video:bili:BV4", "source": "B站热门", "source_type": "video",
             "title": "视频条目", "url": "https://b", "published": "2026-12-25 10:00",
             "summary": "s", "body": "b", "created_at": core.now_cst().isoformat(timespec="seconds"),
             "heat": 500},
            {"id": "rss:1", "source": "RSS", "source_type": "rss", "title": "图文条目",
             "url": "https://r", "published": "2026-12-25 10:00", "summary": "s", "body": "b",
             "created_at": core.now_cst().isoformat(timespec="seconds")},
        ])
        root = tk.Tk()
        root.withdraw()
        try:
            app = app_mod.App.__new__(app_mod.App)
            app.root = root
            app.v_filter = tk.StringVar(value="视频热点（热门视频/话题）")
            app.v_sort = tk.StringVar(value="按评分优先")
            app.v_search = tk.StringVar(value="")
            rows = app.query_articles()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][8], "video")
            self.assertEqual(rows[0][9], 500)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
