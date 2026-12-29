#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LLM 调用记账 + 关键词即时提醒判定（v1.5.3 独立模块，仅标准库）。

记账：每次 LLM 调用记一行（provider / model / token 数 / 是否本地 /
估算费用），存 SQLite 表 ``llm_usage``；路径以 ``.json`` 结尾时改存
JSON 文件（同样的记录结构，原子写）。``cost_summary`` 按日 / 按模型汇总。

价格表 ``DEFAULT_PRICES`` 只是**占位估算**（单位：每 100 万 token 的价格，
currency 字段标币种），各厂商价格经常变动，**需用户按自己账号的实际
计费核对后覆盖**（record_call / estimate_cost 的 ``prices`` 参数，或改
本表）。本地模型（is_local=True，如 Ollama）费用恒为 0。
查不到价格的模型记 price_known=False、费用 0，汇总里单独计数，
不会把未知费用冒充成 0 元结论。

关键词提醒：``should_alert`` 是纯函数（文章 + 关键词 + 已提醒 id 集合
→ 是否提醒），不读文件不写库；已提醒记录存 ``keyword_alerts`` 表
（或同一 JSON 文件），``check_and_mark_alert`` 做「判定 + 落记」防重复。
"""
import json
import os
import re
import sqlite3
import tempfile
from datetime import date, datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))

PRICE_TABLE_NOTE = ("内置单价为占位估算（每 100 万 token），厂商价格经常变动，"
                    "请按自己账号的实际计费核对后用 prices 参数覆盖；"
                    "本地模型费用为 0。")

# 占位单价：{模型名: {"prompt_per_1m": x, "completion_per_1m": y, "currency": "CNY"}}
# 匹配规则：先精确匹配，再取最长的前缀匹配（覆盖带日期后缀的模型名）。
DEFAULT_PRICES = {
    "deepseek-chat":     {"prompt_per_1m": 2.0,  "completion_per_1m": 8.0,  "currency": "CNY"},
    "deepseek-reasoner": {"prompt_per_1m": 4.0,  "completion_per_1m": 16.0, "currency": "CNY"},
    "gpt-4o-mini":       {"prompt_per_1m": 1.1,  "completion_per_1m": 4.4,  "currency": "CNY"},
    "gpt-4o":            {"prompt_per_1m": 18.0, "completion_per_1m": 72.0, "currency": "CNY"},
    "qwen-plus":         {"prompt_per_1m": 0.8,  "completion_per_1m": 2.0,  "currency": "CNY"},
    "qwen-turbo":        {"prompt_per_1m": 0.3,  "completion_per_1m": 0.6,  "currency": "CNY"},
}


# ---------------------------------------------------------------- 价格估算

def _lookup_price(model, prices):
    table = prices if prices is not None else DEFAULT_PRICES
    if not model:
        return None
    if model in table:
        return table[model]
    best = None
    for name, price in table.items():
        if model.startswith(name) and (best is None or len(name) > len(best[0])):
            best = (name, price)
    return best[1] if best else None


def estimate_cost(provider, model, prompt_tokens=0, completion_tokens=0,
                  is_local=False, prices=None):
    """估算单次调用费用，返回 dict（不落库）。

    ``{estimated_cost, currency, price_known, is_local}``；
    本地模型费用 0、price_known=True；未知模型费用 0、price_known=False。
    prices 格式同 DEFAULT_PRICES，传入时完全替代内置表。
    """
    if is_local:
        return {"estimated_cost": 0.0, "currency": "CNY",
                "price_known": True, "is_local": True}
    price = _lookup_price(model, prices)
    if price is None:
        return {"estimated_cost": 0.0, "currency": "CNY",
                "price_known": False, "is_local": False}
    cost = (prompt_tokens * float(price.get("prompt_per_1m", 0))
            + completion_tokens * float(price.get("completion_per_1m", 0))) / 1_000_000.0
    return {"estimated_cost": round(cost, 6),
            "currency": price.get("currency", "CNY"),
            "price_known": True, "is_local": False}


# ---------------------------------------------------------------- 存储层

def _is_json_path(path):
    return str(path).lower().endswith(".json")


def _connect(db_path):
    directory = os.path.dirname(os.path.abspath(db_path))
    os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path):
    """建表（llm_usage / keyword_alerts），可重复调用。JSON 路径则确保文件存在。"""
    if _is_json_path(db_path):
        if not os.path.exists(db_path):
            _save_json_store(db_path, {"llm_usage": [], "keyword_alerts": {}})
        return db_path
    conn = _connect(db_path)
    try:
        conn.execute("""CREATE TABLE IF NOT EXISTS llm_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT NOT NULL, date TEXT NOT NULL,
            provider TEXT DEFAULT '', model TEXT DEFAULT '',
            prompt_tokens INTEGER DEFAULT 0,
            completion_tokens INTEGER DEFAULT 0,
            total_tokens INTEGER DEFAULT 0,
            is_local INTEGER DEFAULT 0,
            estimated_cost REAL DEFAULT 0,
            currency TEXT DEFAULT 'CNY',
            price_known INTEGER DEFAULT 1,
            purpose TEXT DEFAULT ''
        )""")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_llm_usage_date ON llm_usage(date)")
        conn.execute("""CREATE TABLE IF NOT EXISTS keyword_alerts (
            article_id TEXT PRIMARY KEY,
            matched_keywords TEXT DEFAULT '',
            title TEXT DEFAULT '',
            alerted_at TEXT NOT NULL
        )""")
        conn.commit()
    finally:
        conn.close()
    return db_path


def _load_json_store(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {"llm_usage": [], "keyword_alerts": {}}
    if isinstance(data, list):  # 兼容只存记录列表的旧格式
        return {"llm_usage": data, "keyword_alerts": {}}
    if isinstance(data, dict):
        data.setdefault("llm_usage", [])
        data.setdefault("keyword_alerts", {})
        return data
    return {"llm_usage": [], "keyword_alerts": {}}


def _save_json_store(path, store):
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".llm-cost-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(store, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _now_iso():
    return datetime.now(CST).isoformat(timespec="seconds")


def _date_of(ts):
    """从 ISO 时间戳取日期部分；解析不了就用今天（CST）。"""
    try:
        return datetime.fromisoformat(str(ts)).date().isoformat()
    except ValueError:
        return datetime.now(CST).date().isoformat()


# ---------------------------------------------------------------- 记账

def record_call(db_path, provider, model, prompt_tokens=0, completion_tokens=0,
                is_local=False, prices=None, ts=None, purpose=""):
    """记录一次 LLM 调用，返回落库后的记录 dict（含 id 与估算费用）。

    db_path 为 SQLite 路径（建议复用 desk_core.DB_PATH，表名 llm_usage
    不与现有表冲突），或以 .json 结尾的 JSON 文件路径。
    token 数为负抛 ValueError；拿不到 usage 时传 0 亦可（只记调用次数）。
    """
    prompt_tokens = int(prompt_tokens or 0)
    completion_tokens = int(completion_tokens or 0)
    if prompt_tokens < 0 or completion_tokens < 0:
        raise ValueError("token 数不能为负")
    ts = ts or _now_iso()
    est = estimate_cost(provider, model, prompt_tokens, completion_tokens,
                        is_local=is_local, prices=prices)
    rec = {
        "ts": ts, "date": _date_of(ts),
        "provider": str(provider or ""), "model": str(model or ""),
        "prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
        "is_local": bool(is_local),
        "estimated_cost": est["estimated_cost"], "currency": est["currency"],
        "price_known": est["price_known"], "purpose": str(purpose or ""),
    }
    init_db(db_path)
    if _is_json_path(db_path):
        store = _load_json_store(db_path)
        rec["id"] = (max([r.get("id", 0) for r in store["llm_usage"]], default=0) + 1)
        store["llm_usage"].append(rec)
        _save_json_store(db_path, store)
        return rec
    conn = _connect(db_path)
    try:
        cur = conn.execute(
            """INSERT INTO llm_usage
               (ts, date, provider, model, prompt_tokens, completion_tokens,
                total_tokens, is_local, estimated_cost, currency, price_known, purpose)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (rec["ts"], rec["date"], rec["provider"], rec["model"],
             prompt_tokens, completion_tokens, rec["total_tokens"],
             1 if is_local else 0, rec["estimated_cost"], rec["currency"],
             1 if rec["price_known"] else 0, rec["purpose"]))
        conn.commit()
        rec["id"] = cur.lastrowid
    finally:
        conn.close()
    return rec


def _load_usage(db_path, start_date, end_date):
    if _is_json_path(db_path):
        rows = _load_json_store(db_path)["llm_usage"]
        return [r for r in rows if start_date <= str(r.get("date", "")) <= end_date]
    if not os.path.exists(db_path):
        return []
    init_db(db_path)
    conn = _connect(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM llm_usage WHERE date BETWEEN ? AND ? ORDER BY date, id",
            (start_date, end_date)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _agg(rows):
    return {
        "calls": len(rows),
        "prompt_tokens": sum(int(r.get("prompt_tokens") or 0) for r in rows),
        "completion_tokens": sum(int(r.get("completion_tokens") or 0) for r in rows),
        "total_tokens": sum(int(r.get("total_tokens") or 0) for r in rows),
        "estimated_cost": round(sum(float(r.get("estimated_cost") or 0) for r in rows), 6),
        "unknown_price_calls": sum(1 for r in rows if not r.get("price_known", 1)),
    }


def cost_summary(db_path, days=30, end_date=None):
    """汇总最近 ``days`` 天（含今天，CST）的调用量与估算费用。

    返回 ``{days, start_date, end_date, total, totals_by_currency,
    by_day, by_model, price_note}``。by_day 覆盖区间内每一天（无调用
    的日子为 0）；by_model 按 (provider, model, is_local, currency) 分组、
    按费用降序。多币种时 total.estimated_cost 为 None，改看
    totals_by_currency，避免把不同币种相加。
    """
    days = max(1, int(days))
    end = end_date or datetime.now(CST).date()
    if isinstance(end, str):
        end = date.fromisoformat(end)
    start = end - timedelta(days=days - 1)
    rows = _load_usage(db_path, start.isoformat(), end.isoformat())

    currencies = sorted({r.get("currency") or "CNY" for r in rows})
    total = _agg(rows)
    total["currency"] = currencies[0] if len(currencies) == 1 else None
    if len(currencies) > 1:
        total["estimated_cost"] = None
    totals_by_currency = {
        cur: _agg([r for r in rows if (r.get("currency") or "CNY") == cur])
        for cur in currencies
    }

    by_day = []
    for i in range(days):
        d = (start + timedelta(days=i)).isoformat()
        entry = {"date": d}
        entry.update(_agg([r for r in rows if r.get("date") == d]))
        by_day.append(entry)

    groups = {}
    for r in rows:
        key = (r.get("provider") or "", r.get("model") or "",
               bool(r.get("is_local")), r.get("currency") or "CNY")
        groups.setdefault(key, []).append(r)
    by_model = []
    for (provider, model, is_local, currency), grp in groups.items():
        entry = {"provider": provider, "model": model,
                 "is_local": is_local, "currency": currency}
        entry.update(_agg(grp))
        by_model.append(entry)
    by_model.sort(key=lambda e: (-e["estimated_cost"], -e["calls"]))

    return {
        "days": days,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "total": total,
        "totals_by_currency": totals_by_currency,
        "by_day": by_day,
        "by_model": by_model,
        "price_note": PRICE_TABLE_NOTE,
    }


# ---------------------------------------------------------------- 关键词提醒

def normalize_keywords(keywords):
    """关键词入参归一化：list 或逗号/分号/换行分隔字符串 → 去空去重列表。"""
    if keywords is None:
        return []
    if isinstance(keywords, str):
        keywords = re.split(r"[,，\n;；]", keywords)
    out = []
    for kw in keywords:
        kw = str(kw).strip()
        if kw and kw not in out:
            out.append(kw)
    return out


def article_id_of(article):
    """文章唯一 id：优先 id 字段，缺失时用 url 兜底，都没有返回 ''。"""
    if not isinstance(article, dict):
        return ""
    return str(article.get("id") or article.get("url") or "").strip()


def match_alert_keywords(article, keywords):
    """文章 title/summary/body 中命中的关键词（大小写不敏感子串匹配，
    与 desk_core.match_keywords 口径一致）。纯函数。"""
    if not isinstance(article, dict):
        return []
    text = " ".join(str(article.get(f) or "")
                    for f in ("title", "summary", "body")).lower()
    if not text.strip():
        return []
    return [kw for kw in normalize_keywords(keywords) if kw.lower() in text]


def evaluate_alert(article, keywords, already_alerted_ids):
    """提醒判定详情（纯函数）：{should_alert, article_id, matched_keywords, reason}。

    reason 取值：matched / no_match / already_alerted / missing_id /
    no_keywords。没有 id 也没有 url 的文章无法防重复，判定不提醒。
    """
    aid = article_id_of(article)
    kws = normalize_keywords(keywords)
    matched = match_alert_keywords(article, kws)
    already = {str(x) for x in (already_alerted_ids or [])}
    if not kws:
        reason, ok = "no_keywords", False
    elif not matched:
        reason, ok = "no_match", False
    elif not aid:
        reason, ok = "missing_id", False
    elif aid in already:
        reason, ok = "already_alerted", False
    else:
        reason, ok = "matched", True
    return {"should_alert": ok, "article_id": aid,
            "matched_keywords": matched, "reason": reason}


def should_alert(article, keywords, already_alerted_ids):
    """是否应对该文章即时提醒（纯函数，返回 bool）。"""
    return evaluate_alert(article, keywords, already_alerted_ids)["should_alert"]


def load_alerted_ids(db_path):
    """已提醒过的文章 id 集合（SQLite keyword_alerts 表或 JSON 文件）。"""
    if _is_json_path(db_path):
        return set(_load_json_store(db_path)["keyword_alerts"].keys())
    if not os.path.exists(db_path):
        return set()
    init_db(db_path)
    conn = _connect(db_path)
    try:
        rows = conn.execute("SELECT article_id FROM keyword_alerts").fetchall()
        return {r[0] for r in rows}
    finally:
        conn.close()


def mark_alerted(db_path, article, matched_keywords=None, ts=None):
    """记录「已提醒」，返回 True=新记录，False=此前已记录过（不覆盖）。"""
    aid = article_id_of(article)
    if not aid:
        return False
    if matched_keywords is None:
        matched_keywords = []
    ts = ts or _now_iso()
    init_db(db_path)
    if _is_json_path(db_path):
        store = _load_json_store(db_path)
        if aid in store["keyword_alerts"]:
            return False
        store["keyword_alerts"][aid] = {
            "matched_keywords": list(matched_keywords),
            "title": str(article.get("title") or "")[:200],
            "alerted_at": ts,
        }
        _save_json_store(db_path, store)
        return True
    conn = _connect(db_path)
    try:
        cur = conn.execute(
            """INSERT OR IGNORE INTO keyword_alerts
               (article_id, matched_keywords, title, alerted_at)
               VALUES (?, ?, ?, ?)""",
            (aid, ",".join(matched_keywords),
             str(article.get("title") or "")[:200], ts))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def check_and_mark_alert(db_path, article, keywords, ts=None):
    """判定 + 落记一步完成：应提醒时先写入已提醒记录再返回判定结果，
    调用方随后真正弹通知；即使通知失败也不会重复提醒同一篇。
    返回 evaluate_alert 的 dict。"""
    result = evaluate_alert(article, keywords, load_alerted_ids(db_path))
    if result["should_alert"]:
        mark_alerted(db_path, article, result["matched_keywords"], ts=ts)
    return result


def prune_alerts(db_path, keep_days=90):
    """清理 keep_days 天前的已提醒记录，返回删除条数（防表无限增长）。"""
    cutoff = (datetime.now(CST) - timedelta(days=max(1, int(keep_days)))).isoformat(timespec="seconds")
    init_db(db_path)
    if _is_json_path(db_path):
        store = _load_json_store(db_path)
        before = len(store["keyword_alerts"])
        store["keyword_alerts"] = {
            k: v for k, v in store["keyword_alerts"].items()
            if str(v.get("alerted_at", "")) >= cutoff
        }
        _save_json_store(db_path, store)
        return before - len(store["keyword_alerts"])
    conn = _connect(db_path)
    try:
        cur = conn.execute("DELETE FROM keyword_alerts WHERE alerted_at < ?", (cutoff,))
        conn.commit()
        return cur.rowcount
    finally:
        conn.close()
