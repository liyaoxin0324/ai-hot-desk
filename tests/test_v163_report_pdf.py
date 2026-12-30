"""v1.6.3：HTML 报告链接可点 + 打印防截断 CSS + Edge 转 PDF 防截断。

全部离线、无浏览器：PDF 生成用 mock subprocess 模拟 Edge 写出
完整/截断文件，校验完整性检查与自动重试。
"""
import os
import subprocess
import sys
import tempfile
import unittest
import zlib
from html.parser import HTMLParser
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import media_tools as mt
import report_html


class LinkCollector(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.links = []          # [(attrs dict, text)]
        self._cur = None

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._cur = [dict(attrs), ""]

    def handle_data(self, data):
        if self._cur is not None:
            self._cur[1] += data

    def handle_endtag(self, tag):
        if tag == "a" and self._cur is not None:
            self.links.append((self._cur[0], self._cur[1]))
            self._cur = None


def links_of(html_text):
    parser = LinkCollector()
    parser.feed(html_text)
    return parser.links


def print_css_of(html_text):
    start = html_text.index("@media print")
    return html_text[start:html_text.index("</style>", start)]


def make_pdf_bytes(pages=1):
    """构造结构完整的最小 PDF 字节（页对象 + /Count + startxref + %%EOF）。"""
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>"]
    kids = b" ".join(b"%d 0 R" % (3 + i) for i in range(pages))
    objs.append(b"<< /Type /Pages /Kids [" + kids + b"] /Count %d >>" % pages)
    for _ in range(pages):
        objs.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>")
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for num, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % num + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n" % (len(objs) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, xref))
    return bytes(out)


class ReportLinkTests(unittest.TestCase):
    def test_title_and_brief_links_clickable_with_escaping(self):
        # &、引号、括号 URL：href 经 HTML 解析后必须还原为原 URL
        title_url = "https://en.wikipedia.org/wiki/Foo_(bar)?a=1&b=2"
        brief_url = 'https://example.com/x?q="hi"&p=1'
        md = (f"# 日报\n\n## 必读\n\n1. [维基条目]({title_url}) `9.5分`\n"
              f"   摘要见 [原文]({brief_url})，请查收。\n")
        links = links_of(report_html.render_daily_html(md, "2026-12-29"))
        self.assertEqual([a["href"] for a, _ in links], [title_url, brief_url])
        self.assertEqual([t for _, t in links], ["维基条目", "原文"])
        for attrs, _ in links:
            self.assertEqual(attrs["target"], "_blank")
            self.assertEqual(attrs["rel"], "noopener")

    def test_href_attribute_escaping_in_source(self):
        md = '- [x](https://example.com/?a=1&b="2")\n'
        h = report_html.render_daily_html(md)
        # & 与 " 在属性里必须转义，不能裸出现破坏属性
        self.assertIn('href="https://example.com/?a=1&amp;b=&quot;2&quot;"', h)

    def test_bare_url_in_brief_and_trailing_chinese_punct(self):
        md = ("- 标题\n"
              "   详情 https://example.com/long_(path)?x=1&y=2，还有后续说明。\n")
        links = links_of(report_html.render_daily_html(md))
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0][0]["href"],
                         "https://example.com/long_(path)?x=1&y=2")
        self.assertEqual(links[0][1], links[0][0]["href"])

    def test_angle_bracket_and_titled_link(self):
        md = ('- [尖括号](<https://example.com/a_(b)>) 与 '
              '[带标题](https://example.com/c "标题文字")\n')
        links = links_of(report_html.render_daily_html(md))
        self.assertEqual([a["href"] for a, _ in links],
                         ["https://example.com/a_(b)",
                          "https://example.com/c"])

    def test_bold_and_code_interaction(self):
        md = ("- **[加粗链接](https://example.com/a)** 与 "
              "[**链接内加粗**](https://example.com/b) 与 "
              "`[代码不链接](https://example.com/c)`\n")
        h = report_html.render_daily_html(md)
        links = links_of(h)
        self.assertEqual([a["href"] for a, _ in links],
                         ["https://example.com/a", "https://example.com/b"])
        self.assertIn("<strong>", h)
        self.assertIn('class="badge"', h)

    def test_non_http_schemes_not_linkified_and_text_escaped(self):
        md = ('- [坏链](javascript:alert(1)) [数据](data:text/html,x) '
              '<script>alert(1)</script> & "引号"\n')
        h = report_html.render_daily_html(md)
        self.assertEqual(links_of(h), [])
        self.assertNotIn("<script>alert(1)</script>", h)
        self.assertIn("&lt;script&gt;", h)
        self.assertIn("&amp;", h)

    def test_label_escaping_and_nested_brackets(self):
        md = "- [a <b> [内层] & c](https://example.com)\n"
        h = report_html.render_daily_html(md)
        links = links_of(h)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0][1], "a <b> [内层] & c")
        self.assertNotIn("<b>", h)

    def test_heading_quote_and_agenda_links(self):
        md = ("# 日报 [官网](https://example.com/home)\n\n"
              "> 引言 [出处](https://example.com/src)\n\n"
              "## [栏目](https://example.com/col)\n\n- 条目\n")
        h = report_html.render_daily_html(
            md, "2026-12-29",
            todo_items=[{"title": "看 [文档](https://example.com/doc)"}])
        hrefs = [a["href"] for a, _ in links_of(h)]
        # hero 标题链在前，待办区块插在 hero 之后
        self.assertEqual(hrefs, ["https://example.com/home",
                                 "https://example.com/doc",
                                 "https://example.com/src",
                                 "https://example.com/col"])

    def test_multiline_brief_stays_in_card(self):
        md = ("1. [标题](https://example.com)\n"
              "   摘要第一行\n"
              "   摘要第二行 [续链](https://example.com/2)\n"
              "2. 第二条\n")
        h = report_html.render_daily_html(md)
        self.assertEqual(h.count('class="card"'), 2)
        card1 = h[h.index('class="card"'):h.index("</article>")]
        self.assertIn("摘要第一行", card1)
        self.assertIn("摘要第二行", card1)
        self.assertIn("https://example.com/2", card1)


class PrintCssTests(unittest.TestCase):
    def test_long_daily_many_cards_all_present(self):
        lines = ["# AI 热点日报", ""]
        for sec in range(4):
            lines += [f"## 栏目{sec}", ""]
            for i in range(15):
                n = sec * 15 + i
                lines.append(
                    f"{i + 1}. [第{n}条标题](https://example.com/{n}) "
                    f"`{9 - i * 0.1:.1f}分`")
                lines.append(f"   第{n}条摘要，含长链接 "
                             f"https://example.com/very/long/path/{n}"
                             "?a=1&b=2&c=3&d=4&e=5")
            lines.append("")
        h = report_html.render_daily_html("\n".join(lines), "2026-12-29")
        self.assertEqual(h.count('class="card"'), 60)
        for n in (0, 29, 59):
            self.assertIn(f"第{n}条标题", h)
            self.assertIn(f"第{n}条摘要", h)
        self.assertEqual(len(links_of(h)), 120)  # 标题链 + 摘要裸链

    def test_print_css_anti_truncation(self):
        for template in ("magazine", "minimal"):
            h = report_html.render_daily_html(
                "# 日报\n\n- [a](https://example.com)\n   摘要\n",
                template=template,
                todo_items=[{"title": "待办"}])
            css = print_css_of(h)
            self.assertIn("@page{size:A4}", css)
            self.assertIn("@page{margin:15mm}", css)
            # grid/flex 退回块流：长内容才能自然跨页
            self.assertIn(".cards,.todo-cols{display:block", css)
            self.assertIn("h2{display:block", css)
            self.assertIn(".agenda-item{display:block", css)
            # height/overflow 不截断
            self.assertIn("height:auto!important", css)
            self.assertIn("max-height:none!important", css)
            self.assertIn("overflow:visible!important", css)
            self.assertIn("overflow:visible", css)
            # 卡片尽量不拦腰切；整段容器允许跨页
            self.assertIn(".card{margin:0 0 12px;break-inside:avoid", css)
            self.assertIn(".agenda,.todo-col{margin-bottom:16px;"
                          "break-inside:auto", css)
            self.assertIn("break-after:avoid", css)
            # 长链接换行、打印下仍是下划线链接（PDF 里可点）
            self.assertIn("overflow-wrap:anywhere", css)
            self.assertIn("a{color:#000;text-decoration:underline", css)
            # 屏幕版仍是 grid，只在打印时改
            self.assertIn(".cards{display:grid", h[:h.index("@media print")])


class PdfCommandTests(unittest.TestCase):
    def test_build_command_with_profile_and_budget(self):
        cmd = mt.build_pdf_command("/usr/bin/msedge", "/tmp/日报 report.html",
                                   "/tmp/out.pdf", profile_dir="/tmp/prof1")
        self.assertEqual(cmd[0], "/usr/bin/msedge")
        self.assertIn("--headless", cmd)
        self.assertIn("--user-data-dir=/tmp/prof1", cmd)
        self.assertIn("--virtual-time-budget=10000", cmd)
        self.assertIn("--no-pdf-header-footer", cmd)
        self.assertIn("--print-to-pdf=/tmp/out.pdf", cmd)
        self.assertTrue(cmd[-1].startswith("file://"))
        self.assertNotIn(" ", cmd[-1])

    def test_build_command_profile_alias_and_budget_off(self):
        cmd = mt.build_pdf_command("msedge", "/tmp/a.html", "/tmp/a.pdf",
                                   profile="/tmp/prof2",
                                   virtual_time_budget_ms=0)
        self.assertIn("--user-data-dir=/tmp/prof2", cmd)
        self.assertFalse(any(c.startswith("--virtual-time-budget")
                             for c in cmd))
        cmd = mt.build_pdf_command("msedge", "/tmp/a.html", "/tmp/a.pdf",
                                   user_data_dir="/tmp/prof3",
                                   virtual_time_budget_ms=3000)
        self.assertIn("--user-data-dir=/tmp/prof3", cmd)
        self.assertIn("--virtual-time-budget=3000", cmd)

    def test_build_command_without_profile_omits_user_data_dir(self):
        # 纯命令构造不擅自建目录；独立 profile 由 html_to_pdf 负责注入
        cmd = mt.build_pdf_command("msedge", "/tmp/a.html", "/tmp/a.pdf")
        self.assertFalse(any(c.startswith("--user-data-dir") for c in cmd))

    def test_no_run_command_has_isolated_profile(self):
        which = lambda name: "/fake/msedge" if name == "msedge" else None
        r1 = mt.html_to_pdf_via_browser("/tmp/a.html", "/tmp/a.pdf",
                                        which=which)
        r2 = mt.html_to_pdf_via_browser("/tmp/a.html", "/tmp/a.pdf",
                                        which=which)
        for r in (r1, r2):
            self.assertTrue(r["ok"])
            self.assertEqual(r["attempts"], 0)
            self.assertIsNone(r["pages"])
            self.assertIn(f"--user-data-dir={r['profile_dir']}", r["command"])
            self.assertIn("--virtual-time-budget=10000", r["command"])
            self.assertFalse(os.path.exists(r["profile_dir"]))  # 未创建
        # 每次预览都是独立 profile，不与已运行的 Edge 共用
        self.assertNotEqual(r1["profile_dir"], r2["profile_dir"])

    def test_no_browser_explicit(self):
        with mock.patch.object(mt, "find_browser_for_pdf",
                               return_value=None):
            r = mt.html_to_pdf_via_browser("/tmp/a.html", "/tmp/a.pdf",
                                           run=True)
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"], "browser_not_found")
        self.assertEqual(r["attempts"], 0)
        self.assertIsNone(r["pages"])
        self.assertIsNone(r["command"])
        self.assertIn("另存为 PDF", r["fallback"])


class PdfValidateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "x.pdf")

    def write(self, data):
        with open(self.path, "wb") as f:
            f.write(data)
        return self.path

    def test_valid_pdf_pages(self):
        check = mt.validate_pdf_file(self.write(make_pdf_bytes(3)))
        self.assertTrue(check["ok"])
        self.assertEqual(check["pages"], 3)
        self.assertIsNone(check["error"])
        self.assertGreater(check["size"], 0)

    def test_truncated_missing_eof(self):
        data = make_pdf_bytes(2)
        check = mt.validate_pdf_file(self.write(data[:len(data) // 2]))
        self.assertFalse(check["ok"])
        self.assertIn("截断", check["error"])

    def test_empty_bad_header_missing_and_no_pages(self):
        self.assertIn("为空", mt.validate_pdf_file(self.write(b""))["error"])
        check = mt.validate_pdf_file(self.write(b"<html>error</html>"))
        self.assertFalse(check["ok"])
        self.assertIn("%PDF-", check["error"])
        check = mt.validate_pdf_file(os.path.join(self.tmp.name, "no.pdf"))
        self.assertFalse(check["ok"])
        self.assertIn("不存在", check["error"])
        check = mt.validate_pdf_file(
            self.write(b"%PDF-1.4\nstartxref\n0\n%%EOF\n"))
        self.assertFalse(check["ok"])
        self.assertIn("页面", check["error"])

    def test_count_pdf_pages_variants(self):
        self.assertEqual(mt.count_pdf_pages(make_pdf_bytes(5)), 5)
        self.assertEqual(mt.count_pdf_pages(b""), 0)
        self.assertEqual(mt.count_pdf_pages(b"not a pdf"), 0)
        # 只有 /Pages 树的 /Count（页面对象在别处）也能数
        self.assertEqual(
            mt.count_pdf_pages(b"<< /Type /Pages /Count 7 >>"), 7)
        # /Pages 不能被误数成 /Page
        self.assertEqual(mt.count_pdf_pages(b"<< /Type /Pages >>"), 0)
        # 页面字典在 FlateDecode 压缩流里（Skia 对象流）也能数
        inner = b"".join(b"<< /Type /Page /Parent 2 0 R >>" for _ in range(4))
        blob = (b"%PDF-1.5\n1 0 obj\n<< /Type /ObjStm /Filter /FlateDecode >>\n"
                b"stream\n" + zlib.compress(inner) + b"\nendstream\nendobj\n")
        self.assertEqual(mt.count_pdf_pages(blob), 4)


class PdfRunMockTests(unittest.TestCase):
    """mock subprocess 模拟 Edge：截断后重试成功 / 最终失败 / 超时。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.html = os.path.join(self.tmp.name, "日报.html")
        with open(self.html, "w", encoding="utf-8") as f:
            f.write("<html><body>日报</body></html>")
        self.pdf = os.path.join(self.tmp.name, "日报.pdf")
        self.commands = []

    def fake_run_factory(self, outputs):
        """outputs: 每次调用要写出的字节（或 Exception 实例）。"""
        def fake_run(command, timeout=None, stdout=None, stderr=None):
            self.commands.append(list(command))
            out = outputs[min(len(self.commands) - 1, len(outputs) - 1)]
            if isinstance(out, Exception):
                raise out
            target = next(c.split("=", 1)[1] for c in command
                          if c.startswith("--print-to-pdf="))
            profile = next(c.split("=", 1)[1] for c in command
                           if c.startswith("--user-data-dir="))
            # 执行期间独立 profile 必须真实存在
            assert os.path.isdir(profile), profile
            if out is not None:
                with open(target, "wb") as f:
                    f.write(out)
            return subprocess.CompletedProcess(command, 0, b"", b"")
        return fake_run

    def run_pdf(self, outputs, **kwargs):
        kwargs.setdefault("settle_seconds", 0)
        with mock.patch.object(mt.subprocess, "run",
                               self.fake_run_factory(outputs)):
            return mt.html_to_pdf_via_browser(
                self.html, self.pdf, browser="/fake/msedge", run=True,
                **kwargs)

    def profiles_used(self):
        return [next(c.split("=", 1)[1] for c in cmd
                     if c.startswith("--user-data-dir="))
                for cmd in self.commands]

    def test_success_first_attempt(self):
        r = self.run_pdf([make_pdf_bytes(2)])
        self.assertTrue(r["ok"])
        self.assertEqual(r["attempts"], 1)
        self.assertEqual(r["pages"], 2)
        self.assertIsNone(r["error"])
        self.assertTrue(os.path.isfile(self.pdf))
        # 临时 profile 用完已清理
        self.assertFalse(os.path.exists(self.profiles_used()[0]))

    def test_truncated_then_retry_success(self):
        complete = make_pdf_bytes(3)
        truncated = complete[:len(complete) // 2]
        r = self.run_pdf([truncated, complete])
        self.assertTrue(r["ok"])
        self.assertEqual(r["attempts"], 2)
        self.assertEqual(r["pages"], 3)
        self.assertEqual(len(self.commands), 2)
        profiles = self.profiles_used()
        self.assertNotEqual(profiles[0], profiles[1])  # 每次全新 profile
        for cmd in self.commands:
            self.assertIn("--virtual-time-budget=10000", cmd)
        with open(self.pdf, "rb") as f:
            self.assertEqual(f.read(), complete)

    def test_truncated_twice_final_failure_restores_old_pdf(self):
        old = make_pdf_bytes(1)
        with open(self.pdf, "wb") as f:
            f.write(old)
        truncated = make_pdf_bytes(2)[:80]
        r = self.run_pdf([truncated, truncated])
        self.assertFalse(r["ok"])
        self.assertEqual(r["attempts"], 2)
        self.assertIn("已尝试 2 次", r["error"])
        self.assertIn("截断", r["error"])
        self.assertIn("Ctrl+P", r["error"])
        # 旧 PDF 不被半截文件覆盖
        with open(self.pdf, "rb") as f:
            self.assertEqual(f.read(), old)
        # 不留备份残文件
        leftovers = [n for n in os.listdir(self.tmp.name)
                     if ".bak-" in n]
        self.assertEqual(leftovers, [])

    def test_no_output_and_timeout_retry_then_fail(self):
        r = self.run_pdf([None, subprocess.TimeoutExpired("msedge", 60)])
        self.assertFalse(r["ok"])
        self.assertEqual(r["attempts"], 2)
        self.assertIn("不存在", r["error"])   # 第 1 次未生成文件
        self.assertIn("超时", r["error"])     # 第 2 次超时
        self.assertFalse(os.path.exists(self.pdf))

    def test_missing_html_explicit_error_no_subprocess(self):
        with mock.patch.object(mt.subprocess, "run") as run_mock:
            r = mt.html_to_pdf_via_browser(
                os.path.join(self.tmp.name, "missing.html"), self.pdf,
                browser="/fake/msedge", run=True)
        self.assertFalse(r["ok"])
        self.assertEqual(r["attempts"], 0)
        self.assertIn("HTML 文件不存在", r["error"])
        run_mock.assert_not_called()

    def test_caller_profile_dir_respected_and_kept(self):
        profile = os.path.join(self.tmp.name, "my-profile")
        r = self.run_pdf([make_pdf_bytes(1)], profile_dir=profile)
        self.assertTrue(r["ok"])
        self.assertEqual(r["profile_dir"], profile)
        self.assertEqual(self.profiles_used(), [profile])
        self.assertTrue(os.path.isdir(profile))  # 调用方的目录不删


if __name__ == "__main__":
    unittest.main()
