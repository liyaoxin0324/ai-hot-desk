import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import report_html

MD = "# AI 热点日报\n\n## 必读\n\n1. [标题](https://example.com) `9.5分`\n   摘要\n"


class TemplateTest(unittest.TestCase):
    def test_default_is_magazine_gradient(self):
        h = report_html.render_daily_html(MD, "2026-12-29")
        self.assertIn('data-template="magazine"', h)
        self.assertIn("linear-gradient(135deg,#0b1e3a", h)
        self.assertIn('class="card"', h)
        self.assertIn("DAILY", h)

    def test_minimal_white_serif_no_gradient(self):
        h = report_html.render_daily_html(MD, "2026-12-29", template="minimal")
        self.assertIn('data-template="minimal"', h)
        self.assertIn("Georgia", h)
        self.assertIn("serif", h)
        self.assertIn("--bg:#fff", h)
        self.assertNotIn("linear-gradient", h)
        self.assertIn('class="card"', h)  # 结构不变，只换样式

    def test_weekly_template_param(self):
        h = report_html.render_weekly_html(MD, "2026-12-29", template="minimal")
        self.assertIn("WEEKLY", h)
        self.assertIn('data-template="minimal"', h)
        h2 = report_html.render_weekly_html(MD, "2026-12-29")
        self.assertIn('data-template="magazine"', h2)

    def test_unknown_template_falls_back(self):
        h = report_html.render_daily_html(MD, template="nope")
        self.assertIn('data-template="magazine"', h)

    def test_compat_old_api(self):
        # 旧签名 render_report_html(md, date) / render_markdown_html 仍可用
        self.assertIn('class="card"', report_html.render_report_html(MD, "2026-12-29"))
        self.assertIn('class="card"', report_html.render_markdown_html(MD))
        h = report_html.render_report_html(MD, "2026-12-29", template="minimal")
        self.assertIn('data-template="minimal"', h)


class AgendaTest(unittest.TestCase):
    def test_schedule_and_todo_after_hero(self):
        h = report_html.render_daily_html(
            MD, "2026-12-29",
            schedule_items=[{"title": "晨会", "time": "09:30"}],
            todo_items=[{"title": "写周报", "priority": "高", "done": False},
                        {"title": "已完成的事", "priority": "low", "done": True}])
        self.assertIn("今日日程", h)
        self.assertIn("今日待办", h)
        self.assertIn("09:30", h)
        self.assertIn("晨会", h)
        self.assertIn("priority-high", h)
        self.assertIn("高优先级", h)
        self.assertIn("priority-low", h)
        self.assertIn("agenda-item done", h)
        # hero 之后、必读之前
        self.assertLess(h.index('class="hero"'), h.index("今日日程"))
        self.assertLess(h.index("今日待办"), h.index("必读"))

    def test_empty_agenda_not_rendered(self):
        for kwargs in ({}, {"schedule_items": [], "todo_items": []},
                       {"schedule_items": None, "todo_items": [{"priority": "高"}]}):
            h = report_html.render_daily_html(MD, "2026-12-29", **kwargs)
            self.assertNotIn("今日日程", h)
            self.assertNotIn("今日待办", h)
            self.assertNotIn('class="agenda"', h)

    def test_agenda_escaped(self):
        h = report_html.render_daily_html(
            MD, "2026-12-29",
            schedule_items=[{"title": "<script>x</script>", "time": "<b>9</b>"}],
            todo_items=[{"title": 'a & "b"', "priority": "<i>高</i>"}])
        self.assertNotIn("<script>x</script>", h)
        self.assertIn("&lt;script&gt;", h)
        self.assertNotIn("<b>9</b>", h)
        self.assertIn("a &amp;", h)

    def test_agenda_without_hero_and_minimal(self):
        h = report_html.render_daily_html(
            "## 必读\n\n- [a](https://example.com)\n", template="minimal",
            todo_items=[{"title": "买菜"}])
        self.assertIn("今日待办", h)
        self.assertLess(h.index("今日待办"), h.index("必读"))


class TodoSummaryTest(unittest.TestCase):
    def test_three_scopes_and_overdue(self):
        h = report_html.render_todo_summary_html({
            "day": [{"title": "今天的事", "priority": "中"}],
            "week": [{"title": "过期未做", "due": "2026-12-20"},
                     {"title": "过期但已做", "due": "2026-12-20", "done": True}],
            "month": [{"title": "明确逾期", "overdue": True}],
        }, "2026-12-29")
        for label in ("今日待办", "本周待办", "本月待办"):
            self.assertIn(label, h)
        for cls in ("todo-col-day", "todo-col-week", "todo-col-month"):
            self.assertIn(cls, h)
        self.assertIn("待办汇总 2026-12-29", h)
        self.assertEqual(h.count(">逾期<"), 2)  # 已完成的不算逾期
        self.assertIn("#dc2626", h)  # 逾期标红
        self.assertIn("2026-12-20", h)

    def test_scope_aliases_and_empty(self):
        h = report_html.render_todo_summary_html(
            {"今日": [{"title": "别名键"}]}, "2026-12-29", template="minimal")
        self.assertIn("别名键", h)
        self.assertEqual(h.count("暂无待办"), 2)
        self.assertIn('data-template="minimal"', h)
        h2 = report_html.render_todo_summary_html(None, "2026-12-29")
        self.assertEqual(h2.count("暂无待办"), 3)

    def test_todo_summary_escaped(self):
        h = report_html.render_todo_summary_html(
            {"day": [{"title": "<script>x</script>", "due": "<b>"}]}, "2026-12-29")
        self.assertNotIn("<script>x</script>", h)
        self.assertIn("&lt;script&gt;", h)


class PrintAndOfflineTest(unittest.TestCase):
    def test_print_css_all_templates(self):
        for h in (report_html.render_daily_html(MD),
                  report_html.render_daily_html(MD, template="minimal"),
                  report_html.render_weekly_html(MD, template="minimal"),
                  report_html.render_todo_summary_html({}, "2026-12-29")):
            self.assertIn("@media print", h)
            self.assertIn("@page{margin:15mm}", h)
            print_css = h[h.index("@media print"):]
            self.assertIn("background:none", print_css)   # 去渐变背景
            self.assertIn("background-image:none", print_css)
            self.assertIn("break-inside:avoid", print_css)  # 分页控制
            self.assertIn("break-after:avoid", print_css)

    def test_no_external_resources(self):
        for h in (report_html.render_daily_html(
                      MD, template="minimal",
                      todo_items=[{"title": "x"}]),
                  report_html.render_todo_summary_html({"day": [{"title": "x"}]})):
            self.assertNotIn("<script", h)
            self.assertNotIn("<link", h)
            self.assertNotIn("src=", h)
            self.assertNotIn("url(", h)
            self.assertNotIn("@import", h)


if __name__ == "__main__":
    unittest.main()
