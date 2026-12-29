#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""社会热搜新闻聚合（微博 / 知乎 / 头条 / 抖音 / 澎湃 / 财联社 / 新浪 / 华尔街见闻 / 官媒 RSS）。

开源方案优先（对应 Issue #2 的「当前社会热搜新闻」视图）：
- 60s API（https://github.com/vikiboss/60s）：聚合微博、知乎、头条、抖音热榜；
- RSSHub（https://github.com/DIYgod/RSSHub）：澎湃、财联社电报、新浪滚动、华尔街见闻等路由；
- 官媒官方 RSS：人民网、中国新闻网、新华网；
- GDELT（https://www.gdeltproject.org/）：开源全球舆情检索，作为国际/推特相关话题的可选补充。

所有源均为公开接口，不需要登录；国内域名走直连，避开本机代理抖动。
"""
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
CST = timezone(timedelta(hours=8))

# RSSHub 公共实例（按顺序回退；用户也可在 config 里指定自建实例）
RSSHUB_INSTANCES = [
    "https://rsshub.bestblogs.dev",
    "https://rsshub.app",
    "https://rsshub.rssforever.com",
    "http://rsshub.gneko.io",
    "https://rsshub.imlg.co",
    "https://rss.noleron.com",
]
API60S = "https://60s.viki.moe/v2/"

# 源定义：kind = api60s / rsshub / rss / gdelt
SOURCES = [
    {"key": "weibo_hot", "name": "微博热搜", "kind": "api60s", "path": "weibo", "limit": 15},
    {"key": "zhihu_hot", "name": "知乎热榜", "kind": "api60s", "path": "zhihu", "limit": 12},
    {"key": "toutiao_hot", "name": "头条热榜", "kind": "toutiao", "limit": 12},
    {"key": "douyin_hot", "name": "抖音热搜", "kind": "douyin", "limit": 10},
    {"key": "thepaper", "name": "澎湃新闻", "kind": "rsshub", "route": "/thepaper/featured", "limit": 12},
    {"key": "cls", "name": "财联社电报", "kind": "rsshub", "route": "/cls/telegraph", "limit": 12},
    {"key": "sina_roll", "name": "新浪滚动", "kind": "rsshub", "route": "/sina/rollnews", "limit": 12},
    {"key": "wallstreetcn", "name": "华尔街见闻", "kind": "rsshub", "route": "/wallstreetcn/news/global",
     "limit": 10},
    {"key": "people", "name": "人民网", "kind": "rss",
     "url": "http://www.people.com.cn/rss/politics.xml", "limit": 12},
    {"key": "chinanews", "name": "中国新闻网", "kind": "rss",
     "url": "https://www.chinanews.com.cn/rss/scroll-news.xml", "limit": 12},
    {"key": "xinhua", "name": "新华网", "kind": "rss",
     "url": "http://www.xinhuanet.com/politics/news_politics.xml", "limit": 12},
    {"key": "gdelt", "name": "GDELT 舆情", "kind": "gdelt", "limit": 8, "optional": True},
]


def _opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _now_iso():
    return datetime.now(CST).isoformat(timespec="seconds")


def _now_cn():
    return datetime.now(CST).strftime("%Y-%m-%d %H:%M")


def _fetch(url, referer="", timeout=20, tries=3, xml_hint=False):
    """直连抓取，带重试；国内接口偶发限流/空体时重试可显著提升成功率。"""
    last = None
    for attempt in range(tries):
        headers = {"User-Agent": UA,
                   "Accept": ("application/rss+xml, application/xml, text/xml, */*" if xml_hint
                              else "application/json, text/plain, */*"),
                   "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
        if referer:
            headers["Referer"] = referer
        try:
            req = urllib.request.Request(url, headers=headers)
            with _opener().open(req, timeout=timeout) as resp:
                return resp.read()
        except Exception as e:
            last = e
            time.sleep(1.0 + attempt * 1.5)
    raise RuntimeError(str(last)[:110])


def _mkid(key, title, url):
    h = hashlib.md5(f"{title}|{url}".encode("utf-8")).hexdigest()[:12]
    return f"social:{key}:{h}"


def _norm(text):
    return re.sub(r"\s+", " ", (text or "")).strip()


def fetch_api60s(src):
    """60s API：微博/知乎/头条/抖音热榜。"""
    raw = _fetch(API60S + src["path"], referer="https://60s.viki.moe/")
    data = json.loads(raw.decode("utf-8", errors="ignore"))
    items = data.get("data") or []
    out = []
    for idx, it in enumerate(items[:src.get("limit", 12)], 1):
        title = _norm(it.get("title"))
        if not title:
            continue
        link = it.get("link") or ""
        hot = int(it.get("hot_value") or 0)
        out.append({
            "id": _mkid(src["key"], title, link),
            "source": src["name"],
            "source_type": "social",
            "title": title,
            "url": link,
            "published": _now_cn(),
            "summary": f"{src['name']}第 {idx} 位" + (f" · 热度 {hot}" if hot else ""),
            "body": f"来源：{src['name']}\n榜单名次：第 {idx} 位\n热度值：{hot or '—'}\n原始链接：{link}",
            "created_at": _now_iso(),
            "heat": hot,
        })
    return out


def _rss_items(raw):
    """极简 RSS 解析（标准库 ElementTree），返回 (title, link, desc, pub)。"""
    import xml.etree.ElementTree as ET
    text = raw.decode("utf-8", errors="ignore")
    try:
        root = ET.fromstring(text)
    except ET.ParseError:
        m = re.search(r"<(rss|feed)[^>]*>.*</\1>", text, re.S | re.I)
        if not m:
            return []
        try:
            root = ET.fromstring(m.group(0))
        except ET.ParseError:
            return []
    out = []
    for item in root.iter():
        if item.tag.split("}")[-1].lower() not in ("item", "entry"):
            continue
        title = link = desc = pub = ""
        for child in item:
            tag = child.tag.split("}")[-1].lower()
            txt = (child.text or "").strip()
            if tag == "title":
                title = txt
            elif tag == "link":
                link = (child.attrib.get("href") or txt or "").strip()
            elif tag in ("description", "summary", "content", "encoded"):
                if not desc:
                    desc = txt
            elif tag in ("pubdate", "published", "updated", "date"):
                pub = txt
        if title:
            out.append((_norm(title), link, _norm(desc)[:600], pub))
    return out


def fetch_rsshub(src, instances=None):
    """RSSHub 路由：多实例回退。"""
    insts = instances or RSSHUB_INSTANCES
    route = src["route"]
    last = None
    for inst in insts:
        try:
            raw = _fetch(inst + route, referer=inst + "/", timeout=20, tries=1, xml_hint=True)
            items = _rss_items(raw)
            if not items:
                last = "空响应"
                continue
            out = []
            for idx, (title, link, desc, pub) in enumerate(items[:src.get("limit", 12)], 1):
                out.append({
                    "id": _mkid(src["key"], title, link),
                    "source": src["name"],
                    "source_type": "social",
                    "title": title,
                    "url": link,
                    "published": _now_cn(),
                    "summary": desc or f"{src['name']}最新报道",
                    "body": f"来源：{src['name']}\n{desc}",
                    "created_at": _now_iso(),
                    "heat": 0,
                })
            return out
        except Exception as e:
            last = e
            continue
    raise RuntimeError(f"RSSHub 实例均不可用：{str(last)[:80]}")


def fetch_rss(src):
    """官媒官方 RSS。"""
    raw = _fetch(src["url"], referer=src["url"].rsplit("/", 1)[0], timeout=20, tries=2, xml_hint=True)
    items = _rss_items(raw)
    out = []
    for idx, (title, link, desc, pub) in enumerate(items[:src.get("limit", 12)], 1):
        out.append({
            "id": _mkid(src["key"], title, link),
            "source": src["name"],
            "source_type": "social",
            "title": title,
            "url": link,
            "published": _now_cn(),
            "summary": desc or f"{src['name']}最新报道",
            "body": f"来源：{src['name']}\n{desc}",
            "created_at": _now_iso(),
            "heat": 0,
        })
    return out


TOUTIAO_HOT = "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"


def fetch_toutiao_direct(src):
    """头条热榜直连（60s 的头条端点有频率限制，直连更稳）。"""
    raw = _fetch(TOUTIAO_HOT, referer="https://www.toutiao.com/")
    data = json.loads(raw.decode("utf-8", errors="ignore"))
    rows = data.get("data") or []
    out = []
    for idx, it in enumerate(rows[:src.get("limit", 12)], 1):
        title = _norm(it.get("Title"))
        cid = str(it.get("ClusterIdStr") or "")
        url = f"https://www.toutiao.com/trending/{cid}/" if cid else ""
        if not title or not url:
            continue
        hot = int(it.get("HotValue") or 0)
        out.append({
            "id": _mkid(src["key"], title, url),
            "source": src["name"],
            "source_type": "social",
            "title": title,
            "url": url,
            "published": _now_cn(),
            "summary": f"头条热榜第 {idx} 位 · 热度 {hot}",
            "body": f"来源：{src['name']}\n热度值：{hot}",
            "created_at": _now_iso(),
            "heat": hot,
        })
    return out


def fetch_douyin_direct(src):
    """抖音热搜榜直连（iesdouyin 公开接口，避免 60s API 限流）。"""
    url = "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/"
    raw = _fetch(url, referer="https://www.douyin.com/")
    data = json.loads(raw.decode("utf-8", errors="ignore"))
    words = data.get("word_list") or []
    out = []
    for idx, w in enumerate(words[:src.get("limit", 10)], 1):
        title = _norm(w.get("word"))
        if not title:
            continue
        hot = int(w.get("hot_value") or 0)
        link = "https://www.douyin.com/search/" + urllib.parse.quote(title, safe="")
        out.append({
            "id": _mkid(src["key"], title, link),
            "source": src["name"],
            "source_type": "social",
            "title": title,
            "url": link,
            "published": _now_cn(),
            "summary": f"抖音热搜榜第 {idx} 位 · 热度 {hot}",
            "body": f"来源：{src['name']}\n榜单位置：第 {idx} 位\n热度值：{hot}",
            "created_at": _now_iso(),
            "heat": hot,
        })
    return out


def fetch_gdelt(src):
    """GDELT 开源舆情检索（可选源；限流时自动跳过）。"""
    q = urllib.parse.quote("(theme:CLIMATE OR theme:ECONOMY OR theme:CONFLICT) sourcelang:english")
    url = ("https://api.gdeltproject.org/api/v2/doc/doc?query=" + q +
           "&mode=ArtList&maxrecords=%d&format=json&sort=DateDesc&timespan=1d" % src.get("limit", 8))
    raw = _fetch(url, timeout=25, tries=2)
    data = json.loads(raw.decode("utf-8", errors="ignore"))
    out = []
    for it in (data.get("articles") or [])[:src.get("limit", 8)]:
        title = _norm(it.get("title"))
        link = it.get("url") or ""
        if not title or not link:
            continue
        out.append({
            "id": _mkid(src["key"], title, link),
            "source": "GDELT 舆情",
            "source_type": "social",
            "title": title,
            "url": link,
            "published": _now_cn(),
            "summary": f"国际舆情 · {it.get('domain', '')}",
            "body": f"来源：{it.get('domain', '')}\n标题：{title}",
            "created_at": _now_iso(),
            "heat": 0,
        })
    return out


def fetch_social_news(limit_per_source=12, instances=None, only=None):
    """汇总社会热搜新闻源，返回 (条目列表, 错误列表)。"""
    items = []
    errors = []
    for src in SOURCES:
        if only and src["key"] not in only:
            continue
        src = dict(src)
        src["limit"] = min(src.get("limit", limit_per_source), limit_per_source)
        try:
            if src["kind"] == "api60s":
                got = fetch_api60s(src)
            elif src["kind"] == "toutiao":
                got = fetch_toutiao_direct(src)
            elif src["kind"] == "douyin":
                got = fetch_douyin_direct(src)
            elif src["kind"] == "rsshub":
                got = fetch_rsshub(src, instances)
            elif src["kind"] == "rss":
                got = fetch_rss(src)
            else:
                got = fetch_gdelt(src)
            items.extend(got)
        except Exception as e:
            errors.append(f"{src['name']}：{str(e)[:70]}")
            continue
        time.sleep(2.0 if src["kind"] == "api60s" else 0.6)  # 60s API 有频率限制，源之间稍作间隔
    return items, errors


if __name__ == "__main__":
    got, errs = fetch_social_news(limit_per_source=6)
    print("错误:", errs)
    from collections import Counter
    print(Counter(i["source"] for i in got))
    for it in got[:15]:
        print(f"- [{it['source']}] {it['title'][:40]} -> {it['url'][:70]}")
