"""v1.5.3 sources_health 验收：用户源 CRUD/合并、OPML 往返与 XXE 防护、
通道健康状态机。全部用临时目录，不碰仓库真实文件。"""
import json
import os
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sources_health as sh

BUILTIN = [
    {"id": "rss:a", "name": "源A", "url": "https://a.example.com/feed",
     "category": "media", "language": "zh"},
    {"id": "rss:b", "name": "源B", "url": "https://b.example.com/rss",
     "category": "lab", "language": "en"},
    # 内置源内部重复 URL（现有 sources.json 就有这种情况）
    {"id": "rss:b2", "name": "源B副本", "url": "https://b.example.com/rss/",
     "category": "lab", "language": "en"},
]


class UserSourcesCrudTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "user_sources.json")
        self.store = sh.UserSourcesStore(path=self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_get_list_and_persistence(self):
        added = self.store.add_source("我的博客", "https://blog.example.com/feed.xml",
                                      category="dev")
        self.assertTrue(added["id"].startswith("user:"))
        self.assertEqual(added["enabled"], True)
        self.assertTrue(added["created_at"])
        self.assertEqual(self.store.get_source(added["id"])["name"], "我的博客")
        self.assertIsNone(self.store.get_source("user:nope"))
        # 新实例读同一文件（落盘了）
        again = sh.UserSourcesStore(path=self.path)
        self.assertEqual([s["name"] for s in again.list_sources()], ["我的博客"])
        with open(self.path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["version"], 1)
        self.assertEqual(data["sources"][0]["category"], "dev")

    def test_add_dict_and_defaults(self):
        added = self.store.add_source({"url": "https://x.example.com/rss"})
        self.assertEqual(added["name"], "x.example.com")   # 名称缺省用主机名
        self.assertEqual(added["category"], "custom")

    def test_url_validation(self):
        bad = ["", "  ", "example.com/feed", "ftp://a.com/feed",
               "file:///etc/passwd", "javascript:alert(1)", "https://",
               "https://a.com/fe ed", "https://user:pass@a.com/feed",
               "https://a.com:99999/feed", None, 123]
        for url in bad:
            with self.assertRaises(sh.InvalidSourceError, msg=repr(url)):
                self.store.add_source("n", url)
        self.assertEqual(self.store.list_sources(), [])
        ok = self.store.add_source("n", "HTTP://A.Example.COM:80/feed#frag")
        self.assertEqual(ok["url"], "http://a.example.com:80/feed")

    def test_duplicate_normalized_url(self):
        first = self.store.add_source("一", "https://a.example.com/feed")
        for dup in ("https://A.example.com/feed/", "https://a.example.com:443/feed",
                    "https://a.example.com/feed#x"):
            with self.assertRaises(sh.DuplicateSourceError) as ctx:
                self.store.add_source("二", dup)
            self.assertEqual(ctx.exception.existing_id, first["id"])

    def test_update_delete_toggle(self):
        a = self.store.add_source("甲", "https://a.example.com/feed")
        b = self.store.add_source("乙", "https://b.example.com/feed")
        updated = self.store.update_source(a["id"], name="甲改", category="news")
        self.assertEqual((updated["name"], updated["category"]), ("甲改", "news"))
        self.assertEqual(updated["url"], a["url"])  # 未传字段不变
        with self.assertRaises(sh.DuplicateSourceError):
            self.store.update_source(a["id"], url=b["url"])
        with self.assertRaises(sh.SourceNotFoundError):
            self.store.update_source("user:nope", name="x")
        self.assertFalse(self.store.set_enabled(a["id"], False)["enabled"])
        self.assertEqual([s["id"] for s in self.store.list_sources(enabled_only=True)],
                         [b["id"]])
        self.assertTrue(self.store.toggle_enabled(a["id"])["enabled"])
        removed = self.store.delete_source(b["id"])
        self.assertEqual(removed["name"], "乙")
        with self.assertRaises(sh.SourceNotFoundError):
            self.store.delete_source(b["id"])

    def test_corrupt_file_raises_and_is_preserved(self):
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("{不是json")
        with self.assertRaises(sh.SourcesStoreError):
            self.store.list_sources()
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "{不是json")  # 没被覆盖清空

    def test_legacy_plain_list_file(self):
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump([{"name": "手写源", "url": "https://h.example.com/feed"}], f)
        sources = self.store.list_sources()
        self.assertEqual(sources[0]["name"], "手写源")
        self.assertTrue(sources[0]["id"].startswith("user:"))
        self.assertTrue(sources[0]["enabled"])

    def test_no_tmp_leftovers(self):
        self.store.add_source("甲", "https://a.example.com/feed")
        self.assertEqual(os.listdir(self.tmp.name), ["user_sources.json"])


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = sh.UserSourcesStore(
            path=os.path.join(self.tmp.name, "user_sources.json"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_builtin_internal_dedupe_and_fields(self):
        merged = self.store.merged_sources(builtin_sources=BUILTIN)
        self.assertEqual([s["id"] for s in merged], ["rss:a", "rss:b"])
        for s in merged:  # fetch_one_rss 需要的字段齐全
            self.assertTrue(s["id"] and s["name"] and s["url"])
            self.assertEqual(s["origin"], "builtin")
            self.assertTrue(s["enabled"])
        self.assertEqual(merged[0]["language"], "zh")  # 额外字段保留

    def test_user_priority_same_url(self):
        self.store.add_source("我的A", "https://a.example.com/feed/", category="mine")
        merged = self.store.merged_sources(builtin_sources=BUILTIN)
        self.assertEqual(merged[0]["name"], "我的A")       # 用户源在前且胜出
        self.assertEqual(merged[0]["origin"], "user")
        self.assertNotIn("rss:a", [s["id"] for s in merged])

    def test_disabled_user_shadows_builtin(self):
        mine = self.store.add_source("关掉的A", "https://a.example.com/feed",
                                     enabled=False)
        merged = self.store.merged_sources(builtin_sources=BUILTIN)
        self.assertNotIn("https://a.example.com/feed", [s["url"] for s in merged])
        with_disabled = self.store.merged_sources(builtin_sources=BUILTIN,
                                                  include_disabled=True)
        entry = next(s for s in with_disabled if s["id"] == mine["id"])
        self.assertFalse(entry["enabled"])
        self.assertNotIn("rss:a", [s["id"] for s in with_disabled])

    def test_disable_builtin_by_id_and_url(self):
        self.store.set_builtin_enabled("rss:a", False)
        self.store.set_builtin_enabled("https://b.example.com/rss", False)
        self.assertEqual(self.store.merged_sources(builtin_sources=BUILTIN), [])
        self.assertTrue(self.store.is_builtin_disabled(BUILTIN[0]))
        self.assertTrue(self.store.is_builtin_disabled("https://b.example.com/rss/"))
        with_disabled = self.store.merged_sources(builtin_sources=BUILTIN,
                                                  include_disabled=True)
        self.assertEqual([s["enabled"] for s in with_disabled], [False, False])
        self.store.set_builtin_enabled("rss:a", True)
        self.assertEqual([s["id"] for s in
                          self.store.merged_sources(builtin_sources=BUILTIN)],
                         ["rss:a"])

    def test_merge_pure_function_missing_id(self):
        merged = sh.merge_sources(
            [{"name": "", "url": "https://z.example.com/feed"}], [])
        self.assertTrue(merged[0]["id"].startswith("rss:"))
        self.assertEqual(merged[0]["name"], "z.example.com")

    def test_merged_from_builtin_path(self):
        builtin_path = os.path.join(self.tmp.name, "sources.json")
        with open(builtin_path, "w", encoding="utf-8") as f:
            json.dump(BUILTIN, f)
        self.assertEqual(len(self.store.merged_sources(builtin_path=builtin_path)), 2)
        # 内置文件缺失/损坏不崩，只剩用户源
        self.store.add_source("我的", "https://me.example.com/feed")
        merged = self.store.merged_sources(
            builtin_path=os.path.join(self.tmp.name, "不存在.json"))
        self.assertEqual([s["name"] for s in merged], ["我的"])


class OpmlTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = sh.UserSourcesStore(
            path=os.path.join(self.tmp.name, "user_sources.json"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_roundtrip(self):
        self.store.add_source("甲 & 乙 <博客>", "https://a.example.com/feed?a=1&b=2",
                              category="中文分类")
        self.store.add_source("关掉的", "https://b.example.com/rss",
                              category="dev", enabled=False)
        text = self.store.export_opml()
        self.assertIn('xmlUrl="https://a.example.com/feed?a=1&amp;b=2"', text)
        parsed = sh.parse_opml(text)
        self.assertEqual(
            [(p["name"], p["url"], p["category"], p["enabled"]) for p in parsed],
            [("甲 & 乙 <博客>", "https://a.example.com/feed?a=1&b=2", "中文分类", True),
             ("关掉的", "https://b.example.com/rss", "dev", False)])
        # 导入到新 store 还原一致；重复导入全部跳过
        other = sh.UserSourcesStore(path=os.path.join(self.tmp.name, "other.json"))
        result = other.import_opml(text)
        self.assertEqual((result["added"], result["skipped"]), (2, 0))
        self.assertEqual(other.import_opml(text)["skipped"], 2)
        self.assertEqual(
            [(s["name"], s["enabled"]) for s in other.list_sources()],
            [("甲 & 乙 <博客>", True), ("关掉的", False)])

    def test_export_exclude_disabled_and_file(self):
        self.store.add_source("开", "https://a.example.com/feed")
        self.store.add_source("关", "https://b.example.com/feed", enabled=False)
        self.assertEqual(len(sh.parse_opml(
            self.store.export_opml(include_disabled=False))), 1)
        path = os.path.join(self.tmp.name, "subs.opml")
        self.store.export_opml_file(path)
        other = sh.UserSourcesStore(path=os.path.join(self.tmp.name, "o.json"))
        self.assertEqual(other.import_opml_file(path)["added"], 2)

    def test_import_nested_folders_and_invalid_skipped(self):
        opml = """<?xml version="1.0" encoding="UTF-8"?>
        <opml version="1.0"><head><title>t</title></head><body>
          <outline text="科技">
            <outline text="子分类">
              <outline text="源1" type="rss" xmlUrl="https://a.example.com/feed"/>
            </outline>
            <outline text="源2" type="rss" xmlUrl="https://b.example.com/feed"
                     category="显式分类"/>
          </outline>
          <outline text="坏源" type="rss" xmlUrl="ftp://c.example.com/feed"/>
          <outline text="无地址文件夹"/>
        </body></opml>"""
        result = self.store.import_opml(opml)
        self.assertEqual(result["added"], 2)
        self.assertEqual(result["skipped"], 1)
        self.assertEqual(len(result["errors"]), 1)
        by_name = {s["name"]: s for s in self.store.list_sources()}
        self.assertEqual(by_name["源1"]["category"], "子分类")
        self.assertEqual(by_name["源2"]["category"], "显式分类")

    def test_import_update_mode(self):
        self.store.add_source("旧名", "https://a.example.com/feed")
        opml = sh.export_opml([{"name": "新名", "url": "https://a.example.com/feed",
                                "category": "news", "enabled": True}])
        result = self.store.import_opml(opml, on_duplicate="update")
        self.assertEqual(result["updated"], 1)
        self.assertEqual(self.store.list_sources()[0]["name"], "新名")

    def test_xxe_and_malformed_rejected(self):
        xxe = """<?xml version="1.0"?>
        <!DOCTYPE opml [ <!ENTITY xxe SYSTEM "file:///etc/passwd"> ]>
        <opml version="2.0"><body>
          <outline text="&xxe;" xmlUrl="https://a.example.com/feed"/>
        </body></opml>"""
        with self.assertRaises(sh.OpmlError):
            sh.parse_opml(xxe)
        internal = ('<!doctype opml [<!ENTITY a "xxxxxxxxxx">]>'
                    '<opml><body/></opml>')
        with self.assertRaises(sh.OpmlError):
            sh.parse_opml(internal)
        with self.assertRaises(sh.OpmlError):
            sh.parse_opml("<opml><body><outline")
        with self.assertRaises(sh.OpmlError):
            sh.parse_opml("<html><body/></html>")
        self.assertEqual(self.store.list_sources(), [])


class HealthTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "data", "channel_health.json")
        self.now = datetime(2026, 12, 29, 12, 0, tzinfo=sh.CST)
        self.health = sh.HealthStore(path=self.path, clock=lambda: self.now)

    def tearDown(self):
        self.tmp.cleanup()

    def test_unknown_by_default(self):
        summary = self.health.health_summary()
        self.assertEqual(summary["overall"], "unknown")
        self.assertEqual(set(summary["channels"]), set(sh.KNOWN_CHANNELS))
        self.assertEqual(summary["counts"]["unknown"], 5)
        self.assertEqual(self.health.channel_status("rss"), "unknown")
        self.assertIsNone(self.health.get("rss"))

    def test_state_machine(self):
        h = self.health
        entry = h.record_success("rss", duration_ms=1234)
        self.assertEqual(entry["status"], "ok")
        self.assertEqual(entry["last_duration_ms"], 1234)
        self.assertEqual(entry["last_success_at"], "2026-12-29T12:00:00+08:00")
        # 成功后失败 1、2 次 warn，第 3 次 error
        self.assertEqual(h.record_failure("rss", "超时")["status"], "warn")
        self.assertEqual(h.record_failure("rss", "超时")["status"], "warn")
        entry = h.record_failure("rss", RuntimeError("连接被拒"))
        self.assertEqual(entry["status"], "error")
        self.assertEqual(entry["consecutive_failures"], 3)
        self.assertEqual(entry["last_error"], "RuntimeError: 连接被拒")
        self.assertEqual((entry["total_success"], entry["total_failure"]), (1, 3))
        # 再次成功清零连续失败，历史错误保留
        entry = h.record_success("rss", duration_ms=500)
        self.assertEqual((entry["status"], entry["consecutive_failures"]), ("ok", 0))
        self.assertEqual(entry["last_error"], "RuntimeError: 连接被拒")
        self.assertTrue(entry["last_failure_at"])

    def test_never_succeeded_errors_sooner(self):
        self.assertEqual(self.health.record_failure("mp", "x")["status"], "warn")
        self.assertEqual(self.health.record_failure("mp", "x")["status"], "error")

    def test_stale_success_warns(self):
        self.health.record_success("video")
        later = self.now + timedelta(hours=49)
        self.assertEqual(self.health.channel_status("video", now=later), "warn")
        self.assertEqual(
            self.health.channel_status("video", now=later, stale_after_sec=None), "ok")
        summary = self.health.health_summary(channels=["video"], now=later)
        self.assertEqual(summary["overall"], "warn")
        self.assertEqual(summary["channels"]["video"]["label"], "视频热点")

    def test_summary_overall_and_counts(self):
        self.health.record_success("rss")
        self.health.record_failure("llm", "401")
        self.health.record_failure("llm", "401")
        summary = self.health.health_summary()
        self.assertEqual(summary["overall"], "error")  # llm 从未成功连败 2 次
        self.assertEqual(summary["counts"],
                         {"ok": 1, "warn": 0, "error": 1, "unknown": 3})

    def test_error_summary_truncated_and_single_line(self):
        entry = self.health.record_failure("social", "第一行\n第二行 " + "x" * 500)
        self.assertNotIn("\n", entry["last_error"])
        self.assertLessEqual(len(entry["last_error"]), 200)

    def test_persistence_and_corrupt_tolerant(self):
        self.health.record_success("rss", duration_ms=10)
        again = sh.HealthStore(path=self.path, clock=lambda: self.now)
        self.assertEqual(again.get("rss")["total_success"], 1)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write("损坏")
        self.assertEqual(again.channel_status("rss"), "unknown")  # 不抛错
        again.record_failure("rss", "恢复写入")
        self.assertEqual(again.get("rss")["total_failure"], 1)

    def test_timed_context_manager(self):
        with self.health.timed("rss"):
            pass
        self.assertEqual(self.health.get("rss")["last_status"], "ok")
        self.assertIsNotNone(self.health.get("rss")["last_duration_ms"])
        with self.assertRaises(ValueError):
            with self.health.timed("rss"):
                raise ValueError("采集炸了")
        entry = self.health.get("rss")
        self.assertEqual(entry["last_status"], "error")
        self.assertIn("采集炸了", entry["last_error"])

    def test_concurrent_records_not_lost(self):
        def worker():
            store = sh.HealthStore(path=self.path, clock=lambda: self.now)
            for _ in range(25):
                store.record_failure("rss", "并发失败")

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        entry = self.health.get("rss")
        self.assertEqual(entry["total_failure"], 200)
        self.assertEqual(entry["consecutive_failures"], 200)

    def test_reset_and_validation(self):
        self.health.record_success("rss")
        self.health.record_success("mp")
        self.health.reset("rss")
        self.assertIsNone(self.health.get("rss"))
        self.assertIsNotNone(self.health.get("mp"))
        self.health.reset()
        self.assertEqual(self.health.snapshot(), {})
        with self.assertRaises(sh.InvalidSourceError):
            self.health.record_success("")
        with self.assertRaises(sh.InvalidSourceError):
            self.health.record_success("rss", duration_ms=-1)
        # 自定义通道名可用（等）
        self.assertEqual(self.health.record_success("push")["channel"], "push")


class DefaultPathTests(unittest.TestCase):
    def test_paths_next_to_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = os.path.join(tmp, "config.json")
            self.assertEqual(sh.default_user_sources_path(config_path=config),
                             os.path.join(tmp, "user_sources.json"))
            self.assertEqual(sh.default_health_path(config_path=config),
                             os.path.join(tmp, "data", "channel_health.json"))
            store = sh.UserSourcesStore(config_path=config)
            store.add_source("甲", "https://a.example.com/feed")
            self.assertTrue(os.path.exists(os.path.join(tmp, "user_sources.json")))

    def test_env_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"AIHOT_DESK_HOME": tmp}):
                self.assertEqual(sh.default_user_sources_path(),
                                 os.path.join(tmp, "user_sources.json"))


if __name__ == "__main__":
    unittest.main()
