#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""视频热点采集（B 站热门 / 分区榜、抖音热搜话题、头条热榜）。

背景：社区 Issue #2 建议「通过图片、视频方式获取热点信息」。参考开源项目
margbug01/MyDouyin 的做法——它用纯 HTTP 直连抖音 Web 接口（/aweme/v1/web/hot/search/list/、
/aweme/v1/web/search/item/），并用 a_bogus + SM3 做签名。

本模块的取舍：
- 抖音 Web 接口需要 a_bogus 签名，纯 Python 复刻成本高且易随平台风控失效；
  因此抖音侧取「热搜榜」（iesdouyin 公开接口），产出热点话题 + 直达抖音搜索页的链接。
- B 站热门与分区排行榜是公开接口，能拿到真实视频条目（标题、简介、封面、时长、播放量）。
- 头条热榜补充图文类热点新闻链接。

三条链路都不需要登录、不需要 Cookie，且国内域名直连（不走本机代理）。
"""
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
CST = timezone(timedelta(hours=8))

BILI_POPULAR = "https://api.bilibili.com/x/web-interface/popular?ps=%d&pn=1"
BILI_RANK = "https://api.bilibili.com/x/web-interface/ranking/v2?rid=%d&type=all"
DOUYIN_HOT = "https://www.iesdouyin.com/web/api/v2/hotsearch/billboard/word/"
TOUTIAO_HOT = "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"

# B 站分区 rid：188 科技、36 知识、160 生活、181 影视
BILI_RANKS = ((188, "科技"), (36, "知识"), (160, "生活"))


def _opener():
    """国内站点直连，避开本机代理抖动。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _get_json(url, referer="", timeout=20, tries=3):
    """带重试的 JSON 抓取：国内接口偶发返回空体或限流，重试可显著提升成功率。"""
    last = None
    for attempt in range(tries):
        headers = {"User-Agent": UA, "Accept": "application/json, text/plain, */*",
                   "Accept-Language": "zh-CN,zh;q=0.9"}
        if referer:
            headers["Referer"] = referer
        req = urllib.request.Request(url, headers=headers)
        try:
            with _opener().open(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            last = None
            return data
        except Exception as e:
            last = e
            time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(str(last)[:120])


def fmt_heat(n):
    """把播放量/热度值格式化成「143.4万」这类可读文本。"""
    try:
        n = int(n or 0)
    except Exception:
        return "-"
    if n >= 100000000:
        return f"{n / 100000000:.1f}亿"
    if n >= 10000:
        return f"{n / 10000:.1f}万"
    return str(n)


def _now_iso():
    return datetime.now(CST).isoformat(timespec="seconds")


def _published(ts):
    try:
        return datetime.fromtimestamp(int(ts), CST).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return datetime.now(CST).strftime("%Y-%m-%d %H:%M")


def fetch_bilibili(limit=20, with_ranks=True):
    """B 站热门 + 分区排行榜：真实视频条目（含播放链接与封面）。

    排序策略：科技/知识/生活分区在前（更贴近热点资讯），综合热门在后作为补充。
    """
    out = []
    seen = set()

    def take(items, tag):
        for it in items[:limit]:
            bvid = str(it.get("bvid") or "")
            if not bvid or bvid in seen:
                continue
            seen.add(bvid)
            stat = it.get("stat") or {}
            owner = it.get("owner") or {}
            desc = (it.get("desc") or "").strip()
            title = (it.get("title") or "").strip()
            if not title:
                continue
            view = int(stat.get("view") or stat.get("vv") or 0)
            duration = int(it.get("duration") or 0)
            cover = it.get("pic") or ""
            meta = [f"UP主：{owner.get('name') or '未知'}",
                    f"播放：{fmt_heat(view)}",
                    f"时长：{duration // 60}分{duration % 60}秒" if duration else "",
                    f"分区：{it.get('tname') or ''}"]
            meta = [m for m in meta if m]
            body = (desc + ("\n" if desc and meta else "") + " ｜ ".join(meta)).strip()
            out.append({
                "id": "video:bili:" + bvid,
                "source": f"B站热门·{tag}",
                "source_type": "video",
                "title": title,
                "url": f"https://www.bilibili.com/video/{bvid}",
                "published": _published(it.get("pubdate")),
                "summary": desc[:300] or title,
                "body": body,
                "created_at": _now_iso(),
                "tier": "T2",
                "cover": cover,
                "author": owner.get("name") or "",
                "duration_sec": duration,
                "heat": view,
            })

    if with_ranks:
        for rid, tag in BILI_RANKS:
            try:
                data = _get_json(BILI_RANK % rid, referer="https://www.bilibili.com/")
                take((data.get("data") or {}).get("list") or [], tag)
            except Exception:
                continue
    try:
        data = _get_json(BILI_POPULAR % max(1, min(50, limit)), referer="https://www.bilibili.com/")
        take((data.get("data") or {}).get("list") or [], "综合热门")
    except Exception as e:
        raise RuntimeError(f"B站热门榜获取失败：{str(e)[:80]}")
    return out


def fetch_douyin_hot(limit=20):
    """抖音热搜榜：热点话题 + 直达抖音搜索页的链接（热度值来自官方热搜榜）。"""
    data = _get_json(DOUYIN_HOT, referer="https://www.douyin.com/")
    words = data.get("word_list") or []
    if not words:
        # 偶发空体：换时间戳参数再试一次
        data = _get_json(DOUYIN_HOT + ("&_=%d" % int(time.time() * 1000)),
                         referer="https://www.douyin.com/")
        words = data.get("word_list") or []
    out = []
    for idx, w in enumerate(words[:limit], 1):
        word = (w.get("word") or "").strip()
        if not word:
            continue
        hot = int(w.get("hot_value") or 0)
        label = w.get("label")
        tag = "热" if label in (1, "1") else ("新" if label in (3, "3") else "荐")
        out.append({
            "id": "video:douyin:" + urllib.parse.quote(word, safe=""),
            "source": "抖音热搜",
            "source_type": "video_topic",
            "title": word,
            "url": "https://www.douyin.com/search/" + urllib.parse.quote(word, safe=""),
            "published": datetime.now(CST).strftime("%Y-%m-%d %H:%M"),
            "summary": f"抖音热搜榜第 {idx} 位（{tag}）· 热度值 {fmt_heat(hot)}",
            "body": f"抖音热搜话题：{word}\n榜单位置：第 {idx} 位（{tag}）\n热度值：{hot}\n"
                    f"视频入口：抖音站内搜索该话题的结果页",
            "created_at": _now_iso(),
            "tier": "T2",
            "cover": "",
            "author": "",
            "duration_sec": 0,
            "heat": hot,
        })
    return out


def fetch_toutiao_hot(limit=15):
    """头条热榜：图文类热点新闻链接，作为视频话题的补充。"""
    data = _get_json(TOUTIAO_HOT, referer="https://www.toutiao.com/")
    rows = data.get("data") or []
    if not rows:
        data = _get_json(TOUTIAO_HOT + ("&_=%d" % int(time.time() * 1000)),
                         referer="https://www.toutiao.com/")
        rows = data.get("data") or []
    out = []
    for idx, it in enumerate(rows[:limit], 1):
        title = (it.get("Title") or "").strip()
        cid = str(it.get("ClusterIdStr") or "")
        # 接口返回的 Url 带有很长的埋点查询串，这里统一收敛成干净的话题页地址
        url = f"https://www.toutiao.com/trending/{cid}/" if cid else (it.get("Url") or "").strip()
        if not title or not url:
            continue
        hot = int(it.get("HotValue") or 0)
        cover = it.get("Image") or ""
        if isinstance(cover, dict):
            cover = cover.get("url") or cover.get("uri") or ""
        out.append({
            "id": "hotnews:tt:" + (cid or str(idx)),
            "source": "头条热榜",
            "source_type": "hot_news",
            "title": title,
            "url": url,
            "published": datetime.now(CST).strftime("%Y-%m-%d %H:%M"),
            "summary": f"全网热榜第 {idx} 位 · 热度 {fmt_heat(hot)}",
            "body": f"头条热榜热点：{title}\n热度值：{hot}\n话题标签：{it.get('InterestCategory') or '综合'}",
            "created_at": _now_iso(),
            "tier": "T2",
            "cover": cover if isinstance(cover, str) else "",
            "author": "",
            "duration_sec": 0,
            "heat": hot,
        })
    return out


def fetch_hot_videos(limit=20, use_douyin=True, use_toutiao=True, use_bilibili=True):
    """汇总各平台热点，返回统一结构的条目列表（供 desk_core 入库）。"""
    items = []
    errors = []
    if use_bilibili:
        try:
            items += fetch_bilibili(limit=limit)
        except Exception as e:
            errors.append(str(e))
    if use_douyin:
        try:
            items += fetch_douyin_hot(limit=limit)
        except Exception as e:
            errors.append("抖音热搜：" + str(e)[:60])
    if use_toutiao:
        try:
            items += fetch_toutiao_hot(limit=min(limit, 15))
        except Exception as e:
            errors.append("头条热榜：" + str(e)[:60])
    # 注意：不要在这里按总数截断，否则会把后面的平台条目整段裁掉（每个平台内部已各自限量）
    return items, errors


def score_by_rank(items):
    """按榜单位次折算热度分（0-10），供列表排序使用，不代表 AI 评分。"""
    if not items:
        return {}
    total = len(items)
    out = {}
    for i, it in enumerate(items):
        out[it["id"]] = round(4 + 6 * (1 - i / max(1, total - 1)), 1)
    return out


if __name__ == "__main__":
    import sys
    got, errs = fetch_hot_videos(limit=8)
    print("errors:", errs)
    for it in got[:15]:
        print(f"{it['source_type']:11s} {it['heat']:>10} {it['title'][:36]} -> {it['url']}")
