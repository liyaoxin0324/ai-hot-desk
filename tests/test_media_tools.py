import io, json, os, sys, tempfile, unittest, zipfile
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import media_tools as mt

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 64


def make_png(path, size=(400, 200), color=(200, 30, 30)):
    from PIL import Image
    Image.new("RGB", size, color).save(path, format="PNG")
    return path


class CoverCachePathTests(unittest.TestCase):
    def test_deterministic_and_url_sensitive(self):
        a = mt.cover_cache_path("https://x.com/a.jpg", "/tmp/c")
        self.assertEqual(a, mt.cover_cache_path("https://x.com/a.jpg", "/tmp/c"))
        self.assertNotEqual(a, mt.cover_cache_path("https://x.com/b.jpg", "/tmp/c"))
        self.assertTrue(a.endswith(".jpg"))

    def test_unknown_ext_falls_back_to_img(self):
        p = mt.cover_cache_path("https://x.com/cover?size=big", "/tmp/c")
        self.assertTrue(p.endswith(".img"))


class SniffTests(unittest.TestCase):
    def test_magic_numbers(self):
        self.assertEqual(mt.sniff_image_format(PNG_BYTES), "png")
        self.assertEqual(mt.sniff_image_format(JPEG_BYTES), "jpeg")
        self.assertEqual(mt.sniff_image_format(b"GIF89a" + b"\x00" * 10), "gif")
        self.assertEqual(mt.sniff_image_format(b"RIFF\x00\x00\x00\x00WEBPxx"), "webp")
        self.assertIsNone(mt.sniff_image_format(b"<html>404</html>"))
        self.assertIsNone(mt.sniff_image_format(b""))
        self.assertIsNone(mt.sniff_image_format(None))


class DownloadCoverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.cache = os.path.join(self.tmp.name, "covers")

    def test_download_success_and_cache_hit_skips_network(self):
        calls = []
        def opener(url, timeout):
            calls.append(url); return PNG_BYTES
        url = "https://example.com/pic.png"
        path = mt.download_cover(url, self.cache, opener=opener)
        self.assertEqual(path, mt.cover_cache_path(url, self.cache))
        with open(path, "rb") as f:
            self.assertEqual(f.read(), PNG_BYTES)
        # 第二次命中缓存，opener 不应再被调用
        self.assertEqual(mt.download_cover(url, self.cache, opener=opener), path)
        self.assertEqual(len(calls), 1)

    def test_file_like_opener(self):
        path = mt.download_cover("https://example.com/a.jpg", self.cache,
                                 opener=lambda u, t: io.BytesIO(JPEG_BYTES))
        self.assertTrue(path and os.path.isfile(path))

    def test_oversize_rejected_no_file_left(self):
        big = PNG_BYTES + b"\x00" * 5000
        path = mt.download_cover("https://example.com/a.png", self.cache,
                                 max_bytes=1024, opener=lambda u, t: big)
        self.assertIsNone(path)
        self.assertFalse(os.path.exists(
            mt.cover_cache_path("https://example.com/a.png", self.cache)))

    def test_bad_magic_and_network_error_and_bad_scheme(self):
        self.assertIsNone(mt.download_cover(
            "https://example.com/a.png", self.cache,
            opener=lambda u, t: b"<html>not image</html>"))
        def boom(u, t):
            raise OSError("network down")
        self.assertIsNone(mt.download_cover(
            "https://example.com/b.png", self.cache, opener=boom))
        self.assertIsNone(mt.download_cover(
            "file:///etc/passwd", self.cache, opener=lambda u, t: PNG_BYTES))
        self.assertIsNone(mt.download_cover("", self.cache))


@unittest.skipUnless(mt.HAS_PILLOW, "需要 Pillow")
class ThumbnailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.src = make_png(os.path.join(self.tmp.name, "src.png"))

    def test_thumbnail_exact_size_and_bytes(self):
        thumb = mt.load_cover_thumbnail(self.src, 80, 80)
        self.assertEqual(thumb.size, (80, 80))
        data = mt.load_cover_thumbnail(self.src, 80, 60, as_bytes=True)
        self.assertEqual(mt.sniff_image_format(data), "png")

    def test_missing_or_corrupt_returns_none(self):
        self.assertIsNone(mt.load_cover_thumbnail("/no/such.png", 80, 80))
        bad = os.path.join(self.tmp.name, "bad.png")
        with open(bad, "wb") as f:
            f.write(b"not an image at all")
        self.assertIsNone(mt.load_cover_thumbnail(bad, 80, 80))


class NoPillowDegradeTests(unittest.TestCase):
    def test_thumbnail_and_share_image_return_none_without_pillow(self):
        with mock.patch.object(mt, "Image", None), \
             mock.patch.object(mt, "ImageDraw", None), \
             mock.patch.object(mt, "ImageFont", None):
            self.assertFalse(mt.pillow_available())
            self.assertIsNone(mt.load_cover_thumbnail("x.png", 80, 80))
            self.assertIsNone(mt.make_share_image(
                "标题", "2026-12-29", [{"title": "a"}], "/tmp/nope.png"))


@unittest.skipUnless(mt.HAS_PILLOW, "需要 Pillow")
class ShareImageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.out = os.path.join(self.tmp.name, "share.png")

    def test_vertical_png_generated(self):
        items = [{"title": "国产大模型发布新版本，推理成本降一半", "score": 9.2,
                  "source": "机器之心"},
                 {"title": "机器人量产提速", "score": 8.0, "source": "36氪"},
                 ("元组条目也能用", 7.5)]
        result = mt.make_share_image("AI 热点日报", "2026-12-29", items, self.out)
        self.assertEqual(result, self.out)
        from PIL import Image
        with Image.open(self.out) as im:
            self.assertEqual(im.format, "PNG")
            self.assertEqual(im.width, 1080)
            self.assertGreaterEqual(im.height, im.width)  # 竖版

    def test_empty_items_still_generates(self):
        self.assertEqual(mt.make_share_image("日报", "2026-12-29", [], self.out),
                         self.out)
        self.assertTrue(os.path.getsize(self.out) > 0)


class PdfCommandTests(unittest.TestCase):
    def test_build_command(self):
        cmd = mt.build_pdf_command("/usr/bin/msedge", "/tmp/日报 report.html",
                                   "/tmp/out.pdf")
        self.assertEqual(cmd[0], "/usr/bin/msedge")
        self.assertIn("--headless", cmd)
        self.assertIn("--print-to-pdf=/tmp/out.pdf", cmd)
        self.assertTrue(cmd[-1].startswith("file://"))
        self.assertNotIn(" ", cmd[-1])  # URI 已编码空格

    def test_no_run_returns_command_without_executing(self):
        which = lambda name: "/fake/msedge" if name == "msedge" else None
        r = mt.html_to_pdf_via_browser("/tmp/a.html", "/tmp/a.pdf", which=which)
        self.assertTrue(r["ok"])
        self.assertEqual(r["browser"], "/fake/msedge")
        self.assertEqual(r["command"][0], "/fake/msedge")
        self.assertFalse(os.path.exists("/tmp/a.pdf"))  # 没真执行

    def test_no_browser_gives_fallback(self):
        r = mt.html_to_pdf_via_browser("/tmp/a.html", "/tmp/a.pdf",
                                       which=lambda name: None)
        # 本机若装了浏览器走安装路径探测，which 注入不影响那条路；
        # 只有确实找不到时才断言 fallback 结构
        if r["browser"] is None:
            self.assertFalse(r["ok"])
            self.assertIsNone(r["command"])
            self.assertIn("另存为 PDF", r["fallback"])


class RedactTests(unittest.TestCase):
    def test_recursive_redaction_and_original_untouched(self):
        config = {
            "api_key": "sk-abcdefghijklmnop1234",
            "llm": {"token": "tok123", "model": "deepseek", "nested": [
                {"password": "hunter2"}, {"cookie": "session=abc"}]},
            "note": "请求头 Bearer abc.def.ghi 已配置",
            "empty_secret": "",
            "monkey": "不是敏感字段",  # 含 key 子串但不应误伤
        }
        out = mt.redact_config(config)
        self.assertEqual(out["api_key"], mt.REDACTED)
        self.assertEqual(out["llm"]["token"], mt.REDACTED)
        self.assertEqual(out["llm"]["model"], "deepseek")
        self.assertEqual(out["llm"]["nested"][0]["password"], mt.REDACTED)
        self.assertEqual(out["llm"]["nested"][1]["cookie"], mt.REDACTED)
        self.assertNotIn("abc.def.ghi", out["note"])
        self.assertEqual(out["empty_secret"], "")
        self.assertEqual(out["monkey"], "不是敏感字段")
        self.assertEqual(config["api_key"], "sk-abcdefghijklmnop1234")  # 原对象未改


class FeedbackBundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)

    def test_bundle_contents_and_redaction(self):
        log = os.path.join(self.tmp.name, "app.log")
        with open(log, "w", encoding="utf-8") as f:
            f.write("启动成功\n" + "x" * 5000 + "\n崩溃堆栈\n")
        out_zip = os.path.join(self.tmp.name, "feedback.zip")
        result = mt.export_feedback_bundle(
            out_zip, log_paths=[log, os.path.join(self.tmp.name, "missing.log")],
            config_dict={"api_key": "sk-secretsecretsecret", "theme": "dark"},
            version="1.5.5", max_log_bytes=1024)
        self.assertEqual(result, out_zip)
        with zipfile.ZipFile(out_zip) as zf:
            names = zf.namelist()
            self.assertIn("system_info.txt", names)
            self.assertIn("config_redacted.json", names)
            self.assertIn("README.txt", names)
            log_names = [n for n in names if n.startswith("logs/")]
            self.assertEqual(len(log_names), 1)
            log_data = zf.read(log_names[0])
            self.assertIn("崩溃堆栈".encode("utf-8"), log_data)  # 保留尾部
            self.assertLess(len(log_data), 2048)                 # 已截断
            config = json.loads(zf.read("config_redacted.json"))
            self.assertEqual(config["api_key"], mt.REDACTED)
            self.assertEqual(config["theme"], "dark")
            info = zf.read("system_info.txt").decode("utf-8")
            self.assertIn("1.5.5", info)
            self.assertIn("missing.log", info)  # 缺失日志有注明


if __name__ == "__main__":
    unittest.main()
