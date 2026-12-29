#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自定义 RSS 源管理 + OPML 导入导出 + 通道健康状态（v1.5.3，纯标准库）。

独立数据层，不 import desk_core（避免其建目录等副作用），由协调员在
desktop_app.py / desk_core.py 中整合。整合时请把路径显式传进来，例如：

    import desk_core as core
    from sources_health import UserSourcesStore, HealthStore

    user_sources = UserSourcesStore(config_path=core.CONFIG_PATH)
    health = HealthStore(config_path=core.CONFIG_PATH)
    sources = user_sources.merged_sources(builtin_path=core.SOURCES_PATH)
    # sources 中每条都保证有 id/name/url，可直接喂给 core.fetch_one_rss

约定：
- 用户源存独立 JSON（默认与 config.json 同目录的 user_sources.json），
  字段 name/url/category/enabled，外加稳定的 id 与 created_at/updated_at。
- 健康状态是运行数据，默认存 <config 同目录>/data/channel_health.json，
  与 desk_core 的 status.json 同级（data/ 已在 .gitignore 中）。
- 所有写操作线程安全（按文件路径共享锁）且原子写（临时文件 + os.replace）。
- 每次操作都从磁盘重新加载，同一进程多个实例、或外部手改文件都能看到最新值。
"""
import contextlib
import hashlib
import json
import os
import re
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from urllib.parse import urlparse, urlunparse

__all__ = [
    "KNOWN_CHANNELS", "CHANNEL_LABELS",
    "SourcesHealthError", "InvalidSourceError", "DuplicateSourceError",
    "SourceNotFoundError", "SourcesStoreError", "OpmlError",
    "validate_feed_url", "normalize_url", "merge_sources", "load_builtin_sources",
    "parse_opml", "export_opml",
    "default_user_sources_path", "default_health_path",
    "UserSourcesStore", "HealthStore",
]

# 与 desk_core 一致的时间口径（东八区），保证 UI 上时间可直接对照。
CST = timezone(timedelta(hours=8))

KNOWN_CHANNELS = ("rss", "mp", "video", "social", "llm")
CHANNEL_LABELS = {
    "rss": "RSS 资讯",
    "mp": "公众号",
    "video": "视频热点",
    "social": "社会热搜",
    "llm": "模型分析",
}

# 健康状态机阈值
ERROR_CONSECUTIVE_FAILURES = 3      # 连续失败达到此数 -> error
NEVER_OK_ERROR_FAILURES = 2         # 从未成功过且连续失败达到此数 -> error
DEFAULT_STALE_AFTER_SEC = 48 * 3600  # 成功后超过此时长没再成功 -> warn

_MAX_URL_LEN = 2048
_MAX_NAME_LEN = 200
_MAX_CATEGORY_LEN = 64
_MAX_ERROR_LEN = 200
_MAX_OPML_BYTES = 5_000_000
_MAX_OPML_OUTLINES = 2000


class SourcesHealthError(ValueError):
    """本模块所有异常的基类（继承 ValueError，UI 捕获 ValueError 即可）。"""


class InvalidSourceError(SourcesHealthError):
    """源字段不合法（URL 校验失败、名称过长等）。"""


class DuplicateSourceError(SourcesHealthError):
    """与已有用户源 URL 重复（按 normalize_url 判定）。"""

    def __init__(self, message, existing_id=None):
        super().__init__(message)
        self.existing_id = existing_id


class SourceNotFoundError(SourcesHealthError):
    """按 id 找不到用户源。"""


class SourcesStoreError(SourcesHealthError):
    """user_sources.json 损坏或结构不对；文件不会被覆盖，需人工处理。"""


class OpmlError(SourcesHealthError):
    """OPML 解析失败，或包含被拒绝的 DOCTYPE/ENTITY（防 XXE）。"""


# ---------------------------------------------------------------------------
# 基础工具：路径、锁、原子写、时间
# ---------------------------------------------------------------------------

_LOCKS = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path):
    """同一文件路径共享一把锁，多个 Store 实例并发写也不会互相覆盖。"""
    key = os.path.abspath(path)
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


def _module_dir():
    return os.path.dirname(os.path.abspath(__file__))


def _base_dir(config_path=None, base_dir=None):
    """config 所在目录。优先级：显式 base_dir > config_path 目录 >
    环境变量 AIHOT_DESK_HOME（与 desk_core.BASE 同一约定）> 本模块目录。

    注意：macOS/Linux 上 desk_core.BASE 是用户数据目录而非源码目录，
    因此整合时应传 config_path=core.CONFIG_PATH，不要只靠默认值。
    """
    if base_dir:
        return os.path.abspath(base_dir)
    if config_path:
        return os.path.dirname(os.path.abspath(config_path))
    env = os.environ.get("AIHOT_DESK_HOME")
    if env:
        return os.path.abspath(env)
    return _module_dir()


def default_user_sources_path(config_path=None, base_dir=None):
    """默认与 config.json 同目录的 user_sources.json。"""
    return os.path.join(_base_dir(config_path, base_dir), "user_sources.json")


def default_health_path(config_path=None, base_dir=None):
    """默认 <config 同目录>/data/channel_health.json（运行数据，与 status.json 同级）。"""
    return os.path.join(_base_dir(config_path, base_dir), "data", "channel_health.json")


def _atomic_write_text(path, text):
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".tmp-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _atomic_write_json(path, obj):
    _atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def _now(clock=None):
    dt = clock() if clock else datetime.now(CST)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CST)
    return dt.astimezone(CST)


def _iso(dt):
    return dt.astimezone(CST).isoformat(timespec="seconds")


def _parse_time(value):
    """datetime / ISO 字符串 / None -> 带时区的 datetime（None 表示无法解析）。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, str) and value.strip():
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=CST)
    return dt.astimezone(CST)


# ---------------------------------------------------------------------------
# URL 校验与归一化
# ---------------------------------------------------------------------------

def validate_feed_url(url):
    """校验 RSS URL，返回清洗后的 URL（scheme/host 小写、去掉 fragment）。

    只允许 http/https 且必须有主机名；拒绝带用户名/密码的 URL
    （避免凭据被写进 user_sources.json / OPML 导出文件）。
    不合法抛 InvalidSourceError。
    """
    if not isinstance(url, str) or not url.strip():
        raise InvalidSourceError("URL 不能为空")
    url = url.strip()
    if len(url) > _MAX_URL_LEN:
        raise InvalidSourceError("URL 过长（上限 %d 字符）" % _MAX_URL_LEN)
    if any(c.isspace() or ord(c) < 0x20 or c in '<>"`\\' for c in url):
        raise InvalidSourceError("URL 含有空白或非法字符：%s" % url[:80])
    try:
        p = urlparse(url)
        port = p.port  # 端口非法时在这里抛 ValueError
    except ValueError:
        raise InvalidSourceError("URL 解析失败：%s" % url[:80])
    scheme = p.scheme.lower()
    if scheme not in ("http", "https"):
        raise InvalidSourceError("只支持 http/https 的 RSS 地址：%s" % url[:80])
    if p.username or p.password:
        raise InvalidSourceError("URL 不能带用户名/密码，请改用带 token 的订阅地址")
    host = (p.hostname or "").lower()
    if not host:
        raise InvalidSourceError("URL 缺少主机名：%s" % url[:80])
    netloc = "[%s]" % host if ":" in host else host
    if port:
        netloc = "%s:%d" % (netloc, port)
    return urlunparse((scheme, netloc, p.path or "", "", p.query, ""))


def normalize_url(url):
    """去重用的归一化键：scheme/host 小写、去掉默认端口与 fragment、
    路径末尾斜杠去掉（/feed/ 与 /feed 视为同一源）。query 原样保留。"""
    try:
        p = urlparse(str(url).strip())
        port = p.port
    except ValueError:
        return str(url).strip().lower()
    scheme = p.scheme.lower()
    host = (p.hostname or "").lower()
    netloc = "[%s]" % host if ":" in host else host
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = "%s:%d" % (netloc, port)
    path = (p.path or "").rstrip("/")
    return urlunparse((scheme, netloc, path, "", p.query, ""))


def _clean_name(name, url):
    name = " ".join(str(name or "").split())
    if not name:
        name = urlparse(url).hostname or url
    if len(name) > _MAX_NAME_LEN:
        raise InvalidSourceError("名称过长（上限 %d 字符）" % _MAX_NAME_LEN)
    return name


def _clean_category(category):
    category = " ".join(str(category or "").split()) or "custom"
    if len(category) > _MAX_CATEGORY_LEN:
        raise InvalidSourceError("分类过长（上限 %d 字符）" % _MAX_CATEGORY_LEN)
    return category


def _coerce_enabled(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("true", "yes", "on", "1"):
            return True
        if v in ("false", "no", "off", "0"):
            return False
    raise InvalidSourceError("enabled 必须是布尔值，收到：%r" % (value,))


def _synth_id(prefix, url, taken):
    base = "%s:%s" % (prefix, hashlib.sha256(normalize_url(url).encode("utf-8")).hexdigest()[:12])
    candidate, n = base, 2
    while candidate in taken:
        candidate = "%s-%d" % (base, n)
        n += 1
    return candidate


# ---------------------------------------------------------------------------
# 合并：用户源优先、同 URL 去重、内置源可被禁用名单屏蔽
# ---------------------------------------------------------------------------

def load_builtin_sources(path=None):
    """读内置 sources.json。文件缺失/损坏/不是列表时返回 []，
    让用户源仍可采集（内置源是可替换的随包数据，不值得让整轮采集崩掉）。
    path 不传时取本模块同目录的 sources.json；打包后应传 core.SOURCES_PATH。
    """
    path = path or os.path.join(_module_dir(), "sources.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return []
    return data if isinstance(data, list) else []


def _merged_entry(raw, origin, taken_ids):
    """把一条原始源整理成 fetch_one_rss 可直接用的 dict；URL 不合法返回 None。"""
    if not isinstance(raw, dict):
        return None
    try:
        url = validate_feed_url(raw.get("url") or "")
    except InvalidSourceError:
        return None
    entry = dict(raw)  # 保留 language 等额外字段
    entry["url"] = url
    entry["name"] = _clean_name(raw.get("name"), url)
    entry["category"] = _clean_category(raw.get("category"))
    if not entry.get("id"):
        entry["id"] = _synth_id("user" if origin == "user" else "rss", url, taken_ids)
    taken_ids.add(entry["id"])
    entry["origin"] = origin
    return entry


def merge_sources(builtin_sources, user_sources,
                  disabled_builtin_ids=(), disabled_builtin_urls=(),
                  include_disabled=False):
    """合并内置源与用户源，返回新列表（不修改入参）。

    规则：
    - 用户源优先：同 URL（normalize_url 判定）时只保留用户源；
      被禁用的用户源同样屏蔽同 URL 的内置源（用户关掉的就是这个源，
      不应因为内置里有一份就又被采集）。
    - 内置源之间同 URL 也去重，保留先出现的一条
      （现有 sources.json 里就有重复 URL，如 Hugging Face Blog 两条）。
    - 内置源 id 在 disabled_builtin_ids、或 URL 在 disabled_builtin_urls
      中时视为禁用；内置源自身 enabled=False 同样视为禁用。
    - include_disabled=False（采集用）：只返回启用的源。
      include_disabled=True（UI 列表用）：禁用的也返回，enabled=False；
      但被用户源同 URL 屏蔽的内置源仍不出现（去重优先）。
    - 顺序：用户源在前（按存储顺序），其后内置源（按文件顺序）。
    - 每条保证有 id/name/url/category/enabled/origin，可直接喂 fetch_one_rss。
    """
    disabled_ids = {str(i).strip() for i in (disabled_builtin_ids or ()) if str(i).strip()}
    disabled_url_keys = {normalize_url(u) for u in (disabled_builtin_urls or ()) if str(u).strip()}
    result, seen_keys, taken_ids = [], set(), set()

    for raw in user_sources or ():
        entry = _merged_entry(raw, "user", taken_ids)
        if entry is None:
            continue
        key = normalize_url(entry["url"])
        if key in seen_keys:
            continue
        seen_keys.add(key)  # 先占位：禁用用户源也要屏蔽同 URL 内置源
        try:
            entry["enabled"] = _coerce_enabled(raw.get("enabled", True))
        except InvalidSourceError:
            entry["enabled"] = True
        if entry["enabled"] or include_disabled:
            result.append(entry)

    for raw in builtin_sources or ():
        entry = _merged_entry(raw, "builtin", taken_ids)
        if entry is None:
            continue
        key = normalize_url(entry["url"])
        if key in seen_keys:
            continue
        seen_keys.add(key)
        enabled = entry["id"] not in disabled_ids and key not in disabled_url_keys
        if enabled and "enabled" in raw:
            try:
                enabled = _coerce_enabled(raw.get("enabled"))
            except InvalidSourceError:
                enabled = True
        entry["enabled"] = enabled
        if enabled or include_disabled:
            result.append(entry)
    return result


# ---------------------------------------------------------------------------
# OPML 导入导出
# ---------------------------------------------------------------------------

def export_opml(sources, title="AI 热点助手 RSS 订阅", clock=None):
    """把源列表导出为 OPML 2.0 字符串，按 category 分组为文件夹。

    禁用的源带 enabled="false" 属性（非标准属性，其他阅读器会忽略，
    本模块导入时会还原）；其余只用标准属性 text/title/type/xmlUrl/category。
    """
    opml = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = str(title)
    ET.SubElement(head, "dateCreated").text = format_datetime(_now(clock))
    body = ET.SubElement(opml, "body")

    groups, order = {}, []
    for src in sources or ():
        if not isinstance(src, dict):
            continue
        try:
            url = validate_feed_url(src.get("url") or "")
        except InvalidSourceError:
            continue
        category = _clean_category(src.get("category"))
        if category not in groups:
            groups[category] = []
            order.append(category)
        groups[category].append((src, url))

    for category in order:
        folder = ET.SubElement(body, "outline", {"text": category, "title": category})
        for src, url in groups[category]:
            name = _clean_name(src.get("name"), url)
            attrs = {"text": name, "title": name, "type": "rss",
                     "xmlUrl": url, "category": category}
            try:
                if not _coerce_enabled(src.get("enabled", True)):
                    attrs["enabled"] = "false"
            except InvalidSourceError:
                pass
            ET.SubElement(folder, "outline", attrs)

    ET.indent(opml, space="  ")
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            + ET.tostring(opml, encoding="unicode") + "\n")


def _parse_opml_detailed(data):
    """返回 (entries, errors)。entries 为校验通过的源 dict 列表，
    errors 为被跳过的 outline 说明。整体格式问题抛 OpmlError。"""
    if isinstance(data, str):
        # str 已解码，去掉声明里的 encoding 避免与实际编码不一致
        data = re.sub(r'(<\?xml[^?>]*?)\s+encoding\s*=\s*("[^"]*"|\'[^\']*\')',
                      r"\1", data, count=1)
        raw = data.encode("utf-8")
    elif isinstance(data, (bytes, bytearray)):
        raw = bytes(data)
    else:
        raise OpmlError("OPML 内容必须是 str 或 bytes")
    if len(raw) > _MAX_OPML_BYTES:
        raise OpmlError("OPML 文件过大（上限 %d 字节）" % _MAX_OPML_BYTES)
    lowered = raw.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise OpmlError("拒绝包含 DOCTYPE/ENTITY 的 OPML（防 XXE）")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as e:
        raise OpmlError("OPML 解析失败：%s" % e)
    if root.tag.rsplit("}", 1)[-1].lower() != "opml":
        raise OpmlError("不是 OPML 文件（根元素应为 <opml>）")
    body = None
    for child in root:
        if child.tag.rsplit("}", 1)[-1].lower() == "body":
            body = child
            break
    if body is None:
        raise OpmlError("OPML 缺少 <body>")

    entries, errors, count = [], [], [0]

    def walk(elem, folder_category):
        for child in elem:
            if child.tag.rsplit("}", 1)[-1].lower() != "outline":
                continue
            count[0] += 1
            if count[0] > _MAX_OPML_OUTLINES:
                raise OpmlError("OPML 条目过多（上限 %d）" % _MAX_OPML_OUTLINES)
            attrs = {k.lower(): v for k, v in child.attrib.items()}
            xml_url = (attrs.get("xmlurl") or "").strip()
            label = (attrs.get("text") or attrs.get("title") or "").strip()
            if xml_url:
                try:
                    url = validate_feed_url(xml_url)
                    entries.append({
                        "name": _clean_name(label, url),
                        "url": url,
                        "category": _clean_category(attrs.get("category") or folder_category),
                        "enabled": _coerce_enabled(attrs["enabled"])
                                   if "enabled" in attrs else True,
                    })
                except InvalidSourceError as e:
                    errors.append("%s：%s" % (label or xml_url[:60], e))
            # 文件夹 outline（无 xmlUrl）以其名称作为子级分类；
            # 带 xmlUrl 的 outline 若还有子级，子级沿用当前分类。
            walk(child, label if not xml_url and label else folder_category)

    walk(body, None)
    return entries, errors


def parse_opml(data):
    """解析 OPML（str/bytes）为源 dict 列表 [{name,url,category,enabled}]。
    分类取 category 属性，其次最近一层文件夹名，最后 "custom"。
    URL 不合法的条目跳过；DOCTYPE/ENTITY、格式损坏抛 OpmlError。"""
    return _parse_opml_detailed(data)[0]


# ---------------------------------------------------------------------------
# 用户源存储
# ---------------------------------------------------------------------------

class UserSourcesStore:
    """自定义 RSS 源的数据层。path 可注入；不传则默认 config 同目录
    user_sources.json（见 default_user_sources_path）。

    文件结构：{"version": 1, "sources": [...],
               "disabled_builtin_ids": [...], "disabled_builtin_urls": [...]}
    也兼容手写纯列表 [...] 作为 sources。文件损坏时抛 SourcesStoreError
    且不覆盖原文件，避免用户数据被静默清空。
    """

    def __init__(self, path=None, config_path=None, base_dir=None, clock=None):
        self.path = os.path.abspath(path) if path else default_user_sources_path(config_path, base_dir)
        self._clock = clock
        self._lock = _lock_for(self.path)

    # -- 持久化 ---------------------------------------------------------
    def _load(self):
        if not os.path.exists(self.path):
            return {"version": 1, "sources": [],
                    "disabled_builtin_ids": [], "disabled_builtin_urls": []}
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            raise SourcesStoreError(
                "用户源文件损坏，已保留原文件未覆盖：%s（%s）" % (self.path, e))
        if isinstance(data, list):  # 兼容手写的纯列表
            data = {"sources": data}
        if not isinstance(data, dict) or not isinstance(data.get("sources", []), list):
            raise SourcesStoreError("用户源文件结构不对：%s" % self.path)
        sources = []
        taken = set()
        for raw in data.get("sources") or []:
            if not isinstance(raw, dict) or not str(raw.get("url") or "").strip():
                continue
            entry = dict(raw)
            entry["name"] = str(entry.get("name") or "").strip() or entry["url"]
            entry["category"] = str(entry.get("category") or "").strip() or "custom"
            try:
                entry["enabled"] = _coerce_enabled(entry.get("enabled", True))
            except InvalidSourceError:
                entry["enabled"] = True
            if not entry.get("id"):
                entry["id"] = _synth_id("user", str(entry["url"]), taken)
            taken.add(entry["id"])
            sources.append(entry)
        return {
            "version": 1,
            "sources": sources,
            "disabled_builtin_ids": [str(x) for x in data.get("disabled_builtin_ids") or []],
            "disabled_builtin_urls": [str(x) for x in data.get("disabled_builtin_urls") or []],
        }

    def _save(self, data):
        _atomic_write_json(self.path, data)

    # -- CRUD -----------------------------------------------------------
    def list_sources(self, enabled_only=False):
        with self._lock:
            sources = [dict(s) for s in self._load()["sources"]]
        if enabled_only:
            sources = [s for s in sources if s.get("enabled", True)]
        return sources

    def get_source(self, source_id):
        """按 id 取一条（副本），不存在返回 None。"""
        for s in self.list_sources():
            if s.get("id") == source_id:
                return s
        return None

    def add_source(self, name=None, url=None, category="custom", enabled=True):
        """新增用户源，返回存好的 dict（含生成的 id）。
        也可传单个 dict：add_source({"name":..,"url":..,"category":..})。
        URL 不合法抛 InvalidSourceError；与已有源同 URL 抛 DuplicateSourceError
        （异常的 existing_id 是已存在那条的 id）。"""
        if isinstance(name, dict):
            src = name
            name, url = src.get("name"), src.get("url")
            category, enabled = src.get("category", category), src.get("enabled", enabled)
        url = validate_feed_url(url or "")
        entry = {
            "name": _clean_name(name, url),
            "url": url,
            "category": _clean_category(category),
            "enabled": _coerce_enabled(enabled),
        }
        with self._lock:
            data = self._load()
            key = normalize_url(url)
            for s in data["sources"]:
                if normalize_url(s.get("url") or "") == key:
                    raise DuplicateSourceError(
                        "已存在相同 URL 的源：%s" % s.get("name"), existing_id=s.get("id"))
            now = _iso(_now(self._clock))
            entry["id"] = _synth_id("user", url, {s.get("id") for s in data["sources"]})
            entry["created_at"] = entry["updated_at"] = now
            # 字段顺序与 sources.json 对齐，方便人看文件
            ordered = {k: entry[k] for k in
                       ("id", "name", "url", "category", "enabled", "created_at", "updated_at")}
            data["sources"].append(ordered)
            self._save(data)
            return dict(ordered)

    def update_source(self, source_id, name=None, url=None, category=None, enabled=None):
        """改一条用户源，传 None 的字段不变。返回改后的 dict。
        不存在抛 SourceNotFoundError；新 URL 与其他源重复抛 DuplicateSourceError。"""
        if isinstance(name, dict):  # update_source(id, {...})
            fields = name
            name = fields.get("name")
            url = fields.get("url", url)
            category = fields.get("category", category)
            enabled = fields.get("enabled", enabled)
        with self._lock:
            data = self._load()
            target = next((s for s in data["sources"] if s.get("id") == source_id), None)
            if target is None:
                raise SourceNotFoundError("找不到用户源：%s" % source_id)
            new_url = validate_feed_url(url) if url is not None else target["url"]
            if url is not None:
                key = normalize_url(new_url)
                for s in data["sources"]:
                    if s is not target and normalize_url(s.get("url") or "") == key:
                        raise DuplicateSourceError(
                            "已存在相同 URL 的源：%s" % s.get("name"),
                            existing_id=s.get("id"))
            target["url"] = new_url
            if name is not None:
                target["name"] = _clean_name(name, new_url)
            if category is not None:
                target["category"] = _clean_category(category)
            if enabled is not None:
                target["enabled"] = _coerce_enabled(enabled)
            target["updated_at"] = _iso(_now(self._clock))
            self._save(data)
            return dict(target)

    def delete_source(self, source_id):
        """删除一条用户源，返回被删的 dict。不存在抛 SourceNotFoundError。"""
        with self._lock:
            data = self._load()
            for i, s in enumerate(data["sources"]):
                if s.get("id") == source_id:
                    removed = data["sources"].pop(i)
                    self._save(data)
                    return dict(removed)
            raise SourceNotFoundError("找不到用户源：%s" % source_id)

    def set_enabled(self, source_id, enabled):
        return self.update_source(source_id, enabled=_coerce_enabled(enabled))

    def toggle_enabled(self, source_id):
        current = self.get_source(source_id)
        if current is None:
            raise SourceNotFoundError("找不到用户源：%s" % source_id)
        return self.set_enabled(source_id, not current.get("enabled", True))

    # -- 内置源禁用名单 ---------------------------------------------------
    def disabled_builtins(self):
        with self._lock:
            data = self._load()
        return {"ids": list(data["disabled_builtin_ids"]),
                "urls": list(data["disabled_builtin_urls"])}

    def set_builtin_enabled(self, identifier, enabled):
        """启停一个内置源。identifier 含 "://" 按 URL 记，否则按 sources.json
        里的 id 记。返回 enabled。"""
        identifier = str(identifier or "").strip()
        if not identifier:
            raise InvalidSourceError("内置源标识不能为空")
        enabled = _coerce_enabled(enabled)
        with self._lock:
            data = self._load()
            if "://" in identifier:
                key = normalize_url(validate_feed_url(identifier))
                lst = data["disabled_builtin_urls"]
                lst[:] = [u for u in lst if normalize_url(u) != key]
                if not enabled:
                    lst.append(identifier)
            else:
                lst = data["disabled_builtin_ids"]
                lst[:] = [i for i in lst if i != identifier]
                if not enabled:
                    lst.append(identifier)
            self._save(data)
        return enabled

    def is_builtin_disabled(self, source):
        """source 可为内置源 dict，或 id / URL 字符串。"""
        disabled = self.disabled_builtins()
        if isinstance(source, dict):
            if source.get("id") in disabled["ids"]:
                return True
            url = source.get("url") or ""
        elif isinstance(source, str) and "://" in source:
            url = source
        else:
            return source in disabled["ids"]
        key = normalize_url(url)
        return any(normalize_url(u) == key for u in disabled["urls"])

    # -- 合并 -------------------------------------------------------------
    def merged_sources(self, builtin_sources=None, builtin_path=None,
                       include_disabled=False):
        """用户源 + 内置源合并结果，规则见 merge_sources。
        builtin_sources 直接传列表，或 builtin_path 传 sources.json 路径
        （整合时传 core.SOURCES_PATH）；都不传则读本模块同目录 sources.json。"""
        if builtin_sources is None:
            builtin_sources = load_builtin_sources(builtin_path)
        with self._lock:
            data = self._load()
        return merge_sources(builtin_sources, data["sources"],
                             data["disabled_builtin_ids"],
                             data["disabled_builtin_urls"],
                             include_disabled=include_disabled)

    # -- 批量导入 / OPML ----------------------------------------------------
    def import_sources(self, sources, on_duplicate="skip"):
        """批量导入源 dict 列表。on_duplicate: skip（跳过）/ update（覆盖
        名称、分类、启用状态）/ error（抛 DuplicateSourceError，中止后续）。
        返回 {"added": n, "updated": n, "skipped": n, "errors": [...],
              "sources": [新增或更新后的 dict]}。单条不合法只记 errors 不中止。"""
        if on_duplicate not in ("skip", "update", "error"):
            raise InvalidSourceError("on_duplicate 只能是 skip/update/error")
        result = {"added": 0, "updated": 0, "skipped": 0, "errors": [], "sources": []}
        for src in sources or ():
            if not isinstance(src, dict):
                result["skipped"] += 1
                result["errors"].append("不是源对象：%r" % (src,))
                continue
            try:
                added = self.add_source(src)
                result["added"] += 1
                result["sources"].append(added)
            except DuplicateSourceError as e:
                if on_duplicate == "error":
                    raise
                if on_duplicate == "update" and e.existing_id:
                    updated = self.update_source(
                        e.existing_id, name=src.get("name"),
                        category=src.get("category"),
                        enabled=src.get("enabled"))  # 没给 enabled 则保持原状态
                    result["updated"] += 1
                    result["sources"].append(updated)
                else:
                    result["skipped"] += 1
            except InvalidSourceError as e:
                result["skipped"] += 1
                result["errors"].append(str(e))
        return result

    def import_opml(self, data, on_duplicate="skip"):
        """导入 OPML 字符串/bytes，返回同 import_sources 的结果 dict
        （errors 里含被跳过的非法 outline 说明）。XXE/格式损坏抛 OpmlError。"""
        entries, errors = _parse_opml_detailed(data)
        result = self.import_sources(entries, on_duplicate=on_duplicate)
        result["skipped"] += len(errors)
        result["errors"] = errors + result["errors"]
        return result

    def import_opml_file(self, path, on_duplicate="skip"):
        with open(path, "rb") as f:
            return self.import_opml(f.read(), on_duplicate=on_duplicate)

    def export_opml(self, include_disabled=True, title="AI 热点助手 RSS 订阅"):
        """导出用户源为 OPML 字符串。默认含禁用源（备份还原用，
        禁用状态以 enabled="false" 属性保留）；分享给别人时传 False。"""
        sources = self.list_sources(enabled_only=not include_disabled)
        return export_opml(sources, title=title, clock=self._clock)

    def export_opml_file(self, path, include_disabled=True,
                         title="AI 热点助手 RSS 订阅"):
        _atomic_write_text(os.path.abspath(path),
                           self.export_opml(include_disabled, title))
        return os.path.abspath(path)


# ---------------------------------------------------------------------------
# 通道健康状态
# ---------------------------------------------------------------------------

def _clean_channel(channel):
    channel = str(channel or "").strip().lower()
    if not channel or len(channel) > 64 or any(ord(c) < 0x20 for c in channel):
        raise InvalidSourceError("通道名不合法：%r" % (channel,))
    return channel


def _clean_error(error):
    if error is None:
        text = ""
    elif isinstance(error, BaseException):
        text = "%s: %s" % (type(error).__name__, error)
    else:
        text = str(error)
    text = " ".join(text.split())
    if len(text) > _MAX_ERROR_LEN:
        text = text[:_MAX_ERROR_LEN - 1] + "…"
    return text or "未知错误"


def _clean_duration(duration_ms):
    if duration_ms is None:
        return None
    if isinstance(duration_ms, bool) or not isinstance(duration_ms, (int, float)):
        raise InvalidSourceError("duration_ms 必须是数字，收到：%r" % (duration_ms,))
    if duration_ms < 0:
        raise InvalidSourceError("duration_ms 不能为负数")
    return int(round(duration_ms))


def _empty_health(channel):
    return {
        "channel": channel,
        "last_status": None,          # "ok" / "error" / None（从未尝试）
        "last_attempt_at": None,
        "last_success_at": None,
        "last_failure_at": None,
        "consecutive_failures": 0,
        "total_success": 0,
        "total_failure": 0,
        "last_error": "",
        "last_duration_ms": None,
        "updated_at": None,
    }


def _status_for(entry, now_dt, stale_after_sec):
    """状态机：unknown 从未尝试；error 连续失败>=3（或从未成功且>=2）；
    warn 最近一次失败但未达 error，或成功已过期（stale）；其余 ok。"""
    if not entry or not entry.get("last_attempt_at"):
        return "unknown"
    failures = int(entry.get("consecutive_failures") or 0)
    if failures >= ERROR_CONSECUTIVE_FAILURES:
        return "error"
    if failures >= 1:
        if not entry.get("last_success_at") and failures >= NEVER_OK_ERROR_FAILURES:
            return "error"
        return "warn"
    last_success = _parse_time(entry.get("last_success_at"))
    if last_success and stale_after_sec is not None:
        if (now_dt - last_success).total_seconds() > stale_after_sec:
            return "warn"
    return "ok"


class HealthStore:
    """各采集通道（rss/mp/video/social/llm 等）的健康状态存储。

    path 可注入；不传则默认 <config 同目录>/data/channel_health.json。
    健康数据是可丢弃的运行遥测：文件损坏时按空处理（下次记录时覆盖），
    不抛错打断采集。线程安全 + 原子写，同 UserSourcesStore。
    """

    def __init__(self, path=None, config_path=None, base_dir=None, clock=None):
        self.path = os.path.abspath(path) if path else default_health_path(config_path, base_dir)
        self._clock = clock
        self._lock = _lock_for(self.path)

    def _load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return {"version": 1, "channels": {}}
        if not isinstance(data, dict) or not isinstance(data.get("channels"), dict):
            return {"version": 1, "channels": {}}
        channels = {str(k): dict(v) for k, v in data["channels"].items()
                    if isinstance(v, dict)}
        return {"version": 1, "channels": channels}

    # -- 记录 -------------------------------------------------------------
    def record(self, channel, ok, error="", duration_ms=None, at=None):
        """记录一次通道尝试，返回更新后的条目（含计算出的 status）。
        at 可传 datetime/ISO 字符串（默认现在）；error 可传异常对象。"""
        channel = _clean_channel(channel)
        duration_ms = _clean_duration(duration_ms)
        at_dt = _parse_time(at) if at is not None else _now(self._clock)
        if at_dt is None:
            raise InvalidSourceError("at 时间无法解析：%r" % (at,))
        with self._lock:
            data = self._load()
            entry = _empty_health(channel)
            entry.update(data["channels"].get(channel) or {})
            entry["channel"] = channel
            entry["last_attempt_at"] = _iso(at_dt)
            entry["updated_at"] = _iso(at_dt)
            if duration_ms is not None:
                entry["last_duration_ms"] = duration_ms
            if ok:
                entry["last_status"] = "ok"
                entry["last_success_at"] = _iso(at_dt)
                entry["consecutive_failures"] = 0
                entry["total_success"] = int(entry.get("total_success") or 0) + 1
                # last_error/last_failure_at 保留作历史展示，不影响 status
            else:
                entry["last_status"] = "error"
                entry["last_failure_at"] = _iso(at_dt)
                entry["consecutive_failures"] = int(entry.get("consecutive_failures") or 0) + 1
                entry["total_failure"] = int(entry.get("total_failure") or 0) + 1
                entry["last_error"] = _clean_error(error)
            data["channels"][channel] = entry
            _atomic_write_json(self.path, data)
            result = dict(entry)
        result["status"] = _status_for(entry, at_dt, DEFAULT_STALE_AFTER_SEC)
        return result

    def record_success(self, channel, duration_ms=None, at=None):
        return self.record(channel, True, duration_ms=duration_ms, at=at)

    def record_failure(self, channel, error="", duration_ms=None, at=None):
        return self.record(channel, False, error=error,
                           duration_ms=duration_ms, at=at)

    @contextlib.contextmanager
    def timed(self, channel):
        """计时并自动记录成败，异常原样抛出；记录本身失败不掩盖业务异常。

            with health.timed("rss"):
                ...采集...
        """
        start = time.monotonic()
        try:
            yield
        except BaseException as e:
            try:
                self.record_failure(channel, e,
                                    duration_ms=(time.monotonic() - start) * 1000)
            except Exception:
                pass
            raise
        else:
            try:
                self.record_success(channel,
                                    duration_ms=(time.monotonic() - start) * 1000)
            except Exception:
                pass

    # -- 查询 -------------------------------------------------------------
    def get(self, channel):
        """单通道条目（副本，含 status），从未记录返回 None。"""
        channel = _clean_channel(channel)
        with self._lock:
            entry = self._load()["channels"].get(channel)
        if entry is None:
            return None
        result = _empty_health(channel)
        result.update(entry)
        result["status"] = _status_for(result, _now(self._clock),
                                       DEFAULT_STALE_AFTER_SEC)
        return result

    def snapshot(self):
        """全部已记录通道 {channel: entry}（不含未记录的已知通道）。"""
        with self._lock:
            channels = self._load()["channels"]
        now_dt = _now(self._clock)
        out = {}
        for name, entry in channels.items():
            merged = _empty_health(name)
            merged.update(entry)
            merged["status"] = _status_for(merged, now_dt, DEFAULT_STALE_AFTER_SEC)
            out[name] = merged
        return out

    def channel_status(self, channel, now=None,
                       stale_after_sec=DEFAULT_STALE_AFTER_SEC):
        """单通道状态等级：ok / warn / error / unknown。"""
        entry = self.get(channel)
        now_dt = _parse_time(now) if now is not None else _now(self._clock)
        return _status_for(entry, now_dt, stale_after_sec)

    def health_summary(self, channels=None, now=None,
                       stale_after_sec=DEFAULT_STALE_AFTER_SEC):
        """健康汇总，供 UI 直接渲染：

            {"overall": "ok|warn|error|unknown",   # 各通道最差等级
             "counts": {"ok": n, "warn": n, "error": n, "unknown": n},
             "channels": {name: {status, label, last_success_at, ...}},
             "generated_at": iso}

        channels 不传时包含全部已知通道（rss/mp/video/social/llm）
        加上任何已记录的其他通道；未记录的通道 status=unknown。
        stale_after_sec 传 None 可关闭"成功过期变 warn"。
        """
        now_dt = _parse_time(now) if now is not None else _now(self._clock)
        with self._lock:
            recorded = self._load()["channels"]
        if channels is None:
            names = list(KNOWN_CHANNELS) + sorted(
                c for c in recorded if c not in KNOWN_CHANNELS)
        else:
            names = [_clean_channel(c) for c in channels]
        out, counts = {}, {"ok": 0, "warn": 0, "error": 0, "unknown": 0}
        for name in names:
            entry = _empty_health(name)
            entry.update(recorded.get(name) or {})
            entry["channel"] = name
            entry["label"] = CHANNEL_LABELS.get(name, name)
            entry["status"] = _status_for(entry, now_dt, stale_after_sec)
            counts[entry["status"]] += 1
            out[name] = entry
        rank = {"ok": 0, "unknown": 1, "warn": 2, "error": 3}
        overall = max((e["status"] for e in out.values()),
                      key=lambda s: rank[s], default="unknown")
        return {"overall": overall, "counts": counts, "channels": out,
                "generated_at": _iso(now_dt)}

    def reset(self, channel=None):
        """清掉单通道（传 channel）或全部健康记录。"""
        with self._lock:
            if channel is None:
                _atomic_write_json(self.path, {"version": 1, "channels": {}})
            else:
                data = self._load()
                data["channels"].pop(_clean_channel(channel), None)
                _atomic_write_json(self.path, data)
