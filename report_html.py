#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一 HTML 报告渲染模块（长期规范，Leo 2026-12-29 确认）。

日报、趋势周报以及今后同类报告统一走 HTML 样式输出：
- 唯一入口 render_markdown_html()，共用同一套 CSS/卡片/徽标样式；
- 自包含、离线可看、不依赖外网资源；全部文本转义、链接仅 http/https；
- Markdown 仅作可选导出/推送载体，不再是报告的默认呈现形式。
新增报告类型时把内容组织成 Markdown 风格文本后调用本模块，不要另写样式。

模板（template 参数，日报/周报/待办汇总通用）：
- "magazine"（默认）：现有渐变 hero + 卡片杂志风；
- "minimal"：白底、衬线字体、细线分隔的极简风。
未知模板名回退 magazine，不抛错（避免旧调用/配置写错导致报告生成失败）。

待办/日程：render_daily_html()/render_report_html() 可传 schedule_items /
todo_items（list of dict），在 hero 后渲染「今日日程/今日待办」；为空不渲染。
render_todo_summary_html() 生成日/周/本月三栏待办汇总页，逾期标红。
含 @media print 打印样式（去渐变背景、分页控制），可直接打印为 PDF。
"""
import datetime
import html as html_mod
import re

TEMPLATES = ("magazine", "minimal")

# 样式变量抽取：两套模板只差变量与少量覆盖规则，共用结构 CSS。
_TEMPLATE_VARS = {
    "magazine": """
:root{--bg:#eef2f7;--bg-dot:#cbd8ea;--ink:#0f172a;--muted:#64748b;
--font:'Microsoft YaHei UI','PingFang SC',sans-serif;
--hero-bg:linear-gradient(135deg,#0b1e3a,#1d4ed8 60%,#0ea5e9);--hero-ink:#fff;
--hero-radius:20px;--hero-shadow:0 14px 34px rgba(15,40,90,.28);
--accent:#1d4ed8;--accent-bar:linear-gradient(#2563eb,#0ea5e9);
--card-bg:#fff;--card-border:#dce4ef;--card-radius:14px;
--card-shadow:0 3px 10px rgba(15,40,90,.06);
--badge-bg:#e3edfd;--badge-ink:#1d4ed8;--rule:#fbbf24;--line:#dce4ef}
""",
    "minimal": """
:root{--bg:#fff;--bg-dot:transparent;--ink:#1a1a1a;--muted:#6b6b6b;
--font:Georgia,'Songti SC','STSong','SimSun',serif;
--hero-bg:#fff;--hero-ink:#1a1a1a;--hero-radius:0;--hero-shadow:none;
--accent:#1a1a1a;--accent-bar:#1a1a1a;
--card-bg:#fff;--card-border:#e5e5e5;--card-radius:0;--card-shadow:none;
--badge-bg:#fff;--badge-ink:#555;--rule:#999;--line:#e5e5e5}
""",
}

_BASE_CSS = """
*{box-sizing:border-box}body{margin:0;font-family:var(--font);
background:var(--bg);color:var(--ink);
background-image:radial-gradient(var(--bg-dot) 1px,transparent 1px);
background-size:22px 22px}
.wrap{max-width:920px;margin:0 auto;padding:28px 20px 56px}
.hero{background:var(--hero-bg);color:var(--hero-ink);
border-radius:var(--hero-radius);padding:34px 36px;
box-shadow:var(--hero-shadow);position:relative;overflow:hidden}
.kicker{letter-spacing:.28em;font-size:11px;opacity:.8}
h1{margin:10px 0 6px;font-size:30px}.rule{color:var(--rule);letter-spacing:.5em}
.quote{color:#475569;background:var(--card-bg);border-left:4px solid #f59e0b;
border-radius:10px;padding:12px 16px;margin:18px 0}
h2{font-size:20px;margin:34px 0 14px;display:flex;align-items:center;gap:10px}
.h2bar{width:6px;height:22px;border-radius:3px;background:var(--accent-bar)}
h3{font-size:16px;color:var(--accent);margin:22px 0 10px}
.cards{display:grid;gap:12px}
.card{background:var(--card-bg);border:1px solid var(--card-border);
border-radius:var(--card-radius);padding:16px 18px;box-shadow:var(--card-shadow)}
.card:hover{border-color:#93c5fd}
.title{font-size:16px;font-weight:700;line-height:1.55}
.title a{color:var(--ink);text-decoration:none}
.title a:hover{color:var(--accent);text-decoration:underline}
.badge{display:inline-block;background:var(--badge-bg);color:var(--badge-ink);
border-radius:999px;padding:1px 9px;font-size:12px;font-weight:700;margin:0 2px}
.brief{color:var(--muted);line-height:1.75;margin:8px 0 0;font-size:14px}
footer{text-align:center;color:#94a3b8;font-size:12px;margin-top:40px}
.agenda{background:var(--card-bg);border:1px solid var(--card-border);
border-radius:var(--card-radius);box-shadow:var(--card-shadow);
padding:6px 18px 14px;margin-top:22px}
.agenda h2{margin:16px 0 10px;font-size:18px}
.agenda-list{list-style:none;margin:0;padding:0}
.agenda-item{display:flex;align-items:baseline;gap:10px;padding:8px 0;
border-top:1px solid var(--line);line-height:1.6}
.agenda-item:first-child{border-top:none}
.agenda-time{color:var(--accent);font-weight:700;font-size:13px;
white-space:nowrap;min-width:52px}
.agenda-title{flex:1}
.agenda-meta{color:var(--muted);font-size:13px}
.agenda-item.done .agenda-title{color:var(--muted);text-decoration:line-through}
.agenda-item.overdue .agenda-title,.overdue{color:#dc2626}
.overdue-tag{color:#dc2626;border:1px solid #dc2626;border-radius:999px;
padding:0 8px;font-size:12px;font-weight:700;white-space:nowrap}
.priority{border-radius:999px;padding:1px 9px;font-size:12px;font-weight:700;
white-space:nowrap}
.priority-high{background:#fee2e2;color:#b91c1c}
.priority-medium{background:#fef3c7;color:#92400e}
.priority-low{background:#e2e8f0;color:#475569}
.todo-cols{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-top:22px}
.todo-col{background:var(--card-bg);border:1px solid var(--card-border);
border-radius:var(--card-radius);box-shadow:var(--card-shadow);padding:6px 16px 14px}
.todo-col h2{font-size:17px;margin:16px 0 8px}
.todo-empty{color:var(--muted);font-size:14px;padding:8px 0}
@media(max-width:760px){.todo-cols{grid-template-columns:1fr}}
@media(max-width:640px){h1{font-size:23px}.hero{padding:24px}}
"""

_TEMPLATE_CSS = {
    "magazine": """
.hero:after{content:'';position:absolute;right:-40px;top:-40px;width:190px;
height:190px;border-radius:50%;
background:radial-gradient(circle,rgba(255,255,255,.35),transparent 65%)}
""",
    "minimal": """
body{background-image:none}
.hero{border-bottom:2px solid #1a1a1a;padding:28px 4px 20px}
.kicker{color:#888}.rule{color:#bbb}
.quote{border-left:2px solid #1a1a1a;border-radius:0}
h2{border-bottom:1px solid var(--line);padding-bottom:8px}
.h2bar{width:3px;height:18px;border-radius:0}
.cards{gap:0}.card{border:none;border-top:1px solid var(--line);
padding:14px 4px}.card:hover{border-color:var(--line)}
.badge{border:1px solid #ccc;border-radius:2px;font-weight:400}
.agenda,.todo-col{border:none;border-top:1px solid var(--line);padding-left:4px;padding-right:4px}
.priority{border:1px solid currentColor;background:#fff}
""",
}

_PRINT_CSS = """
@media print{
@page{margin:15mm}
body{background:#fff;background-image:none;color:#000}
.wrap{max-width:none;margin:0;padding:0}
.hero{background:none;color:#000;box-shadow:none;border-radius:0;
border-bottom:2px solid #000;padding:0 0 16px}
.hero:after{display:none}
.kicker{opacity:1}.rule{color:#000}
.card,.agenda,.todo-col{box-shadow:none;break-inside:avoid;page-break-inside:avoid}
.agenda-item{break-inside:avoid;page-break-inside:avoid}
h1,h2,h3{break-after:avoid;page-break-after:avoid}
.card:hover{border-color:var(--card-border)}
a{color:#000;text-decoration:none}
footer{margin-top:24px}
}
"""


def _normalize_template(template):
    t = str(template or "magazine").strip().lower()
    return t if t in TEMPLATES else "magazine"


def _css(template):
    t = _normalize_template(template)
    return _TEMPLATE_VARS[t] + _BASE_CSS + _TEMPLATE_CSS[t] + _PRINT_CSS


def _page(title, body_html, template="magazine"):
    esc = html_mod.escape
    t = _normalize_template(template)
    return ("<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>{esc(str(title))}</title><style>{_css(t)}</style></head>"
            f"<body data-template=\"{t}\"><main class=\"wrap\">{body_html}"
            "<footer>AI 热点助手 · 本地生成 · 点击标题查看原文</footer>"
            "</main></body></html>")


# ---------- 待办 / 日程 ----------

_PRIORITY_MAP = {
    "high": ("high", "高"), "h": ("high", "高"), "高": ("high", "高"),
    "1": ("high", "高"), "urgent": ("high", "高"), "紧急": ("high", "高"),
    "medium": ("medium", "中"), "mid": ("medium", "中"), "m": ("medium", "中"),
    "中": ("medium", "中"), "2": ("medium", "中"), "normal": ("medium", "中"),
    "low": ("low", "低"), "l": ("low", "低"), "低": ("low", "低"),
    "3": ("low", "低"),
}


def _item_field(item, *keys):
    for k in keys:
        v = item.get(k)
        if v is not None and str(v).strip() != "":
            return v
    return None


def _parse_date(value):
    """把 'YYYY-MM-DD'（可带时间）解析为 date，失败返回 None。"""
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", str(value or ""))
    if not m:
        return None
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def _is_overdue(item, ref_date=None):
    if item.get("done"):
        return False
    if item.get("overdue"):
        return True
    due = _parse_date(_item_field(item, "due", "due_date", "deadline", "date"))
    ref = _parse_date(ref_date) or datetime.date.today()
    return bool(due and due < ref)


def _render_agenda_items(items, ref_date=None, show_due=False):
    """渲染 <li> 列表；无有效标题的条目跳过。返回 (html, count)。"""
    esc = html_mod.escape
    rows = []
    for raw in items or []:
        item = {"title": raw} if isinstance(raw, str) else dict(raw or {})
        title = _item_field(item, "title", "name", "text")
        if title is None:
            continue
        done = bool(item.get("done"))
        overdue = _is_overdue(item, ref_date)
        cls = "agenda-item" + (" done" if done else "") + (" overdue" if overdue else "")
        parts = [f'<li class="{cls}">']
        time_v = _item_field(item, "time", "start", "start_time")
        if time_v is not None:
            # 纯日期不重复显示为时间（due 另行展示）
            parts.append(f'<span class="agenda-time">{esc(str(time_v))}</span>')
        mark = "✓ " if done else ""
        parts.append(f'<span class="agenda-title">{mark}{esc(str(title))}</span>')
        meta = _item_field(item, "location", "note", "place")
        if meta is not None:
            parts.append(f'<span class="agenda-meta">{esc(str(meta))}</span>')
        if show_due:
            due = _item_field(item, "due", "due_date", "deadline", "date")
            if due is not None:
                parts.append(f'<span class="agenda-meta">{esc(str(due))}</span>')
        prio = _item_field(item, "priority", "prio")
        if prio is not None:
            key, label = _PRIORITY_MAP.get(str(prio).strip().lower(),
                                           ("medium", str(prio)))
            parts.append(f'<span class="priority priority-{key}">'
                         f'{esc(label)}优先级</span>')
        if overdue:
            parts.append('<span class="overdue-tag">逾期</span>')
        parts.append("</li>")
        rows.append("".join(parts))
    return "".join(rows), len(rows)


def _agenda_section(heading, items, ref_date=None):
    """「今日日程/今日待办」区块；空（或无有效条目）时返回空串不渲染。"""
    rows, count = _render_agenda_items(items, ref_date=ref_date)
    if not count:
        return ""
    esc = html_mod.escape
    return (f'<section class="agenda"><h2><span class="h2bar"></span>'
            f'{esc(heading)}</h2><ul class="agenda-list">{rows}</ul></section>')


_SCOPE_ALIASES = (
    ("day", "今日待办", ("day", "daily", "today", "今日", "日", "当天")),
    ("week", "本周待办", ("week", "weekly", "本周", "周", "这周")),
    ("month", "本月待办", ("month", "monthly", "本月", "月", "这个月")),
)


def render_todo_summary_html(todos_by_scope, date_str="", template="magazine"):
    """待办汇总 HTML：日/周/本月三栏，逾期标红。

    todos_by_scope: dict，键可用 day/week/month（或 daily/weekly/monthly、
    今日/本周/本月），值为 list of dict（title, priority, done, due/overdue）。
    date_str 作为逾期判定基准日（due 早于它且未完成即逾期），缺省今天。
    """
    esc = html_mod.escape
    scope_map = {}
    if isinstance(todos_by_scope, dict):
        lowered = {str(k).strip().lower(): v for k, v in todos_by_scope.items()}
        for key, _label, aliases in _SCOPE_ALIASES:
            for alias in aliases:
                if alias in lowered:
                    scope_map[key] = lowered[alias]
                    break
    elif todos_by_scope:  # 容忍直接传 list，当作今日待办
        scope_map["day"] = todos_by_scope

    title = f"待办汇总 {date_str}".strip()
    cols = []
    for key, label, _aliases in _SCOPE_ALIASES:
        rows, count = _render_agenda_items(scope_map.get(key), ref_date=date_str,
                                           show_due=True)
        inner = (f'<ul class="agenda-list">{rows}</ul>' if count
                 else '<p class="todo-empty">暂无待办</p>')
        cols.append(f'<section class="todo-col todo-col-{key}">'
                    f'<h2><span class="h2bar"></span>{esc(label)}</h2>{inner}</section>')
    hero = (f'<header class="hero"><div class="kicker">AI HOT DESK · TODO</div>'
            f'<h1>{esc(title)}</h1><div class="rule">✦ ✦ ✦</div></header>')
    body = hero + f'<div class="todo-cols">{"".join(cols)}</div>'
    return _page(title, body, template=template)


# ---------- Markdown 报告 ----------

def render_markdown_html(md_text, title="AI 热点报告", kicker="AI HOT DESK · REPORT",
                         template="magazine", schedule_items=None, todo_items=None,
                         agenda_date=""):
    """统一 HTML 报告渲染（长期规范）：日报/周报/今后同类报告一律走这里。

    自包含 HTML、离线可看、无外网资源、全转义防注入；Markdown 仅作可选导出。
    template: "magazine"（默认渐变杂志风）| "minimal"（白底衬线极简风）。
    schedule_items/todo_items: 可选 list of dict，在 hero 后渲染
    「今日日程/今日待办」，为空不渲染。
    """
    esc = html_mod.escape
    def inline(text):
        # 先转义，再还原链接/代码/加粗（链接仅允许 http/https）
        t = esc(text)
        t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
                   r'<a href="\2" target="_blank" rel="noopener">\1</a>', t)
        t = re.sub(r"`([^`]+)`", r'<span class="badge">\1</span>', t)
        t = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", t)
        return t
    body, in_list = [], False
    lines = (md_text or "").splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        i += 1
        if not line.strip():
            if in_list:
                body.append("</div>"); in_list = False
            continue
        if line.startswith("# "):
            body.append(f'<header class="hero"><div class="kicker">{esc(kicker)}</div>'
                        f'<h1>{esc(line[2:])}</h1><div class="rule">✦ ✦ ✦</div></header>')
        elif line.startswith("## "):
            if in_list:
                body.append("</div>"); in_list = False
            body.append(f'<h2><span class="h2bar"></span>{esc(line[3:])}</h2>')
        elif line.startswith("### "):
            if in_list:
                body.append("</div>"); in_list = False
            body.append(f"<h3>{esc(line[4:])}</h3>")
        elif line.startswith("> "):
            body.append(f'<p class="quote">{inline(line[2:])}</p>')
        elif re.match(r"^(\d+\. |- )", line):
            if not in_list:
                body.append('<div class="cards">'); in_list = True
            item = re.sub(r"^(\d+\. |- )", "", line)
            brief = ""
            if i < len(lines) and lines[i].startswith(("   ", "  ")) and lines[i].strip():
                brief = lines[i].strip(); i += 1
            body.append(f'<article class="card"><div class="title">{inline(item)}</div>'
                        + (f'<p class="brief">{esc(brief)}</p>' if brief else "") + "</article>")
        else:
            body.append(f"<p>{inline(line.strip())}</p>")
    if in_list:
        body.append("</div>")

    agenda = (_agenda_section("今日日程", schedule_items, ref_date=agenda_date)
              + _agenda_section("今日待办", todo_items, ref_date=agenda_date))
    if agenda:
        hero_idx = next((n for n, part in enumerate(body)
                         if part.startswith('<header class="hero">')), None)
        body.insert(hero_idx + 1 if hero_idx is not None else 0, agenda)
    return _page(title, "".join(body), template=template)


def render_daily_html(md_text, date_str="", template="magazine",
                      schedule_items=None, todo_items=None):
    """日报入口（新名）：可选模板 + 今日日程/待办区块。"""
    return render_markdown_html(
        md_text, title=f"AI 热点日报 {date_str}", kicker="AI HOT DESK · DAILY",
        template=template, schedule_items=schedule_items, todo_items=todo_items,
        agenda_date=date_str)


def render_report_html(md_text, date_str="", template="magazine",
                       schedule_items=None, todo_items=None):
    """日报兼容入口（旧名，签名向后兼容）。"""
    return render_daily_html(md_text, date_str, template=template,
                             schedule_items=schedule_items, todo_items=todo_items)


def render_weekly_html(md_text, date_str="", template="magazine",
                       schedule_items=None, todo_items=None):
    """趋势周报入口，与日报共用样式，同样支持 template 参数。"""
    return render_markdown_html(
        md_text, title=f"AI 热点趋势周报 {date_str}", kicker="AI HOT DESK · WEEKLY",
        template=template, schedule_items=schedule_items, todo_items=todo_items,
        agenda_date=date_str)
