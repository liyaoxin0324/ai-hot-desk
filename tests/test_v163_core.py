# -*- coding: utf-8 -*-
"""v1.6.3 desk_core：周报统一 HTML / 公众号免微信读书登录 / 微信推送开关。

全部 mock，不联网：书架、搜狗、http_get、推送 opener 均注入假实现。
"""
import base64
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import urllib.parse
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("AIHOT_DESK_HOME", tempfile.mkdtemp(prefix="aihot-v163-"))

import desk_core as core  # noqa: E402

BIZ = base64.b64encode(b"3096641940").decode()  # __biz 形态（数字 ID 的 base64）


class FakeResp:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeOpener:
    """记录请求并返回预设 JSON；payload 为 Exception 时模拟网络失败。"""

    def __init__(self, payload):
        self.payload = payload
        self.requests = []

    def open(self, req, timeout=None):
        self.requests.append(req)
        if isinstance(self.payload, Exception):
            raise self.payload
        return FakeResp(self.payload)


class CoreCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self._db, self._report = core.DB_PATH, core.REPORT_DIR
        core.DB_PATH = os.path.join(self.tmp.name, "desk.db")
        core.REPORT_DIR = os.path.join(self.tmp.name, "reports")
        os.makedirs(core.REPORT_DIR, exist_ok=True)
        core.init_db()

    def tearDown(self):
        core.DB_PATH, core.REPORT_DIR = self._db, self._report
        self.tmp.cleanup()

    def cfg(self, **kw):
        base = dict(core.DEFAULT_CFG)
        base.update(kw)
        return mock.patch.object(core, "get_cfg", return_value=base)

    def mp_rows(self):
        conn = sqlite3.connect(core.DB_PATH)
        rows = conn.execute(
            "SELECT id,name,tier,wechat_id,enabled FROM mps ORDER BY id").fetchall()
        conn.close()
        return rows


class WeeklyReportTests(CoreCase):
    MD = "# AI 热点趋势周报\n\n## 趋势\n\n- [示例](https://example.com/a)\n"

    def test_default_generates_html_only_and_returns_html_path(self):
        path = core.make_weekly_report(self.MD, "2026-12-29")
        self.assertTrue(path.endswith("weekly-2026-12-29.html"))
        self.assertTrue(os.path.exists(path))
        self.assertFalse(os.path.exists(
            os.path.join(core.REPORT_DIR, "weekly-2026-12-29.md")))
        with open(path, encoding="utf-8") as f:
            self.assertIn("示例", f.read())

    def test_export_markdown_optional(self):
        path = core.make_weekly_report(self.MD, "2026-12-29", export_markdown=True)
        self.assertTrue(path.endswith(".html"))
        md = os.path.join(core.REPORT_DIR, "weekly-2026-12-29.md")
        self.assertTrue(os.path.exists(md))
        md2 = core.export_weekly_markdown("# 另一份周报\n", "2026-12-30")
        self.assertTrue(md2.endswith("weekly-2026-12-30.md"))
        with open(md2, encoding="utf-8") as f:
            self.assertIn("另一份周报", f.read())

    def test_md_text_none_auto_generates(self):
        fake = mock.Mock()
        fake.weekly_report_text.return_value = "# AI 热点周报（自动）\n\n- 本周共收录 **3** 条\n"
        with mock.patch.object(core, "_search_trends", fake):
            path = core.make_weekly_report(None, "2026-12-29")
        fake.weekly_report_text.assert_called_once()
        with open(path, encoding="utf-8") as f:
            self.assertIn("自动", f.read())

    def test_make_weekly_report_html_compat(self):
        path = core.make_weekly_report_html(self.MD, "2026-12-29")
        self.assertTrue(os.path.exists(path))
        path2 = core.make_weekly_report_html(self.MD)  # 旧一参调用
        self.assertTrue(path2.endswith(".html"))


class MpNoLoginTests(CoreCase):
    def test_search_without_cookie_skips_shelf_and_guides(self):
        core.add_mp_records([{"id": "MP_WXS_1", "name": "大模型日报"}])
        shelf = mock.Mock(side_effect=AssertionError("未登录不应调用书架"))
        sogou = mock.Mock(return_value=[
            {"name": "大模型观察", "wechat_id": "damoxing_guancha", "source": "搜狗微信"}])
        with self.cfg(weread_cookie=""), \
                mock.patch.object(core, "weread_shelf_mps", shelf), \
                mock.patch.object(core, "_sogou_mp_search", sogou):
            results, errors = core.search_mp_by_name("大模型")
        shelf.assert_not_called()
        sogou.assert_called_once()
        names = [r["name"] for r in results]
        self.assertIn("大模型日报", names)      # 已订阅仍查
        self.assertIn("大模型观察", names)      # 搜狗仍查
        self.assertTrue(errors and errors[0].startswith("提示："))
        self.assertIn("未配置微信读书登录", errors[0])
        self.assertNotIn("书架读取失败", "；".join(errors))
        sogou_rec = next(r for r in results if r["source"] == "搜狗微信")
        self.assertEqual(sogou_rec["wechat_id"], "damoxing_guancha")
        self.assertTrue(sogou_rec["pending"])

    def test_search_detailed_guidance(self):
        with self.cfg(weread_cookie="  "), \
                mock.patch.object(core, "weread_shelf_mps",
                                  side_effect=AssertionError("不应调用")), \
                mock.patch.object(core, "_sogou_mp_search", return_value=[]):
            out = core.search_mp_by_name_detailed("任意")
        self.assertFalse(out["weread_configured"])
        self.assertTrue(out["guidance"].startswith("提示："))
        self.assertEqual(out["notice"], out["guidance"])

    def test_search_with_cookie_still_uses_shelf(self):
        shelf = mock.Mock(return_value=[{"id": "MP_WXS_9", "name": "书架大模型"}])
        with self.cfg(weread_cookie="wr_skey=fake"), \
                mock.patch.object(core, "weread_shelf_mps", shelf), \
                mock.patch.object(core, "_sogou_mp_search", return_value=[]):
            results, errors = core.search_mp_by_name("大模型")
        shelf.assert_called_once()
        self.assertIn("书架大模型", [r["name"] for r in results])
        self.assertFalse(any(e.startswith("提示：") for e in errors))

    def test_parse_home_url_without_cookie_no_cover_call(self):
        url = f"https://mp.weixin.qq.com/mp/profile_ext?action=home&__biz={BIZ}"
        http = mock.Mock(side_effect=AssertionError("带 __biz 且未登录不应联网"))
        with self.cfg(weread_cookie=""), mock.patch.object(core, "http_get", http):
            rec = core.parse_mp_home_url(url)
        http.assert_not_called()
        self.assertEqual(rec["id"], "MP_WXS_3096641940")
        self.assertEqual(rec["name"], "公众号_3096641940")  # 名称降级
        self.assertTrue(rec["guidance"].startswith("提示："))

    def test_parse_home_url_name_from_public_page(self):
        page = (f"<script>var biz = '{BIZ}'; var nickname = '公开页名称';</script>")
        with self.cfg(weread_cookie=""), \
                mock.patch.object(core, "http_get",
                                  return_value=(200, page.encode())) as http:
            rec = core.parse_mp_home_url(
                "https://mp.weixin.qq.com/mp/profile_ext?action=home")
        self.assertEqual(rec["name"], "公开页名称")
        for call in http.call_args_list:
            self.assertNotIn("weread.qq.com", call.args[0])

    def test_extract_from_url_without_cookie_no_cover_call(self):
        page = (f"<script>var biz = '{BIZ}';</script>"
                "<span id=\"js_name\">文章里的号</span>")
        with self.cfg(weread_cookie=""), \
                mock.patch.object(core, "http_get",
                                  return_value=(200, page.encode())) as http:
            rec = core.extract_mp_from_url("https://mp.weixin.qq.com/s/abc123")
        self.assertEqual(rec["id"], "MP_WXS_3096641940")
        self.assertEqual(rec["name"], "文章里的号")
        for call in http.call_args_list:
            self.assertNotIn("weread.qq.com", call.args[0])

    def test_extract_without_name_degrades_without_cover(self):
        page = f"<script>var biz = '{BIZ}';</script><p>正文</p>"
        with self.cfg(weread_cookie=""), \
                mock.patch.object(core, "http_get",
                                  return_value=(200, page.encode())) as http:
            rec = core.extract_mp_from_url("https://mp.weixin.qq.com/s/abc123")
        self.assertEqual(rec["name"], "公众号_3096641940")
        self.assertEqual(http.call_count, 1)  # 只取文章页，不调 cover


class AddMpManualTests(CoreCase):
    def test_mp_wxs_and_pure_digits_and_biz(self):
        r1 = core.add_mp_manual("甲号", "MP_WXS_111")
        self.assertEqual((r1["id"], r1["enabled"], r1["pending"]),
                         ("MP_WXS_111", 1, False))
        r2 = core.add_mp_manual("乙号", "222")
        self.assertEqual(r2["id"], "MP_WXS_222")
        r3 = core.add_mp_manual("丙号", BIZ)
        self.assertEqual(r3["id"], "MP_WXS_3096641940")
        r4 = core.add_mp_manual("丁号", f"__biz={BIZ}")
        self.assertEqual(r4["id"], "MP_WXS_3096641940")
        self.assertFalse(r4["added"])  # 已存在不重复

    def test_wechat_id_saved_pending_not_collected(self):
        rec = core.add_mp_manual("搜狗来的号", "sogou_wechat_id")
        self.assertEqual(rec["id"], "WECHAT_sogou_wechat_id")
        self.assertEqual(rec["wechat_id"], "sogou_wechat_id")
        self.assertEqual(rec["enabled"], 0)
        self.assertTrue(rec["pending"])
        self.assertIn("待补全", rec["guidance"])
        self.assertIn(("WECHAT_sogou_wechat_id", "搜狗来的号", rec["tier"],
                       "sogou_wechat_id", 0), self.mp_rows())
        # 采集口径 enabled=1：待补全不参与
        conn = sqlite3.connect(core.DB_PATH)
        ids = [r[0] for r in conn.execute("SELECT id FROM mps WHERE enabled=1")]
        conn.close()
        self.assertNotIn("WECHAT_sogou_wechat_id", ids)

    def test_pending_completed_by_real_id_same_name(self):
        core.add_mp_manual("待补号", "daibu_wechat")
        rec = core.add_mp_manual("待补号", "MP_WXS_333", wechat_id="daibu_wechat")
        self.assertEqual(rec["id"], "MP_WXS_333")
        self.assertEqual(rec["enabled"], 1)
        self.assertNotIn("WECHAT_daibu_wechat", [r[0] for r in self.mp_rows()])

    def test_add_mp_records_wechat_id_enabled_and_migration(self):
        # 旧库：无 wechat_id 列
        old = os.path.join(self.tmp.name, "old.db")
        conn = sqlite3.connect(old)
        conn.execute("CREATE TABLE mps (id TEXT PRIMARY KEY, name TEXT,"
                     " tier TEXT DEFAULT 'T2', enabled INTEGER DEFAULT 1)")
        conn.execute("INSERT INTO mps VALUES('MP_WXS_1','旧号','T2',1)")
        conn.commit(); conn.close()
        with mock.patch.object(core, "DB_PATH", old):
            n = core.add_mp_records([
                {"id": "WECHAT_wx1", "name": "待补", "wechat_id": "wx1", "enabled": 0},
                {"id": "MP_WXS_2", "name": "新号"}])  # 旧三字段兼容
            self.assertEqual(n, 2)
            conn = sqlite3.connect(old)
            cols = {r[1] for r in conn.execute("PRAGMA table_info(mps)")}
            rows = conn.execute(
                "SELECT id,wechat_id,enabled FROM mps ORDER BY id").fetchall()
            conn.close()
        self.assertIn("wechat_id", cols)
        self.assertIn(("MP_WXS_1", "", 1), rows)       # 旧数据保留
        self.assertIn(("WECHAT_wx1", "wx1", 0), rows)

    def test_invalid_manual_input(self):
        with self.assertRaises(ValueError):
            core.add_mp_manual("", "MP_WXS_1")
        with self.assertRaises(ValueError):
            core.add_mp_manual("某号", "  ")


def daily_md(n=12):
    lines = ["# AI 热点日报 · 2026-12-29", "", "## 今日必读 TOP 10", ""]
    for i in range(1, n + 1):
        lines.append(f"{i}. [标题{i}](https://example.com/{i})　`9.0分` · 源{i}")
        lines.append(f"   摘要{i}说明")
        lines.append("")
    return "\n".join(lines)


class WechatPushTests(CoreCase):
    def push_cfg(self, **kw):
        base = {"push_wechat_enabled": True, "push_on_report_generated": True,
                "push_wechat_channel": "serverchan", "push_wechat_key": "FAKEKEY"}
        base.update(kw)
        return base

    def test_defaults(self):
        self.assertTrue(core.DEFAULT_CFG["push_wechat_enabled"])
        self.assertTrue(core.DEFAULT_CFG["push_on_report_generated"])

    def test_content_title_summary_top10_links(self):
        links = core.extract_report_links(daily_md(12))
        self.assertEqual(len(links), 10)
        self.assertEqual(links[0]["summary"], "摘要1说明")
        content = core.build_wechat_push_content(
            "AI 热点日报 2026-12-29（12 条精选）", daily_md(12), count=12)
        self.assertIn("AI 热点日报 2026-12-29", content)
        self.assertIn("[标题1](https://example.com/1)", content)
        self.assertIn("摘要1说明", content)
        self.assertIn("https://example.com/10", content)
        self.assertNotIn("https://example.com/11", content)  # 只推前 10

    def test_payloads_three_channels(self):
        sc = core.build_wechat_payload("serverchan", "K1", "标题", "正文")
        self.assertIn("sctapi.ftqq.com/K1.send", sc["url"])
        form = urllib.parse.parse_qs(sc["data"].decode())
        self.assertEqual(form["title"], ["标题"])
        pp = core.build_wechat_payload("pushplus", "K2", "标题", "正文")
        self.assertEqual(json.loads(pp["data"])["template"], "markdown")
        wc = core.build_wechat_payload(
            "wecom", "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=K3",
            "标题", "正文")
        self.assertEqual(json.loads(wc["data"])["msgtype"], "markdown")
        with self.assertRaises(ValueError):
            core.build_wechat_payload("nope", "K", "t", "c")

    def test_disabled_switches_skip_without_network(self):
        opener = FakeOpener({"code": 0, "data": {"errno": 0}})
        ok, msg = core.push_daily_report_remote(
            "2026-12-29", 3, opener=opener, md_text=daily_md(),
            cfg=self.push_cfg(push_wechat_enabled=False))
        self.assertTrue(ok)
        self.assertIn("总开关已关闭", msg)
        ok, msg = core.push_daily_report_remote(
            "2026-12-29", 3, opener=opener, md_text=daily_md(),
            cfg=self.push_cfg(push_on_report_generated=False))
        self.assertTrue(ok)
        self.assertIn("自动微信推送已关闭", msg)
        self.assertEqual(opener.requests, [])

    def test_empty_channel_no_push_missing_key_fails(self):
        opener = FakeOpener({"code": 0})
        ok, msg = core.push_daily_report_remote(
            "2026-12-29", 3, opener=opener, md_text=daily_md(),
            cfg=self.push_cfg(push_wechat_channel="", push_wechat_key=""))
        self.assertTrue(ok)
        self.assertIn("未选择推送渠道", msg)
        ok, msg = core.push_daily_report_remote(
            "2026-12-29", 3, opener=opener, md_text=daily_md(),
            cfg=self.push_cfg(push_wechat_key=""))
        self.assertFalse(ok)
        self.assertIn("未填写", msg)
        self.assertEqual(opener.requests, [])

    def test_push_success_sends_summary_not_full_text(self):
        opener = FakeOpener({"code": 0, "data": {"errno": 0}})
        ok, msg = core.push_daily_report_remote(
            "2026-12-29", 12, opener=opener, md_text=daily_md(12),
            cfg=self.push_cfg())
        self.assertTrue(ok, msg)
        self.assertEqual(len(opener.requests), 1)
        form = urllib.parse.parse_qs(opener.requests[0].data.decode())
        desp = form["desp"][0]
        self.assertIn("https://example.com/1", desp)
        self.assertNotIn("https://example.com/12", desp)

    def test_push_failure_explicit_and_key_not_leaked(self):
        opener = FakeOpener(RuntimeError("boom https://sctapi.ftqq.com/FAKEKEY.send"))
        ok, msg = core.push_daily_report_remote(
            "2026-12-29", 3, opener=opener, md_text=daily_md(),
            cfg=self.push_cfg())
        self.assertFalse(ok)
        self.assertIn("推送失败", msg)
        self.assertNotIn("FAKEKEY", msg)
        bad = FakeOpener({"code": 400, "message": "bad key"})
        ok, msg = core.push_daily_report_remote(
            "2026-12-29", 3, opener=bad, md_text=daily_md(), cfg=self.push_cfg())
        self.assertFalse(ok)
        self.assertIn("返回异常", msg)

    def test_send_wechat_test(self):
        opener = FakeOpener({"code": 200})
        # 自动推送关着也能手动测试
        ok, msg = core.send_wechat_test(
            opener=opener,
            cfg=self.push_cfg(push_wechat_channel="pushplus",
                              push_on_report_generated=False))
        self.assertTrue(ok, msg)
        self.assertEqual(len(opener.requests), 1)
        payload = json.loads(opener.requests[0].data.decode())
        self.assertIn("测试", payload["title"])
        # 总开关关着：明确失败、不发
        opener2 = FakeOpener({"code": 200})
        ok, msg = core.send_wechat_test(
            opener=opener2, cfg=self.push_cfg(push_wechat_enabled=False))
        self.assertFalse(ok)
        self.assertIn("总开关已关闭", msg)
        self.assertEqual(opener2.requests, [])
        # 未配置渠道：明确失败
        ok, msg = core.send_wechat_test(
            opener=FakeOpener({}), cfg=self.push_cfg(push_wechat_channel=""))
        self.assertFalse(ok)
        self.assertIn("尚未选择", msg)


if __name__ == "__main__":
    unittest.main()
