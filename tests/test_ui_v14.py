"""界面结构验收：视图分段控件、社会热搜视图、日志弹窗、公众号链接页签按钮。"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import desk_core as core


def _build_app(tmpdir):
    try:
        import tkinter as tk
        import desktop_app as app_mod
    except ImportError:
        raise unittest.SkipTest("当前 Python 未安装 tkinter")
    core.DB_PATH = os.path.join(tmpdir, "desk.db")
    core.init_db()
    root = tk.Tk()
    root.withdraw()
    cfg = {"deepseek_api_key": "sk-test", "schedule_mode": "daily", "daily_time": "08:00",
           "deepseek_model": "deepseek-chat", "deepseek_base_url": "https://api.deepseek.com/v1"}
    with mock.patch.object(core, "get_cfg", return_value=cfg):
        app = app_mod.App(root)
        root.update()
    return root, app, app_mod


class UiStructureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root, self.app, self.app_mod = _build_app(self.tmp.name)

    def tearDown(self):
        try:
            self.root.destroy()
        except Exception:
            pass
        self.tmp.cleanup()

    def test_view_segments_include_social_hot(self):
        labels = [b.cget("text") for b, _ in self.app._view_buttons]
        self.assertIn("社会热搜", labels)
        self.assertIn("关键词", labels)
        self.assertEqual(len(labels), 10)  # v1.6.4 新增✓已读视图
        self.assertIn("🕐 稍后读", labels)

    def test_social_view_returns_only_social_rows(self):
        core.insert_articles([
            {"id": "social:1", "source": "微博热搜", "source_type": "social", "title": "热搜一",
             "url": "https://s.weibo.com/", "published": "2026-12-29 10:00", "summary": "s", "body": "b",
             "created_at": core.now_cst().isoformat(timespec="seconds"), "heat": 100},
            {"id": "rss:1", "source": "机器之心", "source_type": "rss", "title": "图文一",
             "url": "https://a.com", "published": "2026-12-29 10:00", "summary": "s", "body": "b",
             "created_at": core.now_cst().isoformat(timespec="seconds")},
        ])
        self.app.set_view("社会热搜新闻")
        rows = self.app.query_articles()
        self.assertTrue(rows)
        self.assertTrue(all(r[8] == "social" for r in rows))

    def test_log_moved_to_popup(self):
        self.assertIsNone(self.app.logbox)
        self.app.open_log_window()
        self.root.update()
        win = getattr(self.app, "_log_win", None)
        self.assertIsNotNone(win)
        self.assertTrue(win.winfo_exists())
        self.assertIsNotNone(getattr(self.app, "_log_text_widget", None))

    def test_mp_dialog_link_tab_has_action_buttons(self):
        import tkinter as tk
        self.app.add_mp_dialog(1)
        self.root.update()
        dialogs = [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]
        self.assertEqual(len(dialogs), 1)
        texts = []

        def walk(w):
            for child in w.winfo_children():
                try:
                    t = child.cget("text")
                    if isinstance(t, str):
                        texts.append(t)
                except Exception:
                    pass
                walk(child)
        walk(dialogs[0])
        for need in ("读取原文", "浏览器打开原文", "打开公众号主页", "复制公众号 ID"):
            self.assertIn(need, texts)


if __name__ == "__main__":
    unittest.main()
