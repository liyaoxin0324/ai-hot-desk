"""v1.6.3 UI 回归：日报链接可点、周报默认 HTML、公众号免登录优先、生成后弹窗+微信。

源码回归不依赖显示环境；GUI 部分需 Xvfb/桌面（无 DISPLAY 时自动跳过）：
    xvfb-run -a python3 -m unittest tests.test_v163_ui -v
"""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import desk_core as core  # noqa: E402

with open(os.path.join(ROOT, "desktop_app.py"), encoding="utf-8") as _f:
    SRC = _f.read()


class SourceRegressionTests(unittest.TestCase):
    def test_report_links_widget_level_click(self):
        # 根因修复：disabled Text 上 tag_bind 不触发，改 widget 级点击按 tag 查 URL map
        self.assertNotIn(".tag_bind(", SRC)
        self.assertIn('t.bind("<Button-1>", _on_text_click)', SRC)
        self.assertIn('t.bind("<Motion>", _on_text_motion)', SRC)
        self.assertIn('"link_urls"', SRC)
        self.assertIn('getattr(platform_utils, "open_in_browser"', SRC)
        self.assertIn('"hand2"', SRC)
        # brief 缩进行的链接也解析（不再整行纯文本）
        self.assertIn('insert_inline(raw_line.strip(), ("brief",))', SRC)
        # 工具栏两行 + 窗口 minsize，防「打印 PDF」截断
        self.assertIn("bar_row1", SRC)
        self.assertIn("bar_row2", SRC)
        self.assertIn("win.minsize(760, 560)", SRC)
        self.assertIn('text="打印 PDF"', SRC)

    def test_weekly_defaults_to_html(self):
        self.assertIn("win.after(80, lambda: win.winfo_exists() and _open_html())", SRC)
        self.assertIn('text="打开 HTML 周报"', SRC)
        self.assertIn('text="导出 Markdown（可选）"', SRC)
        self.assertIn("export_weekly_markdown", SRC)
        self.assertIn("make_weekly_report_html", SRC)
        # 维护/费用保留在弹窗
        self.assertIn("数据库维护（清理日志+优化）", SRC)
        self.assertIn("LLM 费用", SRC)
        # 所有入口一致：菜单与工具栏都走 trends_dialog
        self.assertGreaterEqual(SRC.count("command=self.trends_dialog"), 2)

    def test_mp_tabs_no_login_first(self):
        labels = ["搜索公众号", "粘贴链接", "手动添加", "已订阅管理", "扫码同步（可选）"]  # v1.6.4 短标签防截断
        positions = [SRC.index(f'nb.add(tab_{name}, text="{label}")')
                     for name, label in zip(
                         ("search", "link", "name", "mgr", "qr"), labels)]
        self.assertEqual(positions, sorted(positions))
        # tab_index 语义：0 免登录搜索（主界面添加），3 已订阅管理，4 扫码（登录成功后）
        self.assertIn('text="＋ 添加公众号", command=lambda: self.add_mp_dialog(0)', SRC)
        self.assertIn('text="公众号管理", command=lambda: self.add_mp_dialog(3)', SRC)
        self.assertIn("self.add_mp_dialog(4)", SRC)
        # 手动添加接 core.add_mp_manual，支持 MP_WXS_/数字/biz/微信号
        self.assertIn('getattr(core, "add_mp_manual", None)', SRC)
        self.assertIn("MP_WXS_/数字/biz/微信号", SRC)
        # add_found 的 sel[i] bug 已修
        self.assertIn("found_records.get(i)", SRC)
        self.assertNotIn("sel[i]", SRC)
        # 文案不再把扫码当唯一/推荐路径
        self.assertNotIn("微信扫码·勾选公众号（推荐）", SRC)
        self.assertNotIn("微信扫码授权（推荐）", SRC)
        self.assertIn("未登录微信读书", SRC)

    def test_report_generated_dialog_and_wechat(self):
        self.assertIn("def _on_report_generated", SRC)
        self.assertIn('text="打开 HTML 日报"', SRC)
        self.assertIn("_maybe_push_report_wechat", SRC)
        self.assertIn("push_on_report_generated", SRC)
        self.assertIn("push_wechat_enabled", SRC)
        self.assertIn("threading.Thread(target=job, daemon=True).start()", SRC)
        # 防重复登记
        self.assertIn("_report_push_inflight", SRC)
        self.assertIn("_mark_report_pushed", SRC)
        # 手动/重新生成/定时统一弹窗
        self.assertIn('_on_report_generated(ds, n, "手动生成")', SRC)
        self.assertIn('_on_report_generated(ds, n, "重新生成")', SRC)
        self.assertIn('"定时生成", already_pushed=True', SRC)
        # 设置页开关 + 测试按钮文案 + 失败弹窗 + SendKey 说明
        self.assertIn("微信推送总开关", SRC)
        self.assertIn("日报生成后自动推送到微信", SRC)
        self.assertIn("保存并测试微信推送（生成今日日报并推送，不重新采集）", SRC)
        self.assertIn('messagebox.showerror("微信推送测试失败"', SRC)
        self.assertIn("Server酱 SendKey", SRC)


def _walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from _walk(child)


def _texts(widget):
    out = []
    for w in _walk(widget):
        try:
            t = w.cget("text")
        except Exception:
            continue
        if isinstance(t, str) and t:
            out.append(t)
    return out


def _button(widget, text):
    for w in _walk(widget):
        try:
            if w.cget("text") == text:
                return w
        except Exception:
            continue
    return None


class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import tkinter as tk
            import desktop_app as app_mod
        except ImportError:
            raise unittest.SkipTest("当前 Python 未安装 tkinter")
        cls.tk, cls.app_mod = tk, app_mod
        cls.tmp = tempfile.TemporaryDirectory()
        cls.cfg = {"deepseek_api_key": "sk-test", "schedule_mode": "daily",
                   "daily_time": "08:00", "weread_cookie": "",
                   "push_wechat_enabled": True, "push_on_report_generated": True,
                   "push_wechat_channel": "", "push_wechat_key": ""}
        cls.patchers = [
            mock.patch.object(core, "DB_PATH", os.path.join(cls.tmp.name, "desk.db")),
            mock.patch.object(core, "REPORT_DIR", cls.tmp.name),
            mock.patch.object(core, "get_cfg", return_value=cls.cfg),
            mock.patch.object(core, "log", lambda *a, **k: None),
        ]
        for p in cls.patchers:
            p.start()
        core.init_db()
        try:
            cls.root = tk.Tk()
        except Exception as e:
            for p in cls.patchers:
                p.stop()
            raise unittest.SkipTest(f"无可用显示环境（需 Xvfb）：{e}")
        cls.root.withdraw()
        cls.app = app_mod.App(cls.root)
        cls.root.update()

    @classmethod
    def tearDownClass(cls):
        try:
            cls.root.destroy()
        except Exception:
            pass
        for p in cls.patchers:
            p.stop()
        cls.tmp.cleanup()

    def tearDown(self):
        for w in list(self.root.winfo_children()):
            if isinstance(w, self.tk.Toplevel):
                try:
                    w.destroy()
                except Exception:
                    pass
        self.root.update()
        self.cfg.update({"push_wechat_channel": "", "push_wechat_key": "",
                         "push_wechat_enabled": True,
                         "push_on_report_generated": True, "weread_cookie": ""})
        self.app._report_push_inflight.clear()
        self.app._report_push_last.clear()

    def pump(self, cond, timeout=4.0):
        """跑 mainloop 等待跨线程 after 回调（update+sleep 处理不了 worker 线程投递的 after）。"""
        def safe_cond():
            try:
                return bool(cond())
            except Exception:
                return False
        if safe_cond():
            return True
        result = {"ok": False}
        deadline = time.time() + timeout

        def check():
            if safe_cond() or time.time() >= deadline:
                result["ok"] = safe_cond()
                self.root.quit()
            else:
                self.root.after(20, check)

        self.root.after(20, check)
        self.root.mainloop()
        return result["ok"]

    def test_report_preview_links_clickable(self):
        ds = "2026-12-29"
        md = ("# AI 热点日报 · 2026-12-29\n\n"
              "1. [标题链接](https://example.com/title)　`9.0分` · 测试源\n"
              "   简报里有[简报链接](https://example.com/brief)可点\n"
              "   裸链接 https://example.com/bare 也可点。\n")
        with open(os.path.join(self.tmp.name, f"{ds}.md"), "w", encoding="utf-8") as f:
            f.write(md)
        with mock.patch.object(self.app_mod.platform_utils, "open_in_browser") as opener:
            self.app.view_report(ds)
            self.root.update()
            win = self.app._report_win
            self.assertEqual(tuple(win.minsize()), (760, 560))
            self.assertIn("打印 PDF", _texts(win))
            self.assertIn("打开 HTML 日报", _texts(win))
            text_w = next(w for w in _walk(win) if isinstance(w, self.tk.Text))
            self.assertEqual(str(text_w.cget("state")), "disabled")
            urls = set(self.app._report_link_urls.values())
            self.assertEqual(urls, {"https://example.com/title",
                                    "https://example.com/brief",
                                    "https://example.com/bare"})
            # 点击 brief 缩进行里的链接（disabled 状态下 widget 级点击）
            idx = text_w.search("简报链接", "1.0")
            self.assertTrue(idx)
            x, y, _w, _h = text_w.bbox(idx)
            text_w.event_generate("<Motion>", x=x + 2, y=y + 2)
            self.root.update()
            self.assertEqual(str(text_w.cget("cursor")), "hand2")
            text_w.event_generate("<Button-1>", x=x + 2, y=y + 2)
            self.root.update()
            opener.assert_called_once_with("https://example.com/brief")

    def test_weekly_dialog_auto_opens_html(self):
        with mock.patch.object(core, "make_weekly_report_html",
                               return_value="/tmp/weekly-test.html") as mk, \
             mock.patch.object(self.app_mod.platform_utils, "open_path") as opener:
            self.app.trends_dialog()
            self.assertTrue(self.pump(lambda: opener.called))
            mk.assert_called()
            opener.assert_called_with("/tmp/weekly-test.html")
            texts = _texts(self.app._weekly_win)
            for need in ("打开 HTML 周报", "导出 Markdown（可选）",
                         "数据库维护（清理日志+优化）", "数据占用", "归档90天前"):
                self.assertIn(need, texts)

    def test_mp_dialog_tab_order_and_default(self):
        self.app.add_mp_dialog(0)
        self.root.update()
        nb = self.app._mp_notebook
        labels = [nb.tab(t, "text").strip() for t in nb.tabs()]
        self.assertEqual(labels, ["搜索公众号", "粘贴链接", "手动添加",
                                  "已订阅管理", "扫码同步（可选）"])
        self.assertEqual(nb.index(nb.select()), 0)
        nb.select(3)
        self.root.update()
        self.assertEqual(nb.index(nb.select()), 3)

    def test_mp_manual_add_calls_core(self):
        self.app.add_mp_dialog(2)
        self.root.update()
        nb = self.app._mp_notebook
        tab = self.root.nametowidget(nb.tabs()[2])
        from tkinter import ttk
        entries = [w for w in _walk(tab) if isinstance(w, ttk.Entry)]
        entries[0].insert(0, "测试公众号")       # 名称
        entries[1].insert(0, "gh_test123")      # 微信号标识
        fake = mock.Mock(return_value={
            "id": "WECHAT_gh_test123", "name": "测试公众号", "pending": True,
            "message": "提示：仅凭微信号无法反查公众号 ID，已保存为待补全。"})
        with mock.patch.object(core, "add_mp_manual", fake, create=True):
            _button(tab, "手动添加").invoke()
            self.root.update()
        fake.assert_called_once_with("测试公众号", "gh_test123")
        out = next(w for w in _walk(tab) if isinstance(w, self.tk.Text))
        self.assertIn("待补全", out.get("1.0", "end"))

    def test_mp_search_add_found(self):
        self.app.add_mp_dialog(0)
        self.root.update()
        nb = self.app._mp_notebook
        tab = self.root.nametowidget(nb.tabs()[0])
        from tkinter import ttk
        entry = next(w for w in _walk(tab) if isinstance(w, ttk.Entry))
        entry.insert(0, "机器之心")
        results = [{"name": "机器之心", "id": "MP_WXS_123", "source": "搜狗微信",
                    "wechat_id": "almosthuman2014"}]
        with mock.patch.object(core, "search_mp_by_name", return_value=(results, [])), \
             mock.patch.object(core, "add_mp_records", return_value=1) as add:
            _button(tab, "搜索").invoke()
            tree = next(w for w in _walk(tab) if isinstance(w, ttk.Treeview))
            self.assertTrue(self.pump(lambda: bool(tree.get_children())))
            tree.selection_set(tree.get_children()[0])
            _button(tab, "添加选中").invoke()   # 旧 sel[i] 在此抛 TypeError
            self.root.update()
        add.assert_called_once()
        self.assertEqual(add.call_args[0][0][0]["id"], "MP_WXS_123")

    def test_generated_dialog_push_and_dedupe(self):
        self.cfg.update({"push_wechat_channel": "serverchan", "push_wechat_key": "SCT-test"})
        with mock.patch.object(core, "push_daily_report_remote",
                               return_value=(True, "Server酱推送成功")) as push:
            win = self.app._on_report_generated("2026-12-29", 3, "手动生成")
            self.assertIn("打开 HTML 日报", _texts(win))
            self.assertTrue(self.pump(lambda: push.called))
            self.assertEqual(push.call_count, 1)
            self.pump(lambda: any("Server酱推送成功" in t for t in _texts(win)))
            # 同一天短时间内再次生成：防重复，不再推送
            win2 = self.app._on_report_generated("2026-12-29", 3, "重新生成")
            self.root.update()
            self.assertEqual(push.call_count, 1)
            self.assertTrue(any("避免重复" in t for t in _texts(win2)))

    def test_generated_push_failure_shows_error(self):
        self.cfg.update({"push_wechat_channel": "serverchan", "push_wechat_key": "SCT-test"})
        with mock.patch.object(core, "push_daily_report_remote",
                               return_value=(False, "Server酱返回异常")), \
             mock.patch.object(self.app_mod.messagebox, "showerror") as showerror:
            self.app._on_report_generated("2026-12-28", 2, "手动生成")
            self.assertTrue(self.pump(lambda: showerror.called))
            self.assertIn("微信推送失败", showerror.call_args[0][0])

    def test_trigger_report_unified_dialog(self):
        with mock.patch.object(core, "make_daily_report",
                               return_value=(os.path.join(self.tmp.name, "x.md"), 5)):
            self.app.trigger_report()
            self.assertTrue(self.pump(
                lambda: getattr(self.app, "_report_done_win", None) is not None
                and self.app._report_done_win.winfo_exists()))
            self.assertIn("打开 HTML 日报", _texts(self.app._report_done_win))

    def test_schedule_dialog_push_switches(self):
        self.app.schedule_dialog()
        self.root.update()
        wins = [w for w in self.root.winfo_children()
                if isinstance(w, self.tk.Toplevel)]
        texts = []
        for w in wins:
            texts.extend(_texts(w))
        joined = "\n".join(texts)
        self.assertIn("微信推送总开关", joined)
        self.assertIn("日报生成后自动推送到微信", joined)
        self.assertIn("保存并测试微信推送（生成今日日报并推送，不重新采集）", joined)
        self.assertIn("Server酱 SendKey", joined)


if __name__ == "__main__":
    unittest.main()
