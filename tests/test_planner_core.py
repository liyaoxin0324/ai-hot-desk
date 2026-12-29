import os, sys, tempfile, unittest
from datetime import date
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import planner_core as pc


class PlannerTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = os.path.join(self.tmp.name, "planner.db")
        self.p = pc.Planner(self.db)


class TodoCrudTests(PlannerTestBase):
    def test_add_get_update_delete(self):
        t = self.p.add_todo("写周报", due_date="2026-12-31", priority="high",
                            note="附数据", source_link="https://example.com/a",
                            reference_date="2026-12-29")
        self.assertEqual(t["priority"], "高")          # 英文优先级归一化
        self.assertEqual(t["scope"], "weekly")         # 本周内推导
        self.assertFalse(t["done"])
        self.assertEqual(t["completed_at"], "")
        self.assertEqual(self.p.get_todo(t["id"])["title"], "写周报")

        t2 = self.p.update_todo(t["id"], title="写月报", priority="低", scope="月")
        self.assertEqual((t2["title"], t2["priority"], t2["scope"]), ("写月报", "低", "monthly"))
        self.assertIsNone(self.p.update_todo(99999, title="x"))
        with self.assertRaises(ValueError):
            self.p.update_todo(t["id"], bogus=1)
        with self.assertRaises(ValueError):
            self.p.add_todo("  ")
        with self.assertRaises(ValueError):
            self.p.add_todo("x", priority="紧急")
        with self.assertRaises(ValueError):
            self.p.add_todo("x", due_date="2026-13-01")

        self.assertTrue(self.p.delete_todo(t["id"]))
        self.assertFalse(self.p.delete_todo(t["id"]))
        self.assertIsNone(self.p.get_todo(t["id"]))

    def test_scope_derivation_and_explicit(self):
        ref = "2026-12-29"  # 周二，本周日 2027-01-03
        self.assertEqual(pc.derive_scope("2026-12-29", ref), "daily")
        self.assertEqual(pc.derive_scope("2026-12-28", ref), "daily")   # 已过期按日处理
        self.assertEqual(pc.derive_scope("2027-01-03", ref), "weekly")
        self.assertEqual(pc.derive_scope("2027-01-04", ref), "monthly")
        self.assertEqual(pc.derive_scope(None, ref), "daily")
        t = self.p.add_todo("长期目标", due_date="2026-12-30", scope="monthly")
        self.assertEqual(t["scope"], "monthly")  # 显式 scope 不被推导覆盖
        self.assertEqual([x["id"] for x in self.p.list_todos(scope="monthly")], [t["id"]])

    def test_toggle_and_completed_at(self):
        t = self.p.add_todo("买菜", due_date="2026-12-29")
        done = self.p.toggle_todo(t["id"])
        self.assertTrue(done["done"])
        self.assertTrue(done["completed_at"])
        undone = self.p.set_todo_done(t["id"], False)
        self.assertFalse(undone["done"])
        self.assertEqual(undone["completed_at"], "")
        self.assertIsNone(self.p.toggle_todo(99999))

    def test_day_week_month_overdue_stats(self):
        # 2026-12-29 周二；本周 12-28(周一)~2027-01-03(周日)
        self.p.add_todo("逾期未做", due_date="2026-12-27", priority="高")
        self.p.add_todo("逾期已做", due_date="2026-12-26", done=True)
        today = self.p.add_todo("今天", due_date="2026-12-29", priority="高")
        self.p.add_todo("本周日", due_date="2027-01-03")
        self.p.add_todo("下周一", due_date="2027-01-04")
        self.p.add_todo("无日期")

        self.assertEqual([t["title"] for t in self.p.todos_on("2026-12-29")], ["今天"])
        week = [t["title"] for t in self.p.todos_in_week("2026-12-31")]
        self.assertEqual(set(week), {"今天", "本周日"})
        dec = [t["title"] for t in self.p.todos_in_month(2026, 12)]
        self.assertEqual(set(dec), {"逾期未做", "逾期已做", "今天"})
        jan = [t["title"] for t in self.p.todos_in_month("2027-01-15")]
        self.assertEqual(set(jan), {"本周日", "下周一"})

        overdue = self.p.overdue_todos(today="2026-12-29")
        self.assertEqual([t["title"] for t in overdue], ["逾期未做"])

        stats = self.p.todo_stats(today="2026-12-29")
        self.assertEqual((stats["total"], stats["done"], stats["pending"]), (6, 1, 5))
        self.assertEqual((stats["overdue"], stats["due_today"], stats["due_this_week"]), (1, 1, 2))
        self.assertEqual(stats["by_priority"]["高"]["total"], 2)
        self.assertAlmostEqual(stats["completion_rate"], 1 / 6, places=3)
        # 未完成排在已完成前面
        self.assertEqual(self.p.list_todos()[-1]["title"], "逾期已做")
        self.assertEqual(self.p.todos_on("2026-12-29")[0]["id"], today["id"])


class EventTests(PlannerTestBase):
    def test_timed_and_all_day_queries(self):
        self.p.add_event("晨会", "2026-12-29 09:30", "2026-12-29 10:00", location="会议室")
        self.p.add_event("跨年假", "2026-12-31", all_day=True)  # end 自动补 2027-01-01
        trip = self.p.add_event("出差", "2026-12-30", "2027-01-02", all_day=True)
        self.p.add_event("一月会", "2027-01-15 14:00")  # 默认 1 小时
        self.assertEqual(trip["end"], "2027-01-02")

        today = [e["title"] for e in self.p.today_events("2026-12-29")]
        self.assertEqual(today, ["晨会"])
        dec31 = [e["title"] for e in self.p.events_on("2026-12-31")]
        self.assertEqual(set(dec31), {"跨年假", "出差"})
        jan1 = [e["title"] for e in self.p.events_on("2027-01-01")]
        self.assertEqual(jan1, ["出差"])  # 全天 end 排他，跨年假不占 1 月 1 日
        dec = [e["title"] for e in self.p.events_in_month(2026, 12)]
        self.assertEqual(set(dec), {"晨会", "跨年假", "出差"})
        jan = [e["title"] for e in self.p.events_in_month(2027, 1)]
        self.assertEqual(set(jan), {"出差", "一月会"})

    def test_event_crud_and_validation(self):
        e = self.p.add_event("评审", "2026-12-29T15:00:00+08:00", "2026-12-29T16:00:00+08:00")
        self.assertEqual(e["start"], "2026-12-29T15:00:00")  # 存北京时间墙钟
        e2 = self.p.update_event(e["id"], location="线上", end="2026-12-29 17:00")
        self.assertEqual((e2["location"], e2["end"]), ("线上", "2026-12-29T17:00:00"))
        with self.assertRaises(ValueError):
            self.p.add_event("坏", "2026-12-29 10:00", "2026-12-29 09:00")
        with self.assertRaises(ValueError):
            self.p.add_event("", "2026-12-29 10:00")
        self.assertTrue(self.p.delete_event(e["id"]))
        self.assertIsNone(self.p.get_event(e["id"]))


GOOGLE_STYLE_ICS = (
    "BEGIN:VCALENDAR\r\n"
    "VERSION:2.0\r\n"
    "PRODID:-//Google Inc//Google Calendar 70.9054//EN\r\n"
    "BEGIN:VEVENT\r\n"
    "DTSTART;TZID=Asia/Shanghai:20261230T100000\r\n"
    "DTEND;TZID=Asia/Shanghai:20261230T110000\r\n"
    "RRULE:FREQ=WEEKLY;COUNT=4\r\n"
    "UID:abc123@google.com\r\n"
    "SUMMARY:周会\\, 带逗号\r\n"
    "DESCRIPTION:第一行\\n第二行\\; 带分号\r\n"
    "LOCATION:办公室\r\n"
    "END:VEVENT\r\n"
    "BEGIN:VEVENT\r\n"
    "DTSTART;VALUE=DATE:20270101\r\n"
    "DTEND;VALUE=DATE:20270102\r\n"
    "UID:allday@google.com\r\n"
    "SUMMARY:元旦假期\r\n"
    "END:VEVENT\r\n"
    "BEGIN:VEVENT\r\n"
    "DTSTART:20261231T160000Z\r\n"
    "DURATION:PT1H30M\r\n"
    "SUMMARY:UTC 事件无 UID\r\n"
    "END:VEVENT\r\n"
    "BEGIN:VEVENT\r\n"
    "SUMMARY:缺 DTSTART 的坏事件\r\n"
    "END:VEVENT\r\n"
    "END:VCALENDAR\r\n"
)


class IcsTests(PlannerTestBase):
    def test_import_google_style_and_dedup(self):
        result = self.p.import_ics(GOOGLE_STYLE_ICS)
        self.assertEqual(result["imported"], 3)
        self.assertEqual(result["recurring"], 1)
        self.assertEqual(len(result["errors"]), 1)

        weekly = self.p.get_event_by_uid("abc123@google.com")
        self.assertEqual(weekly["title"], "周会, 带逗号")
        self.assertEqual(weekly["note"], "第一行\n第二行; 带分号")
        self.assertEqual(weekly["start"], "2026-12-30T10:00:00")
        self.assertEqual(weekly["rrule"], "FREQ=WEEKLY;COUNT=4")

        allday = self.p.get_event_by_uid("allday@google.com")
        self.assertTrue(allday["all_day"])
        self.assertEqual((allday["start"], allday["end"]), ("2027-01-01", "2027-01-02"))

        utc_event = [e for e in self.p.list_events() if e["title"] == "UTC 事件无 UID"][0]
        self.assertEqual(utc_event["start"], "2027-01-01T00:00:00")  # 16:00Z = 次日 00:00 北京时间
        self.assertEqual(utc_event["end"], "2027-01-01T01:30:00")    # DURATION 生效
        self.assertTrue(utc_event["uid"])  # 生成了稳定 UID

        again = self.p.import_ics(GOOGLE_STYLE_ICS)
        self.assertEqual((again["imported"], again["duplicates"]), (0, 3))

    def test_export_roundtrip_escaping_and_folding(self):
        long_title = "这是一个很长的中文标题用来验证折行不会切断多字节字符" * 3
        self.p.add_event(long_title, "2026-12-29 10:00", "2026-12-29 11:00",
                         note="备注,含逗号;含分号\n第二行\\反斜杠", location="北京, 朝阳")
        self.p.add_event("全天事", "2026-12-31", all_day=True)
        text = self.p.export_ics()
        self.assertIn("\r\n", text)
        for line in text.split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75)
        self.assertIn("DTSTART:20261229T020000Z", text)  # 北京时间 10:00 = UTC 02:00
        self.assertIn("DTSTART;VALUE=DATE:20261231", text)
        self.assertIn("DTEND;VALUE=DATE:20270101", text)

        other = pc.Planner(os.path.join(self.tmp.name, "other.db"))
        result = other.import_ics(text)
        self.assertEqual(result["imported"], 2)
        events = {e["title"]: e for e in other.list_events()}
        self.assertEqual(events[long_title]["note"], "备注,含逗号;含分号\n第二行\\反斜杠")
        self.assertEqual(events[long_title]["location"], "北京, 朝阳")
        self.assertEqual(events[long_title]["start"], "2026-12-29T10:00:00")
        self.assertTrue(events["全天事"]["all_day"])
        # 往返后 UID 稳定，再导入去重
        self.assertEqual(other.import_ics(text)["duplicates"], 2)

    def test_parse_ics_folded_input_and_cancelled(self):
        text = ("BEGIN:VCALENDAR\nBEGIN:VEVENT\nUID:x1\n"
                "DTSTART:20261229T100000\nDTEND:20261229T110000\n"
                "SUMMARY:折行标\n 题续行\nSTATUS:CANCELLED\nEND:VEVENT\nEND:VCALENDAR\n")
        events = pc.parse_ics(text)
        self.assertEqual(events[0]["title"], "折行标题续行")
        result = self.p.import_ics(text)
        self.assertEqual((result["imported"], result["cancelled"]), (0, 1))

    def test_valarm_does_not_overwrite_and_duplicate_uid(self):
        text = ("BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nUID:alarm1\r\n"
                "DTSTART;TZID=Asia/Shanghai:20261229T100000\r\n"
                "DTEND;TZID=Asia/Shanghai:20261229T110000\r\n"
                "SUMMARY:带提醒的事件\r\nDESCRIPTION:事件备注\r\n"
                "BEGIN:VALARM\r\nACTION:DISPLAY\r\nDESCRIPTION:提醒文字\r\n"
                "TRIGGER:-PT15M\r\nEND:VALARM\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
        self.assertEqual(self.p.import_ics(text)["imported"], 1)
        self.assertEqual(self.p.get_event_by_uid("alarm1")["note"], "事件备注")
        with self.assertRaises(ValueError):
            self.p.add_event("重复", "2026-12-29 12:00", uid="alarm1")


class HolidayTests(unittest.TestCase):
    def names(self, entries):
        return [e["name"] for e in entries]

    def test_statutory_and_off_and_workday(self):
        spring = pc.holidays_on("2026-02-17")
        self.assertIn("春节", self.names(spring))
        self.assertIn("春节假期", self.names(spring))
        self.assertTrue([e for e in spring if e["name"] == "春节"][0]["is_statutory"])
        self.assertIn("春节调休上班", self.names(pc.holidays_on("2026-02-14")))
        self.assertTrue(pc.is_workday("2026-02-14"))   # 周六调休上班
        self.assertTrue(pc.is_off_day("2026-02-20"))   # 春节连休中
        self.assertTrue(pc.is_off_day("2026-12-27"))   # 普通周日
        self.assertFalse(pc.is_off_day("2026-12-29"))  # 普通周二

    def test_known_dates_2025_2027(self):
        cases = {
            "2025-01-29": "春节", "2025-10-06": "中秋节", "2025-05-31": "端午节",
            "2026-09-25": "中秋节", "2026-04-05": "清明节", "2026-06-19": "端午节",
            "2027-02-06": "春节", "2027-02-05": "除夕", "2027-09-15": "中秋节",
            "2027-06-09": "端午节", "2026-08-19": "七夕", "2026-12-22": "冬至",
        }
        for day, name in cases.items():
            self.assertIn(name, self.names(pc.holidays_on(day)), day)
        # 2025 国庆中秋合并放假 10-01~10-08，10-11 调休
        self.assertTrue(pc.is_off_day("2025-10-08"))
        self.assertTrue(pc.is_workday("2025-10-11"))
        # 2027 端午只放当天
        self.assertTrue(pc.is_off_day("2027-06-09"))
        self.assertFalse(pc.is_off_day("2027-06-10"))

    def test_fixed_and_floating_any_year_and_coverage(self):
        self.assertIn("国庆节", self.names(pc.holidays_on("2030-10-01")))
        self.assertIn("圣诞节", self.names(pc.holidays_on("2030-12-25")))
        self.assertEqual(pc.holidays_on("2030-02-06"), [])  # 农历节日不在数据范围
        coverage = pc.holiday_coverage("2030-01-01")
        self.assertTrue(coverage["needs_update"])
        self.assertIn("需更新", coverage["message"])
        self.assertIsNone(pc.is_off_day("2030-10-01"))
        self.assertIn("2025-2027", pc.HOLIDAY_DATA_NOTE)
        # 母亲节 2026-05-10（5 月第 2 个周日），父亲节 2026-06-21
        self.assertIn("母亲节", self.names(pc.holidays_on("2026-05-10")))
        self.assertIn("父亲节", self.names(pc.holidays_on("2026-06-21")))

    def test_month_upcoming_greeting(self):
        feb = pc.holidays_in_month(2027, 2)
        self.assertIn("春节", self.names(feb))
        self.assertIn("元宵节", self.names(feb))
        self.assertIn("情人节", self.names(feb))

        upcoming = pc.upcoming_holidays(days=40, today="2026-12-29")
        by_name = {e["name"]: e for e in upcoming}
        self.assertEqual(by_name["元旦"]["days_until"], 3)
        self.assertIn("腊八节", by_name)
        self.assertIn("除夕", by_name)
        self.assertIn("春节", by_name)
        # 元旦假期 1-01~1-03 默认只提醒首日一次
        self.assertEqual(self.names(upcoming).count("元旦假期"), 1)
        with_off = pc.upcoming_holidays(days=10, today="2026-12-29", include_off_days=True)
        self.assertEqual(self.names(with_off).count("元旦假期"), 3)

        self.assertIn("新春", pc.festival_greeting("春节"))
        self.assertIn("安康", pc.festival_greeting("端午"))
        self.assertEqual(pc.festival_greeting("公司年会"), "公司年会快乐！")


class BackupTests(PlannerTestBase):
    def test_export_import_merge_and_replace(self):
        self.p.add_todo("任务一", due_date="2026-12-31", priority="高")
        self.p.add_event("会议", "2026-12-29 10:00", "2026-12-29 11:00", uid="m1@x")
        data = self.p.export_planner()
        self.assertEqual(data["version"], 1)
        self.assertEqual(len(data["todos"]), 1)
        self.assertEqual(len(data["events"]), 1)

        other = pc.Planner(os.path.join(self.tmp.name, "b.db"))
        r1 = other.import_planner(data)
        self.assertEqual((r1["todos_imported"], r1["events_imported"]), (1, 1))
        r2 = other.import_planner(data)  # 合并去重
        self.assertEqual((r2["todos_imported"], r2["todos_skipped"]), (0, 1))
        self.assertEqual((r2["events_imported"], r2["events_skipped"]), (0, 1))

        other.add_todo("本地任务")
        r3 = other.import_planner(data, replace=True)
        self.assertEqual(r3["todos_imported"], 1)
        self.assertEqual([t["title"] for t in other.list_todos()], ["任务一"])
        with self.assertRaises(ValueError):
            other.import_planner("not-a-dict")

    def test_module_level_backup_and_default_path_env(self):
        old = os.environ.get("AIHOT_DESK_HOME")
        os.environ["AIHOT_DESK_HOME"] = self.tmp.name
        try:
            self.assertEqual(pc.default_db_path(),
                             os.path.join(self.tmp.name, "data", "planner.db"))
            pc.Planner().add_todo("默认库任务")
            data = pc.export_planner()
            self.assertEqual([t["title"] for t in data["todos"]], ["默认库任务"])
            result = pc.import_planner(data)  # 同库合并应全部跳过
            self.assertEqual(result["todos_imported"], 0)
        finally:
            if old is None:
                del os.environ["AIHOT_DESK_HOME"]
            else:
                os.environ["AIHOT_DESK_HOME"] = old

    def test_memory_db_and_shared_db_file(self):
        mem = pc.Planner(":memory:")
        mem.add_todo("内存任务")
        self.assertEqual(len(mem.list_todos()), 1)
        mem.close()
        # 复用传入 db 路径：与其它表共存不冲突
        import sqlite3
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE IF NOT EXISTS existing(x)")
        conn.commit(); conn.close()
        self.p.add_todo("共存任务")
        self.assertEqual(len(self.p.list_todos()), 1)


if __name__ == "__main__":
    unittest.main()
