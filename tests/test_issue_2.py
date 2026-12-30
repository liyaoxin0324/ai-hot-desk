"""Issue #2 回归测试：书架结构兼容与扫码后自动展示。"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import desk_core as core


class ShelfParsingTests(unittest.TestCase):
    def read(self, payload):
        with mock.patch.object(core, "http_get", return_value=(200, json.dumps(payload).encode())):
            return core.weread_shelf_mps(force=True)

    def test_flat_books(self):
        self.assertEqual(self.read({"books": [
            {"bookId": "MP_WXS_1", "title": "测试公众号"},
            {"bookId": "BOOK_1", "title": "电子书"},
        ]}), [{"id": "MP_WXS_1", "name": "测试公众号"}])

    def test_nested_books(self):
        self.assertEqual(self.read({"data": {"books": [
            {"bookId": "MP_WXS_2", "title": "嵌套公众号"},
        ]}}), [{"id": "MP_WXS_2", "name": "嵌套公众号"}])

    def test_fallback_fields_and_dedup(self):
        self.assertEqual(self.read({"bookList": [
            {"id": "MP_WXS_3", "name": "备用字段"},
            {"bookId": "MP_WXS_3", "title": "重复项"},
        ]}), [{"id": "MP_WXS_3", "name": "备用字段"}])

    def test_empty_shelf_is_valid(self):
        self.assertEqual(self.read({"books": [], "synckey": 1}), [])

    def test_auth_error_is_not_reported_as_empty(self):
        with mock.patch.object(core, "http_get", return_value=(200, b'{"errCode": -2012, "errMsg": "LOGIN ERR"}')):
            with self.assertRaisesRegex(RuntimeError, "Cookie"):
                core.weread_shelf_mps(force=True)


class ScanDisplayTests(unittest.TestCase):
    def test_existing_cookie_automatically_populates_list(self):
        try:
            import tkinter as tk
            import desktop_app as app_mod
        except ImportError:
            self.skipTest("当前 Python 未安装 tkinter")

        class FakeSession:
            def __init__(self):
                self.stop_event = core.threading.Event()
            def stop(self):
                self.stop_event.set()
            def start(self):
                return "uid", "https://weread.qq.com/web/confirm?uid=test"
            def check_once(self, timeout=40):
                return {"state": "waiting"}

        with tempfile.TemporaryDirectory() as tmp:
            root = tk.Tk()
            root.withdraw()
            app = app_mod.App.__new__(app_mod.App)
            app.root = root
            app.refresh_ui = lambda: None
            errors = []
            checks = []

            def verify():
                try:
                    dialogs = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)]
                    self.assertEqual(len(dialogs), 1)
                    lists = [w for w in dialogs[0].winfo_children()[0].winfo_children()]
                    # 查找页签下实际加载的公众号条目。
                    found = []
                    def walk(w):
                        for child in w.winfo_children():
                            if isinstance(child, tk.Listbox) and child.size():
                                found.extend(child.get(0, "end"))
                            walk(child)
                    walk(dialogs[0])
                    self.assertIn("自动展示测试号", found)
                    checks.append(True)
                except Exception as e:
                    errors.append(e)
                finally:
                    root.destroy()

            with mock.patch.object(core, "DB_PATH", os.path.join(tmp, "desk.db")), \
                 mock.patch.object(core, "get_cfg", return_value={"weread_cookie": "test=1"}), \
                 mock.patch.object(core, "weread_shelf_mps", return_value=[{"id": "MP_WXS_99", "name": "自动展示测试号"}]), \
                 mock.patch.object(app_mod, "WereadQRLogin", FakeSession):
                core.init_db()
                app.add_mp_dialog(4)  # v1.6.3：扫码页签为可选第 5 页，默认打开免登录搜索页
                root.after(1500, verify)
                root.mainloop()
            if errors:
                raise errors[0]
            self.assertEqual(checks, [True])


if __name__ == "__main__":
    unittest.main()
