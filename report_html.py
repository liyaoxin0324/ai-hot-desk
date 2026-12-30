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
.title{font-size:16px;font-weight:700;line-height:1.55;overflow-wrap:anywhere}
.title a{color:var(--ink);text-decoration:none;cursor:pointer}
.title a:hover{color:var(--accent);text-decoration:underline}
a{overflow-wrap:anywhere;word-break:break-word;cursor:pointer}
a:hover{text-decoration:underline}
.badge{display:inline-block;background:var(--badge-bg);color:var(--badge-ink);
border-radius:999px;padding:1px 9px;font-size:12px;font-weight:700;margin:0 2px}
.brief{color:var(--muted);line-height:1.75;margin:8px 0 0;font-size:14px;
overflow-wrap:anywhere}
.brief a{color:var(--accent);text-decoration:underline}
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

# 打印防截断（v1.6.3）：Chromium/Edge 对 grid/flex 容器的分页碎片化支持差，
# 长日报在 grid 里打印会只出第一页/截断后半段。故打印时一律退回普通块流：
# grid/flex 改 block、清掉 height/overflow 约束让内容自然跨页；整段容器
# （agenda/todo-col）允许跨页断开，只让单个条目/卡片尽量不被拦腰切断——
# 卡片本身高于一页时靠 overflow:visible+height:auto 仍能被浏览器拆页，
# 不会被 break-inside:avoid 截掉。@page 分两条写（size 与 margin 分开）
# 是合法的层叠写法，两条都会生效。
_PRINT_CSS = """
@media print{
@page{size:A4}
@page{margin:15mm}
html,body{height:auto!important;min-height:0!important;
max-height:none!important;overflow:visible!important}
body{background:#fff;background-image:none;color:#000;
-webkit-print-color-adjust:exact;print-color-adjust:exact}
.wrap{max-width:none;width:auto;height:auto;min-height:0;max-height:none;
overflow:visible;margin:0;padding:0}
.hero{background:none;color:#000;box-shadow:none;border-radius:0;
border-bottom:2px solid #000;padding:0 0 16px;position:static;
height:auto;min-height:0;max-height:none;overflow:visible}
.hero:after{display:none}
.kicker{opacity:1}.rule{color:#000}
.cards,.todo-cols{display:block;height:auto;min-height:0;max-height:none;
overflow:visible}
.card,.agenda,.todo-col{display:block;width:auto;height:auto;min-height:0;
max-height:none;overflow:visible;box-shadow:none}
.card{margin:0 0 12px;break-inside:avoid;page-break-inside:avoid}
.agenda,.todo-col{margin-bottom:16px;break-inside:auto;page-break-inside:auto}
.quote{height:auto;max-height:none;overflow:visible;
break-inside:avoid;page-break-inside:avoid}
h2{display:block;height:auto;overflow:visible}
.h2bar{display:inline-block;vertical-align:-4px;margin-right:10px}
.agenda-item{display:block;height:auto;max-height:none;overflow:visible;
break-inside:avoid;page-break-inside:avoid}
.agenda-time{margin-right:10px}
.agenda-meta{margin-left:8px}
h1,h2,h3{break-after:avoid;page-break-after:avoid}
p,li,.title,.brief,.agenda-title{overflow-wrap:anywhere;word-break:break-word}
.card:hover{border-color:var(--card-border)}
a{color:#000;text-decoration:underline;overflow-wrap:anywhere;
word-break:break-word}
footer{margin-top:24px}
}
"""


def _normalize_template(template):
    t = str(template or "magazine").strip().lower()
    return t if t in TEMPLATES else "magazine"


# 周报专属视觉（v1.6.4）：与日报同结构不同画面——紫粉流光 hero、波浪底纹、
# 卡片悬停浮起，版式标识 WEEKLY；打印与减少动效偏好下关闭动画。
_WEEKLY_CSS = """
body.weekly{background:#f3f0fb;background-image:radial-gradient(#d9cffb 1px,transparent 1px);background-size:22px 22px}
body.weekly .hero{background:linear-gradient(120deg,#2e1065,#7c3aed 45%,#db2777 90%);
background-size:200% 200%;animation:weekly-flow 9s ease infinite;border-radius:24px}
@keyframes weekly-flow{0%{background-position:0% 50%}50%{background-position:100% 50%}100%{background-position:0% 50%}}
body.weekly .hero:before{content:'WEEKLY';position:absolute;right:22px;bottom:8px;
font-size:54px;font-weight:800;letter-spacing:.08em;color:rgba(255,255,255,.14)}
body.weekly h2{color:#5b21b6}
body.weekly .h2bar{background:linear-gradient(#7c3aed,#db2777)}
body.weekly .card{border-left:4px solid #a78bfa;transition:transform .18s ease,box-shadow .18s ease}
body.weekly .card:hover{transform:translateY(-3px);box-shadow:0 10px 22px rgba(91,33,182,.16);border-color:#c4b5fd}
body.weekly .badge{background:#ede9fe;color:#6d28d9}
body.weekly .quote{border-left-color:#db2777}
@media(prefers-reduced-motion:reduce){body.weekly .hero{animation:none}
body.weekly .card{transition:none}}
@media print{body.weekly{background:#fff}body.weekly .hero{animation:none;background:none}
body.weekly .hero:before{display:none}body.weekly .card{transform:none}}
"""

def _css(template, variant="daily"):
    t = _normalize_template(template)
    css = _TEMPLATE_VARS[t] + _BASE_CSS + _TEMPLATE_CSS[t]
    if variant == "weekly":
        css += _WEEKLY_CSS
    return css + _PRINT_CSS


def _page(title, body_html, template="magazine", variant="daily"):
    esc = html_mod.escape
    t = _normalize_template(template)
    v = "weekly" if variant == "weekly" else "daily"
    return ("<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>{esc(str(title))}</title><style>{_css(t, v)}</style></head>"
            f"<body class=\"{v}\" data-template=\"{t}\" data-variant=\"{v}\"><main class=\"wrap\">{body_html}"
            "<footer>AI 热点助手 · 本地生成 · 点击标题查看原文</footer>"
            "</main></body></html>")


# ---------- 行内 Markdown（链接/加粗/代码） ----------
#
# 关键顺序：先在原始文本上解析 Markdown 结构，再对每一段（链接文字、
# href、普通文本）分别转义。旧实现先整体转义再正则还原链接，URL 里的
# 引号先变成 &quot;、括号在第一个 ")" 处就把 href 截断，链接因此不可靠。

_MD_ESCAPE_RE = re.compile(r"\\([\\`*{}\[\]()#+\-.!_>~|\"'])")
_BARE_URL_RE = re.compile(r"https?://", re.IGNORECASE)
# 裸链接结尾要剥掉的句读（中英文），它们是正文标点不是 URL 的一部分
_URL_TRAILING_PUNCT = ".,;:!?，。；：！？、·…）】》」』”’"


def _unescape_md(text):
    return _MD_ESCAPE_RE.sub(r"\1", text)


def _safe_url(url):
    """校验并规范化链接目标：仅 http/https 且有主机名，否则返回 None。"""
    url = _unescape_md(str(url or "").strip())
    if not url or any(ch.isspace() or ord(ch) < 32 for ch in url):
        return None
    if any(ch in url for ch in '<>`'):
        return None
    m = re.match(r"(https?)://([^/?#]+)", url, re.IGNORECASE)
    if not m:
        return None
    return url


def _link_html(label_html, url):
    # href 单独按属性转义：& -> &amp;、" -> &quot;，浏览器解析后
    # 还原为原 URL；括号是 URL 合法字符，原样保留。
    href = html_mod.escape(url, quote=True)
    return (f'<a href="{href}" target="_blank" rel="noopener">'
            f"{label_html}</a>")


def _scan_link(text, i):
    """从 text[i]=='[' 处解析 [文字](目标)，成功返回 (文字, 目标, 结束下标)。

    目标支持括号平衡（维基百科式 Foo_(bar) 不会被第一个 ")" 截断）、
    <尖括号> 形式和可选标题 [x](url "标题")；文字支持嵌套 [] 与 \\]。
    解析不成立返回 None，调用方按普通文本转义输出。
    """
    depth, j = 0, i
    while j < len(text):
        ch = text[j]
        if ch == "\\":
            j += 2
            continue
        if ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                break
        j += 1
    else:
        return None
    if j + 1 >= len(text) or text[j + 1] != "(":
        return None
    label = text[i + 1:j]
    k = j + 2
    while k < len(text) and text[k] in " \t":
        k += 1
    if k < len(text) and text[k] == "<":
        end = text.find(">", k + 1)
        if end < 0:
            return None
        url, k = text[k + 1:end], end + 1
    else:
        start, depth = k, 0
        while k < len(text):
            ch = text[k]
            if ch == "\\":
                k += 2
                continue
            if ch == "(":
                depth += 1
            elif ch == ")":
                if depth == 0:
                    break
                depth -= 1
            elif ch.isspace():
                break
            k += 1
        url = text[start:k]
    # 可选标题："..." / '...' / (...)，忽略其内容
    while k < len(text) and text[k] in " \t":
        k += 1
    if k < len(text) and text[k] in "\"'":
        end = text.find(text[k], k + 1)
        if end < 0:
            return None
        k = end + 1
        while k < len(text) and text[k] in " \t":
            k += 1
    if k >= len(text) or text[k] != ")":
        return None
    return label, url, k + 1


def _scan_bare_url(text, i):
    """扫描裸 URL（正文里直接写的 https://...），返回 (url, 结束下标)。

    括号平衡：URL 内的 ( ) 保留，句末未配对的 ")" 不吞；尾部句读剥掉。
    """
    j, depth = i, 0
    while j < len(text):
        ch = text[j]
        # 中文句读是正文分隔符：裸链接紧跟「，还有……」时不能把正文吞进 URL
        if ch.isspace() or ch in '<>"\'`，。；：！？、·…）】》」』“”‘’《〈「『【〔':
            break
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                break
            depth -= 1
        j += 1
    url = text[i:j]
    while url:
        last = url[-1]
        if last in _URL_TRAILING_PUNCT or last == "*":
            url = url[:-1]
        elif last == ")" and url.count(")") > url.count("("):
            url = url[:-1]
        else:
            break
    return url, i + len(url)


def _inline_html(text, allow_links=True):
    """行内渲染：链接（Markdown 式 + 裸 URL）、**加粗**、`代码`徽标。

    先解析结构再逐段转义；非 http/https 链接（如 javascript:）不生成
    <a>，按原文转义显示。代码段内不解析链接。
    """
    esc = html_mod.escape
    text = str(text or "")
    out, plain = [], []

    def flush():
        if plain:
            out.append(esc("".join(plain)))
            del plain[:]

    i = 0
    while i < len(text):
        if text.startswith("**", i):
            end = text.find("**", i + 2)
            if end > i + 2:
                flush()
                out.append("<strong>"
                           + _inline_html(text[i + 2:end], allow_links)
                           + "</strong>")
                i = end + 2
                continue
        if text[i] == "`":
            end = text.find("`", i + 1)
            if end > i + 1:
                flush()
                out.append(f'<span class="badge">{esc(text[i + 1:end])}</span>')
                i = end + 1
                continue
        if allow_links and text[i] == "[":
            parsed = _scan_link(text, i)
            if parsed:
                label, raw_url, end = parsed
                url = _safe_url(raw_url)
                flush()
                if url:
                    label_html = (_inline_html(label, allow_links=False)
                                  if label.strip() else esc(url))
                    out.append(_link_html(label_html, url))
                else:  # 非 http/https：不生成链接，原文转义
                    out.append(esc(text[i:end]))
                i = end
                continue
        if allow_links and _BARE_URL_RE.match(text, i):
            prev = text[i - 1] if i else ""
            # 前一字符是字母/数字/URL 字符时说明是更长串的一部分，不误认
            if not (prev.isalnum() or prev in "/._-=&?#%~"):
                url, end = _scan_bare_url(text, i)
                if _safe_url(url):
                    flush()
                    out.append(_link_html(esc(url), url))
                    i = end
                    continue
        plain.append(text[i])
        i += 1
    flush()
    return "".join(out)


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
        parts.append(f'<span class="agenda-title">{mark}'
                     f'{_inline_html(str(title))}</span>')
        meta = _item_field(item, "location", "note", "place")
        if meta is not None:
            parts.append(f'<span class="agenda-meta">'
                         f'{_inline_html(str(meta))}</span>')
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
                         agenda_date="", variant="daily"):
    """统一 HTML 报告渲染（长期规范）：日报/周报/今后同类报告一律走这里。

    自包含 HTML、离线可看、无外网资源、全转义防注入；Markdown 仅作可选导出。
    template: "magazine"（默认渐变杂志风）| "minimal"（白底衬线极简风）。
    schedule_items/todo_items: 可选 list of dict，在 hero 后渲染
    「今日日程/今日待办」，为空不渲染。
    """
    esc = html_mod.escape
    inline = _inline_html  # 先解析 Markdown 再逐段转义，见 _inline_html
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
                        f'<h1>{inline(line[2:])}</h1><div class="rule">✦ ✦ ✦</div></header>')
        elif line.startswith("## "):
            if in_list:
                body.append("</div>"); in_list = False
            body.append(f'<h2><span class="h2bar"></span>{inline(line[3:])}</h2>')
        elif line.startswith("### "):
            if in_list:
                body.append("</div>"); in_list = False
            body.append(f"<h3>{inline(line[4:])}</h3>")
        elif line.startswith("> "):
            body.append(f'<p class="quote">{inline(line[2:])}</p>')
        elif re.match(r"^(\d+\. |[-*] )", line):
            if not in_list:
                body.append('<div class="cards">'); in_list = True
            item = re.sub(r"^(\d+\. |[-*] )", "", line)
            # 摘要可跨多行缩进续写，全部收进同一张卡片（旧实现只收一行，
            # 其余行会掉到卡片外）；摘要同样走 inline，链接可点。
            brief_lines = []
            while (i < len(lines) and lines[i].startswith(("   ", "  "))
                   and lines[i].strip()):
                brief_lines.append(lines[i].strip()); i += 1
            brief = " ".join(brief_lines)
            body.append(f'<article class="card"><div class="title">{inline(item)}</div>'
                        + (f'<p class="brief">{inline(brief)}</p>' if brief else "")
                        + "</article>")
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
    return _page(title, "".join(body), template=template, variant=variant)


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
    """趋势周报入口：与日报同结构，画面特效区分（紫粉流光 WEEKLY 版式）。"""
    return render_markdown_html(
        md_text, title=f"AI 热点趋势周报 {date_str}", kicker="AI HOT DESK · WEEKLY",
        template=template, schedule_items=schedule_items, todo_items=todo_items,
        agenda_date=date_str, variant="weekly")
