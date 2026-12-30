#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全文搜索 / 同事件去重 / 趋势周报 / 数据库维护（v1.5.3 独立模块，仅标准库）

与 desk_core.py 的约定（只读核对，未修改 desk_core）：
- 数据库默认路径 desk_core.DB_PATH = <BASE>/data/desk.db；本模块所有函数都接受
  db_path 参数，传 None 时才延迟 import desk_core 取 DB_PATH（避免 import 副作用）。
- articles.id 是 TEXT 主键（如 "rss:https://..."），不是整数，因此 FTS5 虚拟表
  不能拿它当 rowid：articles_fts 是独立（非 external-content）虚拟表，另存一列
  article_id UNINDEXED 做关联，title/summary/body/source 四列建索引。
- 后加列 favorite / read_at / kw_hit / collected_at / heat 在旧库上可能不存在，
  本模块用 PRAGMA table_info 探测，缺列时按默认值（未收藏/未读/无关键词）处理。
- 日期统一取 COALESCE(collected_at, created_at)（与 desk_core 日报口径一致），
  格式为 ISO 字符串，时区按东八区（与 desk_core.CST 一致）。

中文分词说明：
- 首选 trigram tokenizer（SQLite >= 3.34）：按三字子串索引，中文子串搜索可用；
  但长度 < 3 的词（如「芯片」「AI」）trigram 匹配不到，这类查询自动降级 LIKE。
- trigram 不可用时退 unicode61：整段中文会被当成一个 token，子串搜索基本失效，
  因此 unicode61 下含中文的查询同样降级 LIKE（结果里 engine 字段会标注）。
- FTS5 整体不可用时全部降级 LIKE，engine="like"、reason="fts_unavailable"。
"""
import difflib
import os
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

CST = timezone(timedelta(hours=8))
FTS_TABLE = "articles_fts"
_FTS_COLUMNS = ("title", "summary", "body", "source")
_EMPTY_SQL = "''"  # SQL 空字符串字面量


# ---------------------------------------------------------------- 基础工具
def _resolve_db_path(db_path):
    if db_path:
        return db_path
    import desk_core  # 延迟导入：仅在调用方没传 db_path 时
    return desk_core.DB_PATH


def _connect(db_path):
    conn = sqlite3.connect(_resolve_db_path(db_path), timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def _columns(conn, table):
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.Error:
        return set()


def _date_expr(cols):
    """文章日期表达式：优先 collected_at，回退 created_at。"""
    if "collected_at" in cols and "created_at" in cols:
        return "COALESCE(NULLIF(collected_at,''), created_at)"
    if "collected_at" in cols:
        return "collected_at"
    return "created_at"


def _col_expr(cols, name, default_sql):
    return name if name in cols else default_sql


def _parse_now(now):
    """now 可为 None / datetime / date / 'YYYY-MM-DD[THH:MM:SS]'，统一成东八区 datetime。"""
    if now is None:
        return datetime.now(CST)
    if isinstance(now, datetime):
        return now if now.tzinfo else now.replace(tzinfo=CST)
    if isinstance(now, date):
        return datetime(now.year, now.month, now.day, tzinfo=CST)
    s = str(now).strip().replace(" ", "T")
    if len(s) == 10:
        s += "T00:00:00"
    dt = datetime.fromisoformat(s)
    return dt if dt.tzinfo else dt.replace(tzinfo=CST)


def _window(days, now):
    """返回 (start_date, end_date_exclusive, [日期字符串...])，含今天共 days 天。"""
    days = max(1, int(days))
    today = _parse_now(now).date()
    start = today - timedelta(days=days - 1)
    dates = [(start + timedelta(days=i)).isoformat() for i in range(days)]
    return start, today + timedelta(days=1), dates


# ---------------------------------------------------------------- FTS5
def _fts_tokenizer_of(conn):
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name=?",
        (FTS_TABLE,)).fetchone()
    if not row or not row[0]:
        return None
    m = re.search(r"tokenize\s*=\s*'([^']+)'", row[0], re.I)
    return m.group(1).split()[0].lower() if m else "unicode61"


def ensure_fts(db_path=None, tokenizer="auto"):
    """确保 articles_fts 存在。tokenizer: auto（trigram 优先）/ trigram / unicode61。

    已存在的表不重建（换分词器请用 rebuild_fts）。返回
    {"available": bool, "tokenizer": str|None, "created": bool}；
    FTS5 不可用时 available=False，不抛异常。
    """
    conn = _connect(db_path)
    try:
        existing = _fts_tokenizer_of(conn)
        if existing:
            return {"available": True, "tokenizer": existing, "created": False}
        candidates = (["trigram", "unicode61"] if tokenizer == "auto"
                      else [tokenizer])
        cols = ", ".join(_FTS_COLUMNS)
        for tok in candidates:
            try:
                conn.execute(
                    f"CREATE VIRTUAL TABLE {FTS_TABLE} USING fts5("
                    f"article_id UNINDEXED, {cols}, tokenize='{tok}')")
                conn.commit()
                return {"available": True, "tokenizer": tok, "created": True}
            except sqlite3.Error:
                conn.rollback()
        return {"available": False, "tokenizer": None, "created": False}
    finally:
        conn.close()


def fts_status(db_path=None):
    """{"available", "tokenizer", "fts_rows", "articles"}，不建表。"""
    conn = _connect(db_path)
    try:
        tok = _fts_tokenizer_of(conn)
        articles = 0
        if _columns(conn, "articles"):
            articles = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        rows = (conn.execute(f"SELECT COUNT(*) FROM {FTS_TABLE}").fetchone()[0]
                if tok else 0)
        return {"available": bool(tok), "tokenizer": tok,
                "fts_rows": rows, "articles": articles}
    finally:
        conn.close()


def sync_fts(db_path=None):
    """增量同步 articles -> articles_fts：按 article_id 补齐新增、更新内容已变
    的行（分析后 summary 会变）、删除孤儿行（文章已删）。幂等，可反复调用。

    返回 {"available", "tokenizer", "added", "updated", "removed", "total"}。
    FTS5 不可用时 available=False，其余计数为 0，不抛异常。
    """
    info = ensure_fts(db_path)
    if not info["available"]:
        return {**info, "added": 0, "updated": 0, "removed": 0, "total": 0}
    conn = _connect(db_path)
    try:
        cols = _columns(conn, "articles")
        if not cols:
            return {**info, "added": 0, "updated": 0, "removed": 0, "total": 0}
        # 纯 SQL 增量比对，不把正文读进 Python（库大时省内存）
        sel = ", ".join(f"COALESCE({_col_expr(cols, c, _EMPTY_SQL)},'')"
                        for c in _FTS_COLUMNS)
        cur = conn.execute(
            f"DELETE FROM {FTS_TABLE} WHERE article_id NOT IN"
            " (SELECT id FROM articles)")
        removed = max(0, cur.rowcount)
        cur = conn.execute(
            f"INSERT INTO {FTS_TABLE}(article_id,{','.join(_FTS_COLUMNS)})"
            f" SELECT id, {sel} FROM articles WHERE id NOT IN"
            f" (SELECT article_id FROM {FTS_TABLE})")
        added = max(0, cur.rowcount)
        diff = " OR ".join(
            f"COALESCE(a.{c},'') IS NOT {FTS_TABLE}.{c}" if c in cols
            else f"'' IS NOT {FTS_TABLE}.{c}" for c in _FTS_COLUMNS)
        sets = ", ".join(
            f"{c}=(SELECT COALESCE({_col_expr(cols, c, _EMPTY_SQL)},'')"
            f" FROM articles WHERE id={FTS_TABLE}.article_id)"
            for c in _FTS_COLUMNS)
        cur = conn.execute(
            f"UPDATE {FTS_TABLE} SET {sets} WHERE EXISTS"
            f" (SELECT 1 FROM articles a WHERE a.id={FTS_TABLE}.article_id"
            f" AND ({diff}))")
        updated = max(0, cur.rowcount)
        total = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        conn.commit()
        return {**info, "added": added, "updated": updated, "removed": removed,
                "total": total}
    finally:
        conn.close()


def rebuild_fts(db_path=None, tokenizer="auto"):
    """删掉 articles_fts 重建并全量同步（只动 FTS 表，不动 articles）。"""
    conn = _connect(db_path)
    try:
        conn.execute(f"DROP TABLE IF EXISTS {FTS_TABLE}")
        conn.commit()
    finally:
        conn.close()
    info = ensure_fts(db_path, tokenizer=tokenizer)
    if not info["available"]:
        return {**info, "added": 0, "updated": 0, "removed": 0, "total": 0}
    return sync_fts(db_path)


def _like_escape(s):
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _has_cjk(s):
    return any("一" <= ch <= "鿿" or "぀" <= ch <= "ヿ"
               or "가" <= ch <= "힣" for ch in s)


def search(db_path=None, query="", filters=None, **kwargs):
    """关键词搜索 + 筛选。

    用法：search(db_path, "大模型 芯片", {"source_type": "rss", "unread_only": True})
    或 search(db_path, "大模型", source_type="rss", favorite_only=True)。
    filters/kwargs 支持：source_type（str 或 list）、source（精确来源名）、
    date_from / date_to（'YYYY-MM-DD' 含当天，或完整 ISO 时间）、
    favorite_only、unread_only、selected_only、min_score、
    limit（默认 50）、offset、engine（auto/fts/like，默认 auto）、
    auto_sync（默认 True，搜前先增量同步 FTS，保证新入库文章可搜）。

    多个关键词空格分隔，全部命中（AND），每个词匹配 title/summary/body/source 任一列。
    返回 {"engine": "fts"|"like"|"filter", "tokenizer", "reason", "query",
          "total": 命中总数（未分页）, "results": [文章 dict...]}。
    engine=like 时 reason 说明降级原因：fts_unavailable / short_query（有 <3 字词，
    trigram 匹配不到）/ cjk_unicode61 / forced。无关键词时 engine=filter。
    结果按 FTS 相关度（bm25）或日期倒序；每条含 rank（仅 FTS 有值）。
    """
    f = dict(filters or {})
    f.update(kwargs)
    query = (query or "").strip()
    tokens = query.split()
    limit = max(1, int(f.get("limit", 50)))
    offset = max(0, int(f.get("offset", 0)))
    want_engine = str(f.get("engine", "auto")).lower()

    conn = _connect(db_path)
    try:
        cols = _columns(conn, "articles")
        if not cols:
            return {"engine": "like", "tokenizer": None, "reason": "no_articles_table",
                    "query": query, "total": 0, "results": []}
        date_expr = _date_expr(cols)
        where, params = [], []

        # ---- 通用筛选 ----
        st = f.get("source_type", f.get("source_types"))
        if st:
            types = [st] if isinstance(st, str) else list(st)
            where.append(f"source_type IN ({','.join('?' * len(types))})")
            params.extend(types)
        if f.get("source"):
            where.append("source = ?")
            params.append(f["source"])
        if f.get("date_from"):
            where.append(f"{date_expr} >= ?")
            params.append(str(f["date_from"]))
        if f.get("date_to"):
            dto = str(f["date_to"])
            if len(dto) == 10:  # 纯日期含当天：< 次日
                nxt = (date.fromisoformat(dto) + timedelta(days=1)).isoformat()
                where.append(f"{date_expr} < ?")
                params.append(nxt)
            else:
                where.append(f"{date_expr} <= ?")
                params.append(dto)
        if f.get("favorite_only"):
            where.append(f"{_col_expr(cols, 'favorite', '0')} = 1")
        if f.get("unread_only"):
            read_col = "read_at" if "read_at" in cols else "NULL"
            where.append(f"({read_col} IS NULL OR {read_col} = '')")
        if f.get("selected_only"):
            where.append(f"{_col_expr(cols, 'selected', '0')} = 1")
        if f.get("min_score") is not None:
            where.append(f"{_col_expr(cols, 'score', '0')} >= ?")
            params.append(float(f["min_score"]))

        # ---- 决定搜索引擎 ----
        engine, reason, tokenizer = "filter", "", None
        if tokens:
            if want_engine == "like":
                engine, reason = "like", "forced"
            else:
                if f.get("auto_sync", True):
                    sync_fts(db_path)
                tokenizer = _fts_tokenizer_of(conn)
                if not tokenizer:
                    engine, reason = "like", "fts_unavailable"
                elif tokenizer == "trigram" and any(len(t) < 3 for t in tokens):
                    engine, reason = "like", "short_query"
                elif tokenizer != "trigram" and any(_has_cjk(t) for t in tokens):
                    engine, reason = "like", "cjk_unicode61"
                else:
                    engine = "fts"

        fields = {
            "id": "a.id", "source": "a.source", "source_type": "a.source_type",
            "title": "a.title", "url": "a.url", "published": "a.published",
            "summary": "a.summary",
            "score": _col_expr(cols, "score", "0").replace("score", "a.score")
                     if "score" in cols else "0",
            "favorite": "a.favorite" if "favorite" in cols else "0",
            "read_at": "a.read_at" if "read_at" in cols else "NULL",
            "kw_hit": "a.kw_hit" if "kw_hit" in cols else "''",
            "heat": "a.heat" if "heat" in cols else "0",
            "created_at": "a.created_at" if "created_at" in cols else "NULL",
            "collected_at": "a.collected_at" if "collected_at" in cols else "NULL",
        }
        select_sql = ", ".join(f"{expr} AS {name}" for name, expr in fields.items())
        # where 里的列名需加 a. 前缀（FTS join 时避免歧义）
        where_sql = " AND ".join(
            re.sub(r"(?<![\w.])(source_type|source|favorite|read_at|selected|score|"
                   r"collected_at|created_at)(?![\w])", r"a.\1", w) for w in where)

        if engine == "fts":
            match = " AND ".join('"' + t.replace('"', '""') + '"' for t in tokens)
            from_sql = (f"FROM {FTS_TABLE} JOIN articles a"
                        f" ON a.id = {FTS_TABLE}.article_id")
            cond = f"{FTS_TABLE} MATCH ?"
            all_where = " AND ".join([cond] + ([where_sql] if where_sql else []))
            all_params = [match] + params
            total = conn.execute(
                f"SELECT COUNT(*) {from_sql} WHERE {all_where}", all_params
            ).fetchone()[0]
            rows = conn.execute(
                f"SELECT {select_sql}, bm25({FTS_TABLE}) AS rank {from_sql}"
                f" WHERE {all_where} ORDER BY rank ASC, {date_expr.replace('collected_at','a.collected_at').replace('created_at','a.created_at')} DESC"
                " LIMIT ? OFFSET ?", all_params + [limit, offset]).fetchall()
        else:
            like_where, like_params = [], []
            if engine == "like":
                for t in tokens:
                    pat = "%" + _like_escape(t) + "%"
                    like_where.append(
                        "(a.title LIKE ? ESCAPE '\\' OR a.summary LIKE ? ESCAPE '\\'"
                        " OR a.body LIKE ? ESCAPE '\\' OR a.source LIKE ? ESCAPE '\\')")
                    like_params.extend([pat] * 4)
            all_where = " AND ".join(
                [w for w in [where_sql] + like_where if w]) or "1=1"
            all_params = params + like_params
            total = conn.execute(
                f"SELECT COUNT(*) FROM articles a WHERE {all_where}", all_params
            ).fetchone()[0]
            date_a = (date_expr.replace("collected_at", "a.collected_at")
                      .replace("created_at", "a.created_at"))
            rows = conn.execute(
                f"SELECT {select_sql}, NULL AS rank FROM articles a"
                f" WHERE {all_where} ORDER BY {date_a} DESC,"
                f" {_col_expr(cols, 'score', '0').replace('score', 'a.score') if 'score' in cols else '0'} DESC"
                " LIMIT ? OFFSET ?", all_params + [limit, offset]).fetchall()
        return {"engine": engine, "tokenizer": tokenizer, "reason": reason,
                "query": query, "total": total,
                "results": [dict(r) for r in rows]}
    finally:
        conn.close()


# ---------------------------------------------------------------- 同事件去重
def normalize_title(title):
    """标题规范化：NFKC + 小写 + 去标点/符号/空白，只留文字与数字。"""
    s = unicodedata.normalize("NFKC", title or "").lower()
    return "".join(ch for ch in s
                   if unicodedata.category(ch)[0] not in ("P", "S", "Z", "C"))


def _title_tokens(normalized):
    """相似度 token 集：拉丁词 + CJK 字符二元组（单字标题退回单字）。"""
    tokens = set(re.findall(r"[a-z0-9]+", normalized))
    cjk = "".join(ch for ch in normalized if _has_cjk(ch))
    if len(cjk) >= 2:
        tokens.update(cjk[i:i + 2] for i in range(len(cjk) - 1))
    elif cjk:
        tokens.add(cjk)
    return tokens


def title_similarity(title_a, title_b):
    """0~1：max(difflib 序列比, token Jaccard)，入参为原始标题。"""
    na, nb = normalize_title(title_a), normalize_title(title_b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    ta, tb = _title_tokens(na), _title_tokens(nb)
    jaccard = len(ta & tb) / len(ta | tb) if ta and tb else 0.0
    return max(ratio, jaccard)


def dedupe_groups(db_path=None, threshold=0.82, days=None, now=None, limit=None):
    """疑似同事件重复组（只报告，绝不删改数据）。

    标题规范化后算相似度，>= threshold 的用并查集聚类。days 限定只看最近
    N 天文章（None=全部）。候选对经 token 倒排索引生成，避免全表 O(n^2)；
    规范化后完全相同的标题必然同组。
    返回 [{group_id, size, max_similarity, representative_id, articles:[...]}]，
    按组大小、相似度降序；articles 含 id/title/source/source_type/url/
    created_at/score/favorite，representative 为组内 score、heat 最高者。
    """
    if not 0 < threshold <= 1:
        raise ValueError("threshold 须在 (0, 1] 内")
    conn = _connect(db_path)
    try:
        cols = _columns(conn, "articles")
        if not cols:
            return []
        date_expr = _date_expr(cols)
        where, params = "title IS NOT NULL AND title != ''", []
        if days:
            start, _, _ = _window(days, now)
            where += f" AND substr({date_expr},1,10) >= ?"
            params.append(start.isoformat())
        rows = conn.execute(
            "SELECT id, title, source, source_type, url,"
            f" {_col_expr(cols, 'score', '0')} AS score,"
            f" {_col_expr(cols, 'heat', '0')} AS heat,"
            f" {_col_expr(cols, 'favorite', '0')} AS favorite,"
            f" {date_expr} AS created_at FROM articles WHERE {where}",
            params).fetchall()
    finally:
        conn.close()

    arts = [dict(r) for r in rows]
    for a in arts:
        a["_norm"] = normalize_title(a["title"])
        a["_tokens"] = _title_tokens(a["_norm"])
    arts = [a for a in arts if a["_norm"]]

    parent = list(range(len(arts)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    pair_sim = {}

    def union(i, j, sim):
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri
        key = (min(i, j), max(i, j))
        pair_sim[key] = max(sim, pair_sim.get(key, 0.0))

    # 规范化完全相同：直接同组
    by_norm = defaultdict(list)
    for i, a in enumerate(arts):
        by_norm[a["_norm"]].append(i)
    for idxs in by_norm.values():
        for j in idxs[1:]:
            union(idxs[0], j, 1.0)
    # 候选对：共享 token；过热 token（出现在 >5% 文章）跳过防爆炸
    inverted = defaultdict(list)
    for i, a in enumerate(arts):
        for t in a["_tokens"]:
            inverted[t].append(i)
    hot = max(50, len(arts) // 20)
    candidates = set()
    for idxs in inverted.values():
        if len(idxs) > hot:
            continue
        for x in range(len(idxs)):
            for y in range(x + 1, len(idxs)):
                candidates.add((idxs[x], idxs[y]))
    for i, j in candidates:
        if find(i) == find(j) and pair_sim.get((i, j), 0) >= threshold:
            continue
        na, nb = arts[i]["_norm"], arts[j]["_norm"]
        if na == nb:
            continue
        # 长度比粗筛：difflib ratio 上界为 2*min/(la+lb)
        if 2 * min(len(na), len(nb)) / (len(na) + len(nb)) < threshold:
            ta, tb = arts[i]["_tokens"], arts[j]["_tokens"]
            jac = len(ta & tb) / len(ta | tb) if ta and tb else 0.0
            if jac < threshold:
                continue
            union(i, j, jac)
            continue
        sim = title_similarity(arts[i]["title"], arts[j]["title"])
        if sim >= threshold:
            union(i, j, sim)

    groups = defaultdict(list)
    for i in range(len(arts)):
        groups[find(i)].append(i)
    out = []
    for idxs in groups.values():
        if len(idxs) < 2:
            continue
        sims = [s for (i, j), s in pair_sim.items()
                if i in idxs and j in idxs]
        members = sorted(
            (arts[i] for i in idxs),
            key=lambda a: (-(a["score"] or 0), -(a["heat"] or 0),
                           a["created_at"] or ""))
        out.append({
            "size": len(idxs),
            "max_similarity": round(max(sims) if sims else 1.0, 4),
            "representative_id": members[0]["id"],
            "articles": [{k: a[k] for k in
                          ("id", "title", "source", "source_type", "url",
                           "created_at", "score", "favorite")}
                         for a in members],
        })
    out.sort(key=lambda g: (-g["size"], -g["max_similarity"]))
    if limit:
        out = out[:int(limit)]
    for n, g in enumerate(out, 1):
        g["group_id"] = n
    return out


# ---------------------------------------------------------------- 趋势 / 周报
def trend_stats(db_path=None, days=7, now=None, top_sources=10, top_keywords=10):
    """最近 days 天（含今天，东八区）的趋势统计。

    返回 {days, start_date, end_date, total, avg_score（仅 score>0 的已评分文章
    均值）, scored_count, favorite_count, unread_count,
    daily: [{date,count,avg_score}]（零填充）, by_source_type: [{source_type,
    count,share}], top_sources: [{source,count,avg_score}],
    top_keywords: [{keyword,count,daily:[与 daily 对齐的每日命中数]}],
    keyword_trend: {keyword: [每日命中数]}}。关键词来自 kw_hit 列（逗号分隔）。
    """
    start, end_excl, dates = _window(days, now)
    conn = _connect(db_path)
    try:
        cols = _columns(conn, "articles")
        base = {"days": len(dates), "start_date": dates[0], "end_date": dates[-1],
                "total": 0, "avg_score": 0.0, "scored_count": 0,
                "favorite_count": 0, "unread_count": 0,
                "daily": [{"date": d, "count": 0, "avg_score": 0.0} for d in dates],
                "by_source_type": [], "top_sources": [],
                "top_keywords": [], "keyword_trend": {}}
        if not cols:
            return base
        date_expr = _date_expr(cols)
        score_expr = _col_expr(cols, "score", "0")
        fav_expr = _col_expr(cols, "favorite", "0")
        read_expr = _col_expr(cols, "read_at", "NULL")
        kw_expr = _col_expr(cols, "kw_hit", "''")
        rows = conn.execute(
            f"SELECT substr({date_expr},1,10) AS d, source, source_type,"
            f" {score_expr} AS score, {fav_expr} AS favorite,"
            f" {read_expr} AS read_at, {kw_expr} AS kw_hit FROM articles"
            f" WHERE substr({date_expr},1,10) >= ?"
            f" AND substr({date_expr},1,10) < ?",
            (start.isoformat(), end_excl.isoformat())).fetchall()
    finally:
        conn.close()

    daily_count, daily_scores = Counter(), defaultdict(list)
    type_count, source_count = Counter(), Counter()
    source_scores = defaultdict(list)
    kw_daily = defaultdict(Counter)
    scores, fav_n, unread_n = [], 0, 0
    for r in rows:
        d = r["d"]
        daily_count[d] += 1
        type_count[r["source_type"] or "(未知)"] += 1
        source_count[r["source"] or "(未知)"] += 1
        if r["score"] and r["score"] > 0:
            scores.append(r["score"])
            daily_scores[d].append(r["score"])
            source_scores[r["source"] or "(未知)"].append(r["score"])
        if r["favorite"]:
            fav_n += 1
        if not r["read_at"]:
            unread_n += 1
        for kw in str(r["kw_hit"] or "").split(","):
            kw = kw.strip()
            if kw:
                kw_daily[kw][d] += 1

    def _avg(vals):
        return round(sum(vals) / len(vals), 3) if vals else 0.0

    total = len(rows)
    base.update({
        "total": total, "avg_score": _avg(scores), "scored_count": len(scores),
        "favorite_count": fav_n, "unread_count": unread_n,
        "daily": [{"date": d, "count": daily_count.get(d, 0),
                   "avg_score": _avg(daily_scores.get(d, []))} for d in dates],
        "by_source_type": [
            {"source_type": t, "count": c,
             "share": round(c / total, 4) if total else 0.0}
            for t, c in type_count.most_common()],
        "top_sources": [
            {"source": s, "count": c, "avg_score": _avg(source_scores.get(s, []))}
            for s, c in source_count.most_common(top_sources)],
    })
    kw_totals = sorted(((kw, sum(cnt.values())) for kw, cnt in kw_daily.items()),
                       key=lambda kv: (-kv[1], kv[0]))[:top_keywords]
    base["top_keywords"] = [
        {"keyword": kw, "count": c,
         "daily": [kw_daily[kw].get(d, 0) for d in dates]}
        for kw, c in kw_totals]
    base["keyword_trend"] = {k["keyword"]: k["daily"] for k in base["top_keywords"]}
    return base


def _md_escape(s):
    return str(s or "").replace("|", "｜").replace("\n", " ").strip()


def weekly_report_text(db_path=None, days=7, now=None, top_articles=10):
    """生成 Markdown 周报文本（默认最近 7 天）：概览/每日条数/来源类型/
    Top 来源/关键词趋势/高分文章。纯文本生成，不写文件、不推送。"""
    stats = trend_stats(db_path, days=days, now=now)
    start, end_excl, _ = _window(days, now)
    conn = _connect(db_path)
    try:
        cols = _columns(conn, "articles")
        top = []
        if cols and "score" in cols:
            date_expr = _date_expr(cols)
            top = conn.execute(
                "SELECT title, url, source, score FROM articles"
                f" WHERE substr({date_expr},1,10) >= ?"
                f" AND substr({date_expr},1,10) < ? AND score > 0"
                " ORDER BY score DESC, heat DESC LIMIT ?"
                if "heat" in cols else
                "SELECT title, url, source, score FROM articles"
                f" WHERE substr({date_expr},1,10) >= ?"
                f" AND substr({date_expr},1,10) < ? AND score > 0"
                " ORDER BY score DESC LIMIT ?",
                (start.isoformat(), end_excl.isoformat(), int(top_articles))
            ).fetchall()
    finally:
        conn.close()

    lines = [f"# AI 热点周报（{stats['start_date']} ~ {stats['end_date']}）", "",
             f"- 本周共收录 **{stats['total']}** 条，已评分 {stats['scored_count']} 条，"
             f"平均分 {stats['avg_score']}",
             f"- 收藏 {stats['favorite_count']} 条，未读 {stats['unread_count']} 条",
             "", "## 每日条数", "", "| 日期 | 条数 | 平均分 |", "| --- | ---: | ---: |"]
    lines += [f"| {d['date']} | {d['count']} | {d['avg_score']} |"
              for d in stats["daily"]]
    lines += ["", "## 来源类型分布", ""]
    if stats["by_source_type"]:
        lines += ["| 类型 | 条数 | 占比 |", "| --- | ---: | ---: |"]
        lines += [f"| {_md_escape(t['source_type'])} | {t['count']} |"
                  f" {t['share'] * 100:.1f}% |" for t in stats["by_source_type"]]
    else:
        lines.append("（本周无数据）")
    lines += ["", "## Top 来源", ""]
    if stats["top_sources"]:
        lines += ["| 来源 | 条数 | 平均分 |", "| --- | ---: | ---: |"]
        lines += [f"| {_md_escape(s['source'])} | {s['count']} | {s['avg_score']} |"
                  for s in stats["top_sources"]]
    else:
        lines.append("（本周无数据）")
    lines += ["", "## 关键词命中趋势", ""]
    if stats["top_keywords"]:
        header = "| 关键词 | 合计 | " + " | ".join(
            d["date"][5:] for d in stats["daily"]) + " |"
        lines += [header, "| --- | ---: |" + " ---: |" * len(stats["daily"])]
        for k in stats["top_keywords"]:
            lines.append(f"| {_md_escape(k['keyword'])} | {k['count']} | "
                         + " | ".join(str(n) for n in k["daily"]) + " |")
    else:
        lines.append("（本周无关键词命中）")
    lines += ["", "## 高分文章", ""]
    if top:
        for r in top:
            title = _md_escape(r["title"]) or "（无标题）"
            link = f"[{title}]({r['url']})" if r["url"] else title
            lines.append(f"- {link}　`{r['score']}` · {_md_escape(r['source'])}")
    else:
        lines.append("（本周无已评分文章）")
    # v1.6.4 使用不到一周/数据不足：补近 7 天社会热点，与日报同格式条目
    covered = sum(1 for d in stats["daily"] if d["count"] > 0)
    if covered < days or stats["total"] < 20:
        lines += ["", "## 近 7 天社会热点（数据补齐）", "",
                  f"> 本地数据覆盖 {covered} 天（不足一周），以下用最近 7 天社会热点补齐周报。", ""]
        social = []
        conn = _connect(db_path)
        try:
            cols = _columns(conn, "articles")
            if cols and "source_type" in cols:
                date_expr = _date_expr(cols)
                heat_expr = "heat" if "heat" in cols else "0"
                social = conn.execute(
                    "SELECT title, url, source, score FROM articles"
                    f" WHERE source_type IN ('social','hot_news','video_topic')"
                    f" AND substr({date_expr},1,10) >= ?"
                    f" AND substr({date_expr},1,10) < ?"
                    f" ORDER BY {heat_expr} DESC, score DESC LIMIT 20",
                    (start.isoformat(), end_excl.isoformat())).fetchall()
                if not social:  # 近7天无社会热点，退到最近收录并标注
                    social = conn.execute(
                        "SELECT title, url, source, score FROM articles"
                        " WHERE source_type IN ('social','hot_news','video_topic')"
                        f" ORDER BY {date_expr} DESC LIMIT 20").fetchall()
                    if social:
                        lines.append("> 近 7 天暂无社会热点，以下为最近收录的社会热点。")
                        lines.append("")
        finally:
            conn.close()
        if social:
            for r in social:
                title = _md_escape(r["title"]) or "（无标题）"
                link = f"[{title}]({r['url']})" if r["url"] else title
                score = f"`{r['score']}` · " if r["score"] else ""
                lines.append(f"- {link}　{score}{_md_escape(r['source'])}")
                lines.append("   社会热点 · 近7天补齐")
        else:
            lines.append("（暂无社会热点数据，先点「抓取社会热搜」采集）")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- 数据库维护
def enable_wal(db_path=None):
    """开启 WAL 日志模式（持久生效，之后所有连接受益），返回实际 journal_mode。
    :memory: 等不支持 WAL 的库返回其原模式（如 'memory'），不抛异常。"""
    conn = _connect(db_path)
    try:
        row = conn.execute("PRAGMA journal_mode=WAL").fetchone()
        return row[0] if row else ""
    finally:
        conn.close()


def _db_file_size(path):
    total = 0
    for suffix in ("", "-wal", "-shm"):
        try:
            total += os.path.getsize(path + suffix)
        except OSError:
            pass
    return total


def db_maintenance(db_path=None, retention_days=None, runs_retention_days=90,
                   now=None):
    """数据库维护：清过期 runs 日志 -> ANALYZE -> VACUUM，返回前后大小。

    - runs_retention_days：删除 runs 表中 ts 早于该天数的日志（默认 90；
      传 None 不清 runs）。runs 表不存在则跳过。
    - retention_days：默认 None，绝不删 articles；只有明确传入时才删
      日期早于该天数且未收藏（favorite != 1）的旧文，并同步清理 FTS 孤儿。
      旧库没有 favorite 列时为安全起见跳过删文（结果里 note 说明）。
    - VACUUM 需无其他连接占用，建议在采集空闲时调用。
    返回 {size_before, size_after, freed_bytes, deleted_runs, deleted_articles,
          journal_mode, note}。大小含 -wal/-shm 文件（维护后先 checkpoint）。
    """
    path = _resolve_db_path(db_path)
    size_before = _db_file_size(path) if path != ":memory:" else 0
    deleted_runs = deleted_articles = 0
    notes = []
    today = _parse_now(now).date()

    conn = sqlite3.connect(path, timeout=30)
    conn.isolation_level = None  # 手动事务，VACUUM 不能在事务内
    try:
        cols = _columns(conn, "articles")
        conn.execute("BEGIN")
        try:
            if runs_retention_days is not None and _columns(conn, "runs"):
                cutoff = (today - timedelta(days=int(runs_retention_days))).isoformat()
                cur = conn.execute(
                    "DELETE FROM runs WHERE substr(ts,1,10) < ?", (cutoff,))
                deleted_runs = max(0, cur.rowcount)
            if retention_days is not None and cols:
                if "favorite" not in cols:
                    notes.append("articles 无 favorite 列，跳过旧文清理")
                else:
                    cutoff = (today - timedelta(days=int(retention_days))).isoformat()
                    date_expr = _date_expr(cols)
                    cur = conn.execute(
                        f"DELETE FROM articles WHERE substr({date_expr},1,10) < ?"
                        " AND COALESCE(favorite,0) != 1", (cutoff,))
                    deleted_articles = max(0, cur.rowcount)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        if deleted_articles and _fts_tokenizer_of(conn):
            conn.execute(
                f"DELETE FROM {FTS_TABLE} WHERE article_id NOT IN"
                " (SELECT id FROM articles)")
        conn.execute("ANALYZE")
        conn.execute("VACUUM")
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        row = conn.execute("PRAGMA journal_mode").fetchone()
        journal_mode = row[0] if row else ""
    finally:
        conn.close()
    size_after = _db_file_size(path) if path != ":memory:" else 0
    return {"size_before": size_before, "size_after": size_after,
            "freed_bytes": size_before - size_after,
            "deleted_runs": deleted_runs,
            "deleted_articles": deleted_articles,
            "journal_mode": journal_mode, "note": "；".join(notes)}
