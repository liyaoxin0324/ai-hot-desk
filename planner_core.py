#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 热点助手 — 待办 / 日历 / 节日核心模块（仅依赖 Python 标准库，无网络）。

独立模块，不依赖 desktop_app.py / desk_core.py / report_html.py，供主程序集成：

    import planner_core
    planner = planner_core.Planner()                 # 默认 data/planner.db
    planner = planner_core.Planner(db_path)          # 或复用传入的 db 路径（如 desk.db，
                                                     # todos/events 表与原有表共存）
    planner.add_todo("写周报", due_date="2026-12-31", priority="高")
    planner.todos_on("2026-12-31")
    planner.today_events()
    planner_core.holidays_on("2027-02-06")           # 节日查询无需数据库
    planner_core.upcoming_holidays(days=30)          # 临近提醒

约定：
- 日期入参接受 date / datetime / "YYYY-MM-DD"；日期时间接受 datetime /
  "YYYY-MM-DD HH:MM[:SS]" / ISO 8601 字符串。
- 带时区的日期时间统一换算成北京时间（UTC+8）墙钟时间后以 naive ISO 字符串存储；
  无时区的按本地墙钟时间理解。ICS 导出时定时事件写 UTC（Z），导入时换算回北京
  时间，因此与 Google / Outlook / Apple 日历互通时时刻不漂移。
- 全天事件的 end 为排他日期（与 ICS 的 DTEND 一致）：单日全天事件
  start="2026-12-31", end="2027-01-01"。add_event 时若 end<=start 自动补一天，
  所以只传 start 或 start==end 都能建单日全天事件。
- 待办 scope（daily/weekly/monthly）是规划粒度，存字段；不传时按 due_date
  相对今天推导（今天及以前→daily，本周内→weekly，更远→monthly，无日期→daily）。
  按日/周/月查询按 due_date 落入的区间查，与 scope 字段无关，两种用法都支持。
- 返回的 dict 里文本字段缺省为 ""，done/all_day 为 bool，id 为 int。
"""
import calendar as _calendar
import hashlib
import os
import re
import sqlite3
import sys
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone

try:
    import platform_utils as _platform_utils
except Exception:  # 单独拷贝本文件时也能用
    _platform_utils = None

CST = timezone(timedelta(hours=8))
PRIORITIES = ("高", "中", "低")
SCOPES = ("daily", "weekly", "monthly")
_PRIORITY_ALIASES = {
    "高": "高", "中": "中", "低": "低",
    "high": "高", "medium": "中", "normal": "中", "low": "低",
    "h": "高", "m": "中", "l": "低", "1": "高", "2": "中", "3": "低",
}
_SCOPE_ALIASES = {
    "daily": "daily", "weekly": "weekly", "monthly": "monthly",
    "day": "daily", "week": "weekly", "month": "monthly",
    "日": "daily", "周": "weekly", "月": "monthly",
    "每日": "daily", "每周": "weekly", "每月": "monthly",
}


def default_db_path():
    """默认 planner.db 路径，与 desk_core 的数据目录保持一致。

    desk_core: BASE = AIHOT_DESK_HOME 或（Windows: exe/源码同级；
    macOS/Linux: platform_utils.default_data_dir()），库在 BASE/data/ 下。
    这里复刻同一规则但不 import desk_core（它 import 时会建目录）。
    """
    base = os.environ.get("AIHOT_DESK_HOME")
    if not base:
        if sys.platform.startswith("win"):
            if getattr(sys, "frozen", False):
                base = os.path.dirname(os.path.abspath(sys.executable))
            else:
                base = os.path.dirname(os.path.abspath(__file__))
        elif _platform_utils is not None:
            base = _platform_utils.default_data_dir()
        else:
            home = os.path.expanduser("~")
            if sys.platform == "darwin":
                base = os.path.join(home, "Library", "Application Support", "AI 热点助手")
            else:
                base = os.path.join(home, ".config", "ai-hot-desk")
    return os.path.join(base, "data", "planner.db")


# ---------------------------------------------------------------- 基础工具

def _now():
    return datetime.now(CST)


def _now_str():
    return _now().isoformat(timespec="seconds")


def _to_date(value, field="日期"):
    """date/datetime/'YYYY-MM-DD'（可带时间部分）→ date；None/'' → None。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    s = str(value).strip()
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        raise ValueError("%s格式不正确：%r（应为 YYYY-MM-DD）" % (field, value))


def _to_datetime(value, field="日期时间"):
    """datetime / ISO 字符串 → 北京时间 naive datetime；None/'' → None。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day)
    else:
        s = str(value).strip().replace(" ", "T", 1)
        if s.endswith(("Z", "z")):
            s = s[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(s)
        except ValueError:
            raise ValueError("%s格式不正确：%r" % (field, value))
    if dt.tzinfo is not None:
        dt = dt.astimezone(CST).replace(tzinfo=None)
    return dt


def normalize_priority(value):
    if value is None or value == "":
        return "中"
    key = str(value).strip().lower()
    if key in _PRIORITY_ALIASES:
        return _PRIORITY_ALIASES[key]
    raise ValueError("优先级不正确：%r（应为 高/中/低）" % (value,))


def normalize_scope(value):
    if value is None or value == "":
        return None
    key = str(value).strip().lower()
    if key in _SCOPE_ALIASES:
        return _SCOPE_ALIASES[key]
    raise ValueError("scope 不正确：%r（应为 daily/weekly/monthly）" % (value,))


def derive_scope(due_date, reference_date=None):
    """按截止日相对参考日（默认今天）推导规划粒度。"""
    due = _to_date(due_date, "due_date")
    if due is None:
        return "daily"
    ref = _to_date(reference_date) or _now().date()
    if due <= ref:
        return "daily"
    week_end = ref + timedelta(days=6 - ref.weekday())  # 本周日
    if due <= week_end:
        return "weekly"
    return "monthly"


def week_range(any_date):
    """某日所在周（周一~周日）的 (start, end) date，end 为周日（含）。"""
    d = _to_date(any_date) or _now().date()
    monday = d - timedelta(days=d.weekday())
    return monday, monday + timedelta(days=6)


def month_range(year, month=None):
    """(year, month) 或单个日期 → (月初, 月末) date，均含。"""
    if month is None:
        d = _to_date(year)
        if d is None:
            raise ValueError("需要 year/month 或一个日期")
        year, month = d.year, d.month
    year, month = int(year), int(month)
    if not 1 <= month <= 12:
        raise ValueError("月份不正确：%r" % (month,))
    return date(year, month, 1), date(year, month, _calendar.monthrange(year, month)[1])


# ---------------------------------------------------------------- 节日数据
# 数据范围与来源：农历节日日期与法定放假/调休安排内置 2025-2027 三年，离线可用。
# 放假安排依据国务院办公厅通知：2025 年国办发明电〔2024〕12号
# (https://www.gov.cn/zhengce/content/202411/content_6986382.htm)、
# 2026 年国办发明电〔2025〕7号、2027 年国办发明电〔2026〕10号
# (https://www.gov.cn/zhengce/content/202611/content_7085101.htm)。
# 固定公历节日与母亲节/父亲节/感恩节（按星期推算）任意年份都准；
# 范围外年份只返回这些，并可通过 holiday_coverage() 提示需更新数据。
HOLIDAY_DATA_YEARS = (2025, 2027)
HOLIDAY_DATA_NOTE = (
    "节日数据内置 2025-2027 年农历节日与法定放假/调休安排（依据国务院办公厅"
    "国办发明电〔2024〕12号、〔2025〕7号、〔2026〕10号通知），离线可用；"
    "固定公历节日任意年份有效。超出 2025-2027 的年份只显示固定公历节日，"
    "农历节日与放假安排需更新数据后才准确。"
)

# (月, 日, 名称, kind, 文案) kind: statutory=法定节日当天 common=常见节日
_FIXED_HOLIDAYS = [
    (1, 1, "元旦", "statutory", "元旦快乐，新年新气象！"),
    (2, 14, "情人节", "common", "情人节快乐，愿有情人终成眷属。"),
    (3, 8, "妇女节", "common", "妇女节快乐，愿你被世界温柔以待。"),
    (3, 12, "植树节", "common", "植树节，种下一棵树，留下一片绿。"),
    (3, 15, "消费者权益日", "common", "消费者权益日，理性消费，维护权益。"),
    (4, 1, "愚人节", "common", "愚人节快乐，开玩笑别过火。"),
    (4, 23, "世界读书日", "common", "世界读书日，今天读点好书。"),
    (5, 1, "劳动节", "statutory", "劳动节快乐，向每一位劳动者致敬！"),
    (5, 4, "青年节", "common", "青年节快乐，青春正当时。"),
    (5, 12, "护士节", "common", "护士节快乐，致敬白衣天使。"),
    (6, 1, "儿童节", "common", "儿童节快乐，愿你童心未泯。"),
    (7, 1, "建党节", "common", "建党节，不忘初心。"),
    (8, 1, "建军节", "common", "建军节快乐，致敬最可爱的人。"),
    (9, 10, "教师节", "common", "教师节快乐，感谢师恩。"),
    (10, 1, "国庆节", "statutory", "国庆快乐，愿山河锦绣、国泰民安！"),
    (12, 24, "平安夜", "common", "平安夜，愿你平安喜乐。"),
    (12, 25, "圣诞节", "common", "圣诞快乐，愿美好如约而至。"),
]

# 按星期推算的节日：(月, 第几个星期几, 星期几(0=周一), 名称, 文案)
_FLOATING_HOLIDAYS = [
    (5, 2, 6, "母亲节", "母亲节快乐，妈妈辛苦了。"),
    (6, 3, 6, "父亲节", "父亲节快乐，爸爸辛苦了。"),
    (11, 4, 3, "感恩节", "感恩节，感谢身边的人。"),
]

_GREETINGS = {name: text for _m, _d, name, _k, text in _FIXED_HOLIDAYS}
_GREETINGS.update({name: text for _m, _n, _w, name, text in _FLOATING_HOLIDAYS})
_GREETINGS.update({
    "除夕": "除夕快乐，年夜饭吃好，岁岁平安！",
    "春节": "新春快乐，万事顺意，阖家幸福！",
    "元宵节": "元宵节快乐，花好月圆人团圆。",
    "腊八节": "腊八节，喝碗腊八粥，过了腊八就是年。",
    "龙抬头": "二月二龙抬头，鸿运当头，精神抖擞。",
    "清明节": "清明时节，慎终追远，踏青惜春。",
    "端午节": "端午安康，粽香情浓。",
    "七夕": "七夕快乐，愿天下有情人终成眷属。",
    "中元节": "中元节，慎终追远，寄托哀思。",
    "中秋节": "中秋快乐，月圆人圆事事圆！",
    "重阳节": "重阳节快乐，登高望远，敬老爱老。",
    "冬至": "冬至快乐，饺子汤圆都安排上，冬至大如年。",
    "立春": "立春，春回大地，万物复苏。",
    "春分": "春分，昼夜平分，草长莺飞，露珠正亮。",
    "夏至": "夏至，昼长夜短，荷风送香。",
    "秋分": "秋分，昼夜平分，秋高气爽。",
})

# 2025-2027 农历/节气节日：{年: [(月, 日, 名称, 是否法定节日当天), ...]}
_DATED_FESTIVALS = {
    2025: [
        (1, 7, "腊八节", False), (1, 28, "除夕", True), (1, 29, "春节", True),
        (2, 3, "立春", False), (2, 12, "元宵节", False), (3, 1, "龙抬头", False),
        (3, 20, "春分", False), (6, 21, "夏至", False), (9, 23, "秋分", False), (4, 4, "清明节", True),
        (5, 31, "端午节", True), (8, 29, "七夕", False), (9, 6, "中元节", False),
        (10, 6, "中秋节", True), (10, 29, "重阳节", False), (12, 21, "冬至", False),
    ],
    2026: [
        (1, 26, "腊八节", False), (2, 16, "除夕", True), (2, 17, "春节", True),
        (2, 4, "立春", False), (3, 3, "元宵节", False), (3, 20, "龙抬头", False),
        (3, 20, "春分", False), (6, 21, "夏至", False), (9, 23, "秋分", False), (4, 5, "清明节", True),
        (6, 19, "端午节", True), (8, 19, "七夕", False), (8, 27, "中元节", False),
        (9, 25, "中秋节", True), (10, 18, "重阳节", False), (12, 22, "冬至", False),
    ],
    2027: [
        (1, 15, "腊八节", False), (2, 5, "除夕", True), (2, 6, "春节", True),
        (2, 4, "立春", False), (2, 20, "元宵节", False), (3, 9, "龙抬头", False),
        (3, 20, "春分", False), (6, 21, "夏至", False), (9, 23, "秋分", False), (4, 5, "清明节", True),
        (6, 9, "端午节", True), (8, 8, "七夕", False), (8, 16, "中元节", False),
        (9, 15, "中秋节", True), (10, 8, "重阳节", False), (12, 22, "冬至", False),
    ],
}

# 法定放假区间与调休上班日（国务院办公厅通知）：
# {年: [(名称, 放假起, 放假止, (调休上班日, ...)), ...]} 日期为 (月, 日)
_OFF_RANGES = {
    2025: [
        ("元旦", (1, 1), (1, 1), ()),
        ("春节", (1, 28), (2, 4), ((1, 26), (2, 8))),
        ("清明节", (4, 4), (4, 6), ()),
        ("劳动节", (5, 1), (5, 5), ((4, 27),)),
        ("端午节", (5, 31), (6, 2), ()),
        ("国庆节、中秋节", (10, 1), (10, 8), ((9, 28), (10, 11))),
    ],
    2026: [
        ("元旦", (1, 1), (1, 3), ((1, 4),)),
        ("春节", (2, 15), (2, 23), ((2, 14), (2, 28))),
        ("清明节", (4, 4), (4, 6), ()),
        ("劳动节", (5, 1), (5, 5), ((5, 9),)),
        ("端午节", (6, 19), (6, 21), ()),
        ("中秋节", (9, 25), (9, 27), ()),
        ("国庆节", (10, 1), (10, 7), ((9, 20), (10, 10))),
    ],
    2027: [
        ("元旦", (1, 1), (1, 3), ()),
        ("春节", (2, 5), (2, 13), ((1, 31), (2, 14))),
        ("清明节", (4, 3), (4, 5), ()),
        ("劳动节", (5, 1), (5, 5), ((5, 8),)),
        ("端午节", (6, 9), (6, 9), ()),
        ("中秋节", (9, 15), (9, 15), ()),
        ("国庆节", (10, 1), (10, 7), ((9, 26), (10, 9))),
    ],
}


def festival_greeting(name):
    """节日主题文案；未知节日给通用文案。接受带/不带“节”的写法。"""
    if not name:
        return ""
    name = str(name).strip()
    if name in _GREETINGS:
        return _GREETINGS[name]
    for key, text in _GREETINGS.items():
        if key in name or name in key or key.rstrip("节") == name.rstrip("节"):
            return text
    return "%s快乐！" % name


def _holiday_entry(d, name, kind, note=""):
    return {
        "date": d.isoformat(),
        "name": name,
        "kind": kind,  # statutory/common/traditional/off/workday
        "is_statutory": kind == "statutory",
        "is_off_day": kind in ("off",),
        "is_workday": kind == "workday",
        "greeting": festival_greeting(name) if kind in ("statutory", "common", "traditional") else "",
        "note": note,
    }


def _floating_date(year, month, nth, weekday):
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + (nth - 1) * 7)


def holidays_on(value):
    """某日的全部节日条目（节日当天/放假日/调休上班日），无则 []。

    范围外年份只含固定公历节日；是否需更新数据见 holiday_coverage()。
    """
    d = _to_date(value)
    if d is None:
        raise ValueError("holidays_on 需要一个日期")
    entries = []
    for m, day, name, kind, _text in _FIXED_HOLIDAYS:
        if (d.month, d.day) == (m, day):
            entries.append(_holiday_entry(d, name, kind))
    for m, nth, weekday, name, _text in _FLOATING_HOLIDAYS:
        if d == _floating_date(d.year, m, nth, weekday):
            entries.append(_holiday_entry(d, name, "common"))
    for m, day, name, statutory in _DATED_FESTIVALS.get(d.year, []):
        if (d.month, d.day) == (m, day):
            entries.append(_holiday_entry(
                d, name, "statutory" if statutory else "traditional"))
    for name, (sm, sd), (em, ed), workdays in _OFF_RANGES.get(d.year, []):
        start, end = date(d.year, sm, sd), date(d.year, em, ed)
        if start <= d <= end:
            entries.append(_holiday_entry(
                d, name + "假期", "off",
                note="放假 %s 至 %s" % (start.isoformat(), end.isoformat())))
        if (d.month, d.day) in workdays:
            entries.append(_holiday_entry(
                d, name + "调休上班", "workday",
                note="%s放假 %s 至 %s，本日调休上班" % (name, start.isoformat(), end.isoformat())))
    order = {"statutory": 0, "traditional": 1, "common": 2, "off": 3, "workday": 4}
    entries.sort(key=lambda e: order.get(e["kind"], 9))
    return entries


def holidays_in_month(year, month=None):
    """某月全部节日条目（按日期排序）；也可传单个日期。"""
    start, end = month_range(year, month)
    out, d = [], start
    while d <= end:
        out.extend(holidays_on(d))
        d += timedelta(days=1)
    return out


def holidays_in_year(year):
    out = []
    for month in range(1, 13):
        out.extend(holidays_in_month(int(year), month))
    return out


def holiday_coverage(value=None):
    """节日数据覆盖情况，供 UI 在过期年份提示更新。

    返回 {covered, needs_update, data_years, note, message}。
    """
    d = _to_date(value) or _now().date()
    lo, hi = HOLIDAY_DATA_YEARS
    covered = lo <= d.year <= hi
    return {
        "covered": covered,
        "needs_update": not covered,
        "data_years": [lo, hi],
        "note": HOLIDAY_DATA_NOTE,
        "message": "" if covered else
        "%d 年的农历节日与放假安排不在内置数据（%d-%d）内，仅显示固定公历节日，需更新数据。"
        % (d.year, lo, hi),
    }


def upcoming_holidays(days=30, today=None, include_off_days=False):
    """未来 days 天内（含今天）的节日临近提醒，按日期排序。

    每条多一个 days_until（0=今天）。放假区间默认只在首日出现一条
    （note 里有完整区间），避免连休多天刷屏；include_off_days=True 则逐日列。
    调休上班日会单独出现，方便提前提醒。
    """
    start = _to_date(today) or _now().date()
    days = max(0, int(days))
    out = []
    for offset in range(days + 1):
        d = start + timedelta(days=offset)
        for entry in holidays_on(d):
            if entry["kind"] == "off" and not include_off_days and offset > 0:
                # 放假区间只提醒一次：窗口内首日（或正在进行的假期在今天）出现，
                # 后续连休日不再重复。
                prev_names = {e["name"] for e in holidays_on(d - timedelta(days=1))
                              if e["kind"] == "off"}
                if entry["name"] in prev_names:
                    continue
            entry = dict(entry, days_until=offset)
            out.append(entry)
    return out


def is_off_day(value):
    """是否休息日（放假区间内，或周末且非调休上班日）。

    内置数据范围外年份返回 None（无法确认放假安排）；范围内返回 bool。
    """
    d = _to_date(value)
    if d is None:
        raise ValueError("is_off_day 需要一个日期")
    if not holiday_coverage(d)["covered"]:
        return None
    kinds = {e["kind"] for e in holidays_on(d)}
    if "workday" in kinds:
        return False
    if "off" in kinds:
        return True
    return d.weekday() >= 5


def is_workday(value):
    off = is_off_day(value)
    return None if off is None else not off


# ---------------------------------------------------------------- 数据库

_SCHEMA = """
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    scope TEXT NOT NULL DEFAULT 'daily',
    due_date TEXT,
    priority TEXT NOT NULL DEFAULT '中',
    done INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    source_link TEXT NOT NULL DEFAULT '',
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_todos_due ON todos(due_date, done);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    uid TEXT UNIQUE,
    title TEXT NOT NULL,
    start TEXT NOT NULL,
    end TEXT NOT NULL,
    all_day INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    rrule TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_events_start ON events(start, end);
"""

_TODO_FIELDS = ("title", "note", "scope", "due_date", "priority", "done",
                "source_link", "created_at", "completed_at")
_EVENT_FIELDS = ("title", "start", "end", "all_day", "note", "location", "uid", "rrule")


def _todo_row(row):
    d = dict(row)
    d["done"] = bool(d["done"])
    d["due_date"] = d["due_date"] or ""
    d["completed_at"] = d["completed_at"] or ""
    return d


def _event_row(row):
    d = dict(row)
    d["all_day"] = bool(d["all_day"])
    d["uid"] = d["uid"] or ""
    return d


class Planner:
    """待办 + 日历事件的 SQLite 存储。db_path 可注入，默认 default_db_path()。

    传 ":memory:" 时保持单连接（测试用）；普通文件每次操作开新连接，
    与 desk_core 的用法一致，多线程调用互不干扰。
    """

    def __init__(self, db_path=None):
        self.db_path = db_path or default_db_path()
        self._memory_conn = None
        if self.db_path == ":memory:":
            self._memory_conn = sqlite3.connect(":memory:")
            self._memory_conn.row_factory = sqlite3.Row
        else:
            parent = os.path.dirname(os.path.abspath(self.db_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        self.init_db()

    @contextmanager
    def _conn(self):
        if self._memory_conn is not None:
            yield self._memory_conn
            self._memory_conn.commit()
            return
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_db(self):
        with self._conn() as conn:
            conn.executescript(_SCHEMA)

    def close(self):
        if self._memory_conn is not None:
            self._memory_conn.close()
            self._memory_conn = None

    # ------------------------------------------------------------ 待办

    def add_todo(self, title, due_date=None, priority="中", note="", scope=None,
                 source_link="", done=False, reference_date=None):
        title = str(title or "").strip()
        if not title:
            raise ValueError("待办标题不能为空")
        due = _to_date(due_date, "due_date")
        scope = normalize_scope(scope) or derive_scope(due, reference_date)
        now = _now_str()
        with self._conn() as conn:
            cur = conn.execute(
                "INSERT INTO todos(title,note,scope,due_date,priority,done,"
                "created_at,completed_at,source_link,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (title, str(note or ""), scope, due.isoformat() if due else None,
                 normalize_priority(priority), 1 if done else 0, now,
                 now if done else None, str(source_link or ""), now))
            todo_id = cur.lastrowid
        return self.get_todo(todo_id)

    def get_todo(self, todo_id):
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM todos WHERE id=?", (int(todo_id),)).fetchone()
        return _todo_row(row) if row else None

    def list_todos(self, scope=None, done=None, priority=None,
                   due_from=None, due_to=None, limit=None):
        """筛选列表；排序：未完成在前，截止日近的在前（无日期最后），优先级高在前。"""
        where, args = [], []
        if scope:
            where.append("scope=?")
            args.append(normalize_scope(scope))
        if done is not None:
            where.append("done=?")
            args.append(1 if done else 0)
        if priority:
            where.append("priority=?")
            args.append(normalize_priority(priority))
        if due_from:
            where.append("due_date>=?")
            args.append(_to_date(due_from, "due_from").isoformat())
        if due_to:
            where.append("due_date<=?")
            args.append(_to_date(due_to, "due_to").isoformat())
        sql = "SELECT * FROM todos"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += (" ORDER BY done ASC, due_date IS NULL ASC, due_date ASC,"
                " CASE priority WHEN '高' THEN 0 WHEN '中' THEN 1 ELSE 2 END, id ASC")
        if limit is not None:
            sql += " LIMIT ?"
            args.append(int(limit))
        with self._conn() as conn:
            rows = conn.execute(sql, args).fetchall()
        return [_todo_row(r) for r in rows]

    def update_todo(self, todo_id, **fields):
        """更新白名单字段，返回更新后的 dict；不存在返回 None。"""
        unknown = set(fields) - set(_TODO_FIELDS)
        if unknown:
            raise ValueError("待办不支持的字段：%s" % ", ".join(sorted(unknown)))
        current = self.get_todo(todo_id)
        if current is None:
            return None
        sets, args = [], []
        for key, value in fields.items():
            if key == "title":
                value = str(value or "").strip()
                if not value:
                    raise ValueError("待办标题不能为空")
            elif key == "due_date":
                due = _to_date(value, "due_date")
                value = due.isoformat() if due else None
            elif key == "priority":
                value = normalize_priority(value)
            elif key == "scope":
                value = normalize_scope(value) or current["scope"]
            elif key == "done":
                value = 1 if value else 0
                if value and not current["done"] and "completed_at" not in fields:
                    sets.append("completed_at=?")
                    args.append(_now_str())
                elif not value and "completed_at" not in fields:
                    sets.append("completed_at=NULL")
            elif key in ("note", "source_link"):
                value = str(value or "")
            sets.append("%s=?" % key)
            args.append(value)
        sets.append("updated_at=?")
        args.append(_now_str())
        args.append(int(todo_id))
        with self._conn() as conn:
            conn.execute("UPDATE todos SET %s WHERE id=?" % ", ".join(sets), args)
        return self.get_todo(todo_id)

    def delete_todo(self, todo_id):
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM todos WHERE id=?", (int(todo_id),))
            return cur.rowcount > 0

    def set_todo_done(self, todo_id, done=True):
        """勾选/取消完成，维护 completed_at；不存在返回 None。"""
        return self.update_todo(todo_id, done=bool(done))

    def toggle_todo(self, todo_id):
        current = self.get_todo(todo_id)
        if current is None:
            return None
        return self.set_todo_done(todo_id, not current["done"])

    complete_todo = set_todo_done

    def todos_between(self, start, end, done=None):
        """due_date 落在 [start, end]（含两端）的待办。"""
        return self.list_todos(done=done, due_from=start, due_to=end)

    def todos_on(self, value=None):
        d = _to_date(value) or _now().date()
        return self.todos_between(d, d)

    todos_for_day = todos_on

    def todos_in_week(self, value=None):
        monday, sunday = week_range(value)
        return self.todos_between(monday, sunday)

    todos_for_week = todos_in_week

    def todos_in_month(self, year, month=None):
        start, end = month_range(year, month)
        return self.todos_between(start, end)

    todos_for_month = todos_in_month

    def overdue_todos(self, today=None):
        """已逾期未完成（due_date < 今天）。"""
        d = _to_date(today) or _now().date()
        return [t for t in self.list_todos(done=False, due_to=d - timedelta(days=1))]

    def todo_stats(self, today=None):
        d = _to_date(today) or _now().date()
        with self._conn() as conn:
            rows = conn.execute("SELECT scope,priority,done,due_date FROM todos").fetchall()
        stats = {
            "total": len(rows), "done": 0, "pending": 0, "overdue": 0,
            "due_today": 0, "due_this_week": 0,
            "by_scope": {s: {"total": 0, "done": 0, "pending": 0} for s in SCOPES},
            "by_priority": {p: {"total": 0, "done": 0, "pending": 0} for p in PRIORITIES},
        }
        monday, sunday = week_range(d)
        for scope, priority, done, due in rows:
            key = "done" if done else "pending"
            stats[key] += 1
            for bucket, name in ((stats["by_scope"], scope), (stats["by_priority"], priority)):
                if name in bucket:
                    bucket[name]["total"] += 1
                    bucket[name][key] += 1
            if due:
                due_d = date.fromisoformat(due)
                if not done and due_d < d:
                    stats["overdue"] += 1
                if not done and due_d == d:
                    stats["due_today"] += 1
                if not done and monday <= due_d <= sunday:
                    stats["due_this_week"] += 1
        stats["completion_rate"] = round(stats["done"] / stats["total"], 4) if stats["total"] else 0.0
        return stats

    # ------------------------------------------------------------ 日历事件

    @staticmethod
    def _normalize_event_times(start, end, all_day):
        """→ (start_str, end_str)。全天存日期（end 排他），定时存 naive ISO。"""
        if all_day:
            s = _to_date(start, "start")
            if s is None:
                raise ValueError("事件开始时间不能为空")
            e = _to_date(end, "end") if end else None
            if e is None or e <= s:
                e = s + timedelta(days=1)
            return s.isoformat(), e.isoformat()
        s = _to_datetime(start, "start")
        if s is None:
            raise ValueError("事件开始时间不能为空")
        e = _to_datetime(end, "end") if end else None
        if e is None:
            e = s + timedelta(hours=1)
        if e < s:
            raise ValueError("事件结束时间不能早于开始时间")
        return s.isoformat(timespec="seconds"), e.isoformat(timespec="seconds")

    def add_event(self, title, start, end=None, all_day=False, note="",
                  location="", uid=None, rrule=""):
        title = str(title or "").strip()
        if not title:
            raise ValueError("事件标题不能为空")
        start_s, end_s = self._normalize_event_times(start, end, bool(all_day))
        now = _now_str()
        try:
            with self._conn() as conn:
                cur = conn.execute(
                    "INSERT INTO events(uid,title,start,end,all_day,note,location,"
                    "rrule,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (str(uid) if uid else None, title, start_s, end_s,
                     1 if all_day else 0, str(note or ""), str(location or ""),
                     str(rrule or ""), now, now))
                event_id = cur.lastrowid
        except sqlite3.IntegrityError:
            raise ValueError("事件 UID 已存在：%s" % uid)
        return self.get_event(event_id)

    def get_event(self, event_id):
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM events WHERE id=?", (int(event_id),)).fetchone()
        return _event_row(row) if row else None

    def get_event_by_uid(self, uid):
        if not uid:
            return None
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM events WHERE uid=?", (str(uid),)).fetchone()
        return _event_row(row) if row else None

    def list_events(self, start=None, end=None):
        """全部事件（按开始时间排序）；给 start/end 时只返回与区间重叠的。

        start/end 为日期时按整天区间理解：[start 00:00, end 次日 00:00)。
        """
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT * FROM events ORDER BY start ASC, all_day DESC, id ASC").fetchall()
        events = [_event_row(r) for r in rows]
        if start is None and end is None:
            return events
        range_start = _range_bound(start, is_end=False)
        range_end = _range_bound(end, is_end=True)
        return [e for e in events if _event_overlaps(e, range_start, range_end)]

    def update_event(self, event_id, **fields):
        unknown = set(fields) - set(_EVENT_FIELDS)
        if unknown:
            raise ValueError("事件不支持的字段：%s" % ", ".join(sorted(unknown)))
        current = self.get_event(event_id)
        if current is None:
            return None
        merged = dict(current, **fields)
        title = str(merged["title"] or "").strip()
        if not title:
            raise ValueError("事件标题不能为空")
        start_s, end_s = self._normalize_event_times(
            merged["start"], merged["end"], bool(merged["all_day"]))
        try:
            with self._conn() as conn:
                conn.execute(
                    "UPDATE events SET uid=?,title=?,start=?,end=?,all_day=?,note=?,"
                    "location=?,rrule=?,updated_at=? WHERE id=?",
                    (str(merged["uid"]) if merged["uid"] else None, title, start_s, end_s,
                     1 if merged["all_day"] else 0, str(merged["note"] or ""),
                     str(merged["location"] or ""), str(merged["rrule"] or ""),
                     _now_str(), int(event_id)))
        except sqlite3.IntegrityError:
            raise ValueError("事件 UID 已存在：%s" % merged["uid"])
        return self.get_event(event_id)

    def delete_event(self, event_id):
        with self._conn() as conn:
            cur = conn.execute("DELETE FROM events WHERE id=?", (int(event_id),))
            return cur.rowcount > 0

    def events_on(self, value=None):
        """某日日程（含跨天事件中覆盖该日的）。"""
        d = _to_date(value) or _now().date()
        return self.list_events(d, d)

    events_for_day = events_on

    def today_events(self, today=None):
        return self.events_on(today)

    def events_in_month(self, year, month=None):
        start, end = month_range(year, month)
        return self.list_events(start, end)

    events_for_month = events_in_month

    # ------------------------------------------------------------ ICS

    def import_ics(self, text):
        """导入 ICS 文本，按 UID 去重（无 UID 的按标题+时间生成稳定 UID 再去重）。

        返回 {total, imported, duplicates, cancelled, recurring, errors}；
        recurring 为带 RRULE 的事件数（只保存规则、不展开，见模块说明）。
        """
        events, errors = _parse_ics_with_errors(text)
        result = {"total": len(events) + len(errors), "imported": 0,
                  "duplicates": 0, "cancelled": 0, "recurring": 0, "errors": errors}
        for event in events:
            if event.get("status") == "CANCELLED":
                result["cancelled"] += 1
                continue
            uid = event.get("uid") or _ics_uid_for(event)
            if self.get_event_by_uid(uid) is not None:
                result["duplicates"] += 1
                continue
            try:
                self.add_event(event["title"], event["start"], event["end"],
                               all_day=event["all_day"], note=event["note"],
                               location=event["location"], uid=uid,
                               rrule=event.get("rrule", ""))
            except (ValueError, sqlite3.IntegrityError) as exc:
                result["errors"].append("%s：%s" % (event["title"], exc))
                continue
            result["imported"] += 1
            if event.get("rrule"):
                result["recurring"] += 1
        return result

    def import_ics_file(self, path):
        with open(path, "rb") as fh:
            raw = fh.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("gb18030", errors="replace")  # 部分中文 Outlook 导出
        return self.import_ics(text)

    def export_ics(self, events=None, calendar_name="AI热点助手"):
        """导出 ICS 文本；events 为 None 时导出全部事件。"""
        if events is None:
            events = self.list_events()
        return generate_ics(events, calendar_name=calendar_name)

    def export_ics_file(self, path, events=None, calendar_name="AI热点助手"):
        text = self.export_ics(events, calendar_name=calendar_name)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        return path

    # ------------------------------------------------------------ 备份

    def export_planner(self):
        """导出为可并入主程序备份 JSON 的 dict。"""
        return {
            "version": 1,
            "exported_at": _now_str(),
            "todos": self.list_todos(),
            "events": self.list_events(),
        }

    def import_planner(self, data, replace=False):
        """从 export_planner() 的 dict 恢复。

        replace=False（默认）合并导入并去重（待办按标题+截止日+创建时间，
        事件按 UID，无 UID 按标题+起止时间）；replace=True 先清空再导入，
        尽量保留原 id。返回导入/跳过计数与 errors。
        """
        if not isinstance(data, dict):
            raise ValueError("备份数据应为 dict")
        todos = data.get("todos") or []
        events = data.get("events") or []
        result = {"todos_imported": 0, "todos_skipped": 0,
                  "events_imported": 0, "events_skipped": 0, "errors": []}
        with self._conn() as conn:
            if replace:
                conn.execute("DELETE FROM todos")
                conn.execute("DELETE FROM events")
            seen_todos = {(r[0], r[1] or "", r[2]) for r in conn.execute(
                "SELECT title,due_date,created_at FROM todos")}
            todo_ids = {r[0] for r in conn.execute("SELECT id FROM todos")}
            for item in todos:
                try:
                    if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                        raise ValueError("待办缺少标题")
                    due = _to_date(item.get("due_date"), "due_date")
                    created = str(item.get("created_at") or _now_str())
                    key = (str(item["title"]).strip(),
                           due.isoformat() if due else "", created)
                    if key in seen_todos:
                        result["todos_skipped"] += 1
                        continue
                    try:
                        priority = normalize_priority(item.get("priority"))
                    except ValueError:
                        priority = "中"
                    scope = normalize_scope(item.get("scope")) or derive_scope(due)
                    keep_id = item.get("id") if isinstance(item.get("id"), int) \
                        and item["id"] not in todo_ids else None
                    conn.execute(
                        "INSERT INTO todos(id,title,note,scope,due_date,priority,done,"
                        "created_at,completed_at,source_link,updated_at)"
                        " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (keep_id, key[0], str(item.get("note") or ""), scope,
                         due.isoformat() if due else None, priority,
                         1 if item.get("done") else 0, created,
                         str(item["completed_at"]) if item.get("completed_at") else None,
                         str(item.get("source_link") or ""),
                         str(item.get("updated_at") or created)))
                    seen_todos.add(key)
                    if keep_id:
                        todo_ids.add(keep_id)
                    result["todos_imported"] += 1
                except (ValueError, sqlite3.IntegrityError) as exc:
                    result["todos_skipped"] += 1
                    result["errors"].append("待办导入失败：%s" % exc)
            seen_uids = {r[0] for r in conn.execute(
                "SELECT uid FROM events WHERE uid IS NOT NULL AND uid<>''")}
            seen_events = {(r[0], r[1], r[2]) for r in conn.execute(
                "SELECT title,start,end FROM events")}
            event_ids = {r[0] for r in conn.execute("SELECT id FROM events")}
            for item in events:
                try:
                    if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                        raise ValueError("事件缺少标题")
                    all_day = bool(item.get("all_day"))
                    start_s, end_s = self._normalize_event_times(
                        item.get("start"), item.get("end"), all_day)
                    uid = str(item.get("uid") or "")
                    key = (str(item["title"]).strip(), start_s, end_s)
                    if (uid and uid in seen_uids) or (not uid and key in seen_events):
                        result["events_skipped"] += 1
                        continue
                    created = str(item.get("created_at") or _now_str())
                    keep_id = item.get("id") if isinstance(item.get("id"), int) \
                        and item["id"] not in event_ids else None
                    conn.execute(
                        "INSERT INTO events(id,uid,title,start,end,all_day,note,"
                        "location,rrule,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                        (keep_id, uid or None, key[0], start_s, end_s,
                         1 if all_day else 0, str(item.get("note") or ""),
                         str(item.get("location") or ""), str(item.get("rrule") or ""),
                         created, str(item.get("updated_at") or created)))
                    if uid:
                        seen_uids.add(uid)
                    seen_events.add(key)
                    if keep_id:
                        event_ids.add(keep_id)
                    result["events_imported"] += 1
                except (ValueError, sqlite3.IntegrityError) as exc:
                    result["events_skipped"] += 1
                    result["errors"].append("事件导入失败：%s" % exc)
        return result

    def stats(self, today=None):
        """待办统计 + 事件计数，供主程序概览页。"""
        d = _to_date(today) or _now().date()
        result = self.todo_stats(d)
        result["events_total"] = len(self.list_events())
        result["events_today"] = len(self.events_on(d))
        result["events_this_month"] = len(self.events_in_month(d.year, d.month))
        return result


def _range_bound(value, is_end):
    if value is None:
        return None
    if isinstance(value, datetime):
        return _to_datetime(value)
    if isinstance(value, date) or (isinstance(value, str) and len(value.strip()) == 10):
        d = _to_date(value)
        base = datetime(d.year, d.month, d.day)
        return base + timedelta(days=1) if is_end else base
    return _to_datetime(value)


def _event_span(event):
    if event["all_day"]:
        s = _to_date(event["start"])
        e = _to_date(event["end"]) or (s + timedelta(days=1))
        return datetime(s.year, s.month, s.day), datetime(e.year, e.month, e.day)
    return _to_datetime(event["start"]), _to_datetime(event["end"])


def _event_overlaps(event, range_start, range_end):
    s, e = _event_span(event)
    if range_start is not None and e <= range_start and e != s:
        return False
    if range_start is not None and e == s and s < range_start:
        return False
    if range_end is not None and s >= range_end:
        return False
    return True


# ---------------------------------------------------------------- ICS 导入/导出
# RFC 5545 基本子集：VEVENT 的 UID/SUMMARY/DESCRIPTION/LOCATION/DTSTART/DTEND/
# DURATION/RRULE/STATUS/URL，兼容 Google / Outlook / Apple 导出的常见字段。
# RRULE 只原样保存并在导出时写回，不展开重复事件（导入结果里计数提示）。

def _ics_unescape(text):
    out, i = [], 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and i + 1 < len(text):
            nxt = text[i + 1]
            out.append("\n" if nxt in "nN" else nxt)
            i += 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _ics_escape(text):
    return (str(text or "").replace("\\", "\\\\").replace(";", "\\;")
            .replace(",", "\\,").replace("\r\n", "\\n").replace("\n", "\\n")
            .replace("\r", "\\n"))


def _ics_fold(line):
    """按 RFC 5545 折行：每行不超过 75 字节，续行以一个空格开头，不切断 UTF-8 字符。"""
    if len(line.encode("utf-8")) <= 75:
        return [line]
    chunks, current, size, limit = [], "", 0, 75
    for ch in line:
        ch_size = len(ch.encode("utf-8"))
        if size + ch_size > limit:
            chunks.append(current)
            current, size, limit = " " + ch, 1 + ch_size, 75
        else:
            current += ch
            size += ch_size
    chunks.append(current)
    return chunks


def _ics_unfold(text):
    lines = []
    for raw in str(text or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw.strip():
            lines.append(raw.rstrip())
    return lines


def _ics_split_line(line):
    """'DTSTART;TZID=Asia/Shanghai:20261229T100000' → (name, params, value)。"""
    in_quotes = False
    for i, ch in enumerate(line):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == ":" and not in_quotes:
            head, value = line[:i], line[i + 1:]
            break
    else:
        return line.strip().upper(), {}, ""
    parts = head.split(";")
    params = {}
    for part in parts[1:]:
        if "=" in part:
            k, v = part.split("=", 1)
            params[k.strip().upper()] = v.strip().strip('"')
    return parts[0].strip().upper(), params, value


def _parse_ics_datetime(value, params):
    """→ (datetime_or_date, all_day)。带 Z/TZID 的换算成北京时间 naive。"""
    value = value.strip()
    if params.get("VALUE", "").upper() == "DATE" or re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value[:8], "%Y%m%d").date(), True
    m = re.fullmatch(r"(\d{8})T(\d{4})(\d{2})?(Z)?", value)
    if not m:
        raise ValueError("无法解析 ICS 时间：%r" % value)
    dt = datetime.strptime(m.group(1) + m.group(2) + (m.group(3) or "00"), "%Y%m%d%H%M%S")
    tzid = params.get("TZID", "")
    if m.group(4):  # UTC
        dt = dt.replace(tzinfo=timezone.utc).astimezone(CST).replace(tzinfo=None)
    elif tzid and tzid not in ("Asia/Shanghai", "Asia/Chongqing", "CST", "China Standard Time"):
        try:
            from zoneinfo import ZoneInfo
            dt = dt.replace(tzinfo=ZoneInfo(tzid)).astimezone(CST).replace(tzinfo=None)
        except Exception:
            pass  # 无 tzdata 时按墙钟时间保留，不丢事件
    return dt, False


_DURATION_RE = re.compile(
    r"^([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?$")


def _parse_ics_duration(value):
    m = _DURATION_RE.match(value.strip().upper())
    if not m:
        raise ValueError("无法解析 ICS DURATION：%r" % value)
    sign = -1 if m.group(1) == "-" else 1
    weeks, days, hours, minutes, seconds = (int(g or 0) for g in m.groups()[1:])
    return sign * timedelta(weeks=weeks, days=days, hours=hours,
                            minutes=minutes, seconds=seconds)


def parse_ics(text):
    """解析 ICS 文本 → 事件 dict 列表（字段与 Planner.add_event 入参对齐）。

    解析失败的单个 VEVENT 跳过不抛错；需要错误明细时用 Planner.import_ics()，
    它返回 errors 列表。已取消（STATUS:CANCELLED）的事件带 status 字段一并
    返回，由调用方决定是否入库（import_ics 会跳过）。
    """
    events, _errors = _parse_ics_with_errors(text)
    return events


def _parse_ics_with_errors(text):
    events, errors = [], []
    current = None
    nested = 0  # VEVENT 内的 VALARM 等子组件，其属性不能覆盖事件本身的
    for line in _ics_unfold(text):
        name, params, value = _ics_split_line(line)
        component = value.strip().upper()
        if name == "BEGIN" and component == "VEVENT" and current is None:
            current = {"_raw": {}}
            nested = 0
            continue
        if current is None:
            continue
        if name == "BEGIN":
            nested += 1
            continue
        if name == "END" and component == "VEVENT" and nested == 0:
            try:
                events.append(_finish_ics_event(current))
            except ValueError as exc:
                errors.append(str(exc))
            current = None
            continue
        if name == "END":
            nested = max(0, nested - 1)
            continue
        if nested == 0:
            current["_raw"].setdefault(name, []).append((params, value))
    if current is not None:
        errors.append("ICS 文件不完整：VEVENT 未闭合")
    return events, errors


def _finish_ics_event(raw_event):
    raw = raw_event["_raw"]

    def first(name):
        items = raw.get(name)
        return items[0] if items else (None, None)

    _p, dtstart = first("DTSTART")
    if not dtstart:
        raise ValueError("VEVENT 缺少 DTSTART，已跳过")
    start, all_day = _parse_ics_datetime(dtstart, _p or {})
    end = None
    end_params, dtend = first("DTEND")
    if dtend:
        end, _ = _parse_ics_datetime(dtend, end_params or {})
    else:
        _dp, duration = first("DURATION")
        if duration:
            delta = _parse_ics_duration(duration)
            end = start + delta
        elif all_day:
            end = start + timedelta(days=1)
        else:
            end = start  # RFC 5545：定时事件无 DTEND/DURATION 时时长为 0
    if isinstance(end, datetime) and isinstance(start, date) and not isinstance(start, datetime):
        end = end.date()
    if isinstance(start, datetime) and isinstance(end, date) and not isinstance(end, datetime):
        end = datetime(end.year, end.month, end.day)
    _p, summary = first("SUMMARY")
    _p, description = first("DESCRIPTION")
    _p, location = first("LOCATION")
    _p, uid = first("UID")
    _p, rrule = first("RRULE")
    _p, status = first("STATUS")
    _p, url = first("URL")
    note = _ics_unescape(description or "")
    if url and url.strip() not in note:
        note = (note + "\n" + url.strip()).strip()
    return {
        "uid": (uid or "").strip(),
        "title": _ics_unescape(summary or "").strip() or "(无标题)",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "all_day": all_day,
        "note": note,
        "location": _ics_unescape(location or ""),
        "rrule": (rrule or "").strip(),
        "status": (status or "").strip().upper(),
    }


def _ics_uid_for(event):
    if event.get("uid"):
        return str(event["uid"])
    if event.get("id"):
        return "planner-%s@ai-hot-desk" % event["id"]
    digest = hashlib.sha1(
        ("%s|%s|%s" % (event.get("title"), event.get("start"), event.get("end")))
        .encode("utf-8")).hexdigest()[:16]
    return "planner-%s@ai-hot-desk" % digest


def generate_ics(events, calendar_name="AI热点助手"):
    """事件 dict 列表 → ICS 文本（CRLF、折行、转义；定时事件写 UTC）。"""
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//ai-hot-desk//planner_core//CN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "X-WR-CALNAME:" + _ics_escape(calendar_name),
        "X-WR-TIMEZONE:Asia/Shanghai",
    ]
    dtstamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for event in events:
        lines.append("BEGIN:VEVENT")
        lines.append("UID:" + _ics_uid_for(event))
        lines.append("DTSTAMP:" + dtstamp)
        if event.get("all_day"):
            start = _to_date(event["start"], "start")
            end = _to_date(event.get("end"), "end") or (start + timedelta(days=1))
            if end <= start:
                end = start + timedelta(days=1)
            lines.append("DTSTART;VALUE=DATE:" + start.strftime("%Y%m%d"))
            lines.append("DTEND;VALUE=DATE:" + end.strftime("%Y%m%d"))
        else:
            start = _to_datetime(event["start"], "start")
            end = _to_datetime(event.get("end"), "end") or start
            to_utc = lambda dt: dt.replace(tzinfo=CST).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            lines.append("DTSTART:" + to_utc(start))
            lines.append("DTEND:" + to_utc(end))
        lines.append("SUMMARY:" + _ics_escape(event.get("title") or "(无标题)"))
        if event.get("location"):
            lines.append("LOCATION:" + _ics_escape(event["location"]))
        if event.get("note"):
            lines.append("DESCRIPTION:" + _ics_escape(event["note"]))
        if event.get("rrule"):
            lines.append("RRULE:" + str(event["rrule"]).strip())
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    folded = []
    for line in lines:
        folded.extend(_ics_fold(line))
    return "\r\n".join(folded) + "\r\n"


build_ics = generate_ics


# ---------------------------------------------------------------- 模块级便捷函数

def export_planner(db_path=None):
    """Planner(db_path).export_planner() 的便捷封装，供主程序备份直接调用。"""
    return Planner(db_path).export_planner()


def import_planner(data, db_path=None, replace=False):
    """Planner(db_path).import_planner(data, replace=replace) 的便捷封装。"""
    return Planner(db_path).import_planner(data, replace=replace)


__all__ = [
    "Planner", "default_db_path", "PRIORITIES", "SCOPES",
    "normalize_priority", "normalize_scope", "derive_scope",
    "week_range", "month_range",
    "HOLIDAY_DATA_YEARS", "HOLIDAY_DATA_NOTE", "festival_greeting",
    "holidays_on", "holidays_in_month", "holidays_in_year",
    "holiday_coverage", "upcoming_holidays", "is_off_day", "is_workday",
    "parse_ics", "generate_ics", "build_ics",
    "export_planner", "import_planner",
]
