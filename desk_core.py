#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 热点助手 — 采集与分析核心模块（仅依赖 Python 标准库）

由 desktop_app.py 调用；支持直接运行脚本时自适应路径，或用环境变量 AIHOT_DESK_HOME 指定数据目录。
"""
import base64
import concurrent.futures
import email.utils
import html as html_mod
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import platform_utils
import report_html as _report_html
try:
    import credentials_vault as _vault
    import llm_cost as _llm_cost
    import search_trends as _search_trends
    import sources_health as _sources_health
except Exception:  # 模块缺失时降级，不影响原功能
    _vault = _llm_cost = _search_trends = _sources_health = None


def _app_dir():
    """数据目录：Windows 用 exe/源码同级目录；macOS/Linux 用用户数据目录。

    macOS 的 .app 包内目录不可写，Linux 的 AppImage 挂载目录也是只读，
    因此非 Windows 平台统一放到用户目录下。
    """
    if platform_utils.IS_WINDOWS:
        if getattr(sys, "frozen", False):
            return os.path.dirname(os.path.abspath(sys.executable))
        return os.path.dirname(os.path.abspath(__file__))
    return platform_utils.default_data_dir()


BASE = os.environ.get("AIHOT_DESK_HOME") or _app_dir()


def resource_path(name):
    """优先读取数据目录下用户自定义的文件，否则回退到打包内置资源。"""
    p = os.path.join(BASE, name)
    if os.path.exists(p):
        return p
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, name)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), name)


CONFIG_PATH = os.path.join(BASE, "config.json")
SOURCES_PATH = resource_path("sources.json")
DATA_DIR = os.path.join(BASE, "data")
DB_PATH = os.path.join(DATA_DIR, "desk.db")
STATUS_PATH = os.path.join(DATA_DIR, "status.json")
REPORT_DIR = os.path.join(DATA_DIR, "reports")
LOG_PATH = os.path.join(DATA_DIR, "run.log")
CST = timezone(timedelta(hours=8))

DEFAULT_CFG = {
    "deepseek_api_key": "",
    "deepseek_base_url": "https://api.deepseek.com/v1",
    "deepseek_model": "deepseek-chat",
    "weread_cookie": "",
    "mps": [],
    "schedule_mode": "daily",      # daily=每天定时一次；interval=按间隔循环
    "daily_time": "08:00",         # 每日推送时间（24小时制 HH:MM）
    "poll_minutes": 60,            # 仅 interval 模式使用
    "report_hour": 8,
    "daily_catchup": True,         # 早上开机错过当天推送时间时，上午 11 点前补推一次
    "push_local": True,            # 桌面弹通知卡片 + 自动打开日报
    "push_wechat_enabled": True,   # 微信推送总开关（渠道/凭据为空时仍不推送）
    "push_on_report_generated": True,  # 日报生成后自动微信推送
    "push_wechat_channel": "",     # "" / "serverchan" / "pushplus" / "wecom"
    "push_wechat_key": "",         # SendKey / PushPlus Token / 企业微信机器人 Webhook
    "video_hot_enabled": True,     # 采集视频热点（B站热门、抖音热搜话题、头条热榜）
    "video_hot_limit": 12,         # 每个平台最多取多少条视频热点
    "video_hot_rss": True,         # 视频热点是否进入日报「视频热点」区块
    "social_hot_enabled": True,    # 采集社会热搜新闻（微博/知乎/官媒/RSSHub 等）
    "social_limit": 12,            # 每个社会热搜源最多取多少条
    "social_hot_rss": True,        # 社会热搜是否进入日报「社会热搜」区块
    "vision_base_url": "",         # 可选：OpenAI 兼容多模态接口地址（用于「看画面」解读视频封面）
    "vision_api_key": "",
    "vision_model": "",
    "llm_provider": "deepseek",    # deepseek / ollama / local（本地模型免 API Key）
    "local_base_url": "http://127.0.0.1:11434/v1",
    "local_model": "",
    "keywords": [],                 # 关键词订阅：关注的领域/话题，命中后单独成组
    "keyword_enabled": True,
    "theme": "light",               # light / dark 界面主题
}

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(REPORT_DIR, exist_ok=True)

LOCK = threading.Lock()
STATUS = {
    "state": "idle",
    "step": "待启动",
    "detail": "",
    "started_at": None,
    "updated_at": datetime.now(CST).isoformat(timespec="seconds"),
    "counters": {},
    "error": "",
}

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def now_cst():
    return datetime.now(CST)


def log(step, detail="", state=None, counters=None):
    with LOCK:
        STATUS["step"] = step
        STATUS["detail"] = detail
        STATUS["updated_at"] = now_cst().isoformat(timespec="seconds")
        if state:
            STATUS["state"] = state
        if counters:
            STATUS["counters"].update(counters)
        if state == "running" and not STATUS["started_at"]:
            STATUS["started_at"] = STATUS["updated_at"]
        if state in ("idle", "done", "error"):
            STATUS["started_at"] = None
    line = f"[{STATUS['updated_at']}] [{state or STATUS['state']}] {step} {detail}"
    print(line, flush=True)
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    try:
        with open(STATUS_PATH, "w", encoding="utf-8") as f:
            json.dump(STATUS, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def save_json(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


_CFG_DECRYPT_ERROR = ""


def get_cfg():
    cfg = dict(DEFAULT_CFG)
    raw = load_json(CONFIG_PATH, {})
    if _vault is not None:
        try:
            raw = _vault.decrypt_config(raw)
        except Exception as e:
            # 解密失败（换机器/账号）：保留密文原样，绝不覆盖；界面据此提示重填
            global _CFG_DECRYPT_ERROR
            _CFG_DECRYPT_ERROR = str(e)
    cfg.update(raw)
    return cfg


def save_cfg(updates):
    cfg = get_cfg()
    cfg.update(updates)
    out = cfg
    if _vault is not None and not _CFG_DECRYPT_ERROR:
        try:
            out = _vault.encrypt_config(cfg)
        except Exception:
            out = cfg
    save_json(CONFIG_PATH, out)
    return cfg


def migrate_credentials():
    """启动时把明文凭据迁移为 DPAPI 加密（Windows），带备份；失败不丢数据。"""
    if _vault is None or not os.path.exists(CONFIG_PATH):
        return {"status": "skipped"}
    try:
        return _vault.migrate_config_file(CONFIG_PATH)
    except Exception as e:
        log("凭据加密迁移失败", str(e)[:120])
        return {"status": "error", "error": str(e)[:120]}


def health_store():
    return _sources_health.HealthStore(config_path=CONFIG_PATH) if _sources_health else None


def user_sources_store():
    return _sources_health.UserSourcesStore(config_path=CONFIG_PATH) if _sources_health else None


def merged_rss_sources(include_disabled=False):
    if _sources_health is None:
        return load_json(SOURCES_PATH, [])
    try:
        return user_sources_store().merged_sources(
            builtin_path=SOURCES_PATH, include_disabled=include_disabled)
    except Exception as e:
        log("自定义源读取失败，回退内置源", str(e)[:120])
        return load_json(SOURCES_PATH, [])


def _record_health(channel, ok, error="", duration_ms=None):
    try:
        hs = health_store()
        if hs:
            hs.record(channel, ok, error=error, duration_ms=duration_ms)
    except Exception:
        pass


_LAST_KW_ALERTS = []


def pop_keyword_alerts():
    out = list(_LAST_KW_ALERTS)
    _LAST_KW_ALERTS.clear()
    return out


def _ensure_mps_schema(conn):
    """确保 mps 表存在且含 wechat_id/enabled 列（旧库原地迁移，不丢数据）。

    wechat_id 保存仅知微信号、尚无法反查 MP_WXS_ ID 的待补全公众号；
    这类记录 enabled=0，不参与采集。迁移可重复调用。
    """
    conn.execute("""CREATE TABLE IF NOT EXISTS mps (
        id TEXT PRIMARY KEY, name TEXT, tier TEXT DEFAULT 'T2',
        enabled INTEGER DEFAULT 1, wechat_id TEXT DEFAULT ''
    )""")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(mps)")}
    if "enabled" not in cols:
        conn.execute("ALTER TABLE mps ADD COLUMN enabled INTEGER DEFAULT 1")
    if "wechat_id" not in cols:
        conn.execute("ALTER TABLE mps ADD COLUMN wechat_id TEXT DEFAULT ''")
    conn.execute("UPDATE mps SET wechat_id='' WHERE wechat_id IS NULL")
    conn.execute("UPDATE mps SET enabled=1 WHERE enabled IS NULL")


def init_db():
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("""CREATE TABLE IF NOT EXISTS articles (
        id TEXT PRIMARY KEY,
        source TEXT, source_type TEXT, title TEXT, url TEXT,
        published TEXT, summary TEXT, body TEXT, score REAL DEFAULT 0,
        ai_related INTEGER DEFAULT 0, selected INTEGER DEFAULT 0,
        created_at TEXT
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_created ON articles(created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_selected ON articles(selected)")
    try:
        conn.execute("ALTER TABLE articles ADD COLUMN analyzed INTEGER DEFAULT 0")
        conn.execute("UPDATE articles SET analyzed=1 WHERE score>0")
        conn.commit()
    except Exception:
        pass
    try:
        conn.execute("ALTER TABLE articles ADD COLUMN collected_at TEXT")
        conn.execute("UPDATE articles SET collected_at=created_at WHERE collected_at IS NULL OR collected_at=''")
        conn.commit()
    except Exception:
        pass
    # 视频热点相关字段：封面、UP主、时长、平台热度
    for col, decl in (("cover", "TEXT"), ("author", "TEXT"),
                      ("duration_sec", "INTEGER DEFAULT 0"), ("heat", "INTEGER DEFAULT 0"),
                      ("kw_hit", "TEXT")):
        try:
            conn.execute(f"ALTER TABLE articles ADD COLUMN {col} {decl}")
        except Exception:
            pass
    # 收藏 / 已读标记（v1.5.2）；稍后读/阅读进度（v1.6.0）
    for col, decl in (("favorite", "INTEGER DEFAULT 0"), ("read_at", "TEXT"),
                      ("read_later", "INTEGER DEFAULT 0"),
                      ("read_progress", "INTEGER DEFAULT 0")):
        try:
            conn.execute(f"ALTER TABLE articles ADD COLUMN {col} {decl}")
        except Exception:
            pass
    conn.execute("""CREATE TABLE IF NOT EXISTS learning_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        topic TEXT DEFAULT '', title TEXT DEFAULT '', url TEXT DEFAULT '',
        summary TEXT DEFAULT '', notes TEXT DEFAULT '', steps TEXT DEFAULT '',
        status TEXT DEFAULT '待学', created_at TEXT, updated_at TEXT
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_learning_topic ON learning_items(topic)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_articles_favorite ON articles(favorite)")
    conn.commit()
    _ensure_mps_schema(conn)
    conn.execute("""CREATE TABLE IF NOT EXISTS runs (
        id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, step TEXT, detail TEXT
    )""")
    conn.commit()
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        pass
    cfg = get_cfg()
    for mp in cfg.get("mps", []):
        if not isinstance(mp, dict) or not mp.get("id") or not mp.get("name"):
            continue
        conn.execute(
            "INSERT OR IGNORE INTO mps(id,name,tier,wechat_id,enabled) VALUES(?,?,?,?,?)",
            (mp["id"], mp["name"], mp.get("tier", "T2"),
             str(mp.get("wechat_id") or ""),
             1 if mp.get("enabled", 1) else 0))
    conn.commit()
    conn.close()


# ---------------- 收藏/已读/学习收藏/备份（v1.5.2） ----------------
def set_article_flag(article_id, favorite=None, read=None, read_later=None, progress=None):
    """设置文章收藏/已读/稍后读/阅读进度标记，返回 (favorite, read_at)。"""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    if favorite is not None:
        conn.execute("UPDATE articles SET favorite=? WHERE id=?", (1 if favorite else 0, article_id))
    if read is not None:
        conn.execute("UPDATE articles SET read_at=? WHERE id=?",
                     (now_cst().isoformat(timespec="seconds") if read else None, article_id))
    if read_later is not None:
        conn.execute("UPDATE articles SET read_later=? WHERE id=?",
                     (1 if read_later else 0, article_id))
    if progress is not None:
        conn.execute("UPDATE articles SET read_progress=? WHERE id=?",
                     (max(0, min(100, int(progress))), article_id))
    conn.commit()
    row = conn.execute("SELECT favorite, read_at FROM articles WHERE id=?", (article_id,)).fetchone()
    conn.close()
    return row or (0, None)


def set_articles_read(article_ids, read=True, exempt_favorite=True):
    """v1.6.5 一键已读/撤销：批量标记，返回实际变更的 id 列表。

    exempt_favorite 时收藏与稍后读豁免（与已看移出主页的豁免口径一致），
    已是目标状态的条目不重复计入，撤销时只恢复本次真正改动的条目。
    """
    ids = [str(i) for i in dict.fromkeys(article_ids or []) if i]
    if not ids:
        return []
    conn = sqlite3.connect(DB_PATH, timeout=30)
    changed = []
    stamp = now_cst().isoformat(timespec="seconds") if read else None
    for i in range(0, len(ids), 400):
        chunk = ids[i:i + 400]
        marks = ",".join("?" * len(chunk))
        cond = "read_at IS NULL" if read else "read_at IS NOT NULL"
        if read and exempt_favorite:
            cond += " AND coalesce(favorite,0)=0 AND coalesce(read_later,0)=0"
        rows = conn.execute(
            f"SELECT id FROM articles WHERE id IN ({marks}) AND {cond}",
            chunk).fetchall()
        hit = [r[0] for r in rows]
        if hit:
            conn.execute(
                f"UPDATE articles SET read_at=? WHERE id IN ({','.join('?' * len(hit))})",
                [stamp] + hit)
            changed.extend(hit)
    conn.commit()
    conn.close()
    return changed


def normalize_search_history(history, keyword="", limit=12):
    """v1.6.5 搜索历史：新词置顶、去重、截断；keyword 为空时只清洗旧历史。"""
    out = []
    kw = (keyword or "").strip()
    for item in ([kw] if kw else []) + list(history or []):
        item = str(item or "").strip()
        if item and item not in out:
            out.append(item)
        if len(out) >= max(1, int(limit)):
            break
    return out


# ---------------- v1.6.0：来源质量/归档/数据占用 ----------------
def source_quality(min_count=3):
    """按来源统计质量分：平均分、精选率、收藏率合成 0-100，低质来源自动降权系数。

    返回 [{source, count, avg_score, selected_rate, quality, weight}]，weight 0.5-1.0，
    供排序降权与健康/周报展示；样本不足 min_count 的来源 weight=1 不降权。
    """
    conn = sqlite3.connect(DB_PATH, timeout=30)
    rows = conn.execute(
        """SELECT source, count(*), avg(score), avg(selected), avg(favorite)
           FROM articles WHERE source IS NOT NULL AND source!=''
           GROUP BY source ORDER BY count(*) DESC""").fetchall()
    conn.close()
    out = []
    for source, cnt, avg_score, sel_rate, fav_rate in rows:
        quality = round(min(100.0, (avg_score or 0) * 6 + (sel_rate or 0) * 30
                            + (fav_rate or 0) * 10), 1)
        weight = 1.0 if cnt < min_count else round(0.5 + quality / 200.0, 3)
        out.append({"source": source, "count": cnt, "avg_score": round(avg_score or 0, 2),
                    "selected_rate": round(sel_rate or 0, 3), "quality": quality,
                    "weight": min(1.0, weight)})
    return out


def data_dir_usage():
    """数据目录占用：{total_bytes, files:[(name,bytes)...前10]}。"""
    total, files = 0, []
    for root, _dirs, names in os.walk(BASE):
        for name in names:
            try:
                size = os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
            total += size
            files.append((os.path.relpath(os.path.join(root, name), BASE), size))
    files.sort(key=lambda x: -x[1])
    return {"total_bytes": total, "files": files[:10]}


def archive_old_articles(days=90, keep_favorite=True):
    """自动归档：删除 days 天前入库且未收藏/未稍后读的文章，返回删除条数。

    只删 articles 行（日报文件不动）；keep_favorite 时保留收藏与稍后读。
    """
    cutoff = (now_cst() - timedelta(days=max(7, int(days)))).strftime("%Y-%m-%d")
    cond = "substr(coalesce(collected_at,created_at,''),1,10) < ? AND substr(coalesce(collected_at,created_at,''),1,10) != ''"
    if keep_favorite:
        cond += " AND coalesce(favorite,0)=0 AND coalesce(read_later,0)=0"
    conn = sqlite3.connect(DB_PATH, timeout=30)
    cur = conn.execute(f"DELETE FROM articles WHERE {cond}", (cutoff,))
    n = cur.rowcount
    conn.commit(); conn.close()
    if n:
        log("自动归档", f"清理 {days} 天前旧文章 {n} 条（保留收藏/稍后读）")
    return n


def extract_share_url(text):
    """从抖音等分享口令整段文本中提取第一个 http(s) 链接；无则返回空串。"""
    m = re.search(r"https?://\S+", text or "")
    return m.group(0).rstrip(".,;:!?") if m else ""


def learning_list(topic=""):
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    if topic:
        rows = conn.execute("SELECT * FROM learning_items WHERE topic=? ORDER BY updated_at DESC, id DESC",
                            (topic,)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM learning_items ORDER BY updated_at DESC, id DESC").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def learning_topics():
    conn = sqlite3.connect(DB_PATH, timeout=30)
    rows = conn.execute("SELECT DISTINCT topic FROM learning_items WHERE topic!='' ORDER BY topic").fetchall()
    conn.close()
    return [r[0] for r in rows]


def learning_save(item):
    """新增或更新学习条目，返回 id。url 可为分享口令，自动提取链接。"""
    now = now_cst().isoformat(timespec="seconds")
    url = extract_share_url(item.get("url", "")) or (item.get("url", "") or "").strip()
    vals = (item.get("topic", "").strip(), item.get("title", "").strip(), url,
            item.get("summary", ""), item.get("notes", ""), item.get("steps", ""),
            item.get("status", "待学") or "待学", now)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    if item.get("id"):
        conn.execute("""UPDATE learning_items SET topic=?,title=?,url=?,summary=?,notes=?,steps=?,
                        status=?,updated_at=? WHERE id=?""", vals + (item["id"],))
        lid = item["id"]
    else:
        cur = conn.execute("""INSERT INTO learning_items
            (topic,title,url,summary,notes,steps,status,updated_at,created_at)
            VALUES(?,?,?,?,?,?,?,?,?)""", vals + (now,))
        lid = cur.lastrowid
    conn.commit(); conn.close()
    return lid


def learning_delete(item_id):
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.execute("DELETE FROM learning_items WHERE id=?", (item_id,))
    conn.commit(); conn.close()


def learning_seed_opencv():
    """首次打开学习收藏时放一条 OpenCV 结构占位（不编造链接）。"""
    if learning_list():
        return False
    learning_save({"topic": "OpenCV", "title": "第1课：Canny 边缘检测（示例占位）", "url": "",
                   "summary": "灰度→高斯模糊→Canny 双阈值→边缘叠加。把教程视频链接粘到链接栏即可。",
                   "notes": "", "steps": "1. pip install opencv-python\n2. 读图转灰度并模糊\n3. cv2.Canny(img, 50, 150)\n4. 改阈值对比效果",
                   "status": "待学"})
    return True


def export_backup(path):
    """导出学习收藏+收藏文章+配置（不含密钥）为 JSON 备份，返回条数。"""
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    favs = [dict(r) for r in conn.execute(
        "SELECT id,source,title,url,published,summary FROM articles WHERE favorite=1").fetchall()]
    conn.close()
    cfg = {k: v for k, v in get_cfg().items()
           if "key" not in k.lower() and "cookie" not in k.lower()}
    data = {"app": "ai-hot-desk", "exported_at": now_cst().isoformat(timespec="seconds"),
            "learning_items": learning_list(), "favorite_articles": favs, "config": cfg}
    try:  # v1.6.0：备份包含待办/日历
        import planner_core as _planner
        data["planner"] = _planner.Planner(
            os.path.join(DATA_DIR, "planner.db")).export_planner()
    except Exception:
        pass
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    return len(data["learning_items"]), len(favs)


def import_backup(path):
    """导入备份中的学习收藏（按标题+链接去重），返回新增条数。不覆盖现有配置/密钥。"""
    data = load_json(path, {})
    existing = {(i["title"], i["url"]) for i in learning_list()}
    n = 0
    for it in data.get("learning_items", []):
        if (it.get("title", ""), it.get("url", "")) in existing:
            continue
        learning_save(it); n += 1
    try:  # v1.6.0：导入待办/日历（去重在 planner_core 内）
        if data.get("planner"):
            import planner_core as _planner
            _planner.Planner(
                os.path.join(DATA_DIR, "planner.db")).import_planner(data["planner"])
    except Exception:
        pass
    return n


def http_get(url, headers=None, timeout=15):
    hdrs = {"User-Agent": UA}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.status, resp.read()


def strip_tags(s):
    s = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", s or "", flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html_mod.unescape(s)).strip()


def weread_headers():
    cfg = get_cfg()
    return {
        "Cookie": cfg.get("weread_cookie", ""),
        "User-Agent": UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Origin": "https://weread.qq.com",
        "Referer": "https://weread.qq.com/",
    }


def weread_cookie_configured(cfg=None):
    """是否已配置微信读书登录 Cookie（只判空，不校验有效性、不联网）。"""
    cfg = get_cfg() if cfg is None else cfg
    return bool(str(cfg.get("weread_cookie") or "").strip())


# 兼容别名：调用方按「是否已登录」语义取用时更直观。
weread_logged_in = weread_cookie_configured


def mp_no_login_guidance():
    """未登录微信读书时公众号功能的降级说明（不绕过登录、不伪造书架结果）。"""
    return ("提示：未配置微信读书登录，已跳过微信读书书架查询；"
            "仍可查看已订阅与搜狗微信结果。搜狗结果只有名称/微信号、无法反查公众号 ID，"
            "可先按微信号保存为待补全（不参与采集），或粘贴公众号文章/主页链接解析 ID；"
            "如需书架匹配与自动采集，再扫码登录微信读书。")


def _mp_name_from_html(page_html):
    """从公众号公开页面 HTML 里尽力提取名称；取不到返回空串。"""
    page_html = page_html or ""
    for pat in (r'id=["\']js_name["\'][^>]*>(.*?)</(?:span|div|h[1-6]|p|a)>',
                r'class=["\'][^"\']*profile_nickname[^"\']*["\'][^>]*>(.*?)</(?:span|div|h[1-6]|p)>',
                r'var\s+nickname\s*=\s*["\']([^"\']+)["\']',
                r'"nickname"\s*:\s*"([^"]+)"'):
        m = re.search(pat, page_html, re.S | re.I)
        if m:
            name = strip_tags(m.group(1)) if "<" in m.group(1) else html_mod.unescape(m.group(1)).strip()
            if name:
                return name
    return ""


def _weread_cover_name(mp_id):
    """用微信读书 cover 接口补公众号名；未配置 Cookie 时直接降级，绝不发请求。"""
    if not weread_cookie_configured():
        return ""
    try:
        _, raw = http_get(
            "https://weread.qq.com/api/mp/cover?" + urllib.parse.urlencode({"bookId": mp_id}),
            weread_headers(), timeout=12)
        return (json.loads(raw.decode("utf-8", "ignore")) or {}).get("name") or ""
    except Exception:
        return ""


def build_mp_link(review_id, book_id=""):
    token = str(review_id or "").strip()
    prefix = f"{book_id}_" if book_id else ""
    if prefix and token.startswith(prefix):
        token = token[len(prefix):]
    elif "_" in token:
        token = token.split("_")[-1]
    token = token.replace("~", "_")
    return "https://mp.weixin.qq.com/s/" + urllib.parse.quote(token, safe="")


def extract_js_content(page_html):
    m = re.search(r'id=["\']js_content["\'][^>]*>(.*?)</div>\s*(?:<script|</body>|$)',
                  page_html or "", flags=re.S | re.I)
    if not m:
        m = re.search(r'id=["\']js_content["\'][^>]*>(.*)', page_html or "", flags=re.S | re.I)
    return strip_tags(m.group(1)) if m else ""


def collect_mp(mp):
    """微信读书 cover 增量采集：每个号取最新一篇"""
    mp_id, name = mp["id"], mp["name"]
    url = "https://weread.qq.com/api/mp/cover?" + urllib.parse.urlencode({"bookId": mp_id})
    try:
        _, raw = http_get(url, weread_headers(), timeout=18)
        data = json.loads(raw.decode("utf-8"))
        if data.get("errCode") not in (None, 0):
            return {"ok": False, "name": name, "err": f"errCode {data.get('errCode')}: {data.get('errMsg','')}"}
        review_id = data.get("reviewId")
        title = data.get("title") or ""
        if not review_id or not title:
            return {"ok": False, "name": name, "err": "未返回最新文章"}
        art_id = "weread:" + review_id
        link = build_mp_link(review_id, mp_id)
        body = ""
        try:
            cu = "https://weread.qq.com/web/mp/content?" + urllib.parse.urlencode({"reviewId": review_id})
            _, ch = http_get(cu, weread_headers(), timeout=20)
            raw_text = ch.decode("utf-8", errors="ignore")
            if not raw_text.lstrip().startswith("{"):
                body = extract_js_content(raw_text)
        except Exception as e:
            body = ""
            log("正文未取到，已保留标题与原文链接", f"{name}（如频繁出现请扫码刷新 Cookie）：{str(e)[:50]}")
        pub = now_cst().strftime("%Y-%m-%d %H:%M")
        brief = body[:180] if body else ("最新发布：" + title)
        return {"ok": True, "name": name, "article": {
            "id": art_id, "source": name, "source_type": "mp", "title": title,
            "url": link, "published": pub, "summary": brief, "body": body[:20000],
            "created_at": now_cst().isoformat(timespec="seconds"), "tier": mp.get("tier", "T2"),
        }}
    except Exception as e:
        return {"ok": False, "name": name, "err": str(e)}


SHELF_CACHE = {"ts": 0, "items": []}
VERTICAL_WORDS = ("大模型", "AI", "人工智能", "程序员", "编程", "算法", "开发", "技术",
                  "机器学习", "深度学习", "数据", "算力", "芯片", "代码", "极客")


def guess_tier(name):
    return "T1_5" if any(w.lower() in (name or "").lower() for w in VERTICAL_WORDS) else "T2"


def weread_shelf_mps(force=False):
    """读取微信读书书架中已关注的公众号（MP_WXS_ 开头的订阅书），带 60 秒缓存。"""
    if not force and time.time() - SHELF_CACHE["ts"] < 60 and SHELF_CACHE["items"] is not None:
        return SHELF_CACHE["items"]
    url = "https://weread.qq.com/web/shelf/sync?" + urllib.parse.urlencode(
        {"userVid": "", "synckey": 0, "lectureSynckey": 0})
    try:
        _, raw = http_get(url, weread_headers(), timeout=20)
        data = json.loads(raw.decode("utf-8", errors="ignore"))
        if data.get("errCode") or data.get("errcode") or (data.get("errMsg") and not data.get("books")):
            raise RuntimeError(f"微信读书返回错误：{data.get('errMsg') or data.get('errCode')}（请检查 Cookie 是否过期）")
        items = []
        seen = set()
        # 微信读书曾在 data/books 与 books 之间切换；兼容两种结构，
        # 避免接口正常返回但 GUI 误判为空书架。
        payload = data.get("data") if isinstance(data.get("data"), dict) else data
        books = payload.get("books") or payload.get("bookList") or payload.get("items") or []
        if isinstance(books, dict):
            books = list(books.values())
        for b in books:
            if not isinstance(b, dict):
                continue
            bid = str(b.get("bookId") or b.get("id") or "")
            if bid.startswith("MP_WXS_") and bid not in seen:
                seen.add(bid)
                items.append({"id": bid, "name": b.get("title") or b.get("name") or bid})
        SHELF_CACHE.update({"ts": time.time(), "items": items})
        return items
    except Exception as e:
        raise RuntimeError(f"读取微信读书书架失败：{e}")


def add_mp_records(records):
    """把 [{id,name,tier,wechat_id,enabled}] 写入 mps 表，返回新增数量。

    wechat_id/enabled 可选：仅知微信号的待补全记录应传 enabled=0，
    采集只取 enabled=1，因此待补全记录不会参与采集。旧三字段记录兼容。
    """
    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        _ensure_mps_schema(conn)
        n = 0
        for r in records or []:
            if not isinstance(r, dict) or not r.get("id") or not r.get("name"):
                continue
            enabled = r.get("enabled", 1)
            cur = conn.execute(
                "INSERT OR IGNORE INTO mps(id,name,tier,wechat_id,enabled) VALUES(?,?,?,?,?)",
                (str(r["id"]), str(r["name"]), r.get("tier") or guess_tier(r["name"]),
                 str(r.get("wechat_id") or ""), 1 if enabled else 0))
            n += cur.rowcount if cur.rowcount > 0 else 0
        conn.commit()
        return n
    finally:
        conn.close()


def _classify_mp_identifier(identifier):
    """把手动输入归类为 (kind, value)。

    kind: mp_id（MP_WXS_数字）/ biz（__biz 原始值）/ wechat（微信号）/ url。
    微信号无法合规反查公众号 ID，这里只分类、不做任何绕登录查询。
    """
    s = str(identifier or "").strip().strip("，。；;")
    if not s:
        raise ValueError("请输入公众号 ID、__biz 或微信号")
    # 搜狗结果的内部 id / 带标签粘贴
    for prefix in ("sogou:", "微信号：", "微信号:", "wechat_id:", "wechat:", "wx:"):
        if s.lower().startswith(prefix.lower()):
            s = s[len(prefix):].strip()
            break
    if s.startswith("http://") or s.startswith("https://"):
        return "url", s
    m = re.search(r"(?:__biz|biz)\s*=\s*([^&\s\"'<>]+)", s)
    if m:
        return "biz", urllib.parse.unquote(m.group(1))
    if s.lower().startswith(("biz:", "__biz:")):
        return "biz", s.split(":", 1)[1].strip()
    m = re.fullmatch(r"MP_WXS_(\d+)", s, re.I)
    if m:
        return "mp_id", "MP_WXS_" + m.group(1)
    if s.isdigit():
        return "mp_id", "MP_WXS_" + s
    # __biz 是数字 ID 的 base64（常见 Mz...== 形态）。仅在形态明确时按 biz 处理，
    # 避免把普通微信号误判：带填充符，或 M 开头且能解出较长数字串。
    if re.fullmatch(r"[A-Za-z0-9+/=_-]+", s):
        num = _decode_biz(s)
        if num and (s.endswith("=") or (s.startswith("M") and len(num) >= 5
                                        and len(s) >= 12)):
            return "biz", s
    return "wechat", s


def add_mp_manual(name, identifier, tier=None, wechat_id=""):
    """手动添加公众号（免微信读书登录）。

    identifier 支持 MP_WXS_数字 / 纯数字 ID / __biz / 微信号（也兼容公众号链接）。
    - 能确定 ID：enabled=1，正常参与采集（采集本身仍需微信读书登录）。
    - 只有微信号：无法反查 ID，以 WECHAT_<微信号>、enabled=0、wechat_id 列
      保存为待补全，不参与采集；日后拿到文章/主页链接解析出 ID 再补全。
    若已有同微信号的待补全记录而这次拿到真实 ID，会用真实 ID 替换待补全行。

    返回 dict：{id,name,tier,wechat_id,enabled,pending,added,guidance,notice,message}。
    """
    name = str(name or "").strip()
    if not name:
        raise ValueError("请输入公众号名称")
    kind, value = _classify_mp_identifier(identifier)
    wechat_id = str(wechat_id or "").strip()
    guidance = ""
    if kind == "url":
        # 链接里带 __biz 时 parse_mp_home_url 不联网也能解析；文章链接走公开页解析。
        if "__biz=" in value:
            rec = parse_mp_home_url(value)
        else:
            rec = extract_mp_from_url(value)
        mp_id, enabled = rec["id"], 1
    elif kind == "biz":
        num = _decode_biz(value)
        if not num:
            raise ValueError("__biz 解析失败，请确认复制的是公众号主页链接中的 __biz 值")
        mp_id, enabled = "MP_WXS_" + num, 1
    elif kind == "mp_id":
        mp_id, enabled = value, 1
    else:
        wechat_id = value
        mp_id, enabled = "WECHAT_" + wechat_id, 0
        guidance = ("提示：仅凭微信号无法反查公众号 ID，已保存为待补全（不参与采集）；"
                    "拿到该号的文章/主页链接后粘贴解析，即可补全为可采集订阅。")
    tier = tier or guess_tier(name)

    os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=30)
    try:
        _ensure_mps_schema(conn)
        existing = conn.execute(
            "SELECT id,name,tier,wechat_id,enabled FROM mps WHERE id=?", (mp_id,)).fetchone()
        added = False
        if existing is None:
            cur = conn.execute(
                "INSERT OR IGNORE INTO mps(id,name,tier,wechat_id,enabled) VALUES(?,?,?,?,?)",
                (mp_id, name, tier, wechat_id, enabled))
            added = cur.rowcount > 0
            existing = conn.execute(
                "SELECT id,name,tier,wechat_id,enabled FROM mps WHERE id=?", (mp_id,)).fetchone()
        elif wechat_id and not existing[3]:
            conn.execute("UPDATE mps SET wechat_id=? WHERE id=?", (wechat_id, mp_id))
            existing = conn.execute(
                "SELECT id,name,tier,wechat_id,enabled FROM mps WHERE id=?", (mp_id,)).fetchone()
        if enabled:
            # 真实 ID 补全：移除同微信号/同名的待补全行，避免列表里留重复的禁用项。
            if wechat_id:
                conn.execute("DELETE FROM mps WHERE id=? AND enabled=0",
                             ("WECHAT_" + wechat_id,))
            conn.execute(
                "DELETE FROM mps WHERE name=? AND enabled=0 AND id LIKE 'WECHAT_%' AND id!=?",
                (name, mp_id))
        conn.commit()
    finally:
        conn.close()
    row_id, row_name, row_tier, row_wechat, row_enabled = existing
    pending = not row_enabled or str(row_id).startswith("WECHAT_")
    if pending and not guidance:
        guidance = ("提示：该公众号尚待补全公众号 ID，不参与采集；"
                    "拿到文章/主页链接后粘贴解析即可补全。")
    message = guidance or ("已添加公众号，可参与采集（采集需微信读书登录）。"
                           if added else "该公众号已在订阅列表中。")
    return {"id": row_id, "name": row_name, "tier": row_tier or tier,
            "wechat_id": row_wechat or wechat_id, "enabled": int(row_enabled or 0),
            "pending": bool(pending), "added": bool(added),
            "guidance": guidance, "notice": guidance, "message": message}


def parse_pub_dt(raw):
    s = str(raw or "").strip()
    if not s:
        return now_cst()
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt is not None:
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(CST)
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone(timedelta(hours=8)))
        return dt.astimezone(CST)
    except Exception:
        return now_cst()


def fmt_pub_display(s):
    """把历史库里残留的 RFC 日期或 ISO T 格式统一显示为 YYYY-MM-DD HH:MM。"""
    s = str(s or "").strip()
    if not s:
        return ""
    if len(s) >= 16 and s[4] == "-" and s[7] == "-" and s[10] in ("T", " "):
        return s[:16].replace("T", " ")
    return parse_pub_dt(s).strftime("%Y-%m-%d %H:%M")


def parse_feed(xml_bytes, source_name, max_items=5):
    text = xml_bytes.decode("utf-8", errors="ignore")
    text = re.sub(r"<\?xml[^>]*\?>", "", text, count=1)
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        m = re.search(r"<(rss|feed|rdf:RDF)[\s>]", text, re.I)
        if not m:
            return []
        start = m.start()
        end = text.rfind("</" + m.group(1) + ">")
        if end < 0:
            return []
        try:
            root = ET.fromstring(text[start:end + len(m.group(1)) + 3])
        except ET.ParseError:
            return []
    tag = root.tag.lower()
    entries = root.findall(".//item") if tag == "rss" else root.findall(".//{http://www.w3.org/2005/Atom}entry")
    if not entries:
        entries = root.findall(".//item") or root.findall(".//entry")
    out = []
    for e in entries[:max_items]:
        def pick(*names):
            for nm in names:
                el = e.find(nm)
                if el is not None and (el.text or "").strip():
                    return el.text.strip()
                for child in e:
                    if child.tag.split("}")[-1].lower() == nm.lower():
                        if child.text and child.text.strip():
                            return child.text.strip()
                        href = child.attrib.get("href")
                        if href:
                            return href
            return ""
        title = html_mod.unescape(strip_tags(pick("title")))
        link = pick("link", "guid")
        if link.startswith("http"):
            pass
        else:
            link = pick("{http://www.w3.org/2005/Atom}link")
        if not link.startswith("http"):
            for child in e:
                if child.tag.split("}")[-1].lower() == "link" and child.attrib.get("href", "").startswith("http"):
                    link = child.attrib["href"]
                    break
        desc = strip_tags(pick("description", "summary", "content"))[:800]
        dt = parse_pub_dt(pick("pubDate", "published", "updated"))
        pub = dt.strftime("%Y-%m-%d %H:%M")
        if title and link.startswith("http"):
            out.append({"id": "rss:" + link, "source": source_name, "source_type": "rss",
                        "title": title, "url": link, "published": pub,
                        "summary": desc, "body": desc, "created_at": dt.isoformat(timespec="seconds"), "tier": "T2"})
    return out


def fetch_one_rss(src):
    try:
        _, raw = http_get(src["url"], timeout=12)
        return parse_feed(raw, src.get("name") or src["id"])
    except Exception:
        return []


def insert_articles(items):
    if not items:
        return 0
    conn = sqlite3.connect(DB_PATH, timeout=30)
    n = 0
    _pending_kw = []
    now_iso = now_cst().isoformat(timespec="seconds")
    for a in items:
        try:
            kw_hit = ",".join(match_keywords(f"{a.get('title', '')} {a.get('summary', '')} {a.get('body', '')}"))
            cur = conn.execute("""INSERT OR IGNORE INTO articles
                (id,source,source_type,title,url,published,summary,body,created_at,collected_at,
                 cover,author,duration_sec,heat,kw_hit,selected)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (a["id"], a["source"], a["source_type"], a["title"], a["url"],
                 a["published"], a.get("summary") or a.get("title") or "（无简介）",
                 a["body"], a["created_at"], now_iso,
                 a.get("cover", ""), a.get("author", ""),
                 int(a.get("duration_sec", 0) or 0), int(a.get("heat", 0) or 0),
                 kw_hit, 1 if kw_hit else 0))
            added = max(0, cur.rowcount)
            n += added
            if added and kw_hit:
                _pending_kw.append((a, kw_hit))
        except Exception:
            pass
    conn.commit()
    conn.close()
    # 关键词即时提醒：事务提交后再落记，避免与入库连接抢写锁
    if _pending_kw and _llm_cost is not None:
        for a, kw_hit in _pending_kw:
            try:
                if _llm_cost.check_and_mark_alert(DB_PATH, a, get_keywords()):
                    _LAST_KW_ALERTS.append(
                        {"title": a.get("title", ""), "kw": kw_hit, "url": a.get("url", "")})
            except Exception:
                pass
    if n and _search_trends is not None:
        try:
            _search_trends.sync_fts(DB_PATH)
        except Exception:
            pass
    return n


def _local_opener():
    """本地模型端点直连（避免本机代理把 127.0.0.1 请求劫持走）。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def detect_local_models(base_url=None):
    """探测本地模型列表（兼容 Ollama 原生 /api/tags 与 OpenAI 兼容 /v1/models）。返回 (models, msg)。"""
    base = (base_url or get_cfg().get("local_base_url") or "http://127.0.0.1:11434/v1").rstrip("/")
    root = base[:-3] if base.endswith("/v1") else base
    models = []
    # 1) OpenAI 兼容 /models
    try:
        req = urllib.request.Request(base + "/models", headers={"Accept": "application/json"})
        with _local_opener().open(req, timeout=6) as r:
            data = json.loads(r.read().decode("utf-8", errors="ignore"))
        for m in (data.get("data") or []):
            mid = m.get("id")
            if mid:
                models.append(mid)
    except Exception:
        pass
    # 2) Ollama 原生 /api/tags
    if not models:
        try:
            req = urllib.request.Request(root + "/api/tags", headers={"Accept": "application/json"})
            with _local_opener().open(req, timeout=6) as r:
                data = json.loads(r.read().decode("utf-8", errors="ignore"))
            for m in (data.get("models") or []):
                name = m.get("name") or m.get("model")
                if name:
                    models.append(name)
        except Exception:
            pass
    if models:
        return models, f"发现 {len(models)} 个本地模型"
    return [], "未发现本地模型（请确认 Ollama / LM Studio 已启动并已 ollama pull 下载模型）"


def _llm_endpoint():
    """返回 (url, model, api_key, is_local)，按配置的模型来源选择。"""
    cfg = get_cfg()
    provider = (cfg.get("llm_provider") or "deepseek").lower()
    if provider in ("ollama", "local", "local_openai"):
        base = (cfg.get("local_base_url") or "http://127.0.0.1:11434/v1").rstrip("/")
        model = (cfg.get("local_model") or "").strip()
        return base + "/chat/completions", model, "local", True
    base_url = cfg.get("deepseek_base_url") or DEFAULT_CFG["deepseek_base_url"]
    return (base_url.rstrip("/") + "/chat/completions",
            cfg.get("deepseek_model") or DEFAULT_CFG["deepseek_model"],
            cfg.get("deepseek_api_key", ""), False)


def _llm_chat(prompt, max_tokens=700, temperature=0.2, tries=3):
    """调用配置的模型来源（DeepSeek 云端或本地模型）并返回文本。

    针对实测到的两类抖动做加固：
    - 偶发读超时 → 超时放宽到 90s，并做指数退避重试；
    - 429 限流 / 5xx 临时故障 → 退避后重试，避免整批条目因一次抖动全失败。
    """
    url, model, key, is_local = _llm_endpoint()
    if not model:
        log("模型未配置", "请在「API Key 与模型设置」里选择模型来源并填写模型名")
        return None
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": temperature,
    }).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    opener = _local_opener() if is_local else urllib.request.build_opener()
    timeout = 300 if is_local else 90  # 本地模型首次要加载进 GPU，冷启动可能上百秒
    last_err = ""
    for attempt in range(tries):
        req = urllib.request.Request(url, data=body, headers=headers)
        try:
            with opener.open(req, timeout=timeout) as resp:
                d = json.loads(resp.read().decode("utf-8"))
            _record_health("llm", True)
            if _llm_cost is not None:
                try:
                    u = d.get("usage") or {}
                    _llm_cost.record_call(
                        DB_PATH, "local" if is_local else "deepseek", model,
                        u.get("prompt_tokens", 0) or 0, u.get("completion_tokens", 0) or 0,
                        is_local=is_local)
                except Exception:
                    pass
            return (d.get("choices") or [{}])[0].get("message", {}).get("content") or ""
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code}"
            if e.code in (400, 401, 402, 403):
                break  # 参数/鉴权/余额问题，重试无意义
        except Exception as e:
            last_err = f"{type(e).__name__}: {str(e)[:80]}"
        if attempt < tries - 1:
            time.sleep(2.0 * (attempt + 1))
    _record_health("llm", False, error=last_err)
    log("模型调用失败", f"{last_err}（已重试 {tries} 次）")
    return None


# 兼容旧调用名
_deepseek_chat = _llm_chat


def analyze_one(art):
    cfg = get_cfg()
    if (cfg.get("llm_provider") or "deepseek").lower() in ("deepseek",) and not cfg.get("deepseek_api_key"):
        return None
    if not (cfg.get("llm_provider") or "deepseek").lower() in ("deepseek",) and not (cfg.get("local_model") or "").strip():
        return None
    prompt = (
        "你是资深 AI 行业资讯编辑。请判断下面这条资讯是否以 AI/大模型/机器人/芯片算力/智能科技为核心主题，"
        "并输出严格 JSON：{\"ai_related\": true/false, \"score\": 0-10, "
        "\"summary_zh\": \"120-180字详细中文摘要：第一句概括核心事件与主体，随后写清关键数据、技术亮点或产品能力，最后点明对行业或用户的实际影响，不要空话套话\"}。"
        "只输出 JSON，不要 Markdown 代码块，不要解释。\n"
        f"来源：{art['source']}\n标题：{art['title']}\n内容：{(art.get('summary') or art.get('body') or '')[:1200]}"
    )
    content = _deepseek_chat(prompt, max_tokens=700, temperature=0.1)
    if not content:
        return None
    m = re.search(r"\{.*\}", content, re.S)
    if not m:
        return None
    try:
        r = json.loads(m.group(0))
        return {"ai_related": bool(r.get("ai_related")), "score": float(r.get("score", 0)),
                "summary_zh": str(r.get("summary_zh", ""))[:300]}
    except Exception:
        return None


def analyze_pending(limit=40):
    init_db()
    conn = sqlite3.connect(DB_PATH, timeout=30)
    rows = conn.execute(
        "SELECT id,source,title,summary,body FROM articles WHERE analyzed=0 "
        f"AND source_type NOT IN ({','.join('?' * len(VIDEO_TYPES))}) "
        "ORDER BY created_at DESC LIMIT ?",
        (*VIDEO_TYPES, limit)).fetchall()
    conn.close()
    if not rows:
        return 0, 0
    if not get_cfg().get("deepseek_api_key") and (get_cfg().get("llm_provider") or "deepseek").lower() == "deepseek":
        log("未配置 API Key，跳过 AI 打分（已正常入库文章，可在「API Key 设置」填写或改用本地模型）")
        return 0, 0
    done = 0
    selected = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(analyze_one, {
            "id": r[0], "source": r[1], "title": r[2], "summary": r[3] or "", "body": r[4] or ""
        }): r[0] for r in rows}
        for fut in concurrent.futures.as_completed(futs):
            aid = futs[fut]
            try:
                res = fut.result()
            except Exception as e:
                log("AI 分析失败", str(e)[:120])
                continue
            if not res:
                continue
            conn = sqlite3.connect(DB_PATH, timeout=30)
            is_sel = 1 if (res["ai_related"] and res["score"] >= 6) else 0
            conn.execute("UPDATE articles SET score=?, ai_related=?, "
                         "selected=CASE WHEN (kw_hit IS NOT NULL AND kw_hit!='') THEN 1 ELSE ? END, "
                         "analyzed=1, summary=? WHERE id=?",
                         (res["score"], 1 if res["ai_related"] else 0, is_sel,
                          res["summary_zh"] or conn.execute("SELECT summary FROM articles WHERE id=?", (aid,)).fetchone()[0],
                          aid))
            conn.commit()
            conn.close()
            done += 1
            selected += is_sel
    return done, selected


def collect_video_hot(limit=None):
    """采集视频热点（B 站热门视频 + 抖音热搜话题 + 头条热榜）。返回新增条数。"""
    import video_core
    cfg = get_cfg()
    limit = int(limit or cfg.get("video_hot_limit", 20) or 20)
    items, errors = video_core.fetch_hot_videos(limit=limit)
    for e in errors:
        log("视频源采集失败", str(e)[:120])
    n = insert_articles(items)
    vids = sum(1 for i in items if i["source_type"] == "video")
    topics = sum(1 for i in items if i["source_type"] == "video_topic")
    news = sum(1 for i in items if i["source_type"] == "hot_news")
    log("视频热点采集完成", f"视频 {vids} 条 · 话题 {topics} 条 · 热点新闻 {news} 条，新增 {n} 条")
    return n


def _sogou_mp_search(name):
    """搜狗微信「公众号」搜索（尽力而为）：返回 [{name, wechat_id, source}]。

    搜狗有较强的反爬与频率限制，失败或返回空时调用方应静默跳过。
    """
    url = "https://weixin.sogou.com/weixin?" + urllib.parse.urlencode({"type": 1, "query": name})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml",
        "Referer": "https://weixin.sogou.com/"})
    with opener.open(req, timeout=15) as r:
        raw = r.read()
    if not raw:
        return []
    html = raw.decode("utf-8", errors="ignore")
    out = []
    for block in re.findall(r'<li[^>]*id="sogou_vr_11002601_box_\d+".*?</li>', html, re.S):
        m = re.search(r"<h3>\s*<a[^>]*>(.*?)</a>", block, re.S)
        if not m:
            continue
        title = strip_tags(m.group(1)).strip()
        wm = re.search(r'微信号[:：]\s*([^<\s]+)', block)
        out.append({"name": title, "wechat_id": wm.group(1).strip() if wm else "", "source": "搜狗微信"})
    return out


def search_mp_by_name(name):
    """按名称搜索公众号：本地已订阅 + 微信读书书架 + 搜狗微信（尽力而为）。

    返回 (results, errors) 二元组（旧签名兼容）；results 每项
    {id, name, tier, source, wechat_id, enabled, pending}。
    未配置 weread_cookie 时不调用书架、不报书架失败，仍查已订阅+搜狗，
    并在 errors 首项放「提示：」开头的降级说明（见 mp_no_login_guidance）。
    """
    name = (name or "").strip()
    if not name:
        return [], []
    results = []
    seen = set()
    seen_wechat = set()
    errors = []

    def add(mid, nm, tier, source, wechat_id="", enabled=1):
        if not nm or not mid or mid in seen:
            return
        if wechat_id and wechat_id in seen_wechat and source == "搜狗微信":
            return
        seen.add(mid)
        if wechat_id:
            seen_wechat.add(wechat_id)
        pending = (not enabled) or str(mid).startswith(("WECHAT_", "sogou:"))
        results.append({"id": mid, "name": nm, "tier": tier or guess_tier(nm),
                        "source": source, "wechat_id": wechat_id or "",
                        "enabled": 1 if enabled else 0, "pending": bool(pending)})

    try:
        os.makedirs(os.path.dirname(os.path.abspath(DB_PATH)), exist_ok=True)
        conn = sqlite3.connect(DB_PATH, timeout=30)
        try:
            _ensure_mps_schema(conn)
            conn.commit()
            rows = conn.execute(
                "SELECT id,name,tier,wechat_id,enabled FROM mps").fetchall()
        finally:
            conn.close()
        for mid, nm, tier, wechat_id, enabled in rows:
            if name.lower() in (nm or "").lower() or (nm or "").lower() in name.lower():
                add(mid, nm, tier, "已订阅" if enabled else "已订阅（待补全）",
                    wechat_id or "", enabled)
    except Exception as e:
        errors.append("本地列表读取失败：" + str(e)[:60])

    if weread_cookie_configured():
        try:
            for x in weread_shelf_mps(force=True):
                nm = x.get("name") or ""
                if name.lower() in nm.lower() or nm.lower() in name.lower():
                    add(x["id"], nm, "", "微信读书书架")
        except Exception as e:
            errors.append("书架读取失败（可能 Cookie 过期）：" + str(e)[:60])
    else:
        errors.insert(0, mp_no_login_guidance())

    try:
        for x in _sogou_mp_search(name):
            add("sogou:" + (x.get("wechat_id") or x["name"]), x["name"], "",
                "搜狗微信", x.get("wechat_id", ""), enabled=0)
    except Exception as e:
        errors.append("搜狗微信暂不可用（反爬限制）：" + str(e)[:50])
    return results, errors


def search_mp_by_name_detailed(name):
    """search_mp_by_name 的结构化版本：{results, errors, guidance, notice,
    weread_configured}。guidance 为「提示：」开头的降级说明（已登录时为空）。"""
    results, errors = search_mp_by_name(name)
    guidance = next((e for e in errors if e.startswith("提示：")), "")
    return {"results": results, "errors": errors, "guidance": guidance,
            "notice": guidance, "weread_configured": weread_cookie_configured()}


def parse_mp_home_url(url):
    """解析公众号主页 / 历史文章链接，得到公众号 ID 与名称（免微信读书登录）。

    公众号主页形如 https://mp.weixin.qq.com/mp/profile_ext?action=home&__biz=xxx
    __biz base64 解码即公众号数字 ID。未配置 weread_cookie 时不调用微信读书
    cover 接口：名称优先取公开页面，取不到降级为「公众号_<数字ID>」，
    并在 guidance/notice 中说明。已登录时才用 cover 补名。
    """
    url = (url or "").strip()
    if not url.startswith("http"):
        raise ValueError("请输入以 http 开头的公众号主页或文章链接")
    biz = ""
    name = ""
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    if qs.get("__biz"):
        biz = qs["__biz"][0]
    if not biz:
        try:
            _, raw = http_get(url, headers={"User-Agent": UA}, timeout=18)
            page_html = raw.decode("utf-8", errors="ignore")
            m = re.search(r'var\s+biz\s*=\s*["\']([^"\']+)["\']', page_html) \
                or re.search(r'__biz=([^&"\'<>\s]+)', page_html)
            if m:
                biz = urllib.parse.unquote(m.group(1))
            name = _mp_name_from_html(page_html)
        except Exception:
            pass
    if not biz:
        raise ValueError("未能从链接中解析出 __biz（请用「历史消息」页面链接）")
    num = _decode_biz(biz)
    if not num:
        raise ValueError("__biz 解析失败，可能不是公众号主页链接")
    mp_id = "MP_WXS_" + num
    if not name:
        name = _weread_cover_name(mp_id)  # 未登录时内部直接降级、不发请求
    guidance = ""
    if not name and not weread_cookie_configured():
        guidance = ("提示：未登录微信读书，已解析出公众号 ID，名称暂用「公众号_"
                    + num + "」占位，可在添加时改名；不影响保存订阅。")
    return {"id": mp_id, "name": name or ("公众号_" + num), "biz": biz,
            "wechat_id": "", "enabled": 1, "pending": False,
            "guidance": guidance, "notice": guidance,
            "home": f"https://mp.weixin.qq.com/mp/profile_ext?action=home&__biz={biz}"}


def get_keywords():
    """返回关键词订阅列表（去空、去重）。"""
    cfg = get_cfg()
    kws = cfg.get("keywords") or []
    if isinstance(kws, str):
        kws = [k for k in re.split(r"[,，\n;；]", kws) if k.strip()]
    out = []
    for k in kws:
        k = str(k).strip()
        if k and k not in out:
            out.append(k)
    return out


def match_keywords(text):
    """在文本里匹配关键词订阅，返回命中的关键词列表。"""
    if not get_cfg().get("keyword_enabled", True):
        return []
    txt = (text or "").lower()
    if not txt:
        return []
    hits = []
    for kw in get_keywords():
        if kw.lower() in txt:
            hits.append(kw)
    return hits


def keyword_hit_stats():
    """统计每个关键词命中的条目数。"""
    stats = {}
    kws = get_keywords()
    if not kws:
        return stats
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        rows = conn.execute("SELECT kw_hit FROM articles WHERE kw_hit IS NOT NULL AND kw_hit!=''").fetchall()
        conn.close()
    except Exception:
        return stats
    for (raw,) in rows:
        for kw in str(raw).split(","):
            kw = kw.strip()
            if kw:
                stats[kw] = stats.get(kw, 0) + 1
    return {kw: stats.get(kw, 0) for kw in kws}


def _report_keyword_section(date_str, is_today):
    """日报中的「关键词命中」区块。"""
    kws = get_keywords()
    if not kws:
        return []
    try:
        conn = sqlite3.connect(DB_PATH, timeout=30)
        if is_today:
            since = (now_cst() - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S")
            rows = conn.execute(
                "SELECT source,title,url,summary,kw_hit,score FROM articles "
                "WHERE kw_hit IS NOT NULL AND kw_hit!='' AND COALESCE(collected_at, created_at)>=? "
                "ORDER BY collected_at DESC LIMIT 15", (since,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT source,title,url,summary,kw_hit,score FROM articles "
                "WHERE kw_hit IS NOT NULL AND kw_hit!='' "
                "AND substr(COALESCE(collected_at, created_at),1,10)=? "
                "ORDER BY collected_at DESC LIMIT 15", (date_str,)).fetchall()
        conn.close()
    except Exception as e:
        log("关键词区块生成失败", str(e)[:100])
        return []
    if not rows:
        return []
    out = ["## 关键词命中", ""]
    for src, title, url, summary, kw_hit, score in rows:
        t = html_mod.unescape(title or "").replace("[", "（").replace("]", "）")
        out.append(f"- [{t}]({url})　`{kw_hit}` · {src}")
        brief = _short_brief(summary, 90)
        if brief:
            out.append(f"  {brief}")
    out.append("")
    return out


def collect_social_news(limit=None):
    """采集社会热搜新闻（微博/知乎/头条/抖音热榜 + 澎湃/财联社/新浪/华尔街见闻 + 官媒 RSS）。"""
    import social_news
    cfg = get_cfg()
    limit = int(limit or cfg.get("social_limit", 12) or 12)
    items, errors = social_news.fetch_social_news(limit_per_source=limit)
    for e in errors:
        log("社会热搜源采集失败", str(e)[:120])
    n = insert_articles(items)
    by_src = {}
    for it in items:
        by_src[it["source"]] = by_src.get(it["source"], 0) + 1
    detail = "、".join(f"{k} {v}" for k, v in list(by_src.items())[:6])
    log("社会热搜采集完成", f"共 {len(items)} 条（{detail}），新增 {n} 条")
    return n


VIDEO_TYPES = ("video", "video_topic", "hot_news")
SOCIAL_TYPES = ("social",)


def _vision_describe(cover_url, title, desc):
    """可选：调用 OpenAI 兼容多模态接口解读视频封面画面（未配置则跳过）。

    这是「看视频实操」的第一版实现：无需 ffmpeg，直接用平台封面图做画面级理解。
    """
    cfg = get_cfg()
    base = (cfg.get("vision_base_url") or "").strip()
    key = (cfg.get("vision_api_key") or "").strip()
    model = (cfg.get("vision_model") or "").strip()
    if not (base and key and model and cover_url):
        return ""
    prompt = ("这是一条热门视频的封面画面。请用中文简要说明画面里发生了什么、涉及哪些关键信息"
              "（人物、场景、数据、字幕要点），80-120字，只描述你确实看到的内容，不要臆测。")
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": f"{prompt}\n视频标题：{title}\n简介：{(desc or '')[:200]}"},
            {"type": "image_url", "image_url": {"url": cover_url}},
        ]}],
        "max_tokens": 500,
        "temperature": 0.2,
    }).encode("utf-8")
    req = urllib.request.Request(
        base.rstrip("/") + "/chat/completions", data=body,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            d = json.loads(resp.read().decode("utf-8"))
        return ((d.get("choices") or [{}])[0].get("message", {}).get("content") or "").strip()
    except Exception as e:
        log("画面解读失败", str(e)[:120])
        return ""


def analyze_video_one(art):
    """为一条视频/话题/社会热搜生成摘要与相关度，返回 dict。"""
    cfg = get_cfg()
    provider = (cfg.get("llm_provider") or "deepseek").lower()
    if provider == "deepseek" and not cfg.get("deepseek_api_key"):
        return None
    if provider != "deepseek" and not (cfg.get("local_model") or "").strip():
        return None
    is_social = art.get("source_type") == "social"
    if is_social:
        prompt = (
            "你是社会热点新闻编辑。下面是一条来自热搜榜或权威媒体的社会热点。"
            "请输出严格 JSON：{\"ai_related\": true/false, \"score\": 0-10（与 AI/大模型/芯片算力/机器人/科技公司的相关度）, "
            "\"summary_zh\": \"80-130字中文摘要：第一句说清事件是什么（人物/机构/地点/时间），"
            "再补充关键信息或争议焦点，最后点明值得关注的影响；不要编造未给出的事实，不要空话套话\"}。"
            "只输出 JSON，不要 Markdown 代码块。\n"
            f"榜单/媒体：{art['source']}\n标题：{art['title']}\n导语：{(art.get('summary') or '')[:600]}\n"
            f"补充：{(art.get('body') or '')[:400]}"
        )
    else:
        prompt = (
            "你是资深科技热点编辑。下面是一条来自热榜的热门视频或热点话题（只有标题与简介，没有画面）。"
            "请输出严格 JSON：{\"ai_related\": true/false, \"score\": 0-10（与 AI/大模型/芯片算力/机器人/前沿科技的相关度）, "
            "\"summary_zh\": \"100-160字中文视频摘要：只客观描述这条视频/话题讲的是什么、有什么关键信息或看点，"
            "不要评价它与 AI 是否相关，不要写『与AI无关』之类的话，不要编造画面中不存在的内容\"}。"
            "只输出 JSON，不要 Markdown 代码块。\n"
            f"平台：{art['source']}\n标题：{art['title']}\n简介：{(art.get('summary') or '')[:600]}\n"
            f"补充信息：{(art.get('body') or '')[:400]}"
        )
    content = _deepseek_chat(prompt, max_tokens=700, temperature=0.2)
    if not content:
        return None
    m = re.search(r"\{.*\}", content, re.S)
    if not m:
        return None
    try:
        r = json.loads(m.group(0))
    except Exception:
        return None
    summary = str(r.get("summary_zh", "") or "").strip()
    # 模型偶尔返回 "-" / "无" 之类的空摘要，视为无效，走一次重试
    if not summary or summary in ("-", "无", "无。", "暂无", "null", "None") or len(summary) < 20:
        summary = ""
    if not summary:
        return None
    if art.get("cover") and cfg.get("vision_base_url") and cfg.get("vision_api_key"):
        desc = _vision_describe(art["cover"], art["title"], art.get("summary", ""))
        if desc:
            summary = (summary + " 画面解读：" + desc)[:420]
    return {"ai_related": bool(r.get("ai_related")),
            "score": float(r.get("score", 0)),
            "summary_zh": summary}


def _analyze_rows(rows, label="条目"):
    """对一批条目生成摘要（失败重试一次，再失败用原始简介兜底）。返回 (完成数, AI相关数)。"""
    if not rows:
        return 0, 0
    if not get_cfg().get("deepseek_api_key") and (get_cfg().get("llm_provider") or "deepseek").lower() == "deepseek":
        log(f"未配置 API Key，跳过{label}摘要生成")
        return 0, 0
    meta = {r[0]: r for r in rows}
    done = 0
    hits = 0
    is_local = (get_cfg().get("llm_provider") or "deepseek").lower() != "deepseek"
    workers = 2 if is_local else 3  # 本地模型显存有限，并发降一档
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        futs = {}
        for r in rows:
            art = {"id": r[0], "source": r[1], "source_type": r[2], "title": r[3],
                   "summary": r[4] or "", "body": r[5] or "", "cover": r[6] or ""}
            futs[ex.submit(analyze_video_one, art)] = r[0]
        for fut in concurrent.futures.as_completed(futs):
            aid = futs[fut]
            row = meta.get(aid)
            try:
                res = fut.result()
            except Exception as e:
                log(f"{label}摘要生成失败", str(e)[:120])
                res = None
            if not res and row:
                try:
                    res = analyze_video_one({
                        "id": aid, "source": row[1], "source_type": row[2], "title": row[3],
                        "summary": row[4] or "", "body": row[5] or "", "cover": row[6] or ""})
                except Exception:
                    res = None
            conn = sqlite3.connect(DB_PATH, timeout=30)
            if not res:
                fallback = (row[4] or row[3] or "（暂无简介）") if row else "（暂无简介）"
                conn.execute("UPDATE articles SET analyzed=1, summary=? WHERE id=?",
                             (fallback[:300], aid))
                done += 1
            else:
                conn.execute(
                    "UPDATE articles SET score=?, ai_related=?, "
                    "selected=CASE WHEN (kw_hit IS NOT NULL AND kw_hit!='') THEN 1 ELSE selected END, "
                    "analyzed=1, summary=? WHERE id=?",
                    (res["score"], 1 if res["ai_related"] else 0, res["summary_zh"], aid))
                done += 1
                hits += 1 if res["ai_related"] else 0
            conn.commit()
            conn.close()
    return done, hits


def analyze_videos(limit=40):
    """分析待处理的视频热点条目，返回 (分析数, 入选数)。

    按来源类型分配配额，避免 B 站高播放视频把配额吃光、抖音话题与头条一直排不上队。
    """
    init_db()
    quota = {"video": max(1, int(limit * 0.55)),
             "video_topic": max(1, int(limit * 0.25)),
             "hot_news": max(1, limit - int(limit * 0.55) - int(limit * 0.25))}
    rows = []
    conn = sqlite3.connect(DB_PATH, timeout=30)
    for st, q in quota.items():
        part = conn.execute(
            "SELECT id,source,source_type,title,summary,body,cover FROM articles "
            "WHERE analyzed=0 AND source_type=? ORDER BY heat DESC, created_at DESC LIMIT ?",
            (st, q)).fetchall()
        rows.extend(part)
    conn.close()
    return _analyze_rows(rows, "视频")


def analyze_social_news(limit=24):
    """分析待处理的社会热搜新闻，返回 (分析数, AI相关数)。"""
    init_db()
    conn = sqlite3.connect(DB_PATH, timeout=30)
    rows = conn.execute(
        "SELECT id,source,source_type,title,summary,body,cover FROM articles "
        "WHERE analyzed=0 AND source_type='social' "
        "ORDER BY heat DESC, created_at DESC LIMIT ?", (limit,)).fetchall()
    conn.close()
    return _analyze_rows(rows, "社会热搜")


def run_cycle(analyze_limit=None):
    with LOCK:
        if STATUS["state"] == "running":
            log("上一轮仍在运行，跳过本次触发")
            return False
        STATUS["state"] = "running"
        STATUS["error"] = ""
        STATUS["counters"] = {}
    try:
        log("开始采集", "公众号 → AI 资讯 RSS", "running")
        init_db()
        conn = sqlite3.connect(DB_PATH, timeout=30)
        mps = [dict(zip(["id", "name", "tier"], r)) for r in
               conn.execute("SELECT id,name,tier FROM mps WHERE enabled=1")]
        conn.close()
        # enabled=0 的待补全（仅微信号）不在 mps 里，天然不参与采集。
        log("采集公众号", f"共 {len(mps)} 个订阅号")
        mp_items = []
        mp_skipped_no_login = bool(mps) and not weread_cookie_configured()
        if mp_skipped_no_login:
            # 未登录不逐个调用微信读书 cover 刷失败；订阅保留，登录后自动恢复采集。
            log("公众号采集已跳过", "未配置微信读书登录；已订阅保留，扫码登录后恢复采集")
        elif mps:
            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as ex:
                for res in ex.map(collect_mp, mps):
                    if res.get("ok"):
                        mp_items.append(res["article"])
                        log("公众号已抓取", f"{res['name']} · {res['article']['title'][:40]}")
                    else:
                        log("公众号采集失败", f"{res['name']}: {res.get('err','')[:100]}")
        n_mp = insert_articles(mp_items)
        if not mp_skipped_no_login:
            _record_health("mp", bool(mp_items) or not mps,
                           error="" if mp_items or not mps else "公众号均未抓取到")

        sources = merged_rss_sources()
        log("采集 AI 资讯 RSS", f"共 {len(sources)} 个信息源")
        rss_items = []
        done_cnt = 0
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as ex:
            for res in ex.map(fetch_one_rss, sources):
                done_cnt += 1
                if res:
                    rss_items.extend(res)
                if done_cnt % 25 == 0:
                    log("RSS 采集进度", f"{done_cnt}/{len(sources)}，已获取 {len(rss_items)} 条")
        n_rss = insert_articles(rss_items)
        _record_health("rss", bool(rss_items),
                       error="" if rss_items else "RSS 未获取到任何条目")
        log("采集完成", f"公众号新增 {n_mp} 条，RSS 新增 {n_rss} 条",
            counters={"mp_new": n_mp, "rss_new": n_rss, "rss_scanned": done_cnt})
        n_video = 0
        if get_cfg().get("video_hot_enabled", True):
            try:
                n_video = collect_video_hot()
                _record_health("video", True)
            except Exception as e:
                _record_health("video", False, error=str(e)[:150])
                log("视频热点采集失败", str(e)[:150])
        n_social = 0
        if get_cfg().get("social_hot_enabled", True):
            try:
                n_social = collect_social_news()
                _record_health("social", True)
            except Exception as e:
                _record_health("social", False, error=str(e)[:150])
                log("社会热搜采集失败", str(e)[:150])
        if analyze_limit is None:
            analyze_limit = 120 if get_cfg().get("schedule_mode", "daily") == "daily" else 40
        analyzed, selected = analyze_pending(limit=analyze_limit)
        v_done, v_hit = analyze_videos(limit=min(30, analyze_limit))
        s_done, s_hit = analyze_social_news(limit=min(24, analyze_limit))
        log("AI 分析完成", f"图文分析 {analyzed} 条（入选 {selected}），视频摘要 {v_done} 条，"
                          f"社会热搜摘要 {s_done} 条（AI 相关 {v_hit + s_hit}）",
            state="done", counters={"analyzed": analyzed, "selected": selected,
                                    "video_new": n_video, "video_analyzed": v_done,
                                    "social_new": n_social, "social_analyzed": s_done})
        return True
    except Exception as e:
        STATUS["error"] = str(e)
        log("运行出错", str(e), state="error")
        return False
    finally:
        with LOCK:
            if STATUS["state"] == "running":
                STATUS["state"] = "idle"


def _short_brief(text, limit=90):
    t = re.sub(r"\s+", " ", text or "").strip()
    if len(t) <= limit:
        return t
    cut = t[:limit]
    for sep in ("。", "；", "，", " "):
        pos = cut.rfind(sep, 30)
        if pos > 30:
            return cut[:pos] + ("。" if sep == "。" else "")
    return cut + "…"


def _report_video_section(date_str, is_today):
    """日报中的「视频热点」区块：视频链接 + 视频摘要。"""
    try:
        import video_core
        conn = sqlite3.connect(DB_PATH, timeout=30)
        cols = "source,source_type,title,url,summary,heat,score,ai_related"
        if is_today:
            since = (now_cst() - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S")
            rows = conn.execute(
                f"SELECT {cols} FROM articles "
                f"WHERE source_type IN ({','.join('?' * len(VIDEO_TYPES))}) "
                "AND COALESCE(collected_at, created_at)>=? "
                "ORDER BY ai_related DESC, score DESC, heat DESC LIMIT 24",
                (*VIDEO_TYPES, since)).fetchall()
        else:
            rows = conn.execute(
                f"SELECT {cols} FROM articles "
                f"WHERE source_type IN ({','.join('?' * len(VIDEO_TYPES))}) "
                "AND substr(COALESCE(collected_at, created_at),1,10)=? "
                "ORDER BY ai_related DESC, score DESC, heat DESC LIMIT 24",
                (*VIDEO_TYPES, date_str)).fetchall()
        conn.close()
    except Exception as e:
        log("视频热点区块生成失败", str(e)[:100])
        return []
    if not rows:
        return []
    vids = [r for r in rows if r[1] == "video"]
    topics = [r for r in rows if r[1] == "video_topic"]
    news = [r for r in rows if r[1] == "hot_news"]
    out = ["## 视频热点（点击直接观看）", ""]
    if vids:
        out += ["### 热门视频", ""]
        for src, _st, title, url, summary, heat, score, ai_rel in vids[:8]:
            t = html_mod.unescape(title or "").replace("[", "（").replace("]", "）")
            mark = " · AI 相关" if ai_rel else ""
            out.append(f"- [{t}]({url})　`热度 {video_core.fmt_heat(heat)}` · {src}{mark}")
            brief = _short_brief(summary, 110)
            if brief:
                out.append(f"  {brief}")
        out.append("")
    if topics:
        out += ["### 抖音热点话题（点击进入话题视频流）", ""]
        for src, _st, title, url, summary, heat, score, ai_rel in topics[:6]:
            t = html_mod.unescape(title or "").replace("[", "（").replace("]", "）")
            out.append(f"- [{t}]({url})　`热度 {video_core.fmt_heat(heat)}`")
        out.append("")
    if news:
        out += ["### 全网热榜新闻", ""]
        for src, _st, title, url, summary, heat, score, ai_rel in news[:5]:
            t = html_mod.unescape(title or "").replace("[", "（").replace("]", "）")
            out.append(f"- [{t}]({url})　`热度 {video_core.fmt_heat(heat)}`")
        out.append("")
    return out


def _report_social_section(date_str, is_today):
    """日报中的「社会热搜新闻」区块：按来源分组，附链接与摘要。"""
    try:
        import video_core
        conn = sqlite3.connect(DB_PATH, timeout=30)
        cols = "source,title,url,summary,heat,score"
        if is_today:
            since = (now_cst() - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S")
            rows = conn.execute(
                f"SELECT {cols} FROM articles WHERE source_type='social' "
                "AND COALESCE(collected_at, created_at)>=? "
                "ORDER BY ai_related DESC, score DESC, heat DESC LIMIT 30", (since,)).fetchall()
        else:
            rows = conn.execute(
                f"SELECT {cols} FROM articles WHERE source_type='social' "
                "AND substr(COALESCE(collected_at, created_at),1,10)=? "
                "ORDER BY ai_related DESC, score DESC, heat DESC LIMIT 30", (date_str,)).fetchall()
        conn.close()
    except Exception as e:
        log("社会热搜区块生成失败", str(e)[:100])
        return []
    if not rows:
        return []
    groups = {}
    for r in rows:
        groups.setdefault(r[0], []).append(r)
    order = ["微博热搜", "知乎热榜", "头条热榜", "抖音热搜", "澎湃新闻", "财联社电报",
             "新浪滚动", "华尔街见闻", "人民网", "中国新闻网", "新华网", "GDELT 舆情"]
    keys = [k for k in order if k in groups] + [k for k in groups if k not in order]
    out = ["## 社会热搜新闻", ""]
    for k in keys:
        items = groups[k][:5]
        out.append(f"### {k}")
        out.append("")
        for src, title, url, summary, heat, score in items:
            t = html_mod.unescape(title or "").replace("[", "（").replace("]", "）")
            hot = f"　`热度 {video_core.fmt_heat(heat)}`" if heat else ""
            out.append(f"- [{t}]({url}){hot}")
            brief = _short_brief(summary, 100)
            if brief:
                out.append(f"  {brief}")
        out.append("")
    return out


def make_daily_report(date_str=None):
    """生成精简美观的 Markdown 日报：Top 10 必读 + 更多精选，全部使用可点击链接，不裸贴网址。"""
    date_str = date_str or now_cst().strftime("%Y-%m-%d")
    init_db()
    conn = sqlite3.connect(DB_PATH, timeout=30)
    is_today = (date_str == now_cst().strftime("%Y-%m-%d"))
    if is_today:
        since = (now_cst() - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%S")
        rows = conn.execute(
            "SELECT source,title,url,summary,score,source_type FROM articles WHERE selected=1 "
            "AND COALESCE(collected_at, created_at)>=? ORDER BY score DESC, created_at DESC LIMIT 25",
            (since,)).fetchall()
        scope = "近 24 小时入库精选"
    else:
        rows = conn.execute(
            "SELECT source,title,url,summary,score,source_type FROM articles WHERE selected=1 "
            "AND substr(COALESCE(collected_at, created_at),1,10)=? ORDER BY score DESC, created_at DESC LIMIT 25",
            (date_str,)).fetchall()
        scope = "当日入库"
    if len(rows) < 3:
        rows = conn.execute(
            "SELECT source,title,url,summary,score,source_type FROM articles WHERE selected=1 "
            "ORDER BY created_at DESC, score DESC LIMIT 25"
        ).fetchall()
        scope = "最新精选"
    conn.close()
    mp_n = sum(1 for r in rows if r[5] == "mp")
    rss_n = len(rows) - mp_n
    lines = [
        f"# AI 热点日报 · {date_str}",
        "",
        f"> {scope} {len(rows)} 条（公众号 {mp_n} · 资讯 {rss_n}） ｜ 生成于 {now_cst().strftime('%H:%M')}",
        "",
    ]
    top = rows[:10]
    rest = rows[10:25]
    if top:
        lines += ["## 今日必读 TOP 10", ""]
        for i, (src, title, url, summary, score, _st) in enumerate(top, 1):
            t = html_mod.unescape(title or "").replace("[", "（").replace("]", "）")
            lines.append(f"{i}. [{t}]({url})　`{score:.1f}分` · {src}")
            brief = _short_brief(summary, 95)
            if brief:
                lines.append(f"   {brief}")
            lines.append("")
    if rest:
        lines += ["## 更多精选速览", ""]
        for src, title, url, summary, score, _st in rest:
            t = html_mod.unescape(title or "").replace("[", "（").replace("]", "）")
            lines.append(f"- [{t}]({url})　`{score:.1f}` · {src}")
        lines.append("")
    if get_cfg().get("video_hot_rss", True):
        lines += _report_video_section(date_str, is_today)
    if get_cfg().get("social_hot_rss", True):
        lines += _report_social_section(date_str, is_today)
    lines += _report_keyword_section(date_str, is_today)
    path = os.path.join(REPORT_DIR, f"{date_str}.md")
    md_text = "\n".join(lines)
    with open(path, "w", encoding="utf-8") as f:
        f.write(md_text)
    try:  # HTML 版同步生成（失败不影响 Markdown 日报）
        with open(os.path.join(REPORT_DIR, f"{date_str}.html"), "w", encoding="utf-8") as f:
            f.write(_report_html.render_report_html(md_text, date_str))
    except Exception:
        pass
    return path, len(rows)



def _planner_store():
    import planner_core
    return planner_core.Planner(os.path.join(DATA_DIR, "planner.db"))


def make_daily_report_html(date_str=None):
    """生成（或刷新）HTML 日报并返回路径；Markdown 版保留。

    v1.6.0：注入今日日程/今日待办（待办与日报联动），模板走配置 report_template。
    """
    date_str = date_str or now_cst().strftime("%Y-%m-%d")
    md_path = os.path.join(REPORT_DIR, f"{date_str}.md")
    if not os.path.exists(md_path):
        make_daily_report(date_str)
    with open(md_path, encoding="utf-8") as f:
        md_text = f.read()
    schedule_items = todo_items = None
    try:
        store = _planner_store()
        schedule_items = store.events_on(date_str)
        todo_items = store.todos_on(date_str)
    except Exception:
        pass
    html_path = os.path.join(REPORT_DIR, f"{date_str}.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(_report_html.render_daily_html(
            md_text, date_str,
            template=get_cfg().get("report_template", "magazine"),
            schedule_items=schedule_items, todo_items=todo_items))
    return html_path


def _weekly_md_text(md_text=None, date_str=None):
    """周报 Markdown 文本：传入则用传入的；None 时按近 7 天数据自动生成。"""
    if md_text is not None:
        return str(md_text)
    date_str = date_str or now_cst().strftime("%Y-%m-%d")
    if _search_trends is not None:
        try:
            text = _search_trends.weekly_report_text(DB_PATH, days=7)
            if text and str(text).strip():
                return str(text)
        except Exception as e:
            log("周报数据生成失败，使用占位文本", str(e)[:100])
    return (f"# AI 热点趋势周报 · {date_str}\n\n"
            "暂无足够数据生成趋势周报；完成几次采集后重试。\n")


def make_weekly_report_html(md_text=None, date_str=None, template=None):
    """趋势周报 HTML（与日报统一走 report_html 样式），返回 HTML 路径。

    兼容旧调用 make_weekly_report_html(md_text[, date_str])；
    md_text=None 时自动按近 7 天数据生成周报文本。
    """
    date_str = date_str or now_cst().strftime("%Y-%m-%d")
    md_text = _weekly_md_text(md_text, date_str)
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, f"weekly-{date_str}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(_report_html.render_weekly_html(
            md_text, date_str,
            template=template or get_cfg().get("report_template", "magazine")))
    return path


def export_weekly_markdown(md_text=None, date_str=None):
    """可选导出周报 Markdown，返回 .md 路径。默认周报只生成 HTML，不写 md。"""
    date_str = date_str or now_cst().strftime("%Y-%m-%d")
    md_text = _weekly_md_text(md_text, date_str)
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, f"weekly-{date_str}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(md_text if md_text.endswith("\n") else md_text + "\n")
    return path


def make_weekly_report(md_text=None, date_str=None, export_markdown=False,
                       template=None, **kwargs):
    """生成趋势周报（统一 HTML），返回 HTML 路径。

    - md_text=None：自动按近 7 天数据生成；传入文本则直接渲染。
    - 默认只生成 HTML；export_markdown=True（别名 export_md/write_markdown）
      时同时把同一份文本导出为 weekly-<date>.md，返回值仍是 HTML 路径，
      md 路径可用 export_weekly_markdown 的命名规则取得。
    """
    if kwargs.pop("export_md", False) or kwargs.pop("write_markdown", False) \
            or kwargs.pop("include_markdown", False):
        export_markdown = True
    if kwargs:
        raise TypeError("make_weekly_report 未知参数：" + ", ".join(sorted(kwargs)))
    date_str = date_str or now_cst().strftime("%Y-%m-%d")
    md_text = _weekly_md_text(md_text, date_str)
    html_path = make_weekly_report_html(md_text, date_str, template=template)
    if export_markdown:
        export_weekly_markdown(md_text, date_str)
    return html_path


def make_todo_summary_html(date_str=None):
    """待办汇总 HTML（日/周/本月，统一 report_html 规范），返回路径。"""
    from datetime import date as _date
    date_str = date_str or now_cst().strftime("%Y-%m-%d")
    today = _date.fromisoformat(date_str)
    store = _planner_store()
    by_scope = {"day": store.todos_on(date_str),
                "week": store.todos_in_week(today),
                "month": store.todos_in_month(today.year, today.month)}
    os.makedirs(REPORT_DIR, exist_ok=True)
    path = os.path.join(REPORT_DIR, f"todos-{date_str}.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(_report_html.render_todo_summary_html(
            by_scope, date_str,
            template=get_cfg().get("report_template", "magazine")))
    return path


# ---------------- 微信推送（Server酱 / PushPlus / 企业微信） ----------------
def extract_report_links(md_text, limit=10):
    """从日报 Markdown 提取前 limit 条原文链接 [{title,url,summary}]。

    只取 Markdown 链接（跳过图片/锚点），按 URL 去重；链接下一行的
    缩进/普通文本作为精选摘要（日报 TOP10 的简述行即此形态）。
    """
    lines = str(md_text or "").splitlines()
    out, seen = [], set()
    for i, line in enumerate(lines):
        for m in re.finditer(r"(?<!!)\[([^\]]+)\]\((https?://[^)\s]+)\)", line):
            title = strip_tags(m.group(1)).strip() or "原文"
            url = m.group(2).strip()
            if url in seen:
                continue
            seen.add(url)
            summary = ""
            for nxt in lines[i + 1:i + 3]:
                s = nxt.strip()
                if not s:
                    continue
                if s.startswith(("#", "-", "|", ">")) or re.search(r"\]\(https?://", s) \
                        or re.match(r"^\d+[.、]\s*\[", s):
                    break
                summary = strip_tags(s).strip("` ")
                break
            out.append({"title": title, "url": url, "summary": summary[:120]})
            if len(out) >= max(1, int(limit or 10)):
                return out
    return out


def build_wechat_push_content(title, md_text=None, count=0, date_str=None, limit=10):
    """构造微信推送正文：标题 + 精选摘要 + 原文链接（前 10 条），不发全文。

    纯函数、无凭据、可直接单测。无链接时退化为正文前段摘要。
    """
    links = extract_report_links(md_text, limit=limit)
    head = f"**{title}**"
    if count:
        head += f"\n精选 {count} 条，先看前 {min(len(links), limit) or limit} 条："
    lines = [head, ""]
    if links:
        for i, it in enumerate(links, 1):
            lines.append(f"{i}. [{it['title']}]({it['url']})")
            if it.get("summary"):
                lines.append(f"   {it['summary']}")
        lines += ["", "完整日报请在电脑端打开 HTML 版查看。"]
    else:
        body = re.sub(r"^#.*$", "", str(md_text or ""), flags=re.M).strip()
        lines.append(body[:600] if body else "今日暂无精选内容，完整日报请在电脑端查看。")
    return "\n".join(lines).strip()


def build_wechat_payload(channel, key, title, content):
    """构造某渠道的请求 {url, data(bytes), headers, payload}；纯函数可测。

    key 由调用方从配置传入，本函数不保存、不打印凭据；未知渠道抛 ValueError。
    """
    channel = str(channel or "").strip()
    key = str(key or "").strip()
    if channel == "serverchan":
        text = content
        if len(text) > 28000:
            text = text[:28000] + "\n\n（内容过长已截断，完整版请查看电脑端日报）"
        payload = {"title": str(title)[:32], "desp": text}
        return {"url": f"https://sctapi.ftqq.com/{key}.send",
                "data": urllib.parse.urlencode(payload).encode("utf-8"),
                "headers": {"User-Agent": UA}, "payload": payload}
    if channel == "pushplus":
        payload = {"token": key, "title": str(title), "content": content,
                   "template": "markdown"}
        return {"url": "https://www.pushplus.plus/send",
                "data": json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                "headers": {"User-Agent": UA, "Content-Type": "application/json"},
                "payload": payload}
    if channel == "wecom":
        text = content
        while len(text.encode("utf-8")) > 3900 and text:
            text = text[:int(len(text) * 0.85)]
        if text != content:
            text += "\n（仅展示前部分条目，完整版请查看电脑端日报）"
        payload = {"msgtype": "markdown", "markdown": {"content": text}}
        url = key if key.startswith("http") else \
            f"https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key={key}"
        return {"url": url,
                "data": json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                "headers": {"User-Agent": UA, "Content-Type": "application/json"},
                "payload": payload}
    raise ValueError(f"未知的推送渠道：{channel or '（空）'}")


# 别名：语义同 build_wechat_payload。
build_wechat_push_payload = build_wechat_payload

_WECHAT_CHANNEL_LABELS = {"serverchan": "Server酱", "pushplus": "PushPlus",
                          "wecom": "企业微信"}


def _sanitize_push_error(text, key):
    s = str(text or "")
    if key:
        s = s.replace(str(key), "***")
    return s[:150]


def _send_wechat(channel, key, title, content, opener=None):
    """实际发送一渠道消息，返回 (ok, message)。opener 可注入以便 mock 测试：
    需有 open(req, timeout=...)，或本身可调用 (req, timeout=...)。"""
    label = _WECHAT_CHANNEL_LABELS.get(channel, channel or "微信")
    try:
        req_spec = build_wechat_payload(channel, key, title, content)
    except ValueError as e:
        return False, str(e)
    req = urllib.request.Request(req_spec["url"], data=req_spec["data"],
                                 headers=req_spec["headers"])
    opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        if hasattr(opener, "open"):
            resp = opener.open(req, timeout=20)
        else:
            resp = opener(req, timeout=20)
        if hasattr(resp, "__enter__"):
            with resp as r:
                raw = r.read()
        else:
            raw = resp.read()
        j = json.loads((raw or b"{}").decode("utf-8", "ignore") or "{}")
    except Exception as e:
        return False, f"{label}推送失败：{_sanitize_push_error(e, key)}"
    if channel == "serverchan":
        code = (j.get("data") or {}).get("errno", j.get("errno", j.get("code", -1)))
        if code in (0, "0") or j.get("code") == 0:
            return True, "Server酱推送成功，请查看微信「服务通知」"
    elif channel == "pushplus":
        if j.get("code") == 200:
            return True, "PushPlus 推送成功，请查看微信公众号消息"
    elif channel == "wecom":
        if j.get("errcode") == 0:
            return True, "企业微信群机器人推送成功"
    return False, f"{label}返回异常：{_sanitize_push_error(j, key)[:120]}"


def _wechat_push_cfg(cfg=None):
    base = dict(DEFAULT_CFG)
    base.update(get_cfg() if cfg is None else cfg)
    return base


def push_daily_report_remote(date_str=None, count=0, opener=None, cfg=None,
                             md_text=None, force=False):
    """将当日日报精选推送到手机微信（Server酱 Turbo / PushPlus / 企业微信）。

    返回 (ok, message)。旧签名 (date_str, count) 兼容；opener/cfg/md_text
    为可注入参数（测试 mock 用，不联网）。开关语义：
    - push_wechat_enabled=False：总开关关闭，不推（返回 ok=True 的跳过说明）；
    - push_on_report_generated=False：报告生成后不自动推，同样跳过；
    - 渠道为空：未配置，不推；渠道已选但凭据为空：明确失败。
    force=True 时忽略两个开关（手动强制推送）。正文为标题+精选摘要+
    前 10 条原文链接，不再发送日报全文。凭据只读配置，不硬编码、不回显。
    """
    cfg = _wechat_push_cfg(cfg)
    if not force and not cfg.get("push_wechat_enabled", True):
        return True, "微信推送总开关已关闭（push_wechat_enabled=False），未推送"
    if not force and not cfg.get("push_on_report_generated", True):
        return True, "报告生成后自动微信推送已关闭（push_on_report_generated=False），未推送"
    channel = str(cfg.get("push_wechat_channel") or "").strip()
    key = str(cfg.get("push_wechat_key") or "").strip()
    if not channel:
        return True, "未开启手机远程推送（未选择推送渠道，仅桌面提醒）"
    if not key:
        label = _WECHAT_CHANNEL_LABELS.get(channel, channel)
        return False, f"{label}推送失败：已选择渠道但未填写 Key/Token/Webhook，请在设置中补全"
    date_str = date_str or now_cst().strftime("%Y-%m-%d")
    title = f"AI 热点日报 {date_str}（{count} 条精选）" if count else f"AI 热点日报 {date_str}"
    if md_text is None:
        md_path = os.path.join(REPORT_DIR, f"{date_str}.md")
        if os.path.exists(md_path):
            with open(md_path, encoding="utf-8") as f:
                md_text = f.read()
        else:
            md_text = "今日暂无精选内容。"
    content = build_wechat_push_content(title, md_text, count=count, date_str=date_str)
    return _send_wechat(channel, key, title, content, opener=opener)


def send_wechat_test(opener=None, cfg=None, message=None, force=False):
    """发送一条微信推送测试消息，返回 (ok, message)。

    忽略 push_on_report_generated（手动测试不该被自动推送开关挡住），
    但尊重总开关 push_wechat_enabled（force=True 可越过）；渠道/凭据
    未配置时明确失败，方便设置页直接提示。opener 可注入 mock。
    """
    cfg = _wechat_push_cfg(cfg)
    if not force and not cfg.get("push_wechat_enabled", True):
        return False, "微信推送总开关已关闭（push_wechat_enabled=False），请先开启再测试"
    channel = str(cfg.get("push_wechat_channel") or "").strip()
    key = str(cfg.get("push_wechat_key") or "").strip()
    if not channel:
        return False, "尚未选择微信推送渠道（Server酱/PushPlus/企业微信），无法测试"
    if not key:
        label = _WECHAT_CHANNEL_LABELS.get(channel, channel)
        return False, f"{label}测试失败：未填写 Key/Token/Webhook"
    title = "AI 热点助手 · 微信推送测试"
    content = build_wechat_push_content(
        title, message or "这是一条测试消息：微信推送通道配置正常，日报生成后会把精选摘要与原文链接推到这里。")
    ok, msg = _send_wechat(channel, key, title, content, opener=opener)
    return ok, ("测试" + msg if ok else msg)


def _decode_biz(biz_str):
    s = (biz_str or "").strip().replace("-", "+").replace("_", "/")
    if not s:
        return ""
    s += "=" * (-len(s) % 4)
    try:
        dec = base64.b64decode(s).decode("utf-8", "ignore").strip()
        return dec if dec.isdigit() else ""
    except Exception:
        return ""


def extract_mp_from_url(raw_input):
    """从一篇微信公众号文章链接解析 {id: MP_WXS_..., name}。免 Cookie、免书架关注。"""
    text = (raw_input or "").strip()
    urls = re.findall(r"https?://mp\.weixin\.qq\.com/[^\s\"'<>，。；）)]+", text)
    url = urls[0] if urls else text
    if not url.startswith("http"):
        raise ValueError("请输入以 http 开头的微信公众号文章链接")

    biz_num = ""
    name = ""
    qs = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    if qs.get("__biz"):
        biz_num = _decode_biz(qs["__biz"][0])

    html = ""
    try:
        _, raw = http_get(url, headers={"User-Agent": UA}, timeout=18)
        html = raw.decode("utf-8", errors="ignore")
    except Exception as e:
        if not biz_num:
            raise ValueError(f"文章链接访问失败：{str(e)[:80]}")

    if html and not biz_num:
        m = re.search(r'var\s+biz\s*=\s*["\']([^"\']+)["\']', html) or re.search(r'__biz=([^&"\'<>\s]+)', html)
        if m:
            biz_num = _decode_biz(m.group(1))

    if html:
        name = _mp_name_from_html(html)

    if not biz_num:
        raise ValueError("未能从链接中解析出公众号 __biz 标识，请确认是文章详情页链接")

    mp_id = "MP_WXS_" + biz_num
    if not name:
        # 兜底用 cover 接口拿公众号名；未配置 Cookie 时内部直接降级、不发请求。
        name = _weread_cover_name(mp_id)
    guidance = ""
    if not name and not weread_cookie_configured():
        guidance = ("提示：未登录微信读书，已解析出公众号 ID，名称暂用「公众号_"
                    + biz_num + "」占位，可在添加时改名；不影响保存订阅。")
    final_name = name or ("公众号_" + biz_num)
    return {"id": mp_id, "name": final_name, "tier": guess_tier(final_name),
            "wechat_id": "", "enabled": 1, "pending": False,
            "guidance": guidance, "notice": guidance}


def mp_biz_from_url(url):
    """从公众号文章页里取出 __biz 原始值（用于打开公众号主页）。"""
    try:
        _, raw = http_get(url, headers={"User-Agent": UA}, timeout=18)
        html = raw.decode("utf-8", errors="ignore")
    except Exception:
        return ""
    m = re.search(r'var\s+biz\s*=\s*["\']([^"\']+)["\']', html)
    if not m:
        m = re.search(r'__biz=([^&"\'<>\s]+)', html)
    return m.group(1) if m else ""


def fetch_mp_article(mp_id):
    """读取某个公众号最新一篇的标题与正文（需要有效的微信读书 Cookie）。

    公众号文章页是 JS 渲染的，浏览器外无法直接抓正文；这里走微信读书的
    cover + content 接口拿到可读正文，取不到时返回空正文与原文链接。
    """
    url = "https://weread.qq.com/api/mp/cover?" + urllib.parse.urlencode({"bookId": mp_id})
    _, raw = http_get(url, weread_headers(), timeout=18)
    data = json.loads(raw.decode("utf-8", errors="ignore"))
    if data.get("errCode") not in (None, 0):
        raise RuntimeError(f"微信读书返回错误：{data.get('errCode')} {data.get('errMsg', '')}（Cookie 可能已过期）")
    review_id = data.get("reviewId")
    title = data.get("title") or ""
    if not review_id:
        raise RuntimeError("未取到最新文章")
    link = build_mp_link(review_id, mp_id)
    body = ""
    try:
        cu = "https://weread.qq.com/web/mp/content?" + urllib.parse.urlencode({"reviewId": review_id})
        _, ch = http_get(cu, weread_headers(), timeout=20)
        raw_text = ch.decode("utf-8", errors="ignore")
        if not raw_text.lstrip().startswith("{"):
            body = extract_js_content(raw_text)
    except Exception:
        body = ""
    return {"title": title, "body": body, "url": link}


def parse_link_details(text):
    """解析文本中的公众号链接，返回 {公众号名: {id, url, home}}（只解析，不写库）。"""
    out = {}
    urls = re.findall(r"https?://mp\.weixin\.qq\.com/[^\s\"'<>，。；）)]+", text or "")
    for u in urls:
        try:
            info = extract_mp_from_url(u)
            biz = mp_biz_from_url(u)
            home = f"https://mp.weixin.qq.com/mp/profile_ext?action=home&__biz={biz}" if biz else ""
            out[info["name"]] = {"id": info["id"], "url": u, "home": home}
        except Exception:
            continue
    return out


def add_mps_from_text_urls(text):
    """批量解析文本中的所有公众号文章链接并入库。返回 [(ok, label, msg)]。"""
    urls = re.findall(r"https?://mp\.weixin\.qq\.com/[^\s\"'<>，。；）)]+", text or "")
    if not urls:
        # 允许整行只有一个 URL 但不规范时按行尝试
        urls = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    results = []
    for u in urls:
        try:
            rec = extract_mp_from_url(u)
            n = add_mp_records([rec])
            results.append((True, rec["name"], "已添加" if n > 0 else "已在列表中"))
        except Exception as e:
            short_u = u if len(u) <= 50 else u[:47] + "..."
            results.append((False, short_u, str(e)[:100]))
    return results


def push_state_path():
    return os.path.join(DATA_DIR, "push_state.json")


def load_push_state():
    return load_json(push_state_path(), {}) or {}


def mark_daily_pushed(date_str):
    save_json(push_state_path(), {"last_daily_push": date_str,
                                  "updated_at": now_cst().isoformat(timespec="seconds")})


def next_daily_ts(now=None, daily_time="08:00"):
    now = now or now_cst()
    try:
        hh, mm = [int(x) for x in str(daily_time).split(":")[:2]]
        hh = min(23, max(0, hh)); mm = min(59, max(0, mm))
    except Exception:
        hh, mm = 8, 0
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if now >= target:
        target = target + timedelta(days=1)
    return target.timestamp()


def scheduler_loop():
    last_report = ""
    while True:
        try:
            now = now_cst()
            if now.strftime("%H:%M") == get_cfg().get("daily_time", "08:00") and last_report != now.strftime("%Y-%m-%d"):
                last_report = now.strftime("%Y-%m-%d")
                p, n = make_daily_report(last_report)
                log("日报已生成", f"{os.path.basename(p)}，{n} 条")
        except Exception as e:
            log("日报生成失败", str(e)[:120])
        time.sleep(30)


def periodic_loop():
    interval = max(5, int(get_cfg().get("poll_minutes", 60)))
    while True:
        time.sleep(interval * 60)
        run_cycle()


