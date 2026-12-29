#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""媒体工具独立模块：封面图缓存/缩略图、日报分享图、打印 PDF、反馈包。

设计原则：
- 纯标准库 + Pillow 可选。Pillow 缺失时相关函数返回 None 降级，不抛异常、
  不影响主程序其它功能；封面下载/缓存、PDF 命令构造、反馈包不依赖 Pillow，
  无 Pillow 也能用。
- 网络函数可注入 opener，便于离线测试；默认 opener 用 urllib，带超时与大小上限。
- 本模块不改 UI，集成方负责把缩略图转成 Tk PhotoImage、把按钮接到这些函数上。

Pillow 打包体积评估（集成方决定是否把 Pillow 打进 exe 时参考）：
- 本机实测（Linux 系统包 Pillow 10.2.0，动态库与系统共享）：PIL 目录约 2MB，
  这是偏低的下限，Windows wheel 自带编解码 DLL 会更大。
- 官方 Windows wheel（cp312 win_amd64）约 3~4MB（估算，随版本浮动）。
- PyInstaller 打包后 exe 增量通常约 3~6MB（估算，onefile 压缩后；实际以
  集成时打包前后对比为准）。若嫌大可用 --exclude-module 裁剪用不到的
  PIL 插件（如 PIL.ImageQt、PIL.ImageShow 及冷门格式插件），或干脆不打包：
  本模块无 Pillow 时自动降级（封面不显示、分享图不可用，其余功能不受影响）。
"""
import glob
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFont
    HAS_PILLOW = True
except Exception:  # ImportError 或 DLL 加载失败都降级，不让主程序崩
    Image = ImageDraw = ImageFont = None
    HAS_PILLOW = False

DEFAULT_MAX_COVER_BYTES = 3 * 1024 * 1024  # 封面图上限 3MB
_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}


def pillow_available():
    """Pillow 是否可用（集成方据此决定是否显示封面/分享图入口）。"""
    return Image is not None


# ------------------------- 封面图：缓存与下载 -------------------------

def cover_cache_path(url, cache_dir):
    """封面缓存路径：以 URL 的 sha256 前 32 位命名，扩展名取 URL 后缀。

    同一 URL 永远映射到同一路径（便于查缓存）；URL 无可识别图片后缀时用
    .img（Pillow 按文件内容识别格式，不依赖扩展名）。纯函数，不建目录。
    """
    digest = hashlib.sha256((url or "").encode("utf-8")).hexdigest()[:32]
    ext = os.path.splitext(urllib.parse.urlparse(url or "").path)[1].lower()
    if ext not in _IMAGE_EXTS:
        ext = ".img"
    return os.path.join(str(cache_dir), digest + ext)


def sniff_image_format(data):
    """按魔数识别图片格式，返回 'jpeg'/'png'/'gif'/'webp'/'bmp' 或 None。

    只看文件头，不解码；用于下载后校验，防止把 HTML 错误页/脚本当图片存。
    """
    if not data or len(data) < 4:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:2] == b"BM":
        return "bmp"
    return None


def _default_opener(url, timeout):
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (compatible; AIHotDesk/1.0)",
        "Accept": "image/*,*/*;q=0.8",
    })
    return urllib.request.urlopen(req, timeout=timeout)


def _read_limited(resp, max_bytes):
    """从 opener 返回值读至多 max_bytes+1 字节（多读 1 字节判超限）。

    opener 可返回 bytes，或带 read(n) 的文件对象/响应对象（支持上下文管理器）。
    """
    if isinstance(resp, (bytes, bytearray)):
        return bytes(resp[:max_bytes + 1])
    if hasattr(resp, "__enter__"):
        with resp as r:
            return r.read(max_bytes + 1)
    return resp.read(max_bytes + 1)


def download_cover(url, cache_dir, timeout=10, max_bytes=DEFAULT_MAX_COVER_BYTES,
                   opener=None):
    """下载封面图到缓存，成功返回本地路径，任何失败返回 None（不抛异常）。

    - 仅 http/https；已缓存且魔数合法时直接返回，不发网络请求；
    - 限大小（默认 3MB，超限丢弃）、校验图片魔数（防错误页冒充）；
    - 原子写入（临时文件 + os.replace），失败不留半截文件；
    - opener(url, timeout) 可注入，返回 bytes 或带 read(n) 的对象，供测试。
    不依赖 Pillow。
    """
    if not url or urllib.parse.urlparse(url).scheme not in ("http", "https"):
        return None
    path = cover_cache_path(url, cache_dir)
    try:
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            with open(path, "rb") as f:
                if sniff_image_format(f.read(16)):
                    return path
        os.makedirs(cache_dir, exist_ok=True)
        data = _read_limited((opener or _default_opener)(url, timeout), max_bytes)
        if not data or len(data) > max_bytes or not sniff_image_format(data):
            return None
        tmp = f"{path}.tmp{os.getpid()}"
        try:
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        return path
    except Exception:
        return None


def load_cover_thumbnail(path, width, height, as_bytes=False):
    """加载封面并裁成 width×height 缩略图（等比缩放后居中裁剪，铺满不留边）。

    返回 PIL Image（集成方用 PIL.ImageTk.PhotoImage 转换给 Tk），
    as_bytes=True 时返回 PNG 字节。无 Pillow、文件不存在或解码失败返回 None。
    透明图会合成到白底上转 RGB，避免 Tk 显示异常。
    """
    if Image is None or not path or width <= 0 or height <= 0:
        return None
    try:
        with Image.open(path) as im:
            im.load()
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")
            scale = max(width / im.width, height / im.height)
            resized = im.resize(
                (max(width, round(im.width * scale)),
                 max(height, round(im.height * scale))),
                Image.LANCZOS)
            left = (resized.width - width) // 2
            top = (resized.height - height) // 2
            thumb = resized.crop((left, top, left + width, top + height))
        if as_bytes:
            buf = io.BytesIO()
            thumb.save(buf, format="PNG")
            return buf.getvalue()
        return thumb
    except Exception:
        return None


# ------------------------- 日报分享图 -------------------------

def _font_candidates(bold=False):
    """中文默认字体候选路径（按优先级）：Windows 微软雅黑 → macOS → Linux Noto。"""
    paths = []
    if sys.platform.startswith("win"):
        fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        names = (["msyhbd.ttc", "msyh.ttc", "simhei.ttf"] if bold
                 else ["msyh.ttc", "msyhbd.ttc", "simhei.ttf", "simsun.ttc"])
        paths += [os.path.join(fonts, n) for n in names]
    elif sys.platform == "darwin":
        paths += ["/System/Library/Fonts/PingFang.ttc",
                  "/System/Library/Fonts/STHeiti Medium.ttc",
                  "/System/Library/Fonts/Hiragino Sans GB.ttc"]
    else:
        weight = "Bold" if bold else "Regular"
        paths += [
            f"/usr/share/fonts/opentype/noto/NotoSansCJK-{weight}.ttc",
            f"/usr/share/fonts/truetype/noto/NotoSansCJK-{weight}.ttc",
            f"/usr/share/fonts/opentype/noto/NotoSerifCJK-{weight}.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
            "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        ]
        for pat in (f"/usr/share/fonts/**/NotoSansCJK*{weight}*",
                    "/usr/share/fonts/**/NotoSansCJK*",
                    "/usr/share/fonts/**/wqy-*.ttc"):
            paths += sorted(glob.glob(pat, recursive=True))
        # DejaVu 无中文，仅作最后回退（中文会显示为方框，但图能生成）
        paths.append("/usr/share/fonts/truetype/dejavu/DejaVuSans%s.ttf"
                     % ("-Bold" if bold else ""))
    return paths


def find_cjk_font(bold=False):
    """探测可用的中文字体路径，找不到返回 None。"""
    for p in _font_candidates(bold):
        if os.path.isfile(p):
            return p
    return None


def _load_font(size, bold=False, font_path=None):
    for p in ([font_path] if font_path else []) + _font_candidates(bold):
        if p and os.path.isfile(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _wrap_text(draw, text, font, max_width, max_lines=None):
    """按像素宽度逐字折行（兼顾中英文混排），超 max_lines 截断加省略号。"""
    lines, cur = [], ""
    for ch in str(text or ""):
        if ch == "\n":
            lines.append(cur); cur = ""; continue
        if cur and draw.textlength(cur + ch, font=font) > max_width:
            lines.append(cur); cur = ch
        else:
            cur += ch
    if cur:
        lines.append(cur)
    if max_lines and len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and draw.textlength(last + "…", font=font) > max_width:
            last = last[:-1]
        lines[-1] = last + "…"
    return lines or [""]


def _item_fields(item):
    """条目容错解析：dict{title,score,source} / (title,score[,source]) / 纯字符串。"""
    if isinstance(item, dict):
        return (str(item.get("title") or ""), item.get("score"),
                str(item.get("source") or ""))
    if isinstance(item, (list, tuple)):
        title = str(item[0]) if item else ""
        score = item[1] if len(item) > 1 else None
        source = str(item[2]) if len(item) > 2 else ""
        return title, score, source
    return str(item or ""), None, ""


def make_share_image(title, date_str, items, out_path, width=1080,
                     footer="由 AI 热点助手生成 · 数据来自公开来源",
                     font_path=None, max_items=10):
    """生成竖版日报分享图 PNG（标题/日期/Top 条目/评分/页脚），返回 out_path。

    items: [{title, score, source}, ...]（也容忍元组/字符串），最多取 max_items 条。
    宽度默认 1080，高度按内容计算且不小于宽的 1.25 倍（竖版，适合手机分享）。
    无 Pillow 时降级返回 None（集成方应提示用户改用 HTML 报告分享）；
    找不到中文字体时回退 DejaVu/默认字体，图能生成但中文可能显示为方框。
    """
    if Image is None or ImageDraw is None or ImageFont is None:
        return None
    try:
        rows = [_item_fields(it) for it in (items or [])[:max_items]]
        margin = 72
        content_w = width - margin * 2
        bg, card = (16, 20, 28), (26, 33, 45)
        fg, muted, accent = (240, 244, 248), (150, 163, 178), (0, 212, 255)

        # 先在临时画布上量高，再建正式画布
        probe = ImageDraw.Draw(Image.new("RGB", (width, 10)))
        f_title = _load_font(62, bold=True, font_path=font_path)
        f_date = _load_font(34, font_path=font_path)
        f_item = _load_font(40, font_path=font_path)
        f_meta = _load_font(30, font_path=font_path)
        f_rank = _load_font(40, bold=True, font_path=font_path)
        f_footer = _load_font(28, font_path=font_path)

        title_lines = _wrap_text(probe, title, f_title, content_w, max_lines=2)
        header_h = 64 + len(title_lines) * 78 + 56 + 40  # kicker+标题+日期+分隔
        rank_w = 88
        laid_out = []
        for t, score, source in rows:
            lines = _wrap_text(probe, t, f_item, content_w - rank_w - 130,
                               max_lines=2)
            # 上内边距 20 + 标题行 + 来源行 48（或下内边距 20）
            row_h = max(110, 20 + len(lines) * 54 + (48 if source else 20))
            laid_out.append((lines, score, source, row_h))
        body_h = sum(r[3] + 20 for r in laid_out) or 120
        footer_h = 110
        height = max(int(width * 1.25), margin + header_h + body_h + footer_h)

        img = Image.new("RGB", (width, height), bg)
        draw = ImageDraw.Draw(img)
        y = margin
        draw.text((margin, y), "AI HOT DESK · 日报", font=f_meta, fill=accent)
        y += 56
        for line in title_lines:
            draw.text((margin, y), line, font=f_title, fill=fg)
            y += 78
        draw.text((margin, y + 4), str(date_str or ""), font=f_date, fill=muted)
        y += 64
        draw.line([(margin, y), (width - margin, y)], fill=accent, width=3)
        y += 36

        if not laid_out:
            draw.text((margin, y), "今日暂无条目", font=f_item, fill=muted)
        for idx, (lines, score, source, row_h) in enumerate(laid_out, 1):
            draw.rounded_rectangle(
                [margin, y, width - margin, y + row_h], radius=18, fill=card)
            draw.text((margin + 24, y + 22), f"{idx:02d}",
                      font=f_rank, fill=accent)
            ty = y + 20
            for line in lines:
                draw.text((margin + rank_w, ty), line, font=f_item, fill=fg)
                ty += 54
            if source:
                draw.text((margin + rank_w, ty), source,
                          font=f_meta, fill=muted)
            if score is not None:
                try:
                    label = f"{float(score):.1f}"
                except (TypeError, ValueError):
                    label = str(score)
                tw = draw.textlength(label, font=f_rank)
                draw.text((width - margin - 24 - tw, y + 22), label,
                          font=f_rank, fill=accent)
            y += row_h + 20

        draw.text((margin, height - margin - 8), str(footer or ""),
                  font=f_footer, fill=muted)
        parent = os.path.dirname(os.path.abspath(str(out_path)))
        os.makedirs(parent, exist_ok=True)
        img.save(str(out_path), format="PNG")
        return str(out_path)
    except Exception:
        return None


# ------------------------- 打印 PDF（浏览器 headless） -------------------------

_BROWSER_NAMES = ("msedge", "microsoft-edge", "chrome", "google-chrome",
                  "google-chrome-stable", "chromium", "chromium-browser")
_PDF_FALLBACK = ("未找到 Edge/Chrome/Chromium，无法自动转 PDF。"
                 "可改用系统浏览器打开 HTML 报告，按 Ctrl+P（macOS 为 Cmd+P）"
                 "选择「另存为 PDF」；report_html 的打印样式已适配分页。")


def find_browser_for_pdf(which=None):
    """探测可用于 --print-to-pdf 的浏览器可执行文件路径，找不到返回 None。

    先 which 常见命令名，再查 Windows/macOS 常见安装路径。
    which 可注入（测试用），签名同 shutil.which。
    """
    which = which or shutil.which
    for name in _BROWSER_NAMES:
        found = which(name)
        if found:
            return found
    candidates = []
    if sys.platform.startswith("win"):
        for root in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                     os.environ.get("LocalAppData", "")):
            if root:
                candidates += [
                    os.path.join(root, "Microsoft", "Edge", "Application", "msedge.exe"),
                    os.path.join(root, "Google", "Chrome", "Application", "chrome.exe"),
                ]
    elif sys.platform == "darwin":
        candidates += ["/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                       "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                       "/Applications/Chromium.app/Contents/MacOS/Chromium"]
    for p in candidates:
        if os.path.isfile(p):
            return p
    return None


def build_pdf_command(browser, html_path, pdf_path):
    """构造 Edge/Chrome headless --print-to-pdf 命令列表（不执行）。

    HTML 用 file:// URI 传入（兼容中文/空格路径）；--no-pdf-header-footer
    去掉浏览器默认页眉页脚（日期/URL），报告自带标题。
    """
    html_uri = Path(os.path.abspath(str(html_path))).as_uri()
    return [str(browser), "--headless", "--disable-gpu",
            "--no-pdf-header-footer",
            f"--print-to-pdf={os.path.abspath(str(pdf_path))}",
            html_uri]


def html_to_pdf_via_browser(html_path, pdf_path, browser=None, run=False,
                            timeout=60, which=None):
    """HTML 转 PDF：默认只探测+构造命令不执行，供集成方决定何时调用。

    返回 dict：{ok, browser, command, pdf_path, error, fallback}
    - run=False：ok 表示已找到浏览器且命令可执行，command 为命令列表；
    - run=True：真执行（subprocess，带超时），ok 以 PDF 文件实际生成为准；
    - 找不到浏览器：ok=False、command=None、fallback 为手动打印说明。
    输入应是 report_html 生成的自包含 HTML（离线可打印）。
    """
    browser = browser or find_browser_for_pdf(which=which)
    if not browser:
        return {"ok": False, "browser": None, "command": None,
                "pdf_path": str(pdf_path), "error": "browser_not_found",
                "fallback": _PDF_FALLBACK}
    command = build_pdf_command(browser, html_path, pdf_path)
    result = {"ok": True, "browser": browser, "command": command,
              "pdf_path": str(pdf_path), "error": None, "fallback": _PDF_FALLBACK}
    if not run:
        return result
    try:
        parent = os.path.dirname(os.path.abspath(str(pdf_path)))
        os.makedirs(parent, exist_ok=True)
        proc = subprocess.run(command, timeout=timeout,
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        if os.path.isfile(pdf_path) and os.path.getsize(pdf_path) > 0:
            return result
        result["ok"] = False
        result["error"] = (f"浏览器退出码 {proc.returncode} 且未生成 PDF："
                           + proc.stderr.decode("utf-8", "ignore")[-500:])
    except Exception as exc:
        result["ok"] = False
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result


# ------------------------- 崩溃日志反馈包 -------------------------

_SENSITIVE_KEY_RE = re.compile(
    r"(api[_-]?key|access[_-]?key|secret|token|cookie|password|passwd|"
    r"credential|authorization|private[_-]?key|[_-]key$|^key$|[_-]auth$|^auth$)",
    re.IGNORECASE)
_SECRET_VALUE_RES = (
    (re.compile(r"(?i)\bBearer\s+\S+"), "Bearer ***REDACTED***"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b"), "***REDACTED***"),
)
REDACTED = "***REDACTED***"


def redact_config(obj):
    """递归脱敏配置：敏感字段名（key/token/cookie/secret/password 等）的值打码。

    返回深拷贝，不改原对象；空值/None 保留（便于判断"未配置"）；
    任意字符串里的 Bearer 令牌、sk- 开头密钥也一并打码（防误填进普通字段）。
    """
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if _SENSITIVE_KEY_RE.search(str(k)) and v not in (None, "", [], {}):
                out[k] = REDACTED
            else:
                out[k] = redact_config(v)
        return out
    if isinstance(obj, (list, tuple)):
        return [redact_config(v) for v in obj]
    if isinstance(obj, str):
        for pat, repl in _SECRET_VALUE_RES:
            obj = pat.sub(repl, obj)
        return obj
    return obj


def system_info_text(version=""):
    """反馈包里的系统信息文本（不含用户名/主目录等个人路径）。"""
    pillow = "未安装"
    if Image is not None:
        pillow = getattr(Image, "__version__", "已安装")
    lines = [
        "AI 热点助手 反馈包系统信息",
        f"应用版本: {version or '未知'}",
        f"生成时间: {time.strftime('%Y-%m-%d %H:%M:%S %z')}",
        f"操作系统: {platform.platform()}",
        f"Python: {platform.python_version()} ({os.path.basename(sys.executable)})",
        f"Pillow: {pillow}",
        f"浏览器(PDF): {find_browser_for_pdf() or '未找到'}",
    ]
    return "\n".join(lines) + "\n"


def export_feedback_bundle(out_zip, log_paths=(), config_dict=None, version="",
                           max_log_bytes=2 * 1024 * 1024):
    """打包反馈包 zip：系统信息 + 脱敏配置 + 日志（每份只取尾部 max_log_bytes）。

    zip 内含 system_info.txt / config_redacted.json / logs/<日志> / README.txt。
    缺失的日志会在 system_info.txt 里注明，不中断打包。
    成功返回 out_zip 路径；写文件失败抛 OSError（用户主动操作，错误应可见，
    集成方捕获后提示即可）。config_dict 原对象不被修改。
    """
    missing = []
    parent = os.path.dirname(os.path.abspath(str(out_zip)))
    os.makedirs(parent, exist_ok=True)
    with zipfile.ZipFile(str(out_zip), "w", zipfile.ZIP_DEFLATED) as zf:
        for idx, log_path in enumerate(log_paths or [], 1):
            name = os.path.basename(str(log_path)) or f"log{idx}.txt"
            arcname = f"logs/{idx:02d}-{name}"
            try:
                size = os.path.getsize(log_path)
                with open(log_path, "rb") as f:
                    if size > max_log_bytes:
                        f.seek(size - max_log_bytes)
                        data = (f"...[日志过长，仅保留尾部 {max_log_bytes} 字节]...\n"
                                .encode("utf-8") + f.read())
                    else:
                        data = f.read()
                zf.writestr(arcname, data)
            except OSError:
                missing.append(str(log_path))
        info = system_info_text(version)
        if missing:
            info += "未找到的日志文件:\n" + "".join(f"- {p}\n" for p in missing)
        zf.writestr("system_info.txt", info)
        zf.writestr("config_redacted.json", json.dumps(
            redact_config(config_dict or {}), ensure_ascii=False, indent=2))
        zf.writestr("README.txt",
                    "这是 AI 热点助手的反馈包，含系统信息、脱敏后的配置与日志尾部。\n"
                    "配置中的密钥/令牌已打码；发送前请仍快速检查一遍日志内容，"
                    "确认不含你不想分享的信息。\n")
    return str(out_zip)
