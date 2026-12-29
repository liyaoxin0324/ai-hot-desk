#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 热点助手 — 节日卡片主视觉目录（v1.6.2 破框主体版）。

图片全部来自 Wikimedia Commons 的自由授权作品（Public domain / CC0 /
CC BY / CC BY-SA），每张记录作者、许可与来源页，弹窗内小字署名。
首次展示时下载缩略图缓存到本地数据目录，之后离线可用；下载失败或
无 Pillow 时 UI 降级为主题色渐变卡，不阻塞弹窗。
"""
import os
import urllib.request

# name -> 卡片元数据。effect: fireworks/snow/petals/lanterns/stars/leaves/sparkle
FESTIVAL_CARDS = {
    "元旦": dict(slug="new-year", effect="fireworks", colors=("#1D4ED8", "#F59E0B"),
                 image="https://thumb.wikimedia.org/wikipedia/commons/thumb/7/70/Bratislava_New_Year_Fireworks.jpg/960px-Bratislava_New_Year_Fireworks.jpg",
                 page="https://commons.wikimedia.org/wiki/File:Bratislava_New_Year_Fireworks.jpg",
                 author="Ondrejk", license="Public domain", license_url=""),
    "春节": dict(slug="spring-festival", effect="lanterns", colors=("#B91C1C", "#F59E0B"),
                 image="https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b2/2015_Taiwan_Lantern_Festival_12.jpg/960px-2015_Taiwan_Lantern_Festival_12.jpg",
                 page="https://commons.wikimedia.org/wiki/File:2015_Taiwan_Lantern_Festival_12.jpg",
                 author="曾成訓", license="CC BY 2.0",
                 license_url="https://creativecommons.org/licenses/by/2.0"),
    "除夕": dict(slug="spring-festival", effect="fireworks", colors=("#B91C1C", "#F59E0B"),
                 image="https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b2/2015_Taiwan_Lantern_Festival_12.jpg/960px-2015_Taiwan_Lantern_Festival_12.jpg",
                 page="https://commons.wikimedia.org/wiki/File:2015_Taiwan_Lantern_Festival_12.jpg",
                 author="曾成訓", license="CC BY 2.0",
                 license_url="https://creativecommons.org/licenses/by/2.0"),
    "元宵节": dict(slug="lantern-festival", effect="lanterns", colors=("#7C2D12", "#FBBF24"),
                   image="https://thumb.wikimedia.org/wikipedia/commons/thumb/5/54/202502_Night_view_of_2025_Taiwan_Lantern_Festival.jpg/960px-202502_Night_view_of_2025_Taiwan_Lantern_Festival.jpg",
                   page="https://commons.wikimedia.org/wiki/File:202502_Night_view_of_2025_Taiwan_Lantern_Festival.jpg",
                   author="Junyu-K", license="CC BY-SA 4.0",
                   license_url="https://creativecommons.org/licenses/by-sa/4.0"),
    "清明节": dict(slug="qingming", effect="petals", colors=("#166534", "#A7F3D0"),
                   image="https://thumb.wikimedia.org/wikipedia/commons/thumb/6/6f/Alexandra_Park_%2C_spring_blossom_-_geograph.org.uk_-_8297632.jpg/960px-Alexandra_Park_%2C_spring_blossom_-_geograph.org.uk_-_8297632.jpg",
                   page="https://commons.wikimedia.org/wiki/File:Alexandra_Park_,_spring_blossom_-_geograph.org.uk_-_8297632.jpg",
                   author="Jim Osley / Geograph", license="CC BY-SA 2.0",
                   license_url="https://creativecommons.org/licenses/by-sa/2.0"),
    "劳动节": dict(slug="labour-day", effect="petals", colors=("#BE123C", "#FDE68A"),
                   image="https://thumb.wikimedia.org/wikipedia/commons/thumb/b/b8/Spring_Tulips_%28153795123%29.jpeg/960px-Spring_Tulips_%28153795123%29.jpeg",
                   page="https://commons.wikimedia.org/wiki/File:Spring_Tulips_(153795123).jpeg",
                   author="Marta Borowiecka", license="CC0",
                   license_url="https://creativecommons.org/publicdomain/zero/1.0/"),
    "端午节": dict(slug="dragon-boat", effect="leaves", colors=("#065F46", "#FACC15"),
                   image="https://thumb.wikimedia.org/wikipedia/commons/thumb/b/ba/Eastern_District_Dragon_Boat_Race_-_2008-06-01_09h52m48s_SN201360.jpg/960px-Eastern_District_Dragon_Boat_Race_-_2008-06-01_09h52m48s_SN201360.jpg",
                   page="https://commons.wikimedia.org/wiki/File:Eastern_District_Dragon_Boat_Race_-_2008-06-01_09h52m48s_SN201360.jpg",
                   author="Stewart~惡龍", license="CC BY 3.0",
                   license_url="https://creativecommons.org/licenses/by/3.0"),
    "七夕": dict(slug="qixi", effect="stars", colors=("#312E81", "#F9A8D4"),
                 image="https://thumb.wikimedia.org/wikipedia/commons/thumb/a/ac/Niulang_and_Zhinv_%28Long_Corridor%29.JPG/960px-Niulang_and_Zhinv_%28Long_Corridor%29.JPG",
                 page="https://commons.wikimedia.org/wiki/File:Niulang_and_Zhinv_(Long_Corridor).JPG",
                 author="shizhao 拍摄，画者不明", license="Public domain", license_url=""),
    "中秋节": dict(slug="mid-autumn", effect="stars", colors=("#1E3A8A", "#FDE68A"),
                   image="https://thumb.wikimedia.org/wikipedia/commons/thumb/d/dd/Full_Moon_Luc_Viatour.jpg/960px-Full_Moon_Luc_Viatour.jpg",
                   page="https://commons.wikimedia.org/wiki/File:Full_Moon_Luc_Viatour.jpg",
                   author="Luc Viatour", license="CC BY-SA 3.0",
                   license_url="https://creativecommons.org/licenses/by-sa/3.0"),
    "国庆节": dict(slug="national-day", effect="fireworks", colors=("#991B1B", "#FACC15"),
                   image="https://thumb.wikimedia.org/wikipedia/commons/thumb/0/01/Red_fireworks_in_night_sky%2C_Rostov-on-Don%2C_Russia.jpg/960px-Red_fireworks_in_night_sky%2C_Rostov-on-Don%2C_Russia.jpg",
                   page="https://commons.wikimedia.org/wiki/File:Red_fireworks_in_night_sky,_Rostov-on-Don,_Russia.jpg",
                   author="Vyacheslav Argenberg", license="CC BY 4.0",
                   license_url="https://creativecommons.org/licenses/by/4.0"),
    "圣诞节": dict(slug="christmas", effect="snow", colors=("#14532D", "#FCA5A5"),
                   image="https://thumb.wikimedia.org/wikipedia/commons/thumb/f/ff/Looking_up_at_a_large_Christmas_tree.jpg/960px-Looking_up_at_a_large_Christmas_tree.jpg",
                   page="https://commons.wikimedia.org/wiki/File:Looking_up_at_a_large_Christmas_tree.jpg",
                   author="aismallard", license="CC BY-SA 3.0",
                   license_url="https://creativecommons.org/licenses/by-sa/3.0"),
    "平安夜": dict(slug="christmas", effect="snow", colors=("#14532D", "#FCA5A5"),
                   image="https://thumb.wikimedia.org/wikipedia/commons/thumb/f/ff/Looking_up_at_a_large_Christmas_tree.jpg/960px-Looking_up_at_a_large_Christmas_tree.jpg",
                   page="https://commons.wikimedia.org/wiki/File:Looking_up_at_a_large_Christmas_tree.jpg",
                   author="aismallard", license="CC BY-SA 3.0",
                   license_url="https://creativecommons.org/licenses/by-sa/3.0"),
    "春分": dict(slug="spring-equinox", effect="dew", colors=("#2E7D32", "#A7F3D0"),
                 image="https://thumb.wikimedia.org/wikipedia/commons/thumb/0/0c/Dew_drops_on_blade_of_grass_in_the_morning.jpg/960px-Dew_drops_on_blade_of_grass_in_the_morning.jpg",
                 page="https://commons.wikimedia.org/wiki/File:Dew_drops_on_blade_of_grass_in_the_morning.jpg",
                 author="Massimo brizzi", license="CC BY-SA 4.0",
                 license_url="https://creativecommons.org/licenses/by-sa/4.0"),
}


# v1.6.2 破框主体：subject 为主体字形（降级/卫星圆用），focus 为图片主体
# 焦点（相对坐标），圆形羽化裁切以焦点为中心放大，主体突出画面。
_SUBJECTS = {
    "new-year": ("🎆", (0.5, 0.45)), "spring-festival": ("🏮", (0.5, 0.45)),
    "lantern-festival": ("🏮", (0.5, 0.5)), "qingming": ("🌸", (0.5, 0.45)),
    "labour-day": ("🌷", (0.5, 0.5)), "dragon-boat": ("🐉", (0.5, 0.5)),
    "qixi": ("🌌", (0.5, 0.5)), "mid-autumn": ("🌕", (0.5, 0.45)),
    "national-day": ("🎆", (0.5, 0.4)), "christmas": ("🎄", (0.5, 0.45)),
    "spring-equinox": ("💧", (0.5, 0.5)), "festival": ("🎉", (0.5, 0.5)),
}

PREVIEW_FESTIVALS = ["元旦", "春节", "元宵节", "清明节", "劳动节",
                     "端午节", "七夕", "中秋节", "国庆节", "圣诞节", "春分"]

_DEFAULT = dict(slug="festival", effect="sparkle", colors=("#2563EB", "#F59E0B"),
                image="", page="", author="", license="", license_url="")

_MAX_BYTES = 4 * 1024 * 1024
_MAGIC = (b"\xff\xd8\xff", b"\x89PNG", b"GIF8", b"RIFF")


def card_for(name):
    """按节日名取卡片元数据（容忍带/不带“节”、组合名如国庆节、中秋节）。"""
    name = str(name or "").strip()
    def _with_subject(meta, nm):
        glyph, focus = _SUBJECTS.get(meta["slug"], _SUBJECTS["festival"])
        return dict(meta, name=nm, subject=glyph, focus=focus)
    if name in FESTIVAL_CARDS:
        return _with_subject(FESTIVAL_CARDS[name], name)
    for key, meta in FESTIVAL_CARDS.items():
        if key in name or name.rstrip("节") == key.rstrip("节"):
            return _with_subject(meta, key)
    return _with_subject(_DEFAULT, name or "节日")


def attribution(meta):
    if not meta.get("image"):
        return ""
    return "图片：%s · %s · Wikimedia Commons" % (meta.get("author", ""), meta.get("license", ""))


def cache_path(meta, cache_dir):
    return os.path.join(cache_dir, "%s.jpg" % meta["slug"])


def ensure_image(name, cache_dir, timeout=12, opener=None):
    """返回本地缓存图片路径；无图/下载失败返回 None（UI 降级渐变卡）。"""
    meta = card_for(name)
    if not meta.get("image"):
        return None
    path = cache_path(meta, cache_dir)
    if os.path.isfile(path) and os.path.getsize(path) > 1024:
        return path
    try:
        os.makedirs(cache_dir, exist_ok=True)
        req = urllib.request.Request(meta["image"],
                                     headers={"User-Agent": "ai-hot-desk festival-card"})
        open_fn = opener or urllib.request.urlopen
        with open_fn(req, timeout=timeout) as resp:
            data = resp.read(_MAX_BYTES + 1)
        if len(data) > _MAX_BYTES or not any(data.startswith(m) for m in _MAGIC):
            return None
        tmp = path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
        return path
    except Exception:
        return None
