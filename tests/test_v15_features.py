"""v1.5.0 功能验收：系统托盘、本地模型探测、关键词订阅、公众号搜索。"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import desk_core as core
import platform_utils


class PlatformUtilsTests(unittest.TestCase):
    def test_platform_detection(self):
        self.assertIn(platform_utils.PLATFORM_NAME, ("Windows", "macOS", "Linux"))
        self.assertTrue(platform_utils.default_data_dir())

    def test_autostart_toggle_is_safe(self):
        # 只验证接口存在且可调用（不真的改系统设置）
        self.assertTrue(hasattr(platform_utils, "autostart_enable"))
        self.assertTrue(hasattr(platform_utils, "autostart_disable"))
        self.assertIsInstance(platform_utils.autostart_enabled(), bool)

    def test_beep_never_raises(self):
        self.assertIsInstance(platform_utils.beep(), bool)


class LocalModelTests(unittest.TestCase):
    def test_detect_local_models_handles_no_service(self):
        models, msg = core.detect_local_models("http://127.0.0.1:59999/v1")
        self.assertEqual(models, [])
        self.assertTrue(msg)

    def test_detect_local_models_parses_ollama_tags(self):
        payload = {"models": [{"name": "qwen2.5:3b"}]}
        with mock.patch.object(core, "_local_opener") as op:
            resp = mock.MagicMock()
            resp.read.return_value = json.dumps(payload).encode()
            ctx = op.return_value.open.return_value
            ctx.__enter__.return_value = resp
            models, msg = core.detect_local_models("http://127.0.0.1:11434/v1")
        self.assertIn("qwen2.5:3b", models)

    def test_llm_endpoint_switches_provider(self):
        with mock.patch.object(core, "get_cfg", return_value={
                "llm_provider": "ollama", "local_base_url": "http://127.0.0.1:11434/v1",
                "local_model": "qwen2.5:3b"}):
            url, model, key, is_local = core._llm_endpoint()
        self.assertTrue(url.endswith("/chat/completions"))
        self.assertEqual(model, "qwen2.5:3b")
        self.assertTrue(is_local)


class KeywordTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._db = core.DB_PATH
        core.DB_PATH = os.path.join(self.tmp.name, "desk.db")
        core.init_db()
        self.cfg = {"keywords": ["具身智能", "芯片"], "keyword_enabled": True}
        patcher = mock.patch.object(core, "get_cfg", return_value=self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        core.DB_PATH = self._db
        self.tmp.cleanup()

    def test_match_keywords(self):
        self.assertEqual(core.match_keywords("英伟达发布新一代具身智能芯片"), ["具身智能", "芯片"])
        self.assertEqual(core.match_keywords("无关内容"), [])

    def test_insert_marks_keyword_hit_and_selects(self):
        core.insert_articles([{
            "id": "rss:kw", "source": "测试", "source_type": "rss", "title": "具身智能新品发布",
            "url": "https://x", "published": "2026-12-29 10:00", "summary": "芯片进展", "body": "b",
            "created_at": core.now_cst().isoformat(timespec="seconds"),
        }])
        import sqlite3
        conn = sqlite3.connect(core.DB_PATH)
        row = conn.execute("SELECT kw_hit, selected FROM articles WHERE id='rss:kw'").fetchone()
        conn.close()
        self.assertIn("具身智能", row[0])
        self.assertEqual(row[1], 1)


class MpSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._db = core.DB_PATH
        core.DB_PATH = os.path.join(self.tmp.name, "desk.db")
        core.init_db()

    def tearDown(self):
        core.DB_PATH = self._db
        self.tmp.cleanup()

    def test_search_matches_local_subscriptions(self):
        core.add_mp_records([{"id": "MP_WXS_1", "name": "卡码大模型", "tier": "T1_5"}])
        with mock.patch.object(core, "weread_shelf_mps", side_effect=RuntimeError("无 Cookie")), \
             mock.patch.object(core, "_sogou_mp_search", return_value=[]):
            results, errors = core.search_mp_by_name("大模型")
        self.assertTrue(any(r["name"] == "卡码大模型" for r in results))
        self.assertTrue(results[0]["source"] == "已订阅")

    def test_parse_mp_home_url_extracts_biz(self):
        html = "<script>var biz = 'MzA5NjY0MTk0MA==';</script>"
        with mock.patch.object(core, "http_get", return_value=(200, html.encode())), \
             mock.patch.object(core, "weread_headers", return_value={}):
            rec = core.parse_mp_home_url("https://mp.weixin.qq.com/mp/profile_ext?action=home")
        self.assertTrue(rec["id"].startswith("MP_WXS_"))
        self.assertIn("profile_ext", rec["home"])


class TrayTests(unittest.TestCase):
    def test_tray_module_exposes_facade(self):
        import tray
        self.assertTrue(hasattr(tray.TrayIcon, "add"))
        self.assertTrue(hasattr(tray.TrayIcon, "remove"))
        self.assertTrue(hasattr(tray.TrayIcon, "notify"))

    def test_menu_command_ids_are_unique(self):
        import tray
        ids = [tray.MENU_SHOW, tray.MENU_COLLECT, tray.MENU_REPORT, tray.MENU_QUIT]
        self.assertEqual(len(ids), len(set(ids)))


if __name__ == "__main__":
    unittest.main()
