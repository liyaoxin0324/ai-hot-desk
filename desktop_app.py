#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 热点助手 — Windows 原生桌面版（tkinter，非网页，仅标准库）"""
import os
import re
import sqlite3
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import ttk, messagebox

import desk_core as core
import platform_utils
import qrcodegen
import tray as tray_mod
import video_core
try:
    import search_trends
    import llm_cost
    import sources_health
except Exception:
    search_trends = llm_cost = sources_health = None
try:  # v1.6.0 待办/日历/节日 + 封面/分享图/反馈包（可选，缺失降级）
    import planner_core
    import media_tools
    import festival_cards
except Exception:
    planner_core = media_tools = festival_cards = None
from weread_qr import WereadQRLogin

APP_VERSION = "1.6.5"
PAGE_SIZES = (10, 20, 50)  # v1.6.5 每页条数档位，默认 10
HOVER_TIP_DELAY_MS = 800   # v1.6.5 悬停摘要防抖延迟（停稳才出，不跟手乱闪）
STATE_CN = {"idle": "空闲", "running": "运行中", "done": "已完成", "error": "出错"}
THEMES = {
    "light": dict(BG="#EEF2F7", CARD="#FFFFFF", BORDER="#DCE4EF", LINE="#E6EDF5",
                  FG="#0F172A", MUTED="#64748B", ACCENT="#2563EB", ACCENT_HOVER="#1D4ED8",
                  SOFT_BLUE="#E3EDFD", SOFT_GREY="#EEF3F9", INK="#0F172A",
                  GREEN="#16A34A", RED="#DC2626", ROW_ALT="#F5F8FC", SEL="#DCE9FD",
                  HEAD_BG="#F1F5FA", INPUT="#FFFFFF", TIP_BG="#FFFBEB", TIP_FG="#92400E"),
    "dark": dict(BG="#0B1220", CARD="#141E30", BORDER="#263650", LINE="#1E2C44",
                 FG="#E6EDF7", MUTED="#94A7C0", ACCENT="#5B9BFF", ACCENT_HOVER="#7FB2FF",
                 SOFT_BLUE="#1B2E4D", SOFT_GREY="#1A2740", INK="#2563EB",
                 GREEN="#34D399", RED="#F87171", ROW_ALT="#101A2C", SEL="#24406B",
                 HEAD_BG="#101A2C", INPUT="#0F1930", TIP_BG="#2A2110", TIP_FG="#FCD34D"),
    # v1.5.4 新增背景主题（浅色系，前景/次要文字对比度均 ≥4.5:1）
    "spring": dict(BG="#E9F4EA", CARD="#F8FCF8", BORDER="#C4DEC8", LINE="#D8EBDB",
                   FG="#17351F", MUTED="#47634E", ACCENT="#2E7D32", ACCENT_HOVER="#256628",
                   SOFT_BLUE="#DCEFDE", SOFT_GREY="#E4F1E5", INK="#1B4332",
                   GREEN="#2E7D32", RED="#C62828", ROW_ALT="#EFF7F0", SEL="#CBE6CE",
                   HEAD_BG="#E2F1E4", INPUT="#FFFFFF", TIP_BG="#FFFBEB", TIP_FG="#92400E"),
    "peach": dict(BG="#FBEAEA", CARD="#FFF9F7", BORDER="#F0CFC8", LINE="#F6DEDA",
                  FG="#3D1F1F", MUTED="#75504B", ACCENT="#C04A4A", ACCENT_HOVER="#A83E3E",
                  SOFT_BLUE="#F9DEDC", SOFT_GREY="#F7E7E4", INK="#7E3232",
                  GREEN="#2E7D32", RED="#C62828", ROW_ALT="#FDF0EE", SEL="#F6D2CE",
                  HEAD_BG="#F9E4E1", INPUT="#FFFFFF", TIP_BG="#FFFBEB", TIP_FG="#92400E"),
    "kraft": dict(BG="#E7D9BE", CARD="#F7F0DD", BORDER="#D3BE93", LINE="#E0D0AC",
                  FG="#3B2F1E", MUTED="#68543A", ACCENT="#8F6224", ACCENT_HOVER="#77511D",
                  SOFT_BLUE="#EFE1C2", SOFT_GREY="#EDE0C6", INK="#5C4020",
                  GREEN="#4A7C2F", RED="#B23A2E", ROW_ALT="#F1E7CF", SEL="#E4D2A8",
                  HEAD_BG="#EEE1C4", INPUT="#FFFDF6", TIP_BG="#FFF7E0", TIP_FG="#7A5510"),
    "mist": dict(BG="#E4EDF5", CARD="#F8FBFD", BORDER="#C3D5E5", LINE="#D6E3EF",
                 FG="#1C2F42", MUTED="#4E6378", ACCENT="#3F719E", ACCENT_HOVER="#346084",
                 SOFT_BLUE="#D8E7F3", SOFT_GREY="#E6EFF6", INK="#2F4A63",
                 GREEN="#2E7D5B", RED="#C0392B", ROW_ALT="#EDF3F9", SEL="#CBDEEE",
                 HEAD_BG="#E1ECF5", INPUT="#FFFFFF", TIP_BG="#FFFBEB", TIP_FG="#92400E"),
    "lavender": dict(BG="#EBE6F6", CARD="#FAF8FF", BORDER="#D2C7EA", LINE="#E0D8F1",
                     FG="#2E2447", MUTED="#5B5178", ACCENT="#6D4FA8", ACCENT_HOVER="#5C418E",
                     SOFT_BLUE="#E2D9F4", SOFT_GREY="#EAE4F6", INK="#4B3573",
                     GREEN="#2E7D5B", RED="#C0392B", ROW_ALT="#F2EEFA", SEL="#DACFF0",
                     HEAD_BG="#E7E0F4", INPUT="#FFFFFF", TIP_BG="#FFFBEB", TIP_FG="#92400E"),
}
THEME_LABELS = {"light": "浅色", "dark": "深色", "spring": "春绿", "peach": "浅桃红",
                "kraft": "牛皮纸", "mist": "雾蓝", "lavender": "薰衣草", "custom": "自定义"}


def _hex_rgb(c):
    c = str(c).lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _mix(c1, c2, t):
    a, b = _hex_rgb(c1), _hex_rgb(c2)
    return "#%02X%02X%02X" % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


def derive_custom_theme(bg, accent):
    """v1.6.0 自定义取色：由背景+强调色派生整套色板，按背景亮度选前景保证对比。"""
    r, g, b = _hex_rgb(bg)
    dark = (0.299 * r + 0.587 * g + 0.114 * b) < 128
    fg = "#F2F6FC" if dark else "#16202E"
    card = _mix(bg, "#FFFFFF" if not dark else "#1E2A3D", 0.55)
    return dict(BG=bg, CARD=card, BORDER=_mix(bg, fg, 0.22), LINE=_mix(bg, fg, 0.14),
                FG=fg, MUTED=_mix(fg, bg, 0.38), ACCENT=accent,
                ACCENT_HOVER=_mix(accent, "#000000", 0.15),
                SOFT_BLUE=_mix(bg, accent, 0.18), SOFT_GREY=_mix(bg, fg, 0.07),
                INK=accent, GREEN="#2E9E5B", RED="#D64545",
                ROW_ALT=_mix(card, bg, 0.5), SEL=_mix(bg, accent, 0.28),
                HEAD_BG=_mix(bg, fg, 0.06), INPUT=card,
                TIP_BG="#FFF7E0" if not dark else "#2A2110",
                TIP_FG="#7A5510" if not dark else "#FCD34D")


try:
    _cfg0 = core.get_cfg()
    _custom = _cfg0.get("custom_theme") or {}
    THEMES["custom"] = derive_custom_theme(_custom.get("bg", "#E8F0E9"),
                                           _custom.get("accent", "#2E7D32"))
    _THEME_NAME = _cfg0.get("theme", "light")
except Exception:
    THEMES["custom"] = derive_custom_theme("#E8F0E9", "#2E7D32")
    _THEME_NAME = "light"
if _THEME_NAME not in THEMES:
    _THEME_NAME = "light"
globals().update(THEMES[_THEME_NAME])
# 分类配色（来源类型徽标/色点）
TYPE_COLORS = {"mp": "#16A34A", "rss": "#2563EB", "social": "#E11D48",
               "video": "#9333EA", "video_topic": "#DB2777", "hot_news": "#EA580C"}
TYPE_LABELS = {"mp": "公众号", "rss": "资讯", "social": "热搜",
               "video": "视频", "video_topic": "话题", "hot_news": "热榜"}


def heat_bar(score, heat=0):
    """评分/热度可视化：色块条（█ 填充 + ░ 空位），9 分以上满格。"""
    v = score if score else min(10.0, (heat or 0) / 300000.0)
    n = max(0, min(5, round(v / 2)))
    return "●" * n + "○" * (5 - n)


def enable_dpi_awareness():
    """Windows DPI 感知：125%/150% 缩放下避免位图拉伸导致小字发糊。"""
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass
FONT_MAIN = ("Microsoft YaHei UI", 10)
FONT_BOLD = ("Microsoft YaHei UI", 10, "bold")


def draw_round_rect(canvas, x, y, w, h, r=8, fill="#FFFFFF", outline="", width=1):
    """在 Canvas 上画圆角矩形（tkinter 没有原生圆角控件，用图元拼一个）。"""
    canvas.delete("all")
    if r <= 0:
        canvas.create_rectangle(x, y, x + w, y + h, fill=fill, outline=outline, width=width)
        return
    canvas.create_rectangle(x + r, y, x + w - r, y + h, fill=fill, outline="")
    canvas.create_rectangle(x, y + r, x + w, y + h - r, fill=fill, outline="")
    # Tk 弧线角度：0° 在 3 点钟方向，逆时针递增（90° 朝上）。
    # 四角各画一个象限：左上 90°、右上 0°、右下 270°、左下 180°，extent 均为 90。
    # （旧版 extent=180 且右下 start=0 画的是上半圆，右下象限未填充，图标右下角缺一块。）
    corners = ((x + r, y + r, 90), (x + w - r, y + r, 0),
               (x + w - r, y + h - r, 270), (x + r, y + h - r, 180))
    for cx, cy, sa in corners:
        canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start=sa, extent=90,
                          style="pieslice", fill=fill, outline="")
    if outline:
        for cx, cy, sa in corners:
            canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start=sa, extent=90,
                              style="arc", outline=outline, width=width)
        canvas.create_line(x + r, y, x + w - r, y, fill=outline)
        canvas.create_line(x + r, y + h, x + w - r, y + h, fill=outline)
        canvas.create_line(x, y + r, x, y + h - r, fill=outline)
        canvas.create_line(x + w, y + r, x + w, y + h - r, fill=outline)


def draw_qr(canvas, text, size_px=244):
    """用纯 Python qrcodegen 把二维码矩阵直接画到 tkinter Canvas 上。"""
    canvas.delete("all")
    qr = qrcodegen.QrCode.encode_text(text, qrcodegen.QrCode.Ecc.MEDIUM)
    n = qr.get_size()
    quiet = 4
    total = n + quiet * 2
    box = max(1, size_px // total)
    span = total * box
    off = (size_px - span) // 2 + quiet * box
    canvas.create_rectangle(0, 0, 999, 999, fill="white", outline="")
    for y in range(n):
        x = 0
        while x < n:
            if qr.get_module(x, y):
                x2 = x
                while x2 + 1 < n and qr.get_module(x2 + 1, y):
                    x2 += 1
                x1p = off + x * box
                y1p = off + y * box
                canvas.create_rectangle(x1p, y1p, off + (x2 + 1) * box, y1p + box,
                                        fill="#111827", outline="")
                x = x2 + 1
            else:
                x += 1


def ui_call(widget, fn, *args, **kwargs):
    try:
        if widget.winfo_exists():
            widget.after(0, lambda: fn(*args, **kwargs))
    except Exception:
        pass


class App:
    def __init__(self, root):
        self.root = root
        self.root.title(f"AI 热点助手 v{APP_VERSION}（本地桌面版）")
        self.theme = _THEME_NAME
        try:
            _sc = max(1.0, min(1.6, self.root.winfo_fpixels("1i") / 96.0))
        except Exception:
            _sc = 1.0
        self.ui_scale = _sc
        _w = min(int(1320 * _sc), self.root.winfo_screenwidth() - 40)
        _h = min(int(820 * _sc), self.root.winfo_screenheight() - 80)
        self.root.geometry(f"{_w}x{_h}")
        self.root.minsize(min(1040, _w), min(700, _h))
        self.root.configure(bg=BG)
        try:
            ico = core.resource_path("app.ico")
            if os.path.exists(ico):
                self.root.iconbitmap(ico)
        except Exception:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.next_run_ts = None
        self.art_map = {}
        self.cur_row = None
        self._tip = None
        self._tip_after = None
        self._pbar_running = False
        self._last_log_text = ""
        self._page = 0            # 列表分页（v1.6.5 默认每页 10 条，可调 10/20/50）
        _ps = core.get_cfg().get("page_size", 10)
        self._page_size = _ps if _ps in PAGE_SIZES else 10
        self._page_total = 0
        self._refresh_after = None   # v1.6.5 刷新定时链单例，防恢复窗口时叠加多条
        self._was_hidden = False     # v1.6.5 任务栏/托盘恢复黑闪修复
        self._last_bulk_read = []    # v1.6.5 一键已读撤销
        self._search_history = core.normalize_search_history(
            core.get_cfg().get("search_history", []))
        self._cover_imgs = {}     # 封面 PhotoImage 强引用防回收
        self._theme_listeners = []  # v1.6.1 子窗口主题即时跟随回调
        self._festival_imgs = {}
        self._density = core.get_cfg().get("card_density", "comfort")
        self._show_splash()  # 启动骨架屏：先画主题色界面，避免模块全黑慢启动
        self._build_ui()
        # v1.6.5 从任务栏/托盘恢复时丝滑重绘，防一瞬间黑模块
        self.root.bind("<Map>", self._on_root_map)
        self.root.bind("<Unmap>", self._on_root_unmap)
        self._splash.lift()
        self.root.after(900, self._hide_splash)
        self._sync_view_buttons()
        self._register_global_hotkey()
        self.root.after(1200, self._festival_check)
        # 系统托盘（Windows 原生；macOS/Linux 需 pystray，否则自动降级）
        self.tray = tray_mod.TrayIcon(
            self.root, title=f"AI 热点助手 v{APP_VERSION}",
            icon_path=core.resource_path("app.ico"),
            on_show=self.show_from_tray, on_collect=self.trigger_run,
            on_report=self.trigger_report, on_quit=self.quit_app)
        if self.tray.add():
            core.log("系统托盘已启用", "左键点击图标恢复窗口，右键图标可打开菜单或退出")
            self._tray_poll()
        else:
            core.log("系统托盘不可用", "关闭窗口将退回最小化到任务栏")
        try:
            core.migrate_credentials()
        except Exception:
            pass
        core.init_db()
        self._push_job_running = False
        self._report_push_inflight = set()   # v1.6.3 日报微信推送防重复（进行中）
        self._report_push_last = {}          # v1.6.3 日报微信推送防重复（最近尝试时间）
        self._report_push_lock = threading.Lock()
        threading.Thread(target=self._scheduler, daemon=True).start()
        self.root.after(300, self.refresh_ui)
        if not core.get_cfg().get("deepseek_api_key"):
            self.root.after(700, lambda: messagebox.showinfo(
                "首次使用提示",
                "欢迎使用 AI 热点助手！\n\n1. 先点击右上角「API Key 设置」填入 DeepSeek API Key（用于 AI 打分和详细摘要）。\n"
                "2. 想添加公众号：点「添加公众号」，默认免登录——搜索名称、粘贴文章链接或手动添加均可，"
                "无需 Cookie；微信读书扫码只是可选方式（同步书架时再用）。"))
        threading.Timer(3.0, self._initial_cycle).start()

    def _show_splash(self):
        """启动动画/骨架屏：主题色背景+品牌+骨架块+进度，首屏不再黑块。"""
        sp = tk.Frame(self.root, bg=BG)
        sp.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._splash = sp
        center = tk.Frame(sp, bg=BG)
        center.place(relx=0.5, rely=0.42, anchor="center")
        logo = tk.Canvas(center, width=72, height=72, bg=BG, highlightthickness=0)
        logo.pack()
        draw_round_rect(logo, 2, 2, 68, 68, r=18, fill=ACCENT)
        logo.create_text(36, 36, text="AH", fill="white",
                         font=("Microsoft YaHei UI", 20, "bold"))
        logo.create_oval(56, 8, 66, 18, fill="#FFB020", outline="")
        tk.Label(center, text="AI 热点助手", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 18, "bold")).pack(pady=(14, 4))
        self._splash_msg = tk.Label(center, text="正在加载热点…", bg=BG, fg=MUTED,
                                    font=("Microsoft YaHei UI", 10))
        self._splash_msg.pack()
        bar = ttk.Progressbar(center, mode="indeterminate", length=260)
        bar.pack(pady=(16, 20))
        bar.start(12)
        self._splash_bar = bar
        # 骨架块（模拟统计卡/列表轮廓，呼吸闪烁）
        sk = tk.Canvas(center, width=520, height=110, bg=BG, highlightthickness=0)
        sk.pack()
        self._skeleton = sk
        self._skeleton_phase = 0
        self._animate_skeleton()
        try:
            self.root.update_idletasks()
            self.root.update()
        except Exception:
            pass

    def _animate_skeleton(self):
        sp = getattr(self, "_splash", None)
        if sp is None or not sp.winfo_exists():
            return
        self._skeleton_phase = (self._skeleton_phase + 1) % 2
        fill = BORDER if self._skeleton_phase else SEL
        sk = self._skeleton
        sk.delete("all")
        for i in range(4):
            x = i * 134
            sk.create_rectangle(x, 0, x + 122, 52, fill=fill, outline="")
        sk.create_rectangle(0, 64, 520, 82, fill=fill, outline="")
        sk.create_rectangle(0, 90, 380, 106, fill=fill, outline="")
        msgs = ("正在加载热点…", "正在整理精选…", "马上就好…")
        self._splash_msg.configure(text=msgs[self._skeleton_phase % len(msgs)]
                                   if self._skeleton_phase else msgs[0])
        self.root.after(420, self._animate_skeleton)

    def _hide_splash(self):
        sp = getattr(self, "_splash", None)
        if sp is None:
            return
        self._splash = None
        try:
            self._splash_bar.stop()
        except Exception:
            pass
        # 淡出（Windows alpha；不支持则直接移除）
        def fade(alpha=1.0):
            try:
                if alpha <= 0.05:
                    sp.destroy()
                    self.root.attributes("-alpha", 1.0)
                    return
                self.root.attributes("-alpha", alpha)
                self.root.after(30, lambda: fade(alpha - 0.18))
            except Exception:
                try:
                    sp.destroy()
                except Exception:
                    pass
        fade()

    # ---------------- v1.6.5 窗口恢复丝滑重绘（防黑模块） ----------------
    def _on_root_unmap(self, event):
        if event.widget is self.root:
            self._was_hidden = True
            self._hide_tip()

    def _on_root_map(self, event):
        """从任务栏/托盘恢复：主题底色预填+淡入+延迟刷新，避免黑块一闪。

        根因：Windows 下 Tk 窗口恢复时子控件（Treeview/Canvas）重绘慢于
        窗口映射，未绘制区先以黑色呈现；旧版恢复时还立即 refresh_ui
        全量查询重建并叠加新的 2 秒刷新链，黑闪更明显。
        """
        if event.widget is not self.root or not getattr(self, "_was_hidden", False):
            return
        self._was_hidden = False
        self._smooth_repaint()

    def _smooth_repaint(self):
        try:
            self.root.configure(bg=BG)  # 主题底色预填，未重绘区不再是黑
            self.root.update_idletasks()
        except Exception:
            pass
        # 轻微淡入掩盖子控件逐个重绘的过程（不支持 alpha 的平台直接跳过）
        def fade(alpha=0.86):
            try:
                if alpha >= 1.0:
                    self.root.attributes("-alpha", 1.0)
                    return
                self.root.attributes("-alpha", alpha)
                self.root.after(24, lambda: fade(min(1.0, alpha + 0.07)))
            except Exception:
                pass
        fade()
        # 恢复瞬间不全量刷新，等首帧画完再走单例刷新链
        if getattr(self, "_refresh_after", None):
            try:
                self.root.after_cancel(self._refresh_after)
            except Exception:
                pass
        self._refresh_after = self.root.after(420, self.refresh_ui)

    def _restore_window_smooth(self):
        """托盘/任务栏恢复统一入口：先映射+主题底色，再淡入延迟刷新。"""
        try:
            self.root.configure(bg=BG)
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            self.root.update_idletasks()
        except Exception:
            pass
        # <Map> 若已触发会走 _smooth_repaint；这里兜底（已映射时 Map 不再发）
        if not getattr(self, "_was_hidden", False):
            self._smooth_repaint()

    # ---------------- UI 构建 ----------------
    def _configure_styles(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TButton", padding=(12, 7), font=("Microsoft YaHei UI", 9),
                        background=CARD, foreground=FG, bordercolor=BORDER,
                        lightcolor=CARD, darkcolor=BORDER, relief="flat", focusthickness=0)
        style.map("TButton", background=[("pressed", SEL), ("active", SOFT_BLUE),
                                         ("disabled", SOFT_GREY)],
                  foreground=[("disabled", MUTED)],
                  bordercolor=[("active", ACCENT)])
        style.configure("Accent.TButton", padding=(14, 7), font=("Microsoft YaHei UI", 9, "bold"),
                        background=INK, foreground="white", bordercolor=INK, focusthickness=0)
        style.map("Accent.TButton", background=[("active", ACCENT_HOVER)])
        style.configure("Soft.TButton", padding=(12, 7), font=("Microsoft YaHei UI", 9),
                        background=SOFT_GREY, foreground=FG, bordercolor=SOFT_GREY, focusthickness=0)
        style.map("Soft.TButton", background=[("active", SOFT_BLUE)])
        style.configure("Treeview", rowheight=38, font=("Microsoft YaHei UI", 10),
                        background=CARD, fieldbackground=CARD, foreground=FG, borderwidth=0)
        style.map("Treeview", background=[("selected", SEL)], foreground=[("selected", FG)])
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9),
                        background=HEAD_BG, foreground=MUTED, relief="flat", padding=(8, 9))
        style.map("Treeview.Heading", background=[("active", SOFT_BLUE)])
        style.configure("TCombobox", padding=5, fieldbackground=INPUT, background=SOFT_GREY,
                        foreground=FG, bordercolor=BORDER, arrowcolor=MUTED,
                        selectbackground=SEL, selectforeground=FG)
        style.map("TCombobox",
                  fieldbackground=[("readonly", INPUT), ("disabled", SOFT_GREY)],
                  background=[("readonly", SOFT_GREY), ("active", SOFT_BLUE)],
                  foreground=[("readonly", FG), ("disabled", MUTED)])
        style.configure("TCheckbutton", background=CARD, foreground=FG,
                        indicatorbackground=INPUT, indicatorforeground="white",
                        bordercolor=BORDER, focusthickness=0, padding=(6, 5))
        style.map("TCheckbutton", background=[("active", SOFT_BLUE)],
                  indicatorbackground=[("selected", ACCENT), ("!selected", INPUT)])
        style.configure("TEntry", fieldbackground=INPUT, foreground=FG, bordercolor=BORDER,
                        insertcolor=FG, selectbackground=SEL, selectforeground=FG)
        style.configure("TNotebook", background=BG)
        style.configure("Vertical.TScrollbar", background=SOFT_GREY, troughcolor=CARD,
                        bordercolor=CARD, arrowcolor=MUTED, relief="flat")
        style.map("Vertical.TScrollbar", background=[("active", SOFT_BLUE)])
        style.configure("TPanedwindow", background=BG)
        style.configure("TNotebook", background=CARD, borderwidth=0, tabmargins=(2, 4, 2, 0))
        style.configure("TNotebook.Tab", padding=(12, 8), font=("Microsoft YaHei UI", 9),
                        background=HEAD_BG, foreground=MUTED, bordercolor=BORDER,
                        lightcolor=HEAD_BG, darkcolor=BORDER)
        style.map("TNotebook.Tab",
                  background=[("selected", CARD), ("active", SOFT_BLUE)],
                  foreground=[("selected", ACCENT), ("active", FG)],
                  expand=[("selected", (1, 2, 1, 0))])
        style.configure("Horizontal.TProgressbar", background=ACCENT,
                        troughcolor=SOFT_GREY, bordercolor=BORDER,
                        lightcolor=ACCENT, darkcolor=ACCENT, thickness=8)

    def _build_ui(self):
        self._configure_styles()
        self.root.bind_all("<MouseWheel>", self._on_mousewheel)
        self.root.bind_all("<Button-4>", self._on_mousewheel)
        self.root.bind_all("<Button-5>", self._on_mousewheel)
        # 顶部菜单
        menubar = tk.Menu(self.root)
        mfile = tk.Menu(menubar, tearoff=0)
        mfile.add_command(label="立即采集并分析", command=self.trigger_run)
        mfile.add_command(label="生成今日日报", command=self.trigger_report)
        mfile.add_command(label="查看今日日报", command=lambda: self.view_report())
        mfile.add_command(label="立即推送一次日报（含定时采集，测试用）", command=self.trigger_full_push_test)
        mfile.add_separator()
        mfile.add_command(label="最小化到系统托盘", command=self.hide_to_tray)
        mfile.add_command(label="退出软件", command=self.quit_app)
        menubar.add_cascade(label="文件", menu=mfile)
        mset = tk.Menu(menubar, tearoff=0)
        mset.add_command(label="定时与推送设置", command=self.schedule_dialog)
        mset.add_command(label="API Key 设置", command=self.api_dialog)
        mset.add_command(label="更新微信读书 Cookie", command=self.cookie_dialog)
        mset.add_command(label="微信扫码登录微信读书", command=self.qr_login_window)
        mset.add_separator()
        mtheme = tk.Menu(mset, tearoff=0)
        self._theme_var = tk.StringVar(value=self.theme)
        for _name, _label in THEME_LABELS.items():
            mtheme.add_radiobutton(label=_label, value=_name, variable=self._theme_var,
                                   command=lambda n=_name: self.set_theme(n))
        mset.add_cascade(label="背景主题（即时预览）", menu=mtheme)
        mset.add_command(label="主题预览选择…", command=self.theme_dialog)
        mset.add_command(label="自定义主题取色…", command=self.custom_theme_dialog)
        mdensity = tk.Menu(mset, tearoff=0)
        self._density_var = tk.StringVar(value=getattr(self, "_density", "comfort"))
        mdensity.add_radiobutton(label="舒适", value="comfort", variable=self._density_var,
                                 command=lambda: self.set_density("comfort"))
        mdensity.add_radiobutton(label="紧凑", value="compact", variable=self._density_var,
                                 command=lambda: self.set_density("compact"))
        mset.add_cascade(label="卡片密度", menu=mdensity)
        self._hide_viewed_var = tk.BooleanVar(
            value=bool(core.get_cfg().get("hide_viewed", True)))
        mset.add_checkbutton(
            label="打开原文/一键已读后移出主页（悬停不算，收藏/稍后读保留）",
            variable=self._hide_viewed_var,
            command=lambda: (core.save_cfg(
                {"hide_viewed": bool(self._hide_viewed_var.get())}),
                self.refresh_articles(force=True)))
        mtpl = tk.Menu(mset, tearoff=0)
        self._tpl_var = tk.StringVar(value=core.get_cfg().get("report_template", "magazine"))
        for _v, _l in (("magazine", "杂志风"), ("minimal", "极简风")):
            mtpl.add_radiobutton(label=_l, value=_v, variable=self._tpl_var,
                                 command=lambda v=_v: core.save_cfg({"report_template": v}))
        mset.add_cascade(label="日报/周报模板", menu=mtpl)
        mset.add_command(label="📅 待办 / 日历 / 节日", command=self.planner_dialog)
        mset.add_command(label="🎉 节日卡片预览…", command=self.festival_preview_dialog)
        mset.add_command(label="导出崩溃日志反馈包（脱敏）", command=self.export_feedback)
        mset.add_command(label="打开数据目录", command=lambda: platform_utils.open_path(core.BASE))
        mset.add_command(label="学习收藏", command=self.learning_dialog)
        mset.add_command(label="RSS 源管理（自定义/OPML）", command=self.sources_dialog)
        mset.add_command(label="通道健康状态", command=self.health_dialog)
        mset.add_command(label="生成周报（打开 HTML）/ 费用 / 去重", command=self.trends_dialog)
        mset.add_command(label="导出数据备份（学习收藏+收藏+配置）", command=self.export_backup)
        mset.add_command(label="导入学习收藏备份", command=self.import_backup)
        menubar.add_cascade(label="设置", menu=mset)
        mhelp = tk.Menu(menubar, tearoff=0)
        mhelp.add_command(label="使用指南", command=self.help_dialog)
        mhelp.add_command(label="关于软件", command=lambda: messagebox.showinfo(
            "关于", f"AI 热点助手 v{APP_VERSION}\n\n纯本地桌面工具 · 仅 Python 标准库\n开源地址：https://github.com/liyaoxin0324/ai-hot-desk"))
        menubar.add_cascade(label="帮助", menu=mhelp)
        self.root.config(menu=menubar)

        # 顶部品牌栏
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=18, pady=(14, 10))
        left_h = tk.Frame(header, bg=BG)
        left_h.pack(side="left")
        logo = tk.Canvas(left_h, width=40, height=40, bg=BG, highlightthickness=0)
        logo.pack(side="left")
        draw_round_rect(logo, 0, 0, 40, 40, r=12, fill=ACCENT)
        logo.create_text(20, 20, text="AH", fill="white", font=("Microsoft YaHei UI", 12, "bold"))
        tf = tk.Frame(left_h, bg=BG)
        tf.pack(side="left", padx=12)
        tk.Label(tf, text="AI 热点助手", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
        tk.Label(tf, text="资讯 · 公众号 · 社会热搜 · 视频热点，每日精选成日报", bg=BG, fg=MUTED,
                 font=("Microsoft YaHei UI", 9)).pack(anchor="w", pady=(2, 0))
        ttk.Button(header, text="立即采集", style="Accent.TButton", command=self.trigger_run).pack(side="right", pady=6)
        self._theme_btn = ttk.Button(
            header, text=f"🎨 {THEME_LABELS.get(self.theme, self.theme)}",
            command=self.theme_dialog)
        self._theme_btn.pack(side="right", padx=6, pady=6)
        ttk.Button(header, text="📅 待办日历", command=self.planner_dialog).pack(side="right", padx=6, pady=6)
        ttk.Button(header, text="📚 学习收藏", command=self.learning_dialog).pack(side="right", padx=6, pady=6)
        ttk.Button(header, text="使用指南", command=self.help_dialog).pack(side="right", padx=6, pady=6)
        ttk.Button(header, text="API Key", command=self.api_dialog).pack(side="right", padx=6, pady=6)

        # 状态卡片行
        cards_row = tk.Frame(self.root, bg=BG)
        cards_row.pack(fill="x", padx=18, pady=(0, 12))
        self.v_state = tk.StringVar(value="空闲")
        self.v_step = tk.StringVar(value="启动中")
        self.v_cnt = tk.StringVar(value="-")
        self.v_src = tk.StringVar(value="-")
        self.v_next = tk.StringVar(value="-")
        specs = [
            ("●", "运行状态", self.v_state, self.v_step),
            ("★", "热点精选 / 文章总数", self.v_cnt, "实时更新"),
            ("◆", "公众号 / RSS 信息源", self.v_src, "实时更新"),
            ("▶", "下次自动采集 / 推送", self.v_next, "定时自动执行"),
        ]
        tile_colors = [ACCENT, "#9333EA", GREEN, "#EA580C"]
        for i, (icon, label, var, sub) in enumerate(specs):
            f = tk.Frame(cards_row, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            f.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0 if i == 3 else 6))
            cards_row.columnconfigure(i, weight=1)
            row = tk.Frame(f, bg=CARD)
            row.pack(fill="x", padx=16, pady=(14, 0))
            tile = tk.Canvas(row, width=34, height=34, bg=CARD, highlightthickness=0)
            tile.pack(side="left")
            draw_round_rect(tile, 0, 0, 34, 34, r=10, fill=tile_colors[i])
            tile.create_text(17, 17, text=icon, fill="white", font=("Microsoft YaHei UI", 12, "bold"))
            col = tk.Frame(row, bg=CARD)
            col.pack(side="left", padx=12)
            tk.Label(col, text=label, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(anchor="w")
            tk.Label(col, textvariable=var, bg=CARD, fg=FG, font=("Microsoft YaHei UI", 15, "bold"),
                     anchor="w").pack(anchor="w", pady=(1, 0))
            sv = tk.StringVar(value=sub or "") if not isinstance(sub, tk.StringVar) else sub
            tk.Label(f, textvariable=sv, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8),
                     anchor="w", justify="left", wraplength=250).pack(
                         anchor="w", padx=16, pady=(4, 14))

        # 工具栏（视图切换 + 操作）
        bar_box = tk.Frame(self.root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        bar_box.pack(fill="x", padx=18, pady=(0, 12))
        bar1 = tk.Frame(bar_box, bg=CARD)
        bar1.pack(fill="x", padx=16, pady=(12, 6))
        ttk.Button(bar1, text="＋ 添加公众号", command=lambda: self.add_mp_dialog(0)).pack(side="left")
        ttk.Button(bar1, text="公众号管理", command=lambda: self.add_mp_dialog(3)).pack(side="left", padx=8)
        ttk.Button(bar1, text="抓取视频热点", command=self.trigger_video_hot).pack(side="left")
        ttk.Button(bar1, text="抓取社会热搜", command=self.trigger_social_hot).pack(side="left", padx=8)
        ttk.Button(bar1, text="关键词订阅", command=self.keyword_dialog).pack(side="left")
        ttk.Separator(bar1, orient="vertical").pack(side="left", fill="y", padx=12, pady=2)
        ttk.Button(bar1, text="生成今日日报", command=self.trigger_report).pack(side="left")
        ttk.Button(bar1, text="查看日报", command=lambda: self.view_report()).pack(side="left", padx=8)
        ttk.Button(bar1, text="定时与推送设置", command=self.schedule_dialog).pack(side="left")
        ttk.Button(bar1, text="源管理", command=self.sources_dialog).pack(side="left", padx=8)
        ttk.Button(bar1, text="健康", command=self.health_dialog).pack(side="left")
        ttk.Button(bar1, text="周报（HTML）", command=self.trends_dialog).pack(side="left", padx=8)

        bar2 = tk.Frame(bar_box, bg=CARD)
        bar2.pack(fill="x", padx=16, pady=(0, 12))
        self.v_filter = tk.StringVar(value="精选热点")
        self._view_buttons = []
        views = [("精选热点", "精选热点（AI筛选）"), ("社会热搜", "社会热搜新闻"),
                 ("视频热点", "视频热点（热门视频/话题）"), ("关键词", "关键词命中"),
                 ("公众号", "仅公众号文章"), ("全部", "全部文章（最新入库）"),
                 ("★ 收藏", "我的收藏"), ("● 未读", "未读内容"),
                 ("✓ 已读", "已读内容"), ("🕐 稍后读", "稍后读队列")]
        for text, value in views:
            b = tk.Button(bar2, text=text, bg=CARD, fg=MUTED, bd=0, relief="flat",
                          font=("Microsoft YaHei UI", 9, "bold"), padx=10, pady=6, cursor="hand2",
                          command=lambda v=value: self.set_view(v))
            b.pack(side="left")
            b.bind("<Enter>", lambda e, bb=b: bb.configure(bg=SOFT_BLUE))
            b.bind("<Leave>", lambda e: self._sync_view_buttons())
            self._view_buttons.append((b, value))
        tk.Frame(bar2, bg=LINE, height=1, width=1).pack(side="left", fill="y", padx=14)

        tk.Label(bar2, text="排序", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(side="left")
        self.v_sort = tk.StringVar(value="按评分优先")
        cs = ttk.Combobox(bar2, textvariable=self.v_sort, state="readonly", width=12,
                          values=("按评分优先", "按时间最新"))
        cs.pack(side="left", padx=(6, 14))
        cs.bind("<<ComboboxSelected>>", lambda e: self.refresh_articles(force=True))

        tk.Label(bar2, text="搜索", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(side="left")
        self.v_search = tk.StringVar()
        # v1.6.5 搜索历史下拉：回车/选中历史词才记入历史，点击即复搜全历史文章
        se = ttk.Combobox(bar2, textvariable=self.v_search, width=17,
                          values=tuple(getattr(self, "_search_history", [])))
        se.pack(side="left", padx=(6, 8))
        se.bind("<KeyRelease>", lambda e: self._search_debounce())
        se.bind("<Return>", lambda e: self._commit_search())
        se.bind("<<ComboboxSelected>>", lambda e: self._commit_search())
        self.search_entry = se
        ttk.Button(bar2, text="清空", style="Soft.TButton",
                   command=lambda: (self.v_search.set(""), self._page_reset_refresh())).pack(side="left")
        ttk.Button(bar2, text="清历史", style="Soft.TButton",
                   command=self._clear_search_history).pack(side="left", padx=(6, 0))
        self.v_card = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar2, text="卡片视图", variable=self.v_card,
                        command=lambda: self.refresh_articles(force=True)).pack(side="left", padx=(10, 0))
        self.lbl_count = tk.Label(bar2, text="", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9))
        self.lbl_count.pack(side="right")

        # 底部状态条（日志改为弹窗）
        bottom = tk.Frame(self.root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        bottom.pack(side="bottom", fill="x", padx=18, pady=(0, 14))
        pb_row = tk.Frame(bottom, bg=CARD)
        pb_row.pack(fill="x", padx=16, pady=10)
        self.pbar = ttk.Progressbar(pb_row, mode="indeterminate", length=140)
        self.pbar.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self.lbl_running_hint = tk.Label(pb_row, text="", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9))
        self.lbl_running_hint.pack(side="left")
        ttk.Button(pb_row, text="运行日志", style="Soft.TButton", command=self.open_log_window).pack(side="right")
        self.logbox = None  # 日志改为弹窗展示

        # 主区域
        main = ttk.PanedWindow(self.root, orient="horizontal")
        main.pack(fill="both", expand=True, padx=18, pady=(0, 12))

        left = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        right = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        main.add(left, weight=3)
        main.add(right, weight=2)

        self._left_panel = left
        lh = tk.Frame(left, bg=CARD)
        lh.pack(fill="x", padx=16, pady=(14, 8))
        tk.Label(lh, text="热点列表", bg=CARD, fg=FG,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        ttk.Button(lh, text="✓ 一键已读", style="Soft.TButton",
                   command=self.mark_page_read).pack(side="left", padx=(12, 0))
        self._btn_undo_read = ttk.Button(lh, text="撤销已读", style="Soft.TButton",
                                         command=self.undo_bulk_read)
        tk.Label(lh, text="悬停看摘要 · 双击开原文", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9)).pack(side="right")
        # v1.6.5 分页控件（默认每页 10 条，可调 10/20/50）+ 一键已读/撤销
        self._page_lbl = tk.Label(lh, text="", bg=CARD, fg=MUTED,
                                  font=("Microsoft YaHei UI", 9))
        ttk.Button(lh, text="下一页 ›", style="Soft.TButton",
                   command=lambda: self._turn_page(1)).pack(side="right", padx=(6, 10))
        self._page_lbl.pack(side="right")
        ttk.Button(lh, text="‹ 上一页", style="Soft.TButton",
                   command=lambda: self._turn_page(-1)).pack(side="right", padx=(10, 6))
        self._v_page_size = tk.StringVar(value=str(getattr(self, "_page_size", 10)))
        _ps_cb = ttk.Combobox(lh, textvariable=self._v_page_size, state="readonly",
                              width=4, values=tuple(str(s) for s in PAGE_SIZES))
        _ps_cb.pack(side="right", padx=(2, 0))
        _ps_cb.bind("<<ComboboxSelected>>", lambda e: self._set_page_size())
        tk.Label(lh, text="每页", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9)).pack(side="right", padx=(10, 2))

        cols = ("score", "source", "title", "published")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="browse")
        for cid, txt, w, st in (("score", "评分/热度", 122, False), ("source", "来源", 152, True),
                                ("title", "标题", 580, True), ("published", "发布时间", 130, False)):
            self.tree.heading(cid, text=txt)
            self.tree.column(cid, width=w, stretch=st, anchor="center" if cid == "score" else "w")
        self.tree.tag_configure("odd", background=CARD, foreground=FG)
        self.tree.tag_configure("even", background=ROW_ALT, foreground=FG)
        self.tree.tag_configure("read", foreground=MUTED)
        self.tree.tag_configure("hot", foreground=RED)
        for _t, _c in TYPE_COLORS.items():
            self.tree.tag_configure("type_" + _t, foreground=_c)
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self._tree_sb = sb
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(12, 0), pady=(0, 14))
        sb.pack(side="right", fill="y", padx=(0, 12), pady=(0, 14))
        self.lbl_empty = tk.Label(left, text="🌱 这里还空着\n点「立即采集」抓取今日热点，或切换上方视图看看",
                                  bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 11), justify="center")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        # v1.6.5 单击查看详情/键盘切换/悬停都不标已读；已读仅双击打开
        # 原文、一键已读、右键「标为已读」等明确操作触发。
        self.tree.bind("<Double-1>", lambda e: self.open_url())
        self.tree.bind("<Motion>", self._on_motion)
        self.tree.bind("<Leave>", lambda e: self._hide_tip())
        self.tree.bind("<Button-3>", self._tree_menu)
        self.root.bind_all("<Control-f>", lambda e: self._focus_search())
        self.root.bind_all("<Control-r>", lambda e: self.refresh_articles(force=True))
        self.root.bind_all("<Control-d>", lambda e: self.toggle_theme())
        self.root.bind_all("<Control-l>", lambda e: self.learning_dialog())

        # 右侧详情
        rh = tk.Frame(right, bg=CARD)
        rh.pack(fill="x", padx=16, pady=(14, 6))
        tk.Label(rh, text="详情", bg=CARD, fg=FG, font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        self.btn_fav = ttk.Button(rh, text="☆ 收藏", style="Soft.TButton", command=self.toggle_favorite)
        self.btn_fav.pack(side="right", padx=(8, 0))
        ttk.Button(rh, text="🕐 稍后读", style="Soft.TButton",
                   command=self.toggle_read_later).pack(side="right", padx=(8, 0))
        ttk.Button(rh, text="复制链接", style="Soft.TButton", command=self.copy_link).pack(side="right", padx=(8, 0))
        ttk.Button(rh, text="打开原文 / 视频", style="Accent.TButton", command=self.open_url).pack(side="right")

        self.d_title = tk.Label(right, text="在左侧选择一条内容", bg=CARD, fg=FG,
                                font=("Microsoft YaHei UI", 13, "bold"), wraplength=460, justify="left", anchor="nw")
        self.d_title.pack(fill="x", padx=16, pady=(4, 6))
        self.d_title.bind("<Configure>", lambda e: self.d_title.configure(wraplength=max(220, e.width - 4)))
        self.d_meta = tk.Label(right, text="", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9), anchor="w")
        self.d_meta.pack(fill="x", padx=16, pady=(0, 10))

        sum_box = tk.Frame(right, bg=SOFT_GREY, highlightbackground=BORDER, highlightthickness=1)
        sum_box.pack(fill="x", padx=16, pady=(0, 10))
        tk.Label(sum_box, text="✦ 要点速览", bg=SOFT_GREY, fg=ACCENT,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=12, pady=(9, 2))
        self.d_sum = tk.Text(sum_box, height=7, wrap="word", bg=SOFT_GREY, fg=FG, relief="flat",
                             font=("Microsoft YaHei UI", 10), padx=6, pady=2, state="disabled",
                             highlightthickness=0, spacing1=2, spacing3=2)
        self.d_sum.pack(fill="x", padx=10, pady=(0, 8))

        tk.Label(right, text="原文节选", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=16)
        self.detail = tk.Text(right, wrap="word", bg=ROW_ALT, fg=FG, relief="flat",
                              font=("Microsoft YaHei UI", 10), padx=12, pady=10,
                              highlightbackground=BORDER, highlightthickness=1)
        self.detail.pack(fill="both", expand=True, padx=16, pady=(6, 8))
        self.detail.configure(state="disabled")
        prog_row = tk.Frame(right, bg=CARD)
        prog_row.pack(fill="x", padx=16, pady=(0, 14))
        tk.Label(prog_row, text="阅读进度", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9)).pack(side="left")
        self._progress = ttk.Scale(prog_row, from_=0, to=100, orient="horizontal",
                                   command=self._set_progress)
        self._progress.pack(side="left", fill="x", expand=True, padx=10)

    # ---------------- 后台调度 ----------------
    def _compute_next_run_ts(self):
        cfg = core.get_cfg()
        now = core.now_cst()
        dt_str = str(cfg.get("daily_time", "08:00"))
        try:
            hh, mm = [int(x) for x in dt_str.split(":")[:2]]
            hh, mm = min(23, max(0, hh)), min(59, max(0, mm))
        except Exception:
            hh, mm = 8, 0
        target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        last_push = core.load_push_state().get("last_daily_push", "")
        today = now.strftime("%Y-%m-%d")
        if now < target:
            return target.timestamp()
        # 已过今日目标时间：上午 11 点前未推送过则立即补推，否则排到明天
        if cfg.get("daily_catchup", True) and last_push != today and now.hour < 11:
            return target.timestamp()
        return core.next_daily_ts(now, f"{hh:02d}:{mm:02d}")

    def _initial_cycle(self):
        cfg = core.get_cfg()
        if cfg.get("schedule_mode", "daily") == "daily":
            dt = cfg.get("daily_time", "08:00")
            core.log("定时推送模式已启用", f"每天 {dt} 集中采集并推送日报，其余时间不自动搜索")
            self.next_run_ts = self._compute_next_run_ts()
        else:
            if core.STATUS["state"] != "running":
                core.run_cycle()
            self.next_run_ts = time.time() + max(5, int(cfg.get("poll_minutes", 60))) * 60

    def _scheduler(self):
        cfg0 = core.get_cfg()
        if cfg0.get("schedule_mode", "daily") == "daily":
            self.next_run_ts = self._compute_next_run_ts()
        else:
            self.next_run_ts = time.time() + max(5, int(cfg0.get("poll_minutes", 60))) * 60
        while True:
            try:
                cfg = core.get_cfg()
                if cfg.get("schedule_mode", "daily") == "daily":
                    if self.next_run_ts and time.time() >= self.next_run_ts and not self._push_job_running:
                        now = core.now_cst()
                        today = now.strftime("%Y-%m-%d")
                        dt_str = str(cfg.get("daily_time", "08:00"))
                        parts = dt_str.split(":")
                        target_hm = f"{int(parts[0]):02d}:{int(parts[1]):02d}" if len(parts) >= 2 else "08:00"
                        last_push = core.load_push_state().get("last_daily_push", "")
                        if now.strftime("%H:%M") >= target_hm and last_push != today:
                            core.mark_daily_pushed(today)
                            self._push_job_running = True
                            self._daily_push_job(today, collect=True)
                        self.next_run_ts = core.next_daily_ts(now, target_hm)
                else:
                    if self.next_run_ts and time.time() >= self.next_run_ts:
                        if core.STATUS["state"] != "running":
                            core.run_cycle()
                        self.next_run_ts = time.time() + max(5, int(cfg.get("poll_minutes", 60))) * 60
            except Exception as e:
                core.log("调度异常", str(e)[:150])
            time.sleep(5)

    def _daily_push_job(self, date_str, collect=True):
        """在后台线程执行：采集 → 生成日报 → 远程推送 → 回到 UI 线程弹桌面提醒。"""
        try:
            self._push_job_running = True
            if collect:
                core.log("每日定时任务启动", f"开始 {date_str} 定时采集与推送（采集完成后立即出日报）")
                core.run_cycle(analyze_limit=120)
            p, n = core.make_daily_report(date_str)
            core.log("日报已生成", f"{os.path.basename(p)}，{n} 条")
            # 定时流程自己推一次并登记防重复；统一弹窗钩子不会再推第二遍。
            # push_on_report_generated 关闭时 core 会跳过本次自动推送并返回说明。
            cfg = core.get_cfg()
            channel = (cfg.get("push_wechat_channel") or "").strip()
            key = (cfg.get("push_wechat_key") or "").strip()
            if not self._wechat_push_enabled(cfg) or not channel:
                ok, msg = True, "微信推送未开启（仅桌面提醒）"
            elif not key:
                ok, msg = False, ("已选择微信推送渠道但未填 Key：请在「定时与推送设置」"
                                  "填入 Server酱 SendKey（或 PushPlus Token / 企业微信 Webhook）。")
            else:
                self._mark_report_pushed(date_str)
                ok, msg = core.push_daily_report_remote(date_str, n)
            core.log("推送结果", msg, state="done" if ok else "error")
            self.root.after(0, lambda: self._on_push_done(date_str, n, ok, msg))
        except Exception as e:
            core.log("每日推送异常", str(e)[:150], state="error")
            self.root.after(0, lambda: core.log("每日推送失败", str(e)[:150]))
        finally:
            self._push_job_running = False
            if core.get_cfg().get("schedule_mode", "daily") == "daily":
                self.next_run_ts = self._compute_next_run_ts()

    # ---------------- 日报生成后：统一弹窗 + 微信推送（v1.6.3） ----------------
    def _push_state(self):
        if not hasattr(self, "_report_push_inflight"):
            self._report_push_inflight = set()
            self._report_push_last = {}
            self._report_push_lock = threading.Lock()
        return self._report_push_inflight, self._report_push_last, self._report_push_lock

    def _wechat_push_enabled(self, cfg=None):
        """微信推送总开关。旧配置无 push_wechat_enabled 时按「是否已选渠道」推断，兼容存量用户。"""
        cfg = core.get_cfg() if cfg is None else cfg
        if "push_wechat_enabled" in cfg:
            return bool(cfg.get("push_wechat_enabled"))
        return bool((cfg.get("push_wechat_channel") or "").strip())

    def _mark_report_pushed(self, date_str):
        _inflight, last, lock = self._push_state()
        with lock:
            last[date_str] = time.time()

    def _maybe_push_report_wechat(self, date_str, n, on_done=None):
        """按 push_on_report_generated 配置在后台线程推送日报到微信，防重复。

        返回立即展示的状态文案；推送结束在 UI 线程回调 on_done(ok, msg)，
        无回调时失败直接弹窗报错。未开启/未配置时静默跳过（只给状态文案，不弹窗打扰）。
        """
        cfg = core.get_cfg()
        if not bool(cfg.get("push_on_report_generated", True)):
            return "微信推送：已关闭「生成后自动推送」（可在「定时与推送设置」中开启）"
        channel = (cfg.get("push_wechat_channel") or "").strip()
        key = (cfg.get("push_wechat_key") or "").strip()
        if not self._wechat_push_enabled(cfg) or not channel:
            return ("微信推送：未开启/未配置（在「定时与推送设置」开启微信推送总开关并填入 "
                    "Server酱 SendKey 等后，生成日报会自动推到微信）")
        inflight, last, lock = self._push_state()
        with lock:
            now = time.time()
            if date_str in inflight or now - last.get(date_str, 0) < 30:
                return "微信推送：刚刚已推送过同一天日报，避免重复发送"
            inflight.add(date_str)
            last[date_str] = now
        if not key:
            with lock:
                inflight.discard(date_str)
            msg = ("已选择微信推送渠道但未填 Key：请在「定时与推送设置」填入 "
                   "Server酱 SendKey（或 PushPlus Token / 企业微信 Webhook）后重试。")
            if on_done is not None:
                self.root.after(0, lambda: on_done(False, msg))
            else:
                self.root.after(0, lambda: messagebox.showerror("微信推送失败", msg))
            return "微信推送：失败，未填 SendKey/Key"

        def job():
            try:
                fn = getattr(core, "push_daily_report_remote", None)
                if fn is None:
                    raise RuntimeError("core.push_daily_report_remote 不可用")
                ok, msg = fn(date_str, n)
            except Exception as e:
                ok, msg = False, f"微信推送失败：{str(e)[:150]}"
            with lock:
                inflight.discard(date_str)
            core.log("日报微信推送", msg, state="done" if ok else "error")
            if on_done is not None:
                self.root.after(0, lambda: on_done(ok, msg))
            elif not ok:
                self.root.after(0, lambda: messagebox.showerror("微信推送失败", msg))

        threading.Thread(target=job, daemon=True).start()
        return "微信推送：正在后台推送到微信…"

    def _open_daily_html(self, date_str, parent=None):
        try:
            hp = core.make_daily_report_html(date_str)
            platform_utils.open_path(hp)
            return hp
        except Exception as e:
            messagebox.showerror("HTML 日报", str(e), parent=parent or self.root)
            return None

    def _on_report_generated(self, date_str, n, source="手动生成",
                             already_pushed=False, push_ok=None, push_msg=None):
        """手动生成/重新生成/定时完成统一弹窗：含「打开 HTML 日报」与微信推送状态。"""
        win = tk.Toplevel(self.root)
        self._report_done_win = win
        win.title("日报已生成")
        win.geometry("540x310")
        win.minsize(500, 280)
        win.transient(self.root)
        win.configure(bg=CARD)
        self._dialog_icon(win)
        tk.Label(win, text=f"☀ {source}完成", bg=CARD, fg=FG,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w", padx=20, pady=(18, 4))
        tk.Label(win, text=f"{date_str} · 精选 {n} 条", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 10)).pack(anchor="w", padx=20)
        v_status = tk.StringVar(value="微信推送：准备中…")
        tk.Label(win, textvariable=v_status, bg=CARD, fg=FG, justify="left",
                 wraplength=490, font=("Microsoft YaHei UI", 9)).pack(
                     anchor="w", padx=20, pady=(12, 4))
        tk.Label(win, text="HTML 日报会在浏览器打开，标题链接可直接点击；"
                           "微信推送需先在「定时与推送设置」配置 Server酱 SendKey 等。",
                 bg=CARD, fg=MUTED, justify="left", wraplength=490,
                 font=("Microsoft YaHei UI", 8)).pack(anchor="w", padx=20)
        row = tk.Frame(win, bg=CARD)
        row.pack(side="bottom", fill="x", padx=20, pady=16)
        ttk.Button(row, text="打开 HTML 日报", style="Accent.TButton",
                   command=lambda: self._open_daily_html(date_str, parent=win)).pack(side="left")
        ttk.Button(row, text="查看日报预览",
                   command=lambda: (win.destroy(), self.view_report(date_str))).pack(side="left", padx=8)
        ttk.Button(row, text="关闭", command=win.destroy).pack(side="right")
        try:
            win.lift()
            win.focus_force()
        except Exception:
            pass
        if already_pushed:
            v_status.set(f"微信推送：{push_msg or '已处理'}")
            if push_ok is False:
                win.after(80, lambda: win.winfo_exists() and messagebox.showerror(
                    "微信推送失败", push_msg or "微信推送未成功", parent=win))
        else:
            def done(ok, msg):
                if win.winfo_exists():
                    v_status.set(f"微信推送：{msg}")
                if not ok:
                    messagebox.showerror("微信推送失败", msg,
                                         parent=win if win.winfo_exists() else self.root)
            v_status.set(self._maybe_push_report_wechat(date_str, n, on_done=done))
        return win

    def _show_toast_card(self, title, subtitle, extra=""):
        """右下角桌面通知卡片（不依赖系统通知权限，不会被静默吞掉）。"""
        try:
            toast = tk.Toplevel(self.root)
            toast.overrideredirect(True)
            toast.attributes("-topmost", True)
            toast.configure(bg="#0F172A")
            _s = getattr(self, "ui_scale", 1.0)
            W, H = int(430 * _s), int(176 * _s)
            sw = self.root.winfo_screenwidth()
            sh = self.root.winfo_screenheight()
            toast.geometry(f"{W}x{H}+{sw - W - 22}+{sh - H - 56}")

            inner = tk.Frame(toast, bg="#0F172A")
            inner.pack(fill="both", expand=True, padx=14, pady=10)
            tk.Label(inner, text=title, bg="#0F172A", fg="#93C5FD",
                     font=("Microsoft YaHei UI", 13, "bold"), anchor="w").pack(fill="x")
            tk.Label(inner, text=subtitle, bg="#0F172A", fg="white",
                     font=("Microsoft YaHei UI", 11), anchor="w").pack(fill="x", pady=(4, 2))
            if extra:
                tk.Label(inner, text=extra, bg="#0F172A", fg="#CBD5E1",
                         font=("Microsoft YaHei UI", 10), anchor="w").pack(fill="x")
            row = tk.Frame(inner, bg="#0F172A")
            row.pack(side="bottom", fill="x", pady=(8, 0))
            ttk.Button(row, text="查看日报", style="Accent.TButton",
                       command=lambda: (toast.destroy(), self.view_report())).pack(side="left")
            ttk.Button(row, text="稍后", command=toast.destroy).pack(side="right")
            toast.after(45000, lambda: toast.winfo_exists() and toast.destroy())
            toast.bind("<Button-1>", lambda e: (toast.destroy(), self.view_report()))
        except Exception:
            pass

    def _on_push_done(self, date_str, n, ok, msg):
        self.refresh_ui()
        if core.get_cfg().get("push_local", True):
            try:
                platform_utils.beep()
            except Exception:
                pass
            try:
                if self.root.state() == "iconic":
                    self._restore_window_smooth()
                else:
                    self.root.lift()
            except Exception:
                pass
            cfg = core.get_cfg()
            remote_enabled = bool(self._wechat_push_enabled(cfg)
                                  and (cfg.get("push_wechat_channel") or "").strip())
            extra = f"手机推送：{msg}" if remote_enabled else "已保存到本地日报目录，点击可查看原文链接"
            self._show_toast_card("☀ 今日 AI 热点日报已送达", f"{date_str} · 精选 {n} 条", extra)
        # 与手动生成/重新生成统一的完成弹窗（含「打开 HTML 日报」）；定时已推过，不重复推。
        self._on_report_generated(date_str, n, "定时生成", already_pushed=True,
                                  push_ok=ok, push_msg=msg)

    # ---------------- 数据与刷新 ----------------
    def query_articles(self):
        mode = self.v_filter.get()
        video_types = ",".join("?" * len(core.VIDEO_TYPES))
        if mode.startswith("精选"):
            where = "WHERE selected=1"
            params = ()
        elif mode.startswith("仅公众号"):
            where = "WHERE source_type='mp'"
            params = ()
        elif mode.startswith("社会热搜"):
            where = "WHERE source_type='social'"
            params = ()
        elif mode.startswith("视频热点"):
            where = f"WHERE source_type IN ({video_types})"
            params = core.VIDEO_TYPES
        elif mode.startswith("我的收藏"):
            where = "WHERE favorite=1"
            params = ()
        elif mode.startswith("未读"):
            where = "WHERE read_at IS NULL"
            params = ()
        elif mode.startswith("已读"):
            where = "WHERE read_at IS NOT NULL"
            params = ()
        elif mode.startswith("稍后读"):
            where = "WHERE coalesce(read_later,0)=1"
            params = ()
        elif mode.startswith("关键词"):
            where = "WHERE kw_hit IS NOT NULL AND kw_hit!=''"
            params = ()
        else:
            where = ""
            params = ()
        if mode.startswith("视频热点"):
            order = ("ORDER BY analyzed DESC, score DESC, heat DESC"
                     if self.v_sort.get() == "按评分优先" else "ORDER BY rowid DESC")
        elif mode.startswith("社会热搜"):
            order = ("ORDER BY analyzed DESC, ai_related DESC, score DESC, heat DESC"
                     if self.v_sort.get() == "按评分优先" else "ORDER BY rowid DESC")
        else:
            order = "ORDER BY score DESC, created_at DESC" if self.v_sort.get() == "按评分优先" else "ORDER BY rowid DESC"
        cols = ("id,score,source,title,published,url,summary,body,source_type,"
                "heat,analyzed,favorite,read_at,cover,coalesce(read_later,0)")
        kw = self.v_search.get().strip()
        conn = sqlite3.connect(core.DB_PATH, timeout=30)
        if kw:
            # v1.6.5 关键词搜索走全历史范围：不受当前视图/已读隐藏/LIMIT 500
            # 截断限制，历史文章（含已读、关键词订阅命中）都能搜到。
            # 旧版先按视图取 500 条再过滤，老文章根本进不了候选集。
            ids = None
            if search_trends is not None:
                try:
                    res = search_trends.search(core.DB_PATH, kw, limit=2000)
                    ids = {r["id"] for r in res.get("results", [])}
                except Exception:
                    ids = None
            if ids is not None:
                # 关键词订阅命中标记也算命中（kw_hit 含订阅词）
                try:
                    ids |= {r[0] for r in conn.execute(
                        "SELECT id FROM articles WHERE kw_hit LIKE ?",
                        (f"%{kw}%",)).fetchall()}
                except Exception:
                    pass
                rows = []
                id_list = list(ids)
                for i in range(0, len(id_list), 400):
                    chunk = id_list[i:i + 400]
                    rows.extend(conn.execute(
                        f"SELECT {cols} FROM articles "
                        f"WHERE id IN ({','.join('?' * len(chunk))}) {order}",
                        chunk).fetchall())
                if self.v_sort.get() == "按评分优先":
                    rows.sort(key=lambda r: -((r[1] or 0)))
                else:
                    rows.sort(key=lambda r: str(r[4] or ""), reverse=True)
            else:
                like = f"%{kw}%"
                rows = conn.execute(
                    f"SELECT {cols} FROM articles WHERE title LIKE ? OR source LIKE ? "
                    f"OR summary LIKE ? OR body LIKE ? OR coalesce(kw_hit,'') LIKE ? "
                    f"{order} LIMIT 2000",
                    (like, like, like, like, like)).fetchall()
        else:
            # v1.6.4 已看过移出主页：精选/全部/热搜/视频/公众号/关键词视图隐藏已读，
            # 收藏与稍后读豁免（不误删）；收藏/未读/已读/稍后读视图本身不隐藏。
            if core.get_cfg().get("hide_viewed", True) and not mode.startswith(
                    ("我的收藏", "未读", "已读", "稍后读")):
                hide = ("(read_at IS NULL OR coalesce(favorite,0)=1 "
                        "OR coalesce(read_later,0)=1)")
                where = f"{where} AND {hide}" if where else f"WHERE {hide}"
            rows = conn.execute(
                f"SELECT {cols} FROM articles {where} {order} LIMIT 500",
                params).fetchall()
        conn.close()
        # v1.6.0 来源质量降权：按评分排序时乘来源权重（样本不足不降权）
        if self.v_sort.get() == "按评分优先":
            try:
                weights = {q["source"]: q["weight"] for q in core.source_quality()}
                rows.sort(key=lambda r: -((r[1] or 0) * weights.get(r[2], 1.0)))
            except Exception:
                pass
        rows = rows[:400]
        self._page_total = len(rows)
        size = getattr(self, "_page_size", 10) or 10
        page = max(0, min(getattr(self, "_page", 0),
                          max(0, (len(rows) - 1) // size)))
        self._page = page
        return rows[page * size:(page + 1) * size]

    def set_view(self, value):
        """切换顶部视图（分段控件）。"""
        self._page = 0
        self.v_filter.set(value)
        self._sync_view_buttons()
        self.refresh_articles(force=True)

    def _sync_view_buttons(self):
        cur = self.v_filter.get()
        for btn, value in getattr(self, "_view_buttons", []):
            active = (value == cur)
            btn.configure(bg=SOFT_BLUE if active else CARD,
                          fg=ACCENT if active else MUTED)

    def refresh_ui(self):
        # v1.6.5 单例刷新链：外部调用先取消旧定时，避免恢复窗口/弹窗后
        # 叠加多条 2 秒刷新链反复重建列表（黑闪/闪烁帮凶）。
        if getattr(self, "_refresh_after", None):
            try:
                self.root.after_cancel(self._refresh_after)
            except Exception:
                pass
            self._refresh_after = None
        try:
            st = dict(core.STATUS)
            conn = sqlite3.connect(core.DB_PATH, timeout=30)
            total = conn.execute("SELECT count(*) FROM articles").fetchone()[0]
            sel = conn.execute("SELECT count(*) FROM articles WHERE selected=1").fetchone()[0]
            mp_n = conn.execute("SELECT count(*) FROM mps").fetchone()[0]
            conn.close()
            st_cn = STATE_CN.get(st["state"], st["state"])
            self.v_state.set(st_cn)
            _step = (st.get("step", "") + " " + str(st.get("detail", ""))).strip()
            if "书架" in _step and ("失败" in _step or "错误" in _step):
                _step = "书架同步失败（不影响免登录添加公众号）"
            elif len(_step) > 42:
                _step = _step[:42] + "…"
            self.v_step.set(_step or "-")
            self.v_cnt.set(f"{sel} / {total}")
            self.v_src.set(f"{mp_n} / {len(core.load_json(core.SOURCES_PATH, []))}")
            if st["state"] == "running":
                if not self._pbar_running:
                    self.pbar.start(60)
                    self._pbar_running = True
                self.lbl_running_hint.configure(text=st.get("step", "正在采集…"), fg=ACCENT)
            else:
                if self._pbar_running:
                    self.pbar.stop()
                    self._pbar_running = False
                mode_cn = f"每天 {core.get_cfg().get('daily_time', '08:00')} 推送" if core.get_cfg().get("schedule_mode", "daily") == "daily" else "间隔循环模式"
                self.lbl_running_hint.configure(text=f"状态：{st_cn} ｜ {mode_cn}", fg=MUTED)
            if self.next_run_ts:
                rem = max(0, int(self.next_run_ts - time.time()))
                if core.get_cfg().get("schedule_mode", "daily") == "daily":
                    hrs, mins = rem // 3600, (rem % 3600) // 60
                    self.v_next.set(f"{hrs} 小时 {mins} 分后")
                else:
                    self.v_next.set(f"{rem // 60} 分 {rem % 60} 秒后")

            if os.path.exists(core.LOG_PATH):
                with open(core.LOG_PATH, encoding="utf-8", errors="ignore") as f:
                    lines = f.readlines()[-80:]
                content = "".join(lines)
                if content != self._last_log_text:
                    self._last_log_text = content
                    if getattr(self, "_log_text_widget", None) is not None:
                        self._refresh_log_text()

            self.refresh_articles()
            try:
                for a in core.pop_keyword_alerts()[:3]:
                    self._show_toast_card("🔔 关键词命中", a.get("kw", ""),
                                          (a.get("title", "") or "")[:60])
            except Exception:
                pass
        except Exception:
            pass
        self._refresh_after = self.root.after(2000, self.refresh_ui)

    def refresh_articles(self, force=False):
        rows = self.query_articles()
        sel = self.tree.selection()
        cur_iid = sel[0] if sel else None
        self.art_map = {r[0]: r for r in rows}
        existing = set(self.tree.get_children())
        want = {r[0] for r in rows}
        total = getattr(self, "_page_total", len(rows))
        self.lbl_count.configure(text=f"共 {total} 条")
        if hasattr(self, "_page_lbl"):
            size = getattr(self, "_page_size", 10) or 10
            pages = max(1, (total + size - 1) // size)
            self._page_lbl.configure(
                text=f"第 {self._page + 1}/{pages} 页 · 每页 {size} 条")
        try:
            if rows:
                self.lbl_empty.place_forget()
            else:
                self.lbl_empty.place(relx=0.5, rely=0.45, anchor="center")
        except Exception:
            pass
        if force or existing != want:
            self.tree.delete(*self.tree.get_children())
            for i, r in enumerate(rows):
                is_video = r[8] in core.VIDEO_TYPES
                base = video_core.fmt_heat(r[9]) if is_video else f"{r[1]:.1f}"
                shown = f"{base} {heat_bar(r[1], r[9])}"
                badge = TYPE_LABELS.get(r[8], "资讯")
                fav = "★ " if len(r) > 11 and r[11] else ""
                unread = "● " if len(r) > 12 and not r[12] else ""
                tags = ["odd" if i % 2 == 0 else "even"]
                if len(r) > 12 and r[12]:
                    tags.append("read")
                if (r[1] or 0) >= 8.5:
                    tags.append("hot")
                self.tree.insert("", "end", iid=r[0], values=(
                    shown, f"[{badge}] {r[2]}", f"{unread}{fav}{r[3]}",
                    core.fmt_pub_display(r[4])), tags=tuple(tags))
            if cur_iid and cur_iid in want:
                self.tree.selection_set(cur_iid)
                self.tree.see(cur_iid)
            elif not cur_iid and rows:
                # 程序自动选中不算看过：selection_set 会触发 <<TreeviewSelect>>
                # 事件回调 on_select，必须抑制标记，否则第一条被误标已读移出
                self._suppress_viewed = True
                self.tree.selection_set(rows[0][0])
                self.on_select(mark_viewed=False)
                self.root.after(150, lambda: setattr(self, "_suppress_viewed", False))
        if getattr(self, "v_card", None) is not None and self.v_card.get():
            if getattr(self, "_tree_sb", None) is not None:
                self._tree_sb.pack_forget()  # 卡片模式隐藏列表滚动条，免右侧白条
            self._render_cards(rows)
        else:
            if getattr(self, "_card_frame", None) is not None:
                self._card_frame.place_forget()
                self._card_sig = None
            if getattr(self, "_tree_sb", None) is not None and not self._tree_sb.winfo_ismapped():
                self._tree_sb.pack(side="right", fill="y", padx=(0, 12), pady=(0, 14))

    def _mark_viewed(self, row_id, refresh_delay=None):
        """v1.6.4 标记已看过并移出主页（收藏/稍后读豁免隐藏，可在✓已读恢复）。"""
        if not row_id:
            return
        try:
            core.set_article_flag(row_id, read=True)
        except Exception:
            return
        if refresh_delay is not None and core.get_cfg().get("hide_viewed", True):
            if getattr(self, "_viewed_refresh_after", None):
                try:
                    self.root.after_cancel(self._viewed_refresh_after)
                except Exception:
                    pass
            self._viewed_refresh_after = self.root.after(
                refresh_delay, lambda: self.refresh_articles(force=True))

    def restore_unread(self):
        """把已读条目恢复到主页（标为未读）。"""
        r = self.cur_row
        if not r:
            return
        core.set_article_flag(r[0], read=False)
        self.refresh_articles(force=True)

    def on_select(self, _event=None, mark_viewed=False):  # 默认不标记：程序选中也触发此回调
        sel = self.tree.selection()
        if not sel:
            return
        r = self.art_map.get(sel[0])
        if not r:
            return
        self.cur_row = r
        try:
            if getattr(self, "_suppress_viewed", False):
                mark_viewed = False
            if mark_viewed and len(r) > 12 and not r[12]:
                # 单击查看详情也算看过：延迟移出主页，先让详情停留可读
                self._mark_viewed(r[0], refresh_delay=2500)
            if hasattr(self, "btn_fav"):
                self.btn_fav.configure(text="★ 已收藏" if len(r) > 11 and r[11] else "☆ 收藏")
        except Exception:
            pass
        _, score, source, title, published, url, summary, body = r[:8]
        source_type = r[8] if len(r) > 8 else ""
        heat = r[9] if len(r) > 9 else 0
        self.d_title.configure(text=title or "")
        if source_type in core.VIDEO_TYPES:
            kind = {"video": "热门视频", "video_topic": "抖音热点话题", "hot_news": "全网热榜新闻"}.get(source_type, "视频热点")
            rel = f"　AI 相关度：{score:.1f}" if len(r) > 10 and r[10] else ""
            meta = f"来源：{source}　｜　类型：{kind}　｜　热度：{video_core.fmt_heat(heat)}{rel}"
        else:
            meta = f"来源：{source}　｜　评分：{score:.1f}"
        self.d_meta.configure(text=meta + f"    ｜    时间：{core.fmt_pub_display(published)}")
        if source_type in core.VIDEO_TYPES:
            sum_txt = summary.strip() if summary else "（该条尚未生成视频摘要，可先点「抓取视频热点」生成）"
        else:
            sum_txt = summary.strip() if summary else "（该条尚未生成 AI 摘要，可查看下方原文内容节选或点击「打开原文」）"
        self.d_sum.configure(state="normal")
        self.d_sum.delete("1.0", "end")
        self.d_sum.insert("end", sum_txt)
        self.d_sum.configure(state="disabled")

        body_txt = (body or "").strip()
        if source_type in core.VIDEO_TYPES and url:
            body_txt = f"视频/话题链接：{url}\n\n" + body_txt
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("end", body_txt[:1600] if body_txt else "（暂无正文节选，双击列表或点击「打开原文」查看完整文章）")
        self.detail.configure(state="disabled")

    def _on_motion(self, event):
        """v1.6.5 悬停只展示摘要总结：停稳 800ms 才出浮层，快速划过不闪；
        已显示时换行也要等停稳才切换内容，旧浮层保持稳定不跟手刷新；
        悬停不标已读、不移出主页。"""
        row_id = self.tree.identify_row(event.y)
        if getattr(self, "_tip_row", None) == row_id and (self._tip or self._tip_after):
            return  # 同一行：浮层/待显示保持不变
        if self._tip_after:
            try:
                self.root.after_cancel(self._tip_after)
            except Exception:
                pass
            self._tip_after = None
        self._tip_row = row_id
        if not row_id:
            self._hide_tip()
            return
        x, y = event.x_root, event.y_root
        self._tip_after = self.root.after(
            HOVER_TIP_DELAY_MS, lambda: self._show_tip(row_id, x, y))

    def _show_tip(self, row_id, x, y):
        self._tip_after = None
        if getattr(self, "_tip_row", None) != row_id:
            return  # 鼠标已移走，防抖取消
        r = self.art_map.get(row_id)
        if not r or not self.root.winfo_exists():
            return
        if self._tip:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None
        tip = tk.Toplevel(self.root)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        frame = tk.Frame(tip, bg=TIP_BG, highlightbackground=TIP_FG, highlightthickness=1)
        frame.pack()
        # 只展示摘要总结（不重复标题），无摘要时给明确提示
        s = (r[6] or "").strip()[:320] or "暂无摘要总结，双击打开原文查看。"
        tk.Label(frame, text=s, bg=TIP_BG, fg=FG,
                 font=("Microsoft YaHei UI", 9), wraplength=520,
                 justify="left").pack(anchor="w", padx=10, pady=8)
        tip.geometry(f"+{x + 14}+{y + 16}")
        self._tip = tip
        self._tip_row = row_id
        # 注意：悬停不调用 _mark_viewed，已读仅明确操作触发

    def _hide_tip(self):
        if self._tip_after:
            try:
                self.root.after_cancel(self._tip_after)
            except Exception:
                pass
            self._tip_after = None
        self._tip_row = None
        if self._tip:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None


    # ---------------- v1.5.3：卡片视图/源管理/健康/周报 ----------------
    def _render_cards(self, rows):
        # 签名未变不重绘：refresh_ui 每 2 秒调用，旧版全量销毁重建导致右侧白条闪烁
        sig = (self.theme, getattr(self, "_density", "comfort"),
               tuple((r[0], r[1], r[3], r[11] if len(r) > 11 else 0)
                     for r in rows))  # v1.6.5 分页后每页最多 10/20/50
        if getattr(self, "_card_sig", None) == sig and getattr(self, "_card_frame", None) is not None:
            self._card_frame.place(x=8, y=52, relwidth=0.985, relheight=0.92)
            self._card_frame.lift()
            return
        # 内容变化/切视图时回到顶部，避免旧滚动位置留下上方空洞（收藏页实测）
        if getattr(self, "_card_canvas", None) is not None:
            try:
                self._card_canvas.yview_moveto(0)
            except Exception:
                pass
        self._card_sig = sig
        if getattr(self, "_card_frame", None) is None:
            fr = tk.Frame(self._left_panel, bg=CARD)
            cv = tk.Canvas(fr, bg=CARD, highlightthickness=0, bd=0)
            sb = ttk.Scrollbar(fr, orient="vertical", command=cv.yview)
            inner = tk.Frame(cv, bg=CARD)
            inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
            win_id = cv.create_window((0, 0), window=inner, anchor="nw")
            # inner 宽度跟随画布，避免右侧露出未填充白条
            def _sync_inner_width(e, _cv=cv, _id=win_id):
                if abs(_cv.itemcget(_id, "width") and int(float(_cv.itemcget(_id, "width"))) - e.width) > 2:
                    _cv.itemconfigure(_id, width=e.width)
            cv.bind("<Configure>", _sync_inner_width)
            cv.configure(yscrollcommand=sb.set)
            cv.pack(side="left", fill="both", expand=True)
            sb.pack(side="right", fill="y")
            self._card_frame, self._card_inner, self._card_canvas = fr, inner, cv
        for w in self._card_inner.winfo_children():
            w.destroy()
        self._card_inner.grid_rowconfigure(0, weight=0)
        try:
            self._card_canvas.yview_moveto(0)
            self._card_canvas.xview_moveto(0)
        except Exception:
            pass
        self._card_frame.place(x=8, y=52, relwidth=0.985, relheight=0.92)
        self._card_frame.lift()
        self._card_inner.columnconfigure(0, weight=1, uniform="cards")
        self._card_inner.columnconfigure(1, weight=1, uniform="cards")
        compact = getattr(self, "_density", "comfort") == "compact"
        head_h = 40 if compact else 64
        for i, r in enumerate(rows):
            card = tk.Frame(self._card_inner, bg=CARD, highlightbackground=BORDER,
                            highlightthickness=1, cursor="hand2")
            card.grid(row=i // 2, column=i % 2, sticky="nsew",
                      padx=4 if compact else 6, pady=4 if compact else 6)
            self._card_inner.columnconfigure(i % 2, weight=1, uniform="cards")
            color = TYPE_COLORS.get(r[8], ACCENT)
            head = tk.Canvas(card, height=head_h, bg=color, highlightthickness=0)
            head.pack(fill="x")
            head.create_text(14, head_h // 2 - 8, text=(r[2] or "热点")[:12], anchor="w",
                             fill="white", font=("Microsoft YaHei UI", 11, "bold"))
            head.create_text(14, head_h - 12,
                             text=TYPE_LABELS.get(r[8], "资讯"),
                             anchor="w", fill="white", font=("Microsoft YaHei UI", 8))
            if len(r) > 13 and r[13] and i < 24:
                self._load_cover_async(head, r[13], head_h,
                                       (r[2] or "热点")[:12],
                                       TYPE_LABELS.get(r[8], "资讯"))
            tk.Label(card, text=r[3], bg=CARD, fg=FG, wraplength=300, justify="left",
                     font=("Microsoft YaHei UI", 9 if compact else 10, "bold")).pack(
                         anchor="w", padx=12, pady=(5 if compact else 8, 2))
            tk.Label(card, text=f"{r[1]:.1f} 分 · {core.fmt_pub_display(r[4])}", bg=CARD, fg=MUTED,
                     font=("Microsoft YaHei UI", 8)).pack(anchor="w", padx=12,
                                                         pady=(0, 6 if compact else 10))
            def _pick(_e=None, rid=r[0]):
                if rid in self.art_map:
                    self.cur_row = self.art_map[rid]
                    try:
                        self.tree.selection_set(rid)
                    except Exception:
                        pass
                    self.on_select(mark_viewed=False)  # v1.6.5 单击不标已读
            def _open(_e=None, rid=r[0]):
                _pick()
                self.open_url()
                return "break"
            # 绑到卡片全部子控件：旧版只绑 card/head，标题/元信息 Label 覆盖区域双击被吞
            stack = [card]
            while stack:
                w = stack.pop()
                w.bind("<Button-1>", _pick)
                w.bind("<Double-1>", _open)
                stack.extend(w.winfo_children())

    def _load_cover_async(self, head, cover_url, head_h, source="", kind=""):
        """v1.6.0 真实封面：后台下载缓存+Pillow 缩略图，失败保留色块占位，不阻塞 UI。"""
        if media_tools is None:
            return
        cached = self._cover_imgs.get(cover_url)
        if cached is not None:  # 已加载封面同步绘制，卡片重建不闪烁
            head.create_image(0, 0, image=cached, anchor="nw")
            head.create_rectangle(0, head_h - 24, 360, head_h,
                                  fill="#000000", stipple="gray50", outline="")
            head.create_text(14, head_h - 12, text=f"{source} · {kind}", anchor="w",
                             fill="white", font=("Microsoft YaHei UI", 9, "bold"))
            return
        cache_dir = os.path.join(core.DATA_DIR, "covers")
        def work():
            try:
                path = media_tools.download_cover(cover_url, cache_dir)
                if not path:
                    return
                img = media_tools.load_cover_thumbnail(path, 360, head_h)
                if img is None:
                    return
                def show():
                    try:
                        from PIL import ImageTk
                        photo = ImageTk.PhotoImage(img)
                        self._cover_imgs[cover_url] = photo
                        if head.winfo_exists():
                            head.create_image(0, 0, image=photo, anchor="nw")
                            head.create_rectangle(0, head_h - 24, 360, head_h,
                                                  fill="#000000", stipple="gray50", outline="")
                            head.create_text(14, head_h - 12, text=f"{source} · {kind}",
                                             anchor="w", fill="white",
                                             font=("Microsoft YaHei UI", 9, "bold"))
                    except Exception:
                        pass
                self.root.after(0, show)
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def _planner(self):
        if planner_core is None:
            return None
        return planner_core.Planner(os.path.join(core.DATA_DIR, "planner.db"))

    def article_to_todo(self):
        r, store = self.cur_row, self._planner()
        if not r or store is None:
            return
        today = core.now_cst().strftime("%Y-%m-%d")
        store.add_todo(f"阅读：{r[3]}", due_date=today, priority="中",
                       source_link=r[5] or "")
        messagebox.showinfo("今日待办", "已加入今日待办，点顶部「📅 待办日历」查看。")

    def _festival_check(self):
        """v1.6.0 节日弹窗：当天节日弹一次（可关），临近 3 天节日状态条提醒。"""
        if planner_core is None or not core.get_cfg().get("festival_popup", True):
            return
        try:
            today = core.now_cst().date()
            todays = planner_core.holidays_on(today)
            shown = core.get_cfg().get("festival_shown", "")
            if todays and shown != today.isoformat():
                core.save_cfg({"festival_shown": today.isoformat()})
                name = todays[0].get("name", "节日") if isinstance(todays[0], dict) else str(todays[0])
                self.show_festival_card(name, today.isoformat())
                return
            upcoming = planner_core.upcoming_holidays(3)
            if upcoming:
                first = upcoming[0]
                name = first.get("name", "") if isinstance(first, dict) else str(first)
                self.lbl_running_hint.configure(text=f"🎉 临近节日：{name}", fg=ACCENT)
        except Exception:
            pass


    # ---------------- v1.6.2 节日卡片（破框主体 + 主题融合 + 大关闭钮） ----------------
    def show_festival_card(self, name, date_str="", preview=False):
        """节日卡片 v1.6.2：去方正——主体圆形羽化裁切、右上溢出破框，
        背景与当前主题渐变融合；极简构图只留主体 + 节日大字 + 关闭钮，
        右上角大号圆形关闭按钮高对比一眼可见。图片失败/无 Pillow 降级
        主题渐变圆 + 主体字形；特效可关，当天只弹一次在 _festival_check。"""
        import math as _math
        import random as _random
        meta = festival_cards.card_for(name) if festival_cards else {
            "name": name, "effect": "sparkle", "colors": (ACCENT, "#F59E0B"),
            "image": "", "author": "", "license": "", "slug": "festival",
            "subject": "🎉", "focus": (0.5, 0.5)}
        greet = planner_core.festival_greeting(name) if planner_core else f"{name}快乐！"
        off_note = ""
        if planner_core and date_str:
            try:
                from datetime import date as _d
                for e in planner_core.holidays_on(_d.fromisoformat(date_str)):
                    if e.get("kind") == "off":
                        off_note = "今天放假，好好休息"
                    elif e.get("kind") == "workday":
                        off_note = "今天调休上班，辛苦了"
            except Exception:
                pass
        _s = getattr(self, "ui_scale", 1.0)
        W, H = int(560 * _s), int(620 * _s)
        win = tk.Toplevel(self.root)
        win.title(f"{name}" + ("（预览）" if preview else ""))
        win.attributes("-topmost", True)
        win.resizable(False, False)
        cv = tk.Canvas(win, width=W, height=H, highlightthickness=0, bd=0)
        cv.pack(fill="both", expand=True)
        state = {"img": None, "img2": None, "fx": bool(core.get_cfg().get("festival_fx", True)),
                 "parts": [], "alive": True, "hover_close": False}
        # 主体圆：右上溢出窗口边缘（破框），卫星小圆左下交叠
        CX, CY, R = int(W * 0.70), int(205 * _s), int(185 * _s)
        SX, SY, SR = int(W * 0.34), int(360 * _s), int(58 * _s)
        CLOSE_C = (W - int(44 * _s), int(44 * _s))
        CLOSE_R = int(25 * _s)

        def pal():
            return THEMES.get(self.theme, THEMES["light"])

        def pill(x, y, text, tag, fill, fg):
            fnt = ("Microsoft YaHei UI", max(9, int(10 * _s)))
            tw = int(16 * _s) + len(text) * int(13 * _s)
            r = int(15 * _s)
            cv.create_oval(x, y - r, x + 2 * r, y + r, fill=fill, outline="", tags=tag)
            cv.create_oval(x + tw - 2 * r, y - r, x + tw, y + r, fill=fill,
                           outline="", tags=tag)
            cv.create_rectangle(x + r, y - r, x + tw - r, y + r, fill=fill,
                                outline="", tags=tag)
            cv.create_text(x + tw / 2, y, text=text, fill=fg, font=fnt, tags=tag)
            return tw

        def draw():
            if not state["alive"] or not win.winfo_exists():
                return
            p = pal()
            cv.configure(bg=p["BG"])
            cv.delete("scene")
            # 背景：主题 BG -> CARD 纵向渐变 + 柔和色晕（与主题融合，无硬边框）
            for i in range(40):
                cv.create_rectangle(0, H * i / 40, W, H * (i + 1) / 40 + 1,
                                    fill=_mix(p["BG"], p["CARD"], i / 39),
                                    outline="", tags="scene")
            halo = _mix(p["BG"], meta["colors"][1], 0.15)
            cv.create_oval(CX - R - 46 * _s, CY - R - 46 * _s,
                           CX + R + 46 * _s, CY + R + 46 * _s,
                           fill=halo, outline="", tags="scene")
            cv.create_oval(-90 * _s, H - 210 * _s, 190 * _s, H + 70 * _s,
                           fill=_mix(p["BG"], p["ACCENT"], 0.16),
                           outline="", tags="scene")
            # 破框装饰环：断开的弧 + 点阵，环绕主体圆并伸出画面
            for start, extent, col, wd in ((18, 118, meta["colors"][1], 5),
                                           (196, 74, p["ACCENT"], 3)):
                rr = R + int(16 * _s)
                cv.create_arc(CX - rr, CY - rr, CX + rr, CY + rr, start=start,
                              extent=extent, style="arc", outline=col,
                              width=max(2, int(wd * _s)), tags="scene")
            for k in range(9):
                a = _math.radians(150 + k * 13)
                rr = R + int(34 * _s)
                x, y = CX + rr * _math.cos(a), CY - rr * _math.sin(a)
                r = (5 - k * 0.35) * _s
                cv.create_oval(x - r, y - r, x + r, y + r,
                               fill=meta["colors"][1], outline="", tags="scene")
            # 主体阴影 + 圆形羽化图（或渐变降级圆）
            cv.create_oval(CX - R + 10 * _s, CY - R + 16 * _s,
                           CX + R + 10 * _s, CY + R + 16 * _s,
                           fill=_mix(p["BG"], "#000000", 0.18), outline="",
                           tags="scene")
            if state["img"] is not None:
                cv.create_image(CX, CY, image=state["img"], tags="scene")
            else:
                for i in range(24):
                    rr = R * (1 - i / 24)
                    cv.create_oval(CX - rr, CY - rr, CX + rr, CY + rr,
                                   fill=_mix(meta["colors"][0], meta["colors"][1], i / 23),
                                   outline="", tags="scene")
                cv.create_text(CX - int(30 * _s), CY, text=meta.get("subject", "🎉"),
                               font=("Microsoft YaHei UI", int(92 * _s)), tags="scene")
            # 卫星小圆（同图放大裁切/主题色）压在主体左下，强化破框层次
            cv.create_oval(SX - SR + 6 * _s, SY - SR + 9 * _s,
                           SX + SR + 6 * _s, SY + SR + 9 * _s,
                           fill=_mix(p["BG"], "#000000", 0.15), outline="",
                           tags="scene")
            if state["img2"] is not None:
                cv.create_image(SX, SY, image=state["img2"], tags="scene")
            else:
                cv.create_oval(SX - SR, SY - SR, SX + SR, SY + SR,
                               fill=_mix(p["CARD"], meta["colors"][1], 0.45),
                               outline="", tags="scene")
                cv.create_text(SX, SY, text=meta.get("subject", "🎉"),
                               font=("Microsoft YaHei UI", int(34 * _s)), tags="scene")
            cv.create_arc(SX - SR - 8 * _s, SY - SR - 8 * _s,
                          SX + SR + 8 * _s, SY + SR + 8 * _s, start=40, extent=200,
                          style="arc", outline=meta["colors"][1],
                          width=max(2, int(3 * _s)), tags="scene")
            # 极简文字：节日大字 + 日期/祝福小字 + 署名
            tx = int(46 * _s)
            cv.create_text(tx, int(452 * _s), anchor="w", text=name, fill=p["FG"],
                           font=("Microsoft YaHei UI", int(46 * _s), "bold"),
                           tags="scene")
            cv.create_line(tx + 2, int(492 * _s), tx + int(74 * _s), int(492 * _s),
                           fill=meta["colors"][1], width=max(3, int(5 * _s)),
                           tags="scene")
            sub = " · ".join(x for x in (date_str, off_note) if x)
            if sub:
                cv.create_text(tx, int(516 * _s), anchor="w", text=sub,
                               fill=p["MUTED"],
                               font=("Microsoft YaHei UI", int(10 * _s)), tags="scene")
            cv.create_text(tx, int(534 * _s), anchor="w", text=greet, fill=p["FG"],
                           width=int(W - 92 * _s),
                           font=("Microsoft YaHei UI", int(12 * _s)), tags="scene")
            attr = festival_cards.attribution(meta) if festival_cards else ""
            if attr:
                cv.create_text(tx, H - int(16 * _s), anchor="w", text=attr,
                               fill=p["MUTED"],
                               font=("Microsoft YaHei UI", 7), tags="scene")
            # 底部小药丸：特效开关 / 不再弹出（预览时只留特效）
            bx = tx
            bx += pill(bx, H - int(44 * _s),
                       "特效：开" if state["fx"] else "特效：关", "fxpill",
                       _mix(p["CARD"], p["ACCENT"], 0.16), p["FG"]) + int(12 * _s)
            if not preview:
                pill(bx, H - int(44 * _s), "不再弹出", "nopill",
                     _mix(p["CARD"], p["FG"], 0.10), p["MUTED"])
            cv.tag_raise("fx")
            draw_close()

        def draw_close():
            cv.delete("close")
            p = pal()
            cx, cy = CLOSE_C
            r = CLOSE_R + (int(3 * _s) if state["hover_close"] else 0)
            # 白色描边光晕 + 高对比红底 + 粗白 ×，任何主题/图片上都醒目
            cv.create_oval(cx - r - 4 * _s, cy - r - 4 * _s,
                           cx + r + 4 * _s, cy + r + 4 * _s,
                           fill="#FFFFFF", outline="", tags="close")
            cv.create_oval(cx - r, cy - r, cx + r, cy + r,
                           fill="#D92D20" if not state["hover_close"] else "#B42318",
                           outline="", tags="close")
            d = int(r * 0.42)
            for x1, y1, x2, y2 in ((cx - d, cy - d, cx + d, cy + d),
                                   (cx - d, cy + d, cx + d, cy - d)):
                cv.create_line(x1, y1, x2, y2, fill="#FFFFFF",
                               width=max(3, int(4 * _s)), capstyle="round",
                               tags="close")
            cv.tag_raise("close")

        def _circle_photo(path, diam, zoom=1.0):
            from PIL import Image, ImageDraw, ImageFilter, ImageTk
            im = Image.open(path).convert("RGB")
            fx, fy = meta.get("focus", (0.5, 0.5))
            side = int(min(im.width, im.height) / zoom)
            cxp, cyp = int(im.width * fx), int(im.height * fy)
            x0 = max(0, min(im.width - side, cxp - side // 2))
            y0 = max(0, min(im.height - side, cyp - side // 2))
            im = im.crop((x0, y0, x0 + side, y0 + side)).resize(
                (diam, diam), Image.LANCZOS)
            mask = Image.new("L", (diam, diam), 0)
            ImageDraw.Draw(mask).ellipse((2, 2, diam - 3, diam - 3), fill=255)
            mask = mask.filter(ImageFilter.GaussianBlur(max(2, diam // 60)))
            out = Image.new("RGBA", (diam, diam), (0, 0, 0, 0))
            out.paste(im, (0, 0))
            out.putalpha(mask)
            return ImageTk.PhotoImage(out)

        def apply_image(path):
            try:
                state["img"] = _circle_photo(path, R * 2)
                state["img2"] = _circle_photo(path, SR * 2, zoom=1.9)
                self._festival_imgs[meta["slug"]] = (state["img"], state["img2"])
                draw()
            except Exception:
                pass

        draw()
        _cache = os.path.join(core.DATA_DIR, "festival")
        _cached = (festival_cards.cache_path(meta, _cache)
                   if festival_cards and meta.get("image") else "")
        if _cached and os.path.isfile(_cached):
            apply_image(_cached)
        elif festival_cards and meta.get("image"):
            _done = {}
            def load_img():
                _done["path"] = festival_cards.ensure_image(name, _cache)
            threading.Thread(target=load_img, daemon=True).start()
            def _poll_img(n=0):
                if not state["alive"] or not win.winfo_exists():
                    return
                if "path" in _done:
                    if _done["path"]:
                        apply_image(_done["path"])
                elif n < 60:
                    win.after(300, lambda: _poll_img(n + 1))
            win.after(300, _poll_img)
        # 粒子特效：全画布轻量漂浮，与破框主体融合，约 6 秒后停
        fx_colors = {"fireworks": ["#F59E0B", "#F87171", "#60A5FA"],
                     "snow": ["#FFFFFF", "#BAE6FD"], "petals": ["#F9A8D4", "#FDE68A"],
                     "lanterns": ["#FBBF24", "#F87171"], "stars": ["#FDE68A", "#FFFFFF"],
                     "leaves": ["#4ADE80", "#FDE68A"], "dew": ["#7DD3FC", "#A7F3D0"],
                     "sparkle": ["#FDE68A", "#FFFFFF"]}
        palette = fx_colors.get(meta["effect"], fx_colors["sparkle"])
        glyph = {"snow": "❄", "petals": "🌸", "lanterns": "🏮",
                 "leaves": "🍃", "stars": "✦", "dew": "💧"}.get(meta["effect"], "✦")
        for _ in range(22):
            state["parts"].append({
                "x": _random.uniform(6, W - 6), "y": _random.uniform(-H, H),
                "v": _random.uniform(0.5, 1.5) * _s, "ph": _random.uniform(0, 6.28),
                "c": _random.choice(palette), "r": _random.uniform(1.6, 3.2) * _s})
        ticks = {"n": 0}
        def animate():
            if not state["alive"] or not win.winfo_exists():
                return
            cv.delete("fx")
            if state["fx"] and ticks["n"] < 180:
                for pt in state["parts"]:
                    pt["y"] += pt["v"]; pt["ph"] += 0.08
                    x = pt["x"] + 6 * _s * _math.sin(pt["ph"])
                    if pt["y"] > H + 8:
                        pt["y"] = -8; pt["x"] = _random.uniform(6, W - 6)
                    if meta["effect"] in ("snow", "petals", "lanterns", "leaves", "dew"):
                        cv.create_text(x, pt["y"], text=glyph, fill=pt["c"],
                                       font=("Microsoft YaHei UI", int(10 * _s)),
                                       tags="fx")
                    else:
                        r = pt["r"]
                        cv.create_oval(x - r, pt["y"] - r, x + r, pt["y"] + r,
                                       fill=pt["c"], outline="", tags="fx")
                ticks["n"] += 1
                cv.tag_raise("close")
                win.after(33, animate)
        animate()

        def _close():
            state["alive"] = False
            if _on_theme in self._theme_listeners:
                self._theme_listeners.remove(_on_theme)
            win.destroy()

        def _on_theme():
            if state["alive"] and win.winfo_exists():
                draw()
        self._theme_listeners.append(_on_theme)

        def _hit(x, y):
            cx, cy = CLOSE_C
            return (x - cx) ** 2 + (y - cy) ** 2 <= (CLOSE_R + 8 * _s) ** 2

        def on_click(e):
            if _hit(e.x, e.y):
                _close()
                return
            for tag in cv.gettags(cv.find_closest(e.x, e.y)[0]):
                if tag == "fxpill":
                    state["fx"] = not state["fx"]
                    core.save_cfg({"festival_fx": state["fx"]})
                    ticks["n"] = 0
                    draw()
                    if state["fx"]:
                        animate()
                    else:
                        cv.delete("fx")
                    return
                if tag == "nopill":
                    core.save_cfg({"festival_popup": False})
                    _close()
                    return

        def on_motion(e):
            hov = _hit(e.x, e.y)
            cv.configure(cursor="hand2" if hov else "")
            if hov != state["hover_close"]:
                state["hover_close"] = hov
                draw_close()
        cv.bind("<Button-1>", on_click)
        cv.bind("<Motion>", on_motion)
        win.bind("<Escape>", lambda e: _close())
        win.protocol("WM_DELETE_WINDOW", _close)
        win.update_idletasks()
        x = (win.winfo_screenwidth() - W) // 2
        y = max(30, (win.winfo_screenheight() - H) // 3)
        win.geometry(f"{W}x{H}+{x}+{y}")
        return win


    def festival_preview_dialog(self):
        """节日卡片预览：逐个节日点开看图片+特效，方便实验。"""
        win = tk.Toplevel(self.root)
        win.title("🎉 节日卡片预览")
        win.configure(bg=BG)
        tk.Label(win, text="点节日名预览卡片弹窗（图片首次需联网下载缓存，之后离线可用）",
                 bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(
                     anchor="w", padx=18, pady=(14, 8))
        grid = tk.Frame(win, bg=BG)
        grid.pack(fill="both", expand=True, padx=18, pady=(0, 16))
        names = festival_cards.PREVIEW_FESTIVALS if festival_cards else []
        for i, nm in enumerate(names):
            meta = festival_cards.card_for(nm)
            fr = tk.Frame(grid, bg=CARD, highlightbackground=BORDER,
                          highlightthickness=1, cursor="hand2")
            fr.grid(row=i // 5, column=i % 5, sticky="nsew", padx=5, pady=5)
            grid.columnconfigure(i % 5, weight=1)
            tk.Frame(fr, bg=meta["colors"][0], height=14).pack(fill="x", padx=8, pady=(8, 4))
            tk.Label(fr, text=nm, bg=CARD, fg=FG,
                     font=("Microsoft YaHei UI", 10, "bold")).pack(pady=(2, 8))
            for w in [fr] + list(fr.winfo_children()):
                w.bind("<Button-1>", lambda e, n=nm: self.show_festival_card(n, preview=True))
        return win

    def export_feedback(self):
        """v1.6.0 崩溃日志反馈包（脱敏 zip）。"""
        if media_tools is None:
            messagebox.showinfo("反馈包", "media_tools 模块不可用")
            return
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(
            title="导出反馈包", defaultextension=".zip",
            initialfile=f"ai-hot-desk-feedback-{core.now_cst():%Y%m%d}.zip",
            filetypes=[("ZIP", "*.zip")])
        if not path:
            return
        try:
            media_tools.export_feedback_bundle(
                path, [core.LOG_PATH], core.get_cfg(), APP_VERSION)
            messagebox.showinfo("反馈包", f"已导出（配置已脱敏）：\n{path}")
        except Exception as e:
            messagebox.showerror("反馈包", str(e))

    def planner_dialog(self):
        """v1.6.0 待办（日/周/本月）+ 月历 + 今日日程 + 节日 + ICS 同步。"""
        store = self._planner()
        if store is None:
            messagebox.showinfo("待办日历", "planner_core 模块不可用")
            return
        import calendar as _cal
        from datetime import date as _date, timedelta as _td
        win = tk.Toplevel(self.root)
        win.title("📅 待办 / 日历 / 节日")
        win.configure(bg=BG)
        _s = getattr(self, "ui_scale", 1.0)
        win.geometry(f"{int(1060*_s)}x{int(720*_s)}")
        state = {"scope": "day", "ym": [core.now_cst().year, core.now_cst().month],
                 "sel_day": core.now_cst().strftime("%Y-%m-%d")}
        head = tk.Frame(win, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 10))
        _ht = tk.Frame(head, bg=BG); _ht.pack(side="left", padx=(0, 14))
        tk.Label(_ht, text="📅 待办 / 日历", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 15, "bold")).pack(anchor="w")
        tk.Label(_ht, text="待办 · 日程 · 节日，与当前主题同步",
                 bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(anchor="w")
        scope_btns = {}
        for label, scope in (("每日待办", "day"), ("本周待办", "week"), ("本月待办", "month")):
            b = ttk.Button(head, text=label,
                           command=lambda s=scope: (state.update(scope=s), reload_todos()))
            b.pack(side="left", padx=3, pady=8)
            scope_btns[scope] = b
        ttk.Button(head, text="🎉 节日卡片", style="Soft.TButton",
                   command=self.festival_preview_dialog).pack(side="right", padx=4, pady=8)
        ttk.Button(head, text="导入 ICS", style="Soft.TButton",
                   command=lambda: ics(False)).pack(side="right", padx=4, pady=8)
        ttk.Button(head, text="导出 ICS", style="Soft.TButton",
                   command=lambda: ics(True)).pack(side="right", padx=4, pady=8)
        ttk.Button(head, text="待办汇总 HTML", style="Soft.TButton",
                   command=lambda: todo_html()).pack(side="right", padx=4, pady=8)
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        left = tk.Frame(body, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        left.pack(side="left", fill="both", expand=True)
        right = tk.Frame(body, bg=CARD, highlightbackground=BORDER, highlightthickness=1,
                         width=int(400*_s))
        right.pack(side="right", fill="y", padx=(12, 0))
        right.pack_propagate(False)
        todo_head = tk.Frame(left, bg=CARD)
        todo_head.pack(fill="x", padx=14, pady=(12, 2))
        todo_title = tk.Label(todo_head, text="每日待办", bg=CARD, fg=FG,
                              font=("Microsoft YaHei UI", 11, "bold"))
        todo_title.pack(side="left")
        todo_count = tk.Label(todo_head, text="", bg=SOFT_BLUE, fg=ACCENT,
                              font=("Microsoft YaHei UI", 8, "bold"), padx=8, pady=2)
        todo_count.pack(side="left", padx=8)
        lb_wrap = tk.Frame(left, bg=CARD)
        lb_wrap.pack(fill="both", expand=True, padx=(12, 6), pady=(6, 12))
        lb = tk.Listbox(lb_wrap, bg=CARD, fg=FG, font=("Microsoft YaHei UI", 10),
                        selectbackground=SEL, selectforeground=FG, relief="flat",
                        highlightthickness=0, activestyle="none", bd=0)
        lb_sb = ttk.Scrollbar(lb_wrap, orient="vertical", command=lb.yview)
        lb.configure(yscrollcommand=lb_sb.set)
        lb.pack(side="left", fill="both", expand=True)
        lb_sb.pack(side="right", fill="y")
        todos = {"rows": []}
        def reload_todos():
            lb.delete(0, "end")
            today = core.now_cst().date()
            if state["scope"] == "day":
                rows = store.todos_on(today.isoformat())
                title = f"每日待办 · {today}"
            elif state["scope"] == "week":
                rows = store.todos_in_week(today)
                title = "本周待办"
            else:
                rows = store.todos_in_month(today.year, today.month)
                title = "本月待办"
            overdue = {t["id"] for t in store.overdue_todos()}
            todos["rows"] = rows
            win.title(f"📅 {title}")
            todo_title.configure(text=title)
            _done = sum(1 for t in rows if t.get("done"))
            todo_count.configure(text=f"{_done}/{len(rows)} 已完成")
            for _sc, _b in scope_btns.items():
                _b.configure(style="Accent.TButton" if _sc == state["scope"] else "TButton")
            for _i, t in enumerate(rows):
                mark = "☑" if t.get("done") else "☐"
                late = " ⚠逾期" if t["id"] in overdue and not t.get("done") else ""
                lb.insert("end", f"{mark} [{t.get('priority','中')}] {t['title']}"
                                 f"  截止 {t.get('due_date') or '-'}{late}")
                lb.itemconfig(_i, background=ROW_ALT if _i % 2 else CARD,
                              foreground=MUTED if t.get("done") else FG)
            if not rows:
                lb.insert("end", "（暂无待办，在右侧添加）")
        # 右侧：月历 + 今日日程 + 添加表单
        cal_head = tk.Frame(right, bg=CARD)
        cal_head.pack(fill="x", padx=14, pady=(12, 4))
        cal_title = tk.Label(cal_head, text="", bg=CARD, fg=FG,
                             font=("Microsoft YaHei UI", 11, "bold"))
        cal_title.pack(side="left")
        ttk.Button(cal_head, text="›", style="Soft.TButton",
                   command=lambda: shift_month(1)).pack(side="right")
        ttk.Button(cal_head, text="‹", style="Soft.TButton",
                   command=lambda: shift_month(-1)).pack(side="right", padx=4)
        cal_grid = tk.Frame(right, bg=CARD)
        cal_grid.pack(fill="x", padx=14)
        tk.Label(right, text="日程详情", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=14, pady=(12, 4))
        sched_wrap = tk.Frame(right, bg=SOFT_GREY, highlightbackground=BORDER,
                              highlightthickness=1)
        sched_wrap.pack(fill="x", padx=14, pady=(0, 4))
        sched_lbl = tk.Text(sched_wrap, bg=SOFT_GREY, fg=FG, height=5, wrap="word",
                            relief="flat", highlightthickness=0, bd=0,
                            font=("Microsoft YaHei UI", 9), padx=10, pady=8)
        sched_sb = ttk.Scrollbar(sched_wrap, orient="vertical", command=sched_lbl.yview)
        sched_lbl.configure(yscrollcommand=sched_sb.set, state="disabled")
        sched_lbl.pack(side="left", fill="both", expand=True)
        sched_sb.pack(side="right", fill="y")
        def render_calendar():
            for w in cal_grid.winfo_children():
                w.destroy()
            y, m = state["ym"]
            cal_title.configure(text=f"{y} 年 {m} 月")
            try:
                hols = {}
                for _h in planner_core.holidays_in_month(y, m):
                    if isinstance(_h, dict) and _h.get("date"):
                        hols.setdefault(str(_h["date"])[:10], _h)
            except Exception:
                hols = {}
            for i, wd in enumerate("一二三四五六日"):
                tk.Label(cal_grid, text=wd, bg=CARD, fg=MUTED,
                         font=("Microsoft YaHei UI", 9, "bold")).grid(row=0, column=i, padx=3, pady=2)
            for r_i, week in enumerate(_cal.monthcalendar(y, m)):
                for c_i, day in enumerate(week):
                    if not day:
                        continue
                    dstr = f"{y:04d}-{m:02d}-{day:02d}"
                    hol = hols.get(dstr) or hols.get(day) or ""
                    hol_name = hol.get("name", "") if isinstance(hol, dict) else str(hol)
                    is_today = dstr == core.now_cst().strftime("%Y-%m-%d")
                    is_sel = dstr == state["sel_day"]
                    _bg = ACCENT if is_today else (SEL if is_sel else
                          (SOFT_BLUE if hol_name else CARD))
                    btn = tk.Button(cal_grid, text=f"{day}" + ("🎉" if hol_name else ""),
                                    bg=_bg, fg="white" if is_today else
                                    (MUTED if c_i >= 5 and not hol_name else FG),
                                    bd=0, relief="flat", activebackground=SEL,
                                    activeforeground=FG,
                                    highlightbackground=ACCENT if is_sel else CARD,
                                    highlightthickness=2 if is_sel else 0,
                                    font=("Microsoft YaHei UI", 9,
                                          "bold" if (is_today or hol_name) else "normal"),
                                    cursor="hand2", width=4,
                                    command=lambda d=dstr, h=hol_name: pick_day(d, h))
                    btn.grid(row=r_i + 1, column=c_i, padx=3, pady=2)
            render_schedule()
        def render_schedule():
            d = state["sel_day"]
            try:
                events = store.events_on(d)
                hols = planner_core.holidays_on(_date.fromisoformat(d))
            except Exception:
                events, hols = [], []
            lines = [f"📌 {d} 日程"]
            for h in hols:
                lines.append(f"🎉 {h.get('name','') if isinstance(h, dict) else h}")
            for e in events:
                lines.append(f"· {str(e.get('start',''))[11:16] or '全天'} {e.get('title','')}")
            if len(lines) == 1:
                lines.append("（无日程/节日）")
            sched_lbl.configure(state="normal")
            sched_lbl.delete("1.0", "end")
            sched_lbl.insert("end", "\n".join(lines))
            sched_lbl.configure(state="disabled")
        def pick_day(dstr, hol_name=""):
            state["sel_day"] = dstr
            v_date.set(dstr)
            render_calendar()
            if hol_name:
                self.show_festival_card(hol_name, dstr, preview=True)
        def shift_month(delta):
            y, m = state["ym"]
            m += delta
            if m < 1:
                y, m = y - 1, 12
            elif m > 12:
                y, m = y + 1, 1
            state["ym"] = [y, m]
            render_calendar()
        # 添加待办/日程表单
        tk.Label(right, text="添加待办 / 日程", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=14, pady=(12, 2))
        v_title = tk.StringVar()
        ttk.Entry(right, textvariable=v_title).pack(fill="x", padx=14)
        row2 = tk.Frame(right, bg=CARD)
        row2.pack(fill="x", padx=14, pady=8)
        tk.Label(row2, text="日期", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(side="left")
        v_date = tk.StringVar(value=state["sel_day"])
        ttk.Entry(row2, textvariable=v_date, width=12).pack(side="left", padx=6)
        v_pri = tk.StringVar(value="中")
        ttk.Combobox(row2, textvariable=v_pri, state="readonly", width=6,
                     values=("高", "中", "低")).pack(side="left")
        def add_todo():
            if not v_title.get().strip():
                return
            store.add_todo(v_title.get().strip(), due_date=v_date.get().strip(),
                           priority=v_pri.get())
            v_title.set("")
            reload_todos()
        def add_event():
            if not v_title.get().strip():
                return
            store.add_event(v_title.get().strip(), start=v_date.get().strip(),
                            end=v_date.get().strip(), all_day=True)
            v_title.set("")
            render_schedule()
        btns = tk.Frame(right, bg=CARD)
        btns.pack(fill="x", padx=14)
        ttk.Button(btns, text="＋ 待办", style="Accent.TButton", command=add_todo).pack(side="left")
        ttk.Button(btns, text="＋ 日程", command=add_event).pack(side="left", padx=8)
        def toggle_done():
            sel = lb.curselection()
            if sel and sel[0] < len(todos["rows"]):
                t = todos["rows"][sel[0]]
                store.set_todo_done(t["id"], not t.get("done"))
                reload_todos()
        def delete_todo():
            sel = lb.curselection()
            if sel and sel[0] < len(todos["rows"]):
                store.delete_todo(todos["rows"][sel[0]]["id"])
                reload_todos()
        lb.bind("<Double-1>", lambda e: toggle_done())
        bar = tk.Frame(left, bg=CARD)
        bar.pack(fill="x", padx=12, pady=(0, 12))
        ttk.Button(bar, text="✓ 完成/恢复（或双击）", command=toggle_done).pack(side="left")
        ttk.Button(bar, text="删除待办", style="Soft.TButton", command=delete_todo).pack(side="left", padx=8)
        tk.Label(bar, text="ICS 可与 Google/Outlook/Apple 日历互导（文件同步，非账号直连）",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(side="right")
        def ics(exp):
            from tkinter import filedialog
            if exp:
                path = filedialog.asksaveasfilename(defaultextension=".ics", parent=win,
                                                    filetypes=[("ICS 日历", "*.ics")])
                if path:
                    store.export_ics_file(path)
                    messagebox.showinfo("ICS", "已导出，可导入 Google/Outlook/Apple 日历", parent=win)
            else:
                path = filedialog.askopenfilename(parent=win,
                                                  filetypes=[("ICS 日历", "*.ics")])
                if path:
                    try:
                        n = store.import_ics_file(path)
                        messagebox.showinfo("ICS", f"导入完成：{n}", parent=win)
                        render_schedule()
                    except Exception as e:
                        messagebox.showerror("ICS 导入", str(e), parent=win)
        def todo_html():
            try:
                today = core.now_cst().date()
                path = core.make_todo_summary_html()
                platform_utils.open_path(path)
            except Exception as e:
                messagebox.showerror("待办汇总", str(e), parent=win)
        def _on_theme():
            if win.winfo_exists():
                reload_todos()
                render_calendar()
        self._theme_listeners.append(_on_theme)
        win.bind("<Destroy>", lambda e: self._theme_listeners.remove(_on_theme)
                 if _on_theme in self._theme_listeners else None)
        reload_todos()
        render_calendar()

    def _dialog_text(self, title, text, w=760, h=560):
        win = tk.Toplevel(self.root)
        win.title(title)
        win.geometry(f"{w}x{h}")
        win.configure(bg=CARD)
        txt = tk.Text(win, wrap="word", bg=CARD, fg=FG, font=("Microsoft YaHei UI", 10),
                      relief="flat", highlightthickness=0)
        sb = ttk.Scrollbar(win, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        txt.pack(side="left", fill="both", expand=True, padx=(14, 0), pady=14)
        sb.pack(side="right", fill="y", padx=(0, 8), pady=14)
        txt.insert("end", text)
        txt.configure(state="disabled")
        return win

    def health_dialog(self):
        if sources_health is None:
            messagebox.showinfo("通道健康", "健康模块不可用")
            return
        try:
            summ = core.health_store().health_summary()
        except Exception as e:
            messagebox.showerror("通道健康", str(e))
            return
        lines = [f"整体状态：{summ.get('overall', 'unknown')}", ""]
        for name, ch in (summ.get("channels") or {}).items():
            lines.append(f"{ch.get('label', name)}：{ch.get('status')}  "
                         f"最近成功 {ch.get('last_success_at') or '-'}  "
                         f"连续失败 {ch.get('consecutive_failures', 0)}  "
                         f"最近错误 {ch.get('last_error') or '-'}")
        try:  # v1.6.0 来源质量评分与降权系数
            lines.append("\n来源质量（质量分/降权系数，低质来源排序自动降权）：")
            for q in core.source_quality()[:15]:
                lines.append(f"{q['source']}：{q['count']} 条 均分 {q['avg_score']} "
                             f"精选率 {q['selected_rate']:.0%} 质量 {q['quality']} 权重 {q['weight']}")
        except Exception:
            pass
        self._dialog_text("通道健康状态", "\n".join(lines))

    def _weekly_html_path(self, md_text):
        """周报 HTML 入口容错：优先 core 新入口，兼容现有 make_weekly_report_html。"""
        for name in ("make_weekly_report_html", "generate_weekly_report_html",
                     "make_weekly_html", "weekly_report_html",
                     "export_weekly_report_html", "make_weekly_report"):
            fn = getattr(core, name, None)
            if not callable(fn):
                continue
            try:
                res = fn(md_text)
            except TypeError:
                res = fn()
            if isinstance(res, dict):
                path = res.get("html_path") or res.get("html") or res.get("path")
            elif isinstance(res, (tuple, list)):
                path = next((x for x in res if isinstance(x, str) and x.endswith(".html")),
                            res[-1] if res else None)
            else:
                path = res
            if path:
                return str(path)
        raise RuntimeError("周报 HTML 入口不可用（core 未提供 make_weekly_report_html）")

    def trends_dialog(self):
        """周报入口（菜单/工具栏一致）：默认生成并在浏览器打开 HTML 周报；
        弹窗保留费用/去重文本与维护功能，Markdown 导出为可选。"""
        parts = []
        if search_trends is not None:
            try:
                parts.append(search_trends.weekly_report_text(core.DB_PATH, days=7))
            except Exception as e:
                parts.append(f"周报生成失败：{e}")
            try:
                groups = search_trends.dedupe_groups(core.DB_PATH, days=7)
                parts.append(f"\n\n## 疑似同事件重复（近7天，{len(groups)} 组）")
                for g in groups[:10]:
                    titles = [a.get("title", "") for a in g.get("articles", [])][:3]
                    parts.append("- " + " / ".join(titles))
            except Exception:
                pass
        if llm_cost is not None:
            try:
                c = llm_cost.cost_summary(core.DB_PATH, days=30)
                t = c.get("total") or {}
                parts.append(f"\n\n## LLM 费用（近30天估算）\n调用 {t.get('calls', 0)} 次，"
                             f"token {t.get('total_tokens', 0)}，估算费用 {t.get('estimated_cost')}")
                parts.append(c.get("price_note", ""))
            except Exception:
                pass
        md_text = "# AI 热点趋势周报\n\n" + ("\n".join(parts) or "暂无数据")

        win = tk.Toplevel(self.root)
        self._weekly_win = win
        win.title("趋势周报（HTML）/ 费用 / 去重")
        win.geometry("840x660")
        win.minsize(720, 540)
        win.transient(self.root)
        win.configure(bg=CARD)
        self._dialog_icon(win)
        tk.Label(win, text="趋势周报 · HTML", bg=CARD, fg=FG,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w", padx=16, pady=(14, 2))
        tk.Label(win, text="周报与日报同格式 HTML（紫粉流光 WEEKLY 版式区分）；使用不到一周时自动补近 7 天社会热点。",
                 bg=CARD, fg=MUTED, wraplength=790, justify="left",
                 font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=16, pady=(0, 6))
        v_status = tk.StringVar(value="正在生成 HTML 周报并在浏览器打开…")
        tk.Label(win, textvariable=v_status, bg=CARD, fg=MUTED, justify="left",
                 wraplength=790, font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=16, pady=(0, 8))
        body = tk.Frame(win, bg=CARD)
        body.pack(fill="both", expand=True, padx=16)
        txt = tk.Text(body, wrap="word", bg=CARD, fg=FG, font=("Microsoft YaHei UI", 10),
                      relief="flat", highlightthickness=0)
        sb = ttk.Scrollbar(body, orient="vertical", command=txt.yview)
        txt.configure(yscrollcommand=sb.set)
        txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        # 窗口内不再展示 Markdown 原文：只留费用/去重摘要，周报本体看 HTML
        _extra = [ln for ln in md_text.splitlines()
                  if ln.startswith(("## 疑似", "## LLM", "- ", "调用", "内置单价"))]
        txt.insert("end", "费用 / 去重摘要（周报全文在浏览器 HTML 中查看）\n\n"
                   + ("\n".join(_extra) if _extra else "暂无费用/去重数据"))
        txt.configure(state="disabled")

        def _open_html():
            try:
                hp = self._weekly_html_path(md_text)
                platform_utils.open_path(hp)
                v_status.set(f"HTML 周报已在浏览器打开：{hp}")
                return hp
            except Exception as e:
                v_status.set(f"HTML 周报生成/打开失败：{e}")
                messagebox.showerror("HTML 周报", str(e), parent=win)
                return None

        def _export_md():
            # 可选导出：优先 core 导出入口，否则另存为 Markdown 文件。
            for name in ("export_weekly_markdown", "export_weekly_report_md", "make_weekly_report_md",
                         "save_weekly_report_md", "export_weekly_md"):
                fn = getattr(core, name, None)
                if callable(fn):
                    try:
                        try:
                            res = fn(md_text)
                        except TypeError:
                            res = fn()
                        path = res.get("path") if isinstance(res, dict) else res
                        messagebox.showinfo("导出 Markdown", f"已导出：{path}", parent=win)
                        return
                    except Exception as e:
                        messagebox.showerror("导出 Markdown", str(e), parent=win)
                        return
            try:
                from tkinter import filedialog
                ds = core.now_cst().strftime("%Y-%m-%d")
                path = filedialog.asksaveasfilename(
                    parent=win, title="导出 Markdown 周报（可选）",
                    initialdir=core.REPORT_DIR, initialfile=f"weekly-{ds}.md",
                    defaultextension=".md", filetypes=[("Markdown", "*.md"), ("全部文件", "*.*")])
                if not path:
                    return
                with open(path, "w", encoding="utf-8") as f:
                    f.write(md_text)
                v_status.set(f"Markdown 周报已导出：{path}")
                messagebox.showinfo("导出 Markdown", f"已导出：{path}", parent=win)
            except Exception as e:
                messagebox.showerror("导出 Markdown", str(e), parent=win)

        def _maint():
            try:
                r = search_trends.db_maintenance(core.DB_PATH)
                messagebox.showinfo("数据库维护", f"完成：{r}", parent=win)
            except Exception as e:
                messagebox.showerror("数据库维护", str(e), parent=win)

        def _usage():
            try:
                u = core.data_dir_usage()
                top = "\n".join(f"{n}  {sz/1024:.0f} KB" for n, sz in u["files"][:6])
                messagebox.showinfo("数据目录占用",
                                    f"总占用 {u['total_bytes']/1024/1024:.1f} MB\n{top}", parent=win)
            except Exception as e:
                messagebox.showerror("数据占用", str(e), parent=win)

        def _archive():
            if messagebox.askyesno("自动归档", "清理 90 天前旧文章？收藏/稍后读保留。", parent=win):
                n = core.archive_old_articles(90)
                messagebox.showinfo("自动归档", f"已清理 {n} 条", parent=win)
                self.refresh_articles(force=True)

        row1 = tk.Frame(win, bg=CARD)
        row1.pack(fill="x", padx=16, pady=(10, 4))
        ttk.Button(row1, text="打开 HTML 周报", style="Accent.TButton",
                   command=_open_html).pack(side="left")
        ttk.Button(row1, text="导出 Markdown（可选）", command=_export_md).pack(side="left", padx=8)
        row2 = tk.Frame(win, bg=CARD)
        row2.pack(fill="x", padx=16, pady=(0, 12))
        ttk.Button(row2, text="数据库维护（清理日志+优化）", command=_maint).pack(side="left")
        ttk.Button(row2, text="数据占用", command=_usage).pack(side="left", padx=8)
        ttk.Button(row2, text="归档90天前", command=_archive).pack(side="left")
        # 默认行为：生成后自动打开 HTML 周报（所有周报入口一致）。
        win.after(80, lambda: win.winfo_exists() and _open_html())

    def sources_dialog(self):
        if sources_health is None:
            messagebox.showinfo("源管理", "源管理模块不可用")
            return
        store = core.user_sources_store()
        win = tk.Toplevel(self.root)
        win.title("RSS 源管理")
        win.geometry("860x600")
        win.configure(bg=CARD)
        lb = tk.Listbox(win, bg=CARD, fg=FG, font=("Microsoft YaHei UI", 9))
        lb.pack(fill="both", expand=True, padx=14, pady=12)
        state = {"rows": []}
        def reload():
            lb.delete(0, "end")
            try:
                rows = store.merged_sources(builtin_path=core.SOURCES_PATH, include_disabled=True)
                user_ids = {x["id"] for x in store.list_sources()}
            except Exception as e:
                messagebox.showerror("源管理", str(e))
                return
            state["rows"] = rows
            for r in rows:
                tag = "自定义" if r["id"] in user_ids else "内置"
                on = "启用" if r.get("enabled", True) else "停用"
                lb.insert("end", f"[{tag}·{on}] {r.get('name','')}  {r.get('url','')}")
        def selected():
            sel = lb.curselection()
            return state["rows"][sel[0]] if sel else None
        def add_src():
            from tkinter import simpledialog
            name = simpledialog.askstring("添加源", "名称", parent=win)
            if not name:
                return
            url = simpledialog.askstring("添加源", "RSS URL", parent=win)
            if not url:
                return
            try:
                store.add_source(name, url)
                reload()
            except Exception as e:
                messagebox.showerror("添加源", str(e))
        def toggle():
            r = selected()
            if not r:
                return
            try:
                if r["id"] in {x["id"] for x in store.list_sources()}:
                    store.toggle_enabled(r["id"])
                else:
                    store.set_builtin_enabled(r["id"], not r.get("enabled", True))
                reload()
            except Exception as e:
                messagebox.showerror("源管理", str(e))
        def delete():
            r = selected()
            if not r:
                return
            try:
                store.delete_source(r["id"])
                reload()
            except Exception as e:
                messagebox.showinfo("源管理", f"内置源不能删除，可停用。{e}")
        def opml(exp):
            from tkinter import filedialog
            if exp:
                path = filedialog.asksaveasfilename(defaultextension=".opml", parent=win)
                if path:
                    store.export_opml_file(path)
                    messagebox.showinfo("OPML", "已导出")
            else:
                path = filedialog.askopenfilename(parent=win)
                if path:
                    try:
                        res = store.import_opml_file(path)
                        messagebox.showinfo("OPML", str(res))
                        reload()
                    except Exception as e:
                        messagebox.showerror("OPML 导入", str(e))
        bar = tk.Frame(win, bg=CARD)
        bar.pack(fill="x", padx=14, pady=(0, 14))
        for label, cmd in (("添加自定义源", add_src), ("启用/停用", toggle),
                           ("删除自定义源", delete), ("导入 OPML", lambda: opml(False)),
                           ("导出 OPML", lambda: opml(True))):
            ttk.Button(bar, text=label, command=cmd).pack(side="left", padx=4)
        reload()

    # ---------------- 主题/收藏/学习/备份（v1.5.2） ----------------
    # ---- 滚轮：全局分发到指针下最近的可滚动祖先 ----
    def _on_mousewheel(self, event):
        if getattr(event, "delta", 0):
            units = -int(event.delta / 120) or (-1 if event.delta > 0 else 1)
        elif getattr(event, "num", None) == 4:
            units = -3
        elif getattr(event, "num", None) == 5:
            units = 3
        else:
            return None
        w = event.widget
        while w is not None:
            cls = w.winfo_class()
            if cls in ("TCombobox", "TEntry", "Entry", "TScrollbar"):
                return None
            if cls in ("Treeview", "Text", "Listbox", "Canvas") and hasattr(w, "yview_scroll"):
                try:
                    w.yview_scroll(units * 3 if cls != "Canvas" else units * 3, "units")
                except Exception:
                    pass
                return "break"
            try:
                parent = w.winfo_parent()
                w = w.nametowidget(parent) if parent else None
            except Exception:
                return None
        return None

    def _apply_theme(self, name, persist=True):
        """即时应用主题：更新全局色板、ttk 样式，并遍历全部窗口按旧色值重映射。"""
        if name not in THEMES:
            return
        old = THEMES.get(self.theme, THEMES["light"])
        new = THEMES[name]
        # 旧色值 -> 新色值（同值多角色时按优先级取先出现者）
        cmap = {}
        for role in ("BG", "CARD", "FG", "MUTED", "BORDER", "LINE", "ACCENT", "ACCENT_HOVER",
                     "SOFT_BLUE", "SOFT_GREY", "INK", "GREEN", "RED", "ROW_ALT", "SEL",
                     "HEAD_BG", "INPUT", "TIP_BG", "TIP_FG"):
            cmap.setdefault(str(old[role]).upper(), new[role])
        self.theme = name
        globals().update(new)
        self._configure_styles()
        opts = ("background", "foreground", "highlightbackground", "highlightcolor",
                "activebackground", "activeforeground", "selectbackground",
                "selectforeground", "insertbackground", "troughcolor",
                "disabledforeground", "readonlybackground")
        def walk(w):
            try:
                if not isinstance(w, ttk.Widget):
                    kw = {}
                    for o in opts:
                        try:
                            v = str(w.cget(o))
                        except Exception:
                            continue
                        if v.upper() in cmap:
                            kw[o] = cmap[v.upper()]
                    if kw:
                        w.configure(**kw)
                if isinstance(w, tk.Canvas):
                    for item in w.find_all():
                        for o in ("fill", "outline"):
                            try:
                                v = str(w.itemcget(item, o))
                            except Exception:
                                continue
                            if v.upper() in cmap:
                                w.itemconfigure(item, **{o: cmap[v.upper()]})
                if isinstance(w, tk.Text):
                    for tag in w.tag_names():
                        kw = {}
                        for o in ("foreground", "background"):
                            try:
                                v = str(w.tag_cget(tag, o))
                            except Exception:
                                continue
                            if v and v.upper() in cmap:
                                kw[o] = cmap[v.upper()]
                        if kw:
                            w.tag_configure(tag, **kw)
                if isinstance(w, tk.Menu):
                    w.configure(bg=CARD, fg=FG, activebackground=SOFT_BLUE, activeforeground=FG)
            except Exception:
                pass
            for c in w.winfo_children():
                walk(c)
        walk(self.root)
        # Treeview 标签色
        try:
            self.tree.tag_configure("odd", background=CARD, foreground=FG)
            self.tree.tag_configure("even", background=ROW_ALT, foreground=FG)
            self.tree.tag_configure("read", foreground=MUTED)
            self.tree.tag_configure("hot", foreground=RED)
        except Exception:
            pass
        self._sync_view_buttons()
        if hasattr(self, "_theme_var"):
            self._theme_var.set(name)
        if hasattr(self, "_theme_btn"):
            self._theme_btn.configure(text=f"🎨 {THEME_LABELS[name]}")
        self._card_sig = None
        if getattr(self, "v_card", None) is not None and self.v_card.get():
            self.refresh_articles(force=True)
        for _cb in list(getattr(self, "_theme_listeners", [])):
            try:
                _cb()
            except Exception:
                pass
        if persist:
            core.save_cfg({"theme": name})

    def set_theme(self, name):
        """选择背景主题：即时生效并持久化，无需重启。"""
        if name not in THEMES or name == self.theme:
            return
        self._apply_theme(name, persist=True)

    def toggle_theme(self):
        """Ctrl+D：在全部背景主题间循环，即时生效。"""
        names = list(THEME_LABELS)
        nxt = names[(names.index(self.theme) + 1) % len(names)] \
            if self.theme in names else "light"
        self.set_theme(nxt)

    def theme_dialog(self):
        """主题预览选择：悬停/点击整窗预览，应用确认、取消回退。"""
        original = self.theme
        chosen = {"name": original}
        win = tk.Toplevel(self.root)
        win.title("选择背景主题（悬停预览）")
        win.geometry("640x430")
        win.configure(bg=BG)
        win.transient(self.root)
        tk.Label(win, text="悬停或点击主题卡片即可整窗预览，点「应用」保存，取消则恢复原主题。",
                 bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=18, pady=(14, 10))
        grid = tk.Frame(win, bg=BG)
        grid.pack(fill="both", expand=True, padx=18)
        cards = {}
        def preview(name):
            chosen["name"] = name
            if name != self.theme:
                self._apply_theme(name, persist=False)
            for n, fr in cards.items():
                fr.configure(highlightbackground=ACCENT if n == name else BORDER,
                             highlightthickness=2 if n == name else 1)
        for i, (name, label) in enumerate(THEME_LABELS.items()):
            pal = THEMES[name]
            fr = tk.Frame(grid, bg=pal["CARD"], highlightbackground=BORDER,
                          highlightthickness=1, cursor="hand2")
            fr.grid(row=i // 4, column=i % 4, sticky="nsew", padx=6, pady=6)
            grid.columnconfigure(i % 4, weight=1)
            tk.Frame(fr, bg=pal["BG"], height=26).pack(fill="x", padx=8, pady=(8, 4))
            tk.Frame(fr, bg=pal["ACCENT"], height=10).pack(fill="x", padx=8)
            tk.Label(fr, text=label, bg=pal["CARD"], fg=pal["FG"],
                     font=("Microsoft YaHei UI", 10, "bold")).pack(pady=(6, 2))
            tk.Label(fr, text="Aa 热点", bg=pal["CARD"], fg=pal["MUTED"],
                     font=("Microsoft YaHei UI", 8)).pack(pady=(0, 8))
            cards[name] = fr
            stack = [fr]
            while stack:
                w = stack.pop()
                w.bind("<Enter>", lambda e, n=name: preview(n))
                w.bind("<Button-1>", lambda e, n=name: preview(n))
                stack.extend(w.winfo_children())
        bar = tk.Frame(win, bg=BG)
        bar.pack(fill="x", padx=18, pady=14)
        def apply():
            self._apply_theme(chosen["name"], persist=True)
            win.destroy()
        def cancel():
            if self.theme != original:
                self._apply_theme(original, persist=False)
            win.destroy()
        ttk.Button(bar, text="应用主题", style="Accent.TButton", command=apply).pack(side="right")
        ttk.Button(bar, text="取消", style="Soft.TButton", command=cancel).pack(side="right", padx=8)
        win.protocol("WM_DELETE_WINDOW", cancel)
        preview(original)

    def _focus_search(self):
        try:
            self.search_entry.focus_set()
            self.search_entry.select_range(0, "end")
        except Exception:
            pass

    # ---------------- v1.6.5 搜索历史 ----------------
    def _page_reset_refresh(self):
        self._page = 0
        self.refresh_articles(force=True)

    def _search_debounce(self):
        """输入防抖：停顿 350ms 才查，避免逐字全库搜索卡顿闪烁。"""
        if getattr(self, "_search_after", None):
            try:
                self.root.after_cancel(self._search_after)
            except Exception:
                pass
        self._search_after = self.root.after(350, self._page_reset_refresh)

    def _commit_search(self):
        """回车/点选历史词：记入搜索历史并立即复搜（全历史范围）。"""
        kw = self.v_search.get().strip()
        if kw:
            self._search_history = core.normalize_search_history(
                getattr(self, "_search_history", []), kw)
            core.save_cfg({"search_history": self._search_history})
            try:
                self.search_entry.configure(values=tuple(self._search_history))
            except Exception:
                pass
        self._page_reset_refresh()

    def _clear_search_history(self):
        self._search_history = []
        core.save_cfg({"search_history": []})
        try:
            self.search_entry.configure(values=())
        except Exception:
            pass
        self.lbl_running_hint.configure(text="搜索历史已清除", fg=MUTED)

    def _turn_page(self, delta):
        size = getattr(self, "_page_size", 10) or 10
        pages = max(1, (getattr(self, "_page_total", 0) + size - 1) // size)
        self._page = max(0, min(pages - 1, self._page + delta))
        self.refresh_articles(force=True)

    def _set_page_size(self):
        try:
            size = int(self._v_page_size.get())
        except Exception:
            size = 10
        self._page_size = size if size in PAGE_SIZES else 10
        core.save_cfg({"page_size": self._page_size})
        self._page = 0
        self.refresh_articles(force=True)

    # ---------------- v1.6.5 一键已读 ----------------
    def mark_page_read(self):
        """当前页一键全部已读（收藏/稍后读豁免），可撤销。"""
        ids = [r[0] for r in getattr(self, "art_map", {}).values()
               if not (len(r) > 12 and r[12])]
        if not ids:
            self.lbl_running_hint.configure(text="当前页没有未读条目", fg=MUTED)
            return
        if not messagebox.askyesno(
                "一键已读",
                f"把当前页 {len(ids)} 条标为已读并移出主页？\n"
                "收藏与稍后读不受影响，之后可点「撤销已读」恢复。"):
            return
        changed = core.set_articles_read(ids, read=True)
        self._last_bulk_read = changed
        try:
            self._btn_undo_read.pack(side="left", padx=(6, 0))
        except Exception:
            pass
        self.lbl_running_hint.configure(
            text=f"已标记 {len(changed)} 条为已读（收藏/稍后读豁免）", fg=ACCENT)
        self.refresh_articles(force=True)

    def undo_bulk_read(self):
        ids = getattr(self, "_last_bulk_read", [])
        if not ids:
            return
        core.set_articles_read(ids, read=False)
        self._last_bulk_read = []
        try:
            self._btn_undo_read.pack_forget()
        except Exception:
            pass
        self.lbl_running_hint.configure(text="已撤销一键已读，条目回到主页", fg=ACCENT)
        self.refresh_articles(force=True)

    def set_density(self, density):
        """v1.6.0 卡片密度：compact 紧凑 / comfort 舒适，持久化。"""
        self._density = density
        core.save_cfg({"card_density": density})
        style = ttk.Style(self.root)
        style.configure("Treeview", rowheight=30 if density == "compact" else 38)
        self._card_sig = None
        self.refresh_articles(force=True)

    def custom_theme_dialog(self):
        """v1.6.0 主题自定义取色器：选背景+强调色，派生整套色板即时预览保存。"""
        from tkinter import colorchooser
        cur = core.get_cfg().get("custom_theme") or {}
        bg = colorchooser.askcolor(title="选择背景色", initialcolor=cur.get("bg", "#E8F0E9"),
                                   parent=self.root)[1]
        if not bg:
            return
        accent = colorchooser.askcolor(title="选择强调色",
                                       initialcolor=cur.get("accent", "#2E7D32"),
                                       parent=self.root)[1]
        if not accent:
            return
        THEMES["custom"] = derive_custom_theme(bg, accent)
        core.save_cfg({"custom_theme": {"bg": bg, "accent": accent}})
        self.theme = ""  # 强制重映射
        self._apply_theme("custom", persist=True)

    def toggle_read_later(self):
        r = self.cur_row
        if not r:
            return
        conn = sqlite3.connect(core.DB_PATH, timeout=30)
        row = conn.execute("SELECT coalesce(read_later,0) FROM articles WHERE id=?",
                           (r[0],)).fetchone()
        conn.close()
        core.set_article_flag(r[0], read_later=not (row and row[0]))
        self.refresh_articles(force=True)

    def _set_progress(self, value):
        if self.cur_row:
            core.set_article_flag(self.cur_row[0], progress=int(float(value)))

    def _register_global_hotkey(self):
        """v1.6.0 全局快捷键 Ctrl+Alt+H 唤起窗口（Windows RegisterHotKey）。

        非 Windows 或注册失败时降级：仅应用内 Ctrl+H 唤起/置顶，菜单中说明。
        """
        self.root.bind_all("<Control-h>", lambda e: self.show_from_tray())
        if not platform_utils.IS_WINDOWS:
            return
        def worker():
            try:
                import ctypes
                from ctypes import wintypes
                user32 = ctypes.windll.user32
                MOD_CONTROL, MOD_ALT, VK_H = 0x0002, 0x0001, 0x48
                if not user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT, VK_H):
                    return
                msg = wintypes.MSG()
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    if msg.message == 0x0312:  # WM_HOTKEY
                        self.root.after(0, self.show_from_tray)
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def toggle_favorite(self):
        r = self.cur_row
        if not r:
            return
        cur = bool(len(r) > 11 and r[11])
        core.set_article_flag(r[0], favorite=not cur)
        self.refresh_articles(force=True)

    def _tree_menu(self, event):
        row_id = self.tree.identify_row(event.y)
        if row_id:
            self._suppress_viewed = True
            self.tree.selection_set(row_id)
            self.on_select(mark_viewed=False)  # 右键菜单不算看过
            self.root.after(150, lambda: setattr(self, "_suppress_viewed", False))
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="打开原文 / 视频", command=self.open_url)
        m.add_command(label="复制链接", command=self.copy_link)
        m.add_command(label="收藏 / 取消收藏", command=self.toggle_favorite)
        m.add_command(label="稍后读 / 移出稍后读", command=self.toggle_read_later)
        m.add_command(label="存入学习收藏", command=self.save_to_learning)
        m.add_command(label="加入今日待办", command=self.article_to_todo)
        m.add_command(label="标为已读（移出主页）",
                      command=lambda: self.cur_row and self._mark_viewed(
                          self.cur_row[0], refresh_delay=300))
        m.add_command(label="恢复到主页（标为未读）", command=self.restore_unread)
        m.tk_popup(event.x_root, event.y_root)

    def save_to_learning(self):
        r = self.cur_row
        if not r:
            return
        core.learning_save({"topic": TYPE_LABELS.get(r[8], "资讯"), "title": r[3],
                            "url": r[5] or "", "summary": (r[6] or "")[:500],
                            "notes": f"来自热点列表 · {r[2]}", "steps": "", "status": "待学"})
        messagebox.showinfo("学习收藏", "已存入学习收藏，点顶部「📚 学习收藏」查看。")

    def export_backup(self):
        from tkinter import filedialog
        path = filedialog.asksaveasfilename(
            title="导出数据备份", defaultextension=".json",
            initialfile=f"ai-hot-desk-backup-{core.now_cst():%Y%m%d}.json",
            filetypes=[("JSON 备份", "*.json")])
        if not path:
            return
        n_learn, n_fav = core.export_backup(path)
        messagebox.showinfo("导出完成",
                            f"已导出学习收藏 {n_learn} 条、收藏文章 {n_fav} 条与配置（不含 API Key/Cookie）。\n{path}")

    def import_backup(self):
        from tkinter import filedialog
        path = filedialog.askopenfilename(title="导入学习收藏备份",
                                          filetypes=[("JSON 备份", "*.json")])
        if not path:
            return
        n = core.import_backup(path)
        messagebox.showinfo("导入完成", f"新增学习收藏 {n} 条（重复条目已跳过）。")

    def learning_dialog(self):
        core.learning_seed_opencv()
        win = tk.Toplevel(self.root)
        win.title("📚 学习收藏")
        win.configure(bg=BG)
        _s = getattr(self, "ui_scale", 1.0)
        win.geometry(f"{int(980*_s)}x{int(700*_s)}")
        head = tk.Frame(win, bg=BG)
        head.pack(fill="x", padx=16, pady=(14, 8))
        tk.Label(head, text="📚 学习收藏", bg=BG, fg=FG,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(side="left")
        tk.Label(head, text="按主题收藏视频/教程链接+摘要+实操步骤，抖音分享口令整段粘贴自动提取链接",
                 bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(side="left", padx=12)
        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        left = tk.Frame(body, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        left.pack(side="left", fill="both", expand=True)
        right = tk.Frame(body, bg=CARD, highlightbackground=BORDER, highlightthickness=1, width=int(380*_s))
        right.pack(side="right", fill="y", padx=(12, 0))
        right.pack_propagate(False)
        cols = ("topic", "title", "status")
        tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="browse")
        for cid, txt, w in (("topic", "主题", 110), ("title", "标题", 360), ("status", "状态", 80)):
            tree.heading(cid, text=txt)
            tree.column(cid, width=w, anchor="w")
        tree.tag_configure("odd", background=CARD, foreground=FG)
        tree.tag_configure("even", background=ROW_ALT, foreground=FG)
        tree.pack(fill="both", expand=True, padx=10, pady=10)
        items = {}
        fields = {}
        for label, key, h in (("主题", "topic", 1), ("标题", "title", 1), ("链接/分享口令", "url", 2),
                              ("摘要", "summary", 3), ("笔记", "notes", 2), ("实操步骤", "steps", 3)):
            tk.Label(right, text=label, bg=CARD, fg=MUTED,
                     font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
            t = tk.Text(right, height=h, wrap="word", bg=INPUT, fg=FG, relief="flat",
                        font=("Microsoft YaHei UI", 10), highlightbackground=BORDER, highlightthickness=1)
            t.pack(fill="x", padx=14)
            fields[key] = t
        tk.Label(right, text="状态", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        v_status = tk.StringVar(value="待学")
        ttk.Combobox(right, textvariable=v_status, state="readonly",
                     values=("待学", "学习中", "已完成")).pack(fill="x", padx=14)
        cur = {"id": None}

        def reload_list():
            tree.delete(*tree.get_children())
            items.clear()
            for i, it in enumerate(core.learning_list()):
                items[it["id"]] = it
                tree.insert("", "end", iid=it["id"],
                            values=(it["topic"], it["title"], it["status"]),
                            tags=("odd" if i % 2 == 0 else "even",))

        def fill(it):
            cur["id"] = it["id"] if it else None
            for k, t in fields.items():
                t.delete("1.0", "end")
                t.insert("end", (it or {}).get(k, "") or "")
            v_status.set((it or {}).get("status", "待学"))

        def on_sel(_e=None):
            sel = tree.selection()
            if sel:
                fill(items.get(int(sel[0])))

        def save():
            data = {k: t.get("1.0", "end").strip() for k, t in fields.items()}
            data["status"] = v_status.get()
            data["id"] = cur["id"]
            if not data["title"]:
                messagebox.showwarning("学习收藏", "标题不能为空", parent=win)
                return
            cur["id"] = core.learning_save(data)
            reload_list()
            tree.selection_set(cur["id"])

        def open_link():
            url = core.extract_share_url(fields["url"].get("1.0", "end")) or fields["url"].get("1.0", "end").strip()
            if url.startswith("http"):
                webbrowser.open(url)
            else:
                messagebox.showinfo("学习收藏", "这条还没有链接，把教程链接或抖音分享口令粘到链接栏再保存。", parent=win)

        def delete():
            if cur["id"] and messagebox.askyesno("删除", "删除这条学习收藏？", parent=win):
                core.learning_delete(cur["id"])
                fill(None)
                reload_list()

        tree.bind("<<TreeviewSelect>>", on_sel)
        btns = tk.Frame(right, bg=CARD)
        btns.pack(fill="x", padx=14, pady=14)
        ttk.Button(btns, text="＋ 新建", command=lambda: fill(None)).pack(side="left")
        ttk.Button(btns, text="保存", style="Accent.TButton", command=save).pack(side="left", padx=8)
        ttk.Button(btns, text="打开链接", command=open_link).pack(side="left")
        ttk.Button(btns, text="删除", style="Soft.TButton", command=delete).pack(side="right")
        reload_list()
        first = tree.get_children()
        if first:
            tree.selection_set(first[0])
            on_sel()


    def open_url(self):
        r = self.cur_row
        if not r:
            sel = self.tree.selection()
            r = self.art_map.get(sel[0]) if sel else None
        if r and r[5]:
            self._mark_viewed(r[0], refresh_delay=800)  # 双击打开原文后移出主页
            platform_utils.open_path(r[5])
        else:
            messagebox.showinfo("提示", "请先选中一条热点")

    def copy_link(self):
        if self.cur_row and self.cur_row[5]:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.cur_row[5])
            self.lbl_running_hint.configure(text="原文链接已复制到剪贴板")

    # ---------------- 后台任务包装 ----------------
    def run_bg(self, fn, msg=None):
        if msg:
            core.log("操作", msg)

        def target():
            try:
                fn()
            except Exception as e:
                core.log("操作失败", str(e)[:200])

        threading.Thread(target=target, daemon=True).start()

    def trigger_run(self):
        self.run_bg(core.run_cycle, "用户点击「立即采集并分析」")

    def keyword_dialog(self):
        """关键词订阅管理：关注领域/话题，命中内容单独成组展示。"""
        win = tk.Toplevel(self.root)
        win.title("关键词订阅")
        win.geometry("560x520")
        win.minsize(520, 460)
        win.transient(self.root)
        win.configure(bg=CARD)
        self._dialog_icon(win)

        tk.Label(win, text="关键词订阅", bg=CARD, fg=FG,
                 font=("Microsoft YaHei UI", 13, "bold")).pack(anchor="w", padx=18, pady=(16, 2))
        tk.Label(win, text="填写你关注的领域或话题（如：具身智能、芯片、机器人、苹果发布会）。\n"
                            "采集时命中标题或摘要的内容会被单独标记，并出现在日报「关键词命中」区块。",
                 bg=CARD, fg=MUTED, justify="left", wraplength=510).pack(anchor="w", padx=18, pady=(0, 10))

        r_in = tk.Frame(win, bg=CARD)
        r_in.pack(fill="x", padx=18)
        e_kw = ttk.Entry(r_in, width=34)
        e_kw.pack(side="left")
        ttk.Button(r_in, text="添加", command=lambda: add_kw(e_kw.get().strip())).pack(side="left", padx=8)

        lb_kw = tk.Listbox(win, font=FONT_MAIN, activestyle="none", bg=INPUT, fg=FG, relief="flat",
                           highlightthickness=1, highlightbackground=BORDER, bd=0)
        lb_kw.pack(fill="both", expand=True, padx=18, pady=10)

        lbl_stat = tk.Label(win, text="", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9))
        lbl_stat.pack(anchor="w", padx=18)

        def refresh():
            lb_kw.delete(0, "end")
            stats = core.keyword_hit_stats()
            for kw in core.get_keywords():
                lb_kw.insert("end", f"{kw}　（命中 {stats.get(kw, 0)} 条）")
            lbl_stat.configure(text=f"共 {len(core.get_keywords())} 个关键词，"
                                    f"累计命中 {sum(stats.values())} 条内容")

        def add_kw(text):
            text = (text or "").strip()
            if not text:
                return
            kws = core.get_keywords()
            if text not in kws:
                kws.append(text)
                core.save_cfg({"keywords": kws})
            e_kw.delete(0, "end")
            refresh()

        def del_kw():
            sel = lb_kw.curselection()
            if not sel:
                return
            kws = core.get_keywords()
            for i in reversed(sel):
                if i < len(kws):
                    kws.pop(i)
            core.save_cfg({"keywords": kws})
            refresh()

        bar = tk.Frame(win, bg=CARD)
        bar.pack(fill="x", padx=18, pady=(4, 14))
        ttk.Button(bar, text="删除选中", command=del_kw).pack(side="left")
        ttk.Button(bar, text="刷新统计", command=refresh).pack(side="left", padx=8)
        ttk.Button(bar, text="查看命中内容", style="Accent.TButton",
                   command=lambda: (win.destroy(), self.set_view("关键词命中"))).pack(side="right")
        refresh()

    def trigger_social_hot(self):
        """抓取社会热搜新闻（微博/知乎/官媒等）并生成摘要。"""
        def job():
            core.init_db()
            n = core.collect_social_news()
            done, hit = core.analyze_social_news(limit=24)
            core.log("社会热搜已更新", f"新增 {n} 条，生成摘要 {done} 条（AI 相关 {hit} 条）")

            def after():
                self.set_view("社会热搜新闻")
                self.refresh_ui()
                messagebox.showinfo("社会热搜已更新",
                                    f"新增 {n} 条热点，生成摘要 {done} 条。\n"
                                    "列表已切换到「社会热搜」，双击条目可打开原文。")
            self.root.after(0, after)
        self.run_bg(job, "正在抓取微博 / 知乎 / 官媒 / 澎湃 / 财联社等社会热搜…")

    def open_log_window(self):
        """运行日志弹窗（不再常驻底部）。"""
        win = getattr(self, "_log_win", None)
        if win is not None and win.winfo_exists():
            win.lift()
            win.focus_force()
            self._refresh_log_text()
            return
        win = tk.Toplevel(self.root)
        win.title("运行日志")
        win.geometry("860x520")
        win.minsize(620, 360)
        win.transient(self.root)
        win.configure(bg=CARD)
        self._log_win = win
        self._log_text_widget = tk.Text(win, wrap="word", bg=INPUT, fg=FG, relief="flat",
                                        font=("Consolas", 9), padx=14, pady=12,
                                        highlightbackground=BORDER, highlightthickness=1)
        sb = ttk.Scrollbar(win, orient="vertical", command=self._log_text_widget.yview)
        self._log_text_widget.configure(yscrollcommand=sb.set)
        self._log_text_widget.pack(side="left", fill="both", expand=True, padx=(14, 0), pady=14)
        sb.pack(side="right", fill="y", padx=(0, 14), pady=14)
        bar = tk.Frame(win, bg=CARD)
        bar.pack(side="bottom", fill="x", padx=14, pady=(0, 12))

        def copy_all():
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(self._log_text_widget.get("1.0", "end"))
            except Exception:
                pass

        ttk.Button(bar, text="复制全部", style="Soft.TButton", command=copy_all).pack(side="left")
        ttk.Button(bar, text="清空", style="Soft.TButton", command=self._clear_log).pack(side="left", padx=8)
        ttk.Button(bar, text="刷新", command=self._refresh_log_text).pack(side="left")
        ttk.Button(bar, text="关闭", style="Accent.TButton", command=win.destroy).pack(side="right")
        self._refresh_log_text()
        win.protocol("WM_DELETE_WINDOW", lambda: self._close_log_window())

    def _close_log_window(self):
        win = getattr(self, "_log_win", None)
        if win is not None and win.winfo_exists():
            win.destroy()
        self._log_win = None
        self._log_text_widget = None

    def _refresh_log_text(self):
        w = getattr(self, "_log_text_widget", None)
        if w is None:
            return
        content = ""
        if os.path.exists(core.LOG_PATH):
            try:
                with open(core.LOG_PATH, encoding="utf-8", errors="ignore") as f:
                    content = "".join(f.readlines()[-400:])
            except Exception:
                content = ""
        w.configure(state="normal")
        w.delete("1.0", "end")
        w.insert("end", content or "（暂无日志）")
        w.configure(state="disabled")
        w.see("end")

    def _clear_log(self):
        try:
            if os.path.exists(core.LOG_PATH):
                open(core.LOG_PATH, "w", encoding="utf-8").close()
        except Exception:
            pass
        self._refresh_log_text()

    def trigger_video_hot(self):
        def job():
            core.init_db()
            n = core.collect_video_hot()
            done, hit = core.analyze_videos(limit=24)
            core.log("视频热点已更新", f"新增 {n} 条，生成摘要 {done} 条（AI 相关 {hit} 条）")

            def after():
                self.v_filter.set("视频热点（热门视频/话题）")
                self.refresh_articles(force=True)
                self.refresh_ui()
                messagebox.showinfo("视频热点已更新",
                                    f"新增 {n} 条热点，生成视频摘要 {done} 条。\n"
                                    "列表已切换到「视频热点」，双击条目可直接打开视频链接。")
            self.root.after(0, after)
        self.run_bg(job, "正在抓取 B 站热门 / 抖音热搜 / 头条热榜…")

    def trigger_report(self):
        def job():
            ds = core.now_cst().strftime("%Y-%m-%d")
            try:
                p, n = core.make_daily_report(ds)
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("日报生成失败", str(e)[:200]))
                return
            core.log("日报已生成", f"{os.path.basename(p)}，{n} 条")
            self.root.after(0, lambda: (self.refresh_ui(),
                                        self._on_report_generated(ds, n, "手动生成")))
        self.run_bg(job, "正在生成今日日报…")

    def trigger_full_push_test(self):
        if self._push_job_running or core.STATUS["state"] == "running":
            messagebox.showinfo("提示", "已有采集或推送任务正在运行，请稍后再试。")
            return
        if not messagebox.askyesno("立即执行一次完整推送", "将立即执行一次完整流程（采集最新资讯 + AI 分析 + 生成日报 + 推送），约需 2~3 分钟。\n现在开始吗？"):
            return
        today = core.now_cst().strftime("%Y-%m-%d")
        self.run_bg(lambda: self._daily_push_job(today, collect=True), "手动触发一次完整日报推送测试")

    # ---------------- 日报富文本阅读器 ----------------
    def view_report(self, date_str=None):
        date_str = date_str or core.now_cst().strftime("%Y-%m-%d")
        old_win = getattr(self, "_report_win", None)
        if old_win is not None:
            try:
                if old_win.winfo_exists():
                    old_win.destroy()
            except Exception:
                pass
        p = os.path.join(core.REPORT_DIR, f"{date_str}.md")
        if not os.path.exists(p):
            try:
                p, _ = core.make_daily_report(date_str)
            except Exception as e:
                messagebox.showerror("错误", str(e))
                return

        win = tk.Toplevel(self.root)
        self._report_win = win
        win.title(f"AI 热点日报 · {date_str}")
        win.attributes("-topmost", True)
        win.after(1500, lambda: win.winfo_exists() and win.attributes("-topmost", False))
        win.geometry("900x780")
        win.minsize(760, 560)
        win.configure(bg=CARD)

        # 工具栏两行布局：避免窄窗口下「打印 PDF」等按钮被截断。
        bar = tk.Frame(win, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        bar.pack(fill="x", padx=12, pady=(10, 8))
        bar_row1 = tk.Frame(bar, bg=CARD)
        bar_row1.pack(fill="x", padx=8, pady=(8, 4))
        bar_row2 = tk.Frame(bar, bg=CARD)
        bar_row2.pack(fill="x", padx=8, pady=(0, 8))
        tk.Label(bar_row1, text="日报日期：", bg=CARD, fg=FG).pack(side="left")
        dvar = tk.StringVar(value=date_str)
        dates = sorted({fn.rsplit(".", 1)[0] for fn in os.listdir(core.REPORT_DIR) if fn.endswith((".md", ".html"))}, reverse=True)
        if date_str not in dates:
            dates.insert(0, date_str)
        dcb = ttk.Combobox(bar_row1, textvariable=dvar, values=dates, width=13)
        dcb.pack(side="left", padx=4)

        body_holder = tk.Frame(win, bg=CARD)
        body_holder.pack(fill="both", expand=True, padx=12)

        t = tk.Text(body_holder, wrap="word", font=("Microsoft YaHei UI", 10), padx=18, pady=14,
                    bg=CARD, fg=FG, relief="flat", spacing3=4)
        sb = ttk.Scrollbar(body_holder, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=sb.set)
        t.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        t.tag_configure("h1", font=("Microsoft YaHei UI", 17, "bold"), foreground=FG, spacing1=6, spacing3=12)
        t.tag_configure("h2", font=("Microsoft YaHei UI", 12, "bold"), foreground=ACCENT, spacing1=14, spacing3=6)
        t.tag_configure("quote", font=("Microsoft YaHei UI", 9), foreground=MUTED, background=SOFT_GREY,
                        lmargin1=10, lmargin2=10, spacing1=6, spacing3=10)
        t.tag_configure("brief", font=("Microsoft YaHei UI", 9), foreground=MUTED, lmargin1=26, lmargin2=26, spacing3=8)
        t.tag_configure("bold", font=("Microsoft YaHei UI", 10, "bold"))
        t.tag_configure("code", font=("Consolas", 9, "bold"), foreground=ACCENT, background=SOFT_BLUE)
        t.tag_configure("item", spacing1=3, lmargin1=6)

        state = {"raw": "", "link_seq": 0, "link_urls": {}}
        self._report_link_urls = state["link_urls"]

        # Text 处于 disabled 时 tag_bind 点击不触发（日报链接点不动的根因）：
        # 改为 widget 级点击/悬停，按鼠标位置的 tag 查 URL map。
        def _link_url_at(event):
            try:
                idx = t.index(f"@{event.x},{event.y}")
            except Exception:
                return None
            for tag in t.tag_names(idx):
                url = state["link_urls"].get(tag)
                if url:
                    return url
            return None

        def _on_text_click(event):
            # v1.6.5 单击/双击都打开原文：双击会先触发 Button-1 再触发
            # Double-Button-1，用同 URL 800ms 去重防开两个标签页；
            # 返回 break 阻止只读 Text 的选中文本吞掉第二次点击。
            url = _link_url_at(event)
            if not url:
                return None
            now = time.time()
            if (state.get("last_url") == url
                    and now - state.get("last_open_ts", 0) < 0.8):
                return "break"
            state["last_url"], state["last_open_ts"] = url, now
            opener = getattr(platform_utils, "open_in_browser", None) or webbrowser.open
            try:
                opener(url)
            except Exception as e:
                messagebox.showerror("打开链接失败", str(e)[:150], parent=win)
            return "break"

        def _on_text_motion(event):
            t.configure(cursor="hand2" if _link_url_at(event) else "")

        t.bind("<Button-1>", _on_text_click)
        t.bind("<Double-Button-1>", _on_text_click)
        t.bind("<Motion>", _on_text_motion)

        _inline_re = re.compile(
            r"\[([^\]]+)\]\((https?://[^)\s]+)\)|(https?://[^\s<>\]]+)|`([^`]+)`|\*\*([^*]+)\*\*")

        def _insert_link(text, url, base_tags):
            state["link_seq"] += 1
            tag = f"link_{state['link_seq']}"
            t.tag_configure(tag, foreground=ACCENT, underline=True)
            state["link_urls"][tag] = url
            t.insert("end", text, tuple(base_tags) + (tag,))

        def insert_inline(text, base_tags):
            """解析一行内的 Markdown 链接/裸 URL/代码/加粗（含 brief 缩进行的链接）。"""
            pos = 0
            for m in _inline_re.finditer(text):
                if m.start() > pos:
                    t.insert("end", text[pos:m.start()], base_tags)
                if m.group(2):
                    _insert_link(m.group(1), m.group(2), base_tags)
                elif m.group(3):
                    url = m.group(3)
                    trail = ""
                    while url and url[-1] in "。，；、）】》\"\'":
                        trail = url[-1] + trail
                        url = url[:-1]
                    _insert_link(url, url, base_tags)
                    if trail:
                        t.insert("end", trail, base_tags)
                elif m.group(4):
                    t.insert("end", m.group(4), tuple(base_tags) + ("code",))
                elif m.group(5):
                    t.insert("end", m.group(5), tuple(base_tags) + ("bold",))
                pos = m.end()
            if pos < len(text):
                t.insert("end", text[pos:], base_tags)

        def render_md(md_text):
            t.configure(state="normal")
            t.delete("1.0", "end")
            state["raw"] = md_text
            state["link_seq"] = 0
            state["link_urls"].clear()
            for raw_line in md_text.splitlines():
                if not raw_line.strip():
                    t.insert("end", "\n")
                    continue
                if raw_line.startswith("   "):
                    # brief 缩进行同样解析链接（此前整行纯文本插入，链接不可点）。
                    insert_inline(raw_line.strip(), ("brief",))
                    t.insert("end", "\n", ("brief",))
                    continue
                line = raw_line.rstrip()
                if line.startswith("# "):
                    insert_inline(line[2:], ("h1",))
                    t.insert("end", "\n", ("h1",))
                    continue
                if line.startswith("## "):
                    insert_inline(line[3:], ("h2",))
                    t.insert("end", "\n", ("h2",))
                    continue
                if line.startswith("> "):
                    insert_inline(line[2:], ("quote",))
                    t.insert("end", "\n", ("quote",))
                    continue
                line_tag = ("item",)
                if line.startswith("- "):
                    line = "• " + line[2:]
                insert_inline(line, line_tag)
                t.insert("end", "\n", line_tag)
            t.configure(state="disabled")

        def load_d():
            ds = dvar.get().strip()
            fp = os.path.join(core.REPORT_DIR, f"{ds}.md")
            if not os.path.exists(fp):
                try:
                    core.make_daily_report(ds)
                except Exception as e:
                    messagebox.showerror("生成失败", str(e), parent=win)
                    return
            if os.path.exists(fp):
                with open(fp, encoding="utf-8") as _f:
                    render_md(_f.read())
            else:
                messagebox.showinfo("提示", f"没有找到 {ds} 的日报", parent=win)

        def regen():
            ds = core.now_cst().strftime("%Y-%m-%d")
            try:
                _p, n = core.make_daily_report(ds)
            except Exception as e:
                messagebox.showerror("失败", str(e), parent=win)
                return
            dvar.set(ds)
            load_d()
            self._on_report_generated(ds, n, "重新生成")

        def copy_md():
            win.clipboard_clear()
            win.clipboard_append(state["raw"])
            messagebox.showinfo("已复制", "Markdown 原文已复制到剪贴板", parent=win)

        ttk.Button(bar_row1, text="加载", command=load_d).pack(side="left", padx=4)
        ttk.Button(bar_row1, text="重新生成今日", command=regen).pack(side="left", padx=4)

        def open_html():
            self._open_daily_html(dvar.get().strip(), parent=win)

        def share_img():
            if media_tools is None:
                messagebox.showinfo("分享图", "media_tools 模块不可用", parent=win)
                return
            try:
                rows = self.query_articles()[:8]
                items = [{"title": r[3], "score": r[1], "source": r[2]} for r in rows]
                out = os.path.join(core.REPORT_DIR, f"share-{dvar.get().strip()}.png")
                res = media_tools.make_share_image("AI 热点日报", dvar.get().strip(), items, out)
                if res:
                    platform_utils.open_path(out)
                else:
                    messagebox.showinfo("分享图", "需要 Pillow 才能生成分享图（打包版已内置）。", parent=win)
            except Exception as e:
                messagebox.showerror("分享图", str(e), parent=win)

        def print_pdf():
            try:
                hp = core.make_daily_report_html(dvar.get().strip())
                pdf = hp.rsplit(".", 1)[0] + ".pdf"
                res = (media_tools.html_to_pdf_via_browser(hp, pdf, run=True)
                       if media_tools else {"ok": False})
                if res.get("ok"):
                    core.log("PDF 已生成", f"{os.path.basename(pdf)}，{res.get('pages') or '?'} 页，尝试 {res.get('attempts') or 1} 次")
                    platform_utils.open_path(pdf)
                else:
                    platform_utils.open_path(hp)
                    detail = str(res.get("error") or res.get("fallback") or "未探测到 Edge/Chrome")
                    messagebox.showwarning(
                        "打印 PDF 未完整生成",
                        f"{detail}\n\n已打开 HTML 日报，可用浏览器 Ctrl+P 另存 PDF；"
                        "若反复失败，请把这条提示截图反馈。", parent=win)
            except Exception as e:
                messagebox.showerror("打印 PDF", str(e), parent=win)

        ttk.Button(bar_row2, text="打开 HTML 日报", style="Accent.TButton", command=open_html).pack(side="left")
        ttk.Button(bar_row2, text="打印 PDF", command=print_pdf).pack(side="left", padx=6)
        ttk.Button(bar_row2, text="分享图", command=share_img).pack(side="left")
        ttk.Button(bar_row2, text="复制 Markdown", command=copy_md).pack(side="left", padx=6)
        ttk.Button(bar_row2, text="打开所在目录",
                   command=lambda: platform_utils.open_path(core.REPORT_DIR)).pack(side="left")
        tk.Label(bar_row2, text="链接单击/双击均可打开原文", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9)).pack(side="right")
        with open(p, encoding="utf-8") as _f:
            render_md(_f.read())

    # ---------------- 添加公众号（多页签） ----------------
    def _dialog_icon(self, win):
        try:
            ico = core.resource_path("app.ico")
            if os.path.exists(ico):
                win.iconbitmap(ico)
        except Exception:
            pass

    def add_mp_dialog(self, tab_index=0):
        win = tk.Toplevel(self.root)
        win.title("公众号中心")
        _s = getattr(self, "ui_scale", 1.0)
        _w = min(int(1020 * _s), win.winfo_screenwidth() - 40)
        _h = min(int(740 * _s), win.winfo_screenheight() - 60)
        win.geometry(f"{_w}x{_h}")
        win.minsize(min(900, _w), min(640, _h))
        win.transient(self.root)
        win.configure(bg=CARD)
        self._dialog_icon(win)

        mp_header = tk.Frame(win, bg=SOFT_BLUE, highlightbackground=BORDER, highlightthickness=1)
        mp_header.pack(fill="x", padx=16, pady=(14, 10))
        tk.Label(mp_header, text="公众号中心", bg=SOFT_BLUE, fg=FG,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        tk.Label(mp_header, text="默认免登录添加：搜索公众号 / 粘贴链接 / 手动添加；微信读书扫码为可选方式（同步书架时再用）",
                 bg=SOFT_BLUE, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=14, pady=(0, 2))
        _weread_logged = bool(core.get_cfg().get("weread_cookie"))
        tk.Label(mp_header,
                 text=("微信读书：已保存登录状态（可选功能，书架同步可用）" if _weread_logged
                       else "微信读书：未登录（不影响免登录添加；需要同步书架时再到「微信读书扫码（可选）」页签登录）"),
                 bg=SOFT_BLUE, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=14, pady=(0, 10))
        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=12, pady=(0, 10))
        self._mp_notebook = nb
        # 页签顺序（v1.6.3 免登录优先）：0 搜索 / 1 粘贴链接 / 2 手动添加 / 3 已订阅管理 / 4 微信读书扫码（可选）
        # 先按此顺序建页签框，下方各段只负责填充内容，填充顺序不影响页签顺序。
        tab_search = tk.Frame(nb, bg=CARD)
        nb.add(tab_search, text="搜索公众号")
        tab_link = tk.Frame(nb, bg=CARD)
        nb.add(tab_link, text="粘贴链接")
        tab_name = tk.Frame(nb, bg=CARD)
        nb.add(tab_name, text="手动添加")
        tab_mgr = tk.Frame(nb, bg=CARD)
        nb.add(tab_mgr, text="已订阅管理")
        tab_qr = tk.Frame(nb, bg=CARD)
        nb.add(tab_qr, text="扫码同步（可选）")

        qr_state = {"session": None, "gen": 0, "items": [], "filtered": []}

        def get_existing_ids():
            conn = sqlite3.connect(core.DB_PATH, timeout=30)
            ids = {r[0] for r in conn.execute("SELECT id FROM mps").fetchall()}
            conn.close()
            return ids

        def stop_qr():
            if qr_state["session"]:
                try:
                    qr_state["session"].stop()
                except Exception:
                    pass

        win.protocol("WM_DELETE_WINDOW", lambda: (stop_qr(), win.destroy()))
        win.bind("<Destroy>", lambda e: stop_qr() if e.widget == win else None)

        # ===== Tab 4: 微信读书扫码（可选）扫码授权 + 勾选 =====
        tk.Label(tab_qr, text="说明：这是可选方式——扫码登录微信读书后同步「我关注的公众号」。不扫码也能用「搜索公众号 / 粘贴链接 / 手动添加」免登录添加全网任意公众号。",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8), wraplength=930, justify="left").pack(side="bottom", anchor="w", padx=14, pady=(2, 8))
        body_qr = tk.Frame(tab_qr, bg=CARD)
        body_qr.pack(fill="both", expand=True)

        left_qr = tk.Frame(body_qr, bg=SOFT_GREY, highlightbackground=BORDER, highlightthickness=1, width=290)
        left_qr.pack(side="left", fill="y", padx=(6, 10), pady=8)
        left_qr.pack_propagate(False)
        tk.Label(left_qr, text="① 手机微信扫码授权", bg=SOFT_GREY, fg=FG, font=FONT_BOLD).pack(pady=(12, 4))
        tk.Label(left_qr, text="登录微信读书接口以读取关注的公众号", bg=SOFT_GREY, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(pady=(0, 8))
        qr_canvas = tk.Canvas(left_qr, width=208, height=208, bg="white", highlightthickness=1, highlightbackground=BORDER)
        qr_canvas.pack(pady=4)
        qr_canvas.create_text(104, 104, text="正在生成二维码…", fill=MUTED, font=FONT_MAIN)
        v_qr_status = tk.StringVar(value="准备扫码…")
        v_qr_detail = tk.StringVar(value="正在准备微信读书连接")
        status_card = tk.Frame(left_qr, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        status_card.pack(fill="x", padx=12, pady=(8, 6))
        tk.Label(status_card, textvariable=v_qr_status, bg=CARD, fg=ACCENT,
                 font=("Microsoft YaHei UI", 9, "bold"), wraplength=240, justify="left").pack(
                     anchor="w", padx=10, pady=(8, 2))
        tk.Label(status_card, textvariable=v_qr_detail, bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 8), wraplength=240, justify="left").pack(
                     anchor="w", padx=10, pady=(0, 8))

        btn_qr = tk.Frame(left_qr, bg=SOFT_GREY)
        # 先占底部空间：旧版按钮排在状态卡后，125% 缩放下被窗口底部吞掉
        btn_qr.pack(side="bottom", fill="x", padx=8, pady=(4, 10))

        right_qr = tk.Frame(body_qr, bg=CARD)
        right_qr.pack(side="left", fill="both", expand=True, padx=(4, 8), pady=8)
        tk.Label(right_qr, text="② 选择要添加的公众号（点击条目即可勾选/取消）", bg=CARD, fg=FG, font=FONT_BOLD).pack(anchor="w")

        f_bar = tk.Frame(right_qr, bg=CARD)
        f_bar.pack(fill="x", pady=8)
        v_qr_search = tk.StringVar()
        tk.Label(f_bar, text="筛选：", bg=CARD, fg=MUTED).pack(side="left")
        es = ttk.Entry(f_bar, textvariable=v_qr_search, width=20)
        es.pack(side="left")
        v_sel_info = tk.StringVar(value="尚未加载列表")
        tk.Label(f_bar, textvariable=v_sel_info, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(side="right")

        lb_frame = tk.Frame(right_qr, bg=CARD)
        lb_frame.pack(fill="both", expand=True)
        lb_qr = tk.Listbox(lb_frame, selectmode="multiple", font=("Microsoft YaHei UI", 10),
                           activestyle="none", selectbackground=SEL, selectforeground=FG,
                           highlightthickness=1, highlightbackground=BORDER, bd=0)
        lsb = ttk.Scrollbar(lb_frame, orient="vertical", command=lb_qr.yview)
        lb_qr.configure(yscrollcommand=lsb.set)
        lb_qr.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")
        qr_empty = tk.Label(lb_frame, text="公众号列表将在这里显示\n\n扫码成功后自动加载书架；不扫码可直接用\n「搜索公众号 / 粘贴链接 / 手动添加」免登录添加。",
                            bg=SOFT_GREY, fg=MUTED, font=("Microsoft YaHei UI", 10),
                            justify="center", wraplength=330)
        qr_empty.place(relx=0.5, rely=0.45, anchor="center")

        def apply_qr_filter(_e=None):
            kw = v_qr_search.get().strip().lower()
            ex = get_existing_ids()
            qr_state["filtered"] = [it for it in qr_state["items"] if kw in it["name"].lower() or kw in it["id"].lower()]
            lb_qr.selection_clear(0, "end")
            lb_qr.delete(0, "end")
            if not qr_state["filtered"]:
                if qr_empty.winfo_exists():
                    qr_empty.lift()
                v_sel_info.set("暂无公众号")
            else:
                qr_empty.lower()
            auto_n = 0
            for idx, it in enumerate(qr_state["filtered"]):
                is_ex = it["id"] in ex
                prefix = "✔ 已添加 · " if is_ex else ""
                lb_qr.insert("end", f"{prefix}{it['name']}")
                if is_ex:
                    lb_qr.itemconfigure(idx, foreground="#94A3B8")
                else:
                    lb_qr.selection_set(idx)
                    auto_n += 1
            v_sel_info.set(f"书架共 {len(qr_state['items'])} 个，已默认勾选 {auto_n} 个未添加项")

        es.bind("<KeyRelease>", apply_qr_filter)
        lb_qr.bind("<ButtonRelease-1>", lambda e: v_sel_info.set(
            f"当前手动选中 {len(lb_qr.curselection())} 个（列表共 {len(qr_state['filtered'])} 项）"))

        def load_shelf_into_qr():
            qr_state["load_gen"] = qr_state.get("load_gen", 0) + 1
            load_gen = qr_state["load_gen"]
            v_qr_status.set("正在读取公众号…")
            v_qr_detail.set("正在同步你的微信读书书架，请稍候")

            def job():
                try:
                    shelf = core.weread_shelf_mps(force=True)
                    items = [{"id": x["id"], "name": x["name"]} for x in shelf]
                except Exception as e:
                    if qr_state["load_gen"] != load_gen:
                        return
                    def failed():
                        v_qr_status.set("暂时无法读取公众号")
                        v_qr_detail.set("可扫码重新登录重试；也可以直接用搜索/粘贴链接/手动添加免登录添加，不必登录")
                        qr_empty.configure(text="读取失败\n\n可扫描左侧二维码重新登录，\n或切换到「搜索公众号 / 粘贴链接 / 手动添加」免登录添加。")
                        qr_empty.lift()
                    ui_call(win, failed)
                    return

                def done():
                    if qr_state["load_gen"] != load_gen:
                        return
                    qr_state["items"] = items
                    v_qr_status.set(f"已同步 {len(items)} 个公众号" if items else "书架中暂无公众号")
                    v_qr_detail.set("未添加的已默认勾选，确认后点击右下角添加" if items else "请先在微信读书关注公众号，然后重新读取")
                    qr_empty.configure(text="书架中暂无公众号\n\n可先在微信读书关注公众号后重新读取，\n或使用「搜索公众号 / 粘贴链接 / 手动添加」免登录添加。")
                    apply_qr_filter()
                    core.log("公众号书架已同步", f"共 {len(items)} 个公众号")
                    self.refresh_ui()
                ui_call(win, done)
            threading.Thread(target=job, daemon=True).start()

        def start_qr_flow():
            stop_qr()
            qr_state["gen"] += 1
            my_gen = qr_state["gen"]
            sess = WereadQRLogin()
            qr_state["session"] = sess
            qr_canvas.delete("all")
            qr_canvas.create_text(104, 104, text="正在获取二维码…", fill=MUTED, font=FONT_MAIN)
            v_qr_status.set("正在连接微信服务器…")
            v_qr_detail.set("正在获取本次登录二维码")

            def worker():
                try:
                    _uid, url = sess.start()
                except Exception as e:
                    ui_call(win, lambda: v_qr_status.set(f"二维码获取失败：{str(e)[:50]}"))
                    return
                if qr_state["gen"] != my_gen:
                    return

                def draw():
                    draw_qr(qr_canvas, url, 208)
                    v_qr_status.set("请用微信「扫一扫」扫码")
                    v_qr_detail.set("扫码后在手机上确认登录，公众号会自动显示")
                ui_call(win, draw)

                start_t = time.time()
                while not sess.stop_event.is_set() and time.time() - start_t < 300:
                    try:
                        res = sess.check_once(timeout=40)
                    except Exception as e:
                        res = {"state": "error", "msg": str(e)[:60]}
                    if sess.stop_event.is_set() or qr_state["gen"] != my_gen:
                        return
                    st = res.get("state")
                    if st == "waiting":
                        ui_call(win, lambda: v_qr_status.set("等待扫码…（请用微信扫一扫）"))
                    elif st == "scanned":
                        ui_call(win, lambda: v_qr_status.set("已扫码！请在手机上点「确认登录」"))
                    elif st in ("need_otp", "error"):
                        ui_call(win, lambda m=res.get("msg", "登录失败"): v_qr_status.set(m))
                        return
                    elif st == "ok":
                        core.save_cfg({"weread_cookie": res["cookie"]})
                        core.log("微信扫码登录成功", "Cookie 已自动保存并刷新")

                        def after_login():
                            v_qr_status.set("登录成功，正在同步公众号")
                            v_qr_detail.set("授权已保存，正在读取书架，请稍候")
                            load_shelf_into_qr()
                        ui_call(win, after_login)
                        return
                    time.sleep(1.5)
                if qr_state["gen"] == my_gen:
                    ui_call(win, lambda: v_qr_status.set("二维码已过期或超时，请点下方「刷新二维码」"))

            threading.Thread(target=worker, daemon=True).start()

        def add_selected_qr():
            sel = lb_qr.curselection()
            if not sel:
                messagebox.showinfo("提示", "请先点击勾选至少一个公众号", parent=win)
                return
            recs = []
            for i in sel:
                if i >= len(qr_state["filtered"]):
                    continue
                it = qr_state["filtered"][i]
                recs.append({"id": it["id"], "name": it["name"], "tier": core.guess_tier(it["name"])})
            n = core.add_mp_records(recs)
            core.log("公众号添加完成", f"勾选 {len(recs)} 个，新增 {n} 个")
            messagebox.showinfo("添加成功", f"已勾选 {len(recs)} 个，成功新增 {n} 个公众号！\n点击主界面「立即采集并分析」即可抓取。", parent=win)
            apply_qr_filter()
            reload_mgr()
            self.refresh_ui()

        def select_all_unadded():
            lb_qr.selection_clear(0, "end")
            for i in range(lb_qr.size()):
                if lb_qr.itemcget(i, "foreground") != "#94A3B8":
                    lb_qr.selection_set(i)

        ttk.Button(btn_qr, text="刷新二维码", command=start_qr_flow).pack(fill="x", padx=8, pady=3)
        ttk.Button(btn_qr, text="不扫码·直接读书架", command=load_shelf_into_qr).pack(fill="x", padx=8, pady=3)

        act_qr = tk.Frame(right_qr, bg=CARD)
        act_qr.pack(fill="x", pady=(8, 0))
        ttk.Button(act_qr, text="全选未添加", command=select_all_unadded).pack(side="left")
        ttk.Button(act_qr, text="清空选择", command=lambda: lb_qr.selection_clear(0, "end")).pack(side="left", padx=6)
        ttk.Button(act_qr, text="添加勾选的公众号", style="Accent.TButton", command=add_selected_qr).pack(side="right")

        # ===== Tab 1: 粘贴链接（免登录） =====
        tk.Label(tab_link, text="粘贴任意公众号文章链接，自动反查公众号名称与 ID（支持一次粘贴多条）",
                 bg=CARD, fg=FG, font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", padx=16, pady=(14, 4))
        tk.Label(tab_link, text="获取方法：在微信里打开该公众号任意一篇文章 → 右上角「···」→「复制链接」→ 回到这里 Ctrl+V 粘贴。\n"
                                "优点：无需 Cookie、无需先在微信读书关注、可以添加全网任意公众号！",
                 bg=CARD, fg=MUTED, justify="left", wraplength=920).pack(anchor="w", padx=16, pady=(0, 8))
        t_links = tk.Text(tab_link, height=4, wrap="word", font=("Consolas", 10), bg=INPUT, fg=FG,
                          highlightthickness=1, highlightbackground=BORDER, relief="flat")
        t_links.pack(fill="x", padx=16)
        # 解析按钮紧贴输入框（旧版在预览框下方，125% 下被吞，看不到提交入口）
        link_bar = tk.Frame(tab_link, bg=CARD)
        link_bar.pack(fill="x", padx=16, pady=(8, 0))
        btn_parse = ttk.Button(link_bar, text="解析并添加", style="Accent.TButton",
                               command=lambda: run_link_parse())
        btn_parse.pack(side="left")
        ttk.Button(link_bar, text="清空输入", style="Soft.TButton",
                   command=lambda: (t_links.delete("1.0", "end"),
                                    v_link_status.set("已清空，粘贴链接后点「解析并添加」"))).pack(side="left", padx=8)
        v_link_status = tk.StringVar(value="粘贴链接后点「解析并添加」（粘贴公众号链接会自动解析）")
        tk.Label(link_bar, textvariable=v_link_status, bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9)).pack(side="left", padx=6)
        def _auto_parse(_e=None):
            def _check():
                txt = t_links.get("1.0", "end")
                if "mp.weixin.qq.com" in txt:
                    run_link_parse()
            win.after(350, _check)
        t_links.bind("<<Paste>>", _auto_parse)

        res_head = tk.Frame(tab_link, bg=CARD)
        res_head.pack(fill="x", padx=16, pady=(10, 4))
        tk.Label(res_head, text="解析结果", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 10, "bold")).pack(side="left")
        tk.Label(res_head, text="选中一行后可读取原文、打开公众号主页或复制 ID", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9)).pack(side="right")

        res_tree = ttk.Treeview(tab_link, columns=("name", "id", "status"), show="headings", height=4)
        for cid, txt, w in (("name", "公众号名称", 240), ("id", "公众号 ID", 230), ("status", "状态", 300)):
            res_tree.heading(cid, text=txt)
            res_tree.column(cid, width=w, anchor="w")
        res_tree.tag_configure("odd", background=CARD)
        res_tree.tag_configure("even", background=ROW_ALT)
        res_tree.pack(fill="x", padx=16)
        link_records = {}

        act_link = tk.Frame(tab_link, bg=CARD)
        act_link.pack(fill="x", padx=16, pady=8)
        preview = tk.Text(tab_link, height=5, wrap="word", font=FONT_MAIN, bg=INPUT, fg=FG, relief="flat",
                          highlightthickness=1, highlightbackground=BORDER)
        preview.pack(fill="both", expand=True, padx=16, pady=(0, 12))

        def current_link_rec():
            sel = res_tree.selection()
            if not sel:
                messagebox.showinfo("提示", "请先在解析结果里选中一行", parent=win)
                return None
            return link_records.get(sel[0])

        def do_read_article():
            rec = current_link_rec()
            if not rec:
                return
            mid = rec["id"]
            preview.configure(state="normal")
            preview.delete("1.0", "end")
            preview.insert("end", f"正在读取《{rec['name']}》最新一篇…\n")
            preview.configure(state="disabled")

            def job():
                try:
                    art = core.fetch_mp_article(mid)
                except Exception as e:
                    def fail():
                        preview.configure(state="normal")
                        preview.delete("1.0", "end")
                        preview.insert("end", f"读取失败：{str(e)[:120]}\n\n"
                                       f"可点「浏览器打开原文」直接查看文章页面。")
                        preview.configure(state="disabled")
                    ui_call(win, fail)
                    return

                def show():
                    preview.configure(state="normal")
                    preview.delete("1.0", "end")
                    preview.insert("end", f"{art['title']}\n{art['url']}\n\n{art['body'] or '（正文需在微信内查看）'}")
                    preview.configure(state="disabled")
                ui_call(win, show)
            threading.Thread(target=job, daemon=True).start()

        def open_in_browser():
            rec = current_link_rec()
            if not rec:
                return
            try:
                webbrowser.open(rec["url"])
            except Exception as e:
                messagebox.showerror("打开失败", str(e)[:120], parent=win)

        def open_homepage():
            rec = current_link_rec()
            if not rec:
                return
            url = rec.get("home") or ""
            if not url:
                messagebox.showinfo("提示", "未取到该公众号主页地址，可先复制 ID 到微信搜索", parent=win)
                return
            try:
                webbrowser.open(url)
            except Exception as e:
                messagebox.showerror("打开失败", str(e)[:120], parent=win)

        def copy_mp_id():
            rec = current_link_rec()
            if not rec:
                return
            try:
                self.root.clipboard_clear()
                self.root.clipboard_append(rec["id"])
            except Exception:
                pass

        ttk.Button(act_link, text="读取原文", style="Accent.TButton", command=do_read_article).pack(side="left")
        ttk.Button(act_link, text="浏览器打开原文", command=open_in_browser).pack(side="left", padx=8)
        ttk.Button(act_link, text="打开公众号主页", command=open_homepage).pack(side="left")
        ttk.Button(act_link, text="复制公众号 ID", command=copy_mp_id).pack(side="left", padx=8)

        def run_link_parse():
            txt = t_links.get("1.0", "end").strip()
            if not txt:
                v_link_status.set("请先粘贴至少一个公众号文章链接")
                messagebox.showinfo("提示", "请先粘贴至少一个公众号文章链接", parent=win)
                return
            btn_parse.configure(state="disabled", text="解析中…")
            v_link_status.set("正在解析链接，请稍候…")
            res_tree.delete(*res_tree.get_children())
            link_records.clear()
            preview.configure(state="normal")
            preview.delete("1.0", "end")
            preview.insert("end", "正在解析链接…\n")
            preview.configure(state="disabled")

            def job():
                try:
                    results = core.add_mps_from_text_urls(txt)
                    extra = core.parse_link_details(txt)
                except Exception as e:
                    def fail():
                        btn_parse.configure(state="normal", text="解析并添加")
                        v_link_status.set(f"解析失败：{str(e)[:80]}，请检查链接后重试")
                    ui_call(win, fail)
                    return

                def show():
                    res_tree.delete(*res_tree.get_children())
                    preview.configure(state="normal")
                    preview.delete("1.0", "end")
                    for ok, label, msg in results:
                        mark = "✔ 已添加：" if ok else "✘ 失败："
                        rec = extra.get(label, {})
                        row_id = res_tree.insert("", "end", values=(label, rec.get("id", ""),
                                                                   f"{mark}{msg}"))
                        link_records[row_id] = {"name": label, "id": rec.get("id", ""),
                                                "url": rec.get("url", ""), "home": rec.get("home", "")}
                    if not results:
                        preview.insert("end", "没有解析到可识别的公众号文章链接。")
                        v_link_status.set("未解析到公众号链接，请确认粘贴的是 mp.weixin.qq.com 文章链接")
                    else:
                        ok_n = sum(1 for ok, _l, _m in results if ok)
                        v_link_status.set(f"解析完成：成功添加 {ok_n} 个，失败 {len(results) - ok_n} 个（详情见下方结果）")
                    btn_parse.configure(state="normal", text="解析并添加")
                    preview.configure(state="disabled")
                ui_call(win, show)
            threading.Thread(target=job, daemon=True).start()

        # ===== Tab 0: 搜索公众号（免登录，多通道） =====
        tk.Label(tab_search, text="按名称搜索公众号（免登录）：同时查询「已订阅列表」「微信读书书架」「搜狗微信」",
                 bg=CARD, fg=FG, font=FONT_BOLD).pack(anchor="w", padx=16, pady=(14, 4))
        tk.Label(tab_search, text="也可以直接粘贴公众号主页链接（mp.weixin.qq.com/mp/profile_ext?action=home&__biz=...），"
                                  "软件会自动解析出公众号 ID 并添加。未登录微信读书时书架通道无结果属正常，不影响免登录添加。",
                 bg=CARD, fg=MUTED, justify="left", wraplength=920).pack(anchor="w", padx=16, pady=(0, 8))
        r_s = tk.Frame(tab_search, bg=CARD)
        r_s.pack(fill="x", padx=16)
        e_sname = ttk.Entry(r_s, width=30)
        e_sname.pack(side="left")
        ttk.Button(r_s, text="搜索", style="Accent.TButton", command=lambda: do_search(e_sname.get().strip())).pack(side="left", padx=8)
        ttk.Button(r_s, text="按主页链接添加", command=lambda: do_home(e_sname.get().strip())).pack(side="left")

        lbl_sinfo = tk.Label(tab_search,
                             text=("" if core.get_cfg().get("weread_cookie") else
                                   "未登录微信读书：仍可免登录搜索与添加（已订阅/搜狗通道）；书架通道需到「微信读书扫码（可选）」登录后才有结果。"),
                             bg=CARD, fg=MUTED, justify="left", wraplength=920)
        lbl_sinfo.pack(anchor="w", padx=16, pady=(6, 4))
        tree_s = ttk.Treeview(tab_search, columns=("name", "id", "src", "wechat"), show="headings", height=8)
        for cid, txt, w in (("name", "公众号名称", 260), ("id", "公众号 ID", 230),
                            ("src", "来源通道", 130), ("wechat", "微信号", 140)):
            tree_s.heading(cid, text=txt)
            tree_s.column(cid, width=w, anchor="w")
        tree_s.pack(fill="both", expand=True, padx=16, pady=4)
        found_records = {}

        def do_search(name):
            if not name:
                messagebox.showinfo("提示", "请输入公众号名称", parent=win)
                return
            lbl_sinfo.configure(text="正在搜索…", fg=MUTED)

            def job():
                results, errors = core.search_mp_by_name(name)

                def show():
                    tree_s.delete(*tree_s.get_children())
                    found_records.clear()
                    for r in results:
                        rid = tree_s.insert("", "end", values=(r["name"], r["id"], r["source"], r.get("wechat_id", "")))
                        found_records[rid] = r
                    msg = f"共找到 {len(results)} 个结果"
                    if errors:
                        msg += "　（" + "；".join(errors[:2]) + "）"
                    if not core.get_cfg().get("weread_cookie"):
                        msg += "　未登录微信读书时书架通道无结果属正常，可直接添加搜到的结果，或用「粘贴链接 / 手动添加」。"
                    lbl_sinfo.configure(text=msg, fg=FG if results else RED)
                ui_call(win, show)
            threading.Thread(target=job, daemon=True).start()

        def do_home(url):
            if not url.startswith("http"):
                messagebox.showinfo("提示", "请粘贴公众号主页链接（以 http 开头）", parent=win)
                return

            def job():
                try:
                    rec = core.parse_mp_home_url(url)
                except Exception as e:
                    ui_call(win, lambda: lbl_sinfo.configure(text=f"解析失败：{str(e)[:90]}", fg=RED))
                    return

                def show():
                    n = core.add_mp_records([{"id": rec["id"], "name": rec["name"], "tier": core.guess_tier(rec["name"])}])
                    tree_s.delete(*tree_s.get_children())
                    found_records.clear()
                    rid = tree_s.insert("", "end", values=(rec["name"], rec["id"], "主页链接", ""))
                    found_records[rid] = rec
                    lbl_sinfo.configure(text=f"已解析并添加：{rec['name']}（{rec['id']}），新增 {n} 条", fg=GREEN)
                ui_call(win, show)
            threading.Thread(target=job, daemon=True).start()

        def add_found():
            sel = tree_s.selection()
            if not sel:
                messagebox.showinfo("提示", "请先选中要添加的公众号", parent=win)
                return
            recs = []
            for i in sel:
                r = found_records.get(i)
                if not r:
                    continue
                if r["id"].startswith("sogou:"):
                    messagebox.showinfo(
                        "需要手动添加",
                        f"「{r['name']}」来自搜狗微信（微信号：{r.get('wechat_id') or '未知'}）。\n"
                        "搜狗只提供名称与微信号，无法反查公众号 ID。\n"
                        "可到「手动添加」页签填名称 + 该微信号免登录添加；"
                        "或在微信「搜一搜」找到公众号后，复制任意文章链接到「粘贴链接」页签添加。",
                        parent=win)
                    continue
                recs.append({"id": r["id"], "name": r["name"], "tier": core.guess_tier(r["name"])})
            if not recs:
                return
            n = core.add_mp_records(recs)
            lbl_sinfo.configure(text=f"已添加 {len(recs)} 个公众号（新增 {n} 条）", fg=GREEN)
            core.log("搜索添加公众号", f"{len(recs)} 个，新增 {n}")

        bar_s = tk.Frame(tab_search, bg=CARD)
        bar_s.pack(fill="x", padx=16, pady=(6, 12))
        ttk.Button(bar_s, text="添加选中", style="Accent.TButton", command=add_found).pack(side="left")
        tk.Label(bar_s, text="提示：搜狗通道只给名称与微信号，可到「手动添加」页签填名称+微信号添加",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(side="left", padx=12)

        # ===== Tab 2: 手动添加（免登录）+ 书架匹配（可选，需登录） =====
        tk.Label(tab_name, text="方式一：手动添加（免登录）", font=FONT_BOLD, bg=CARD, fg=FG).pack(
            anchor="w", padx=16, pady=(14, 4))
        tk.Label(tab_name,
                 text="填公众号名称 + 标识即可添加。标识支持：MP_WXS_ 开头 ID、纯数字 fakeid、"
                      "__biz（biz 参数）、微信号（如 gh_ 开头或自定义微信号）。仅填微信号时先保存为待补全，拿到文章/主页链接后再补全 ID。",
                 bg=CARD, fg=MUTED, justify="left", wraplength=920).pack(anchor="w", padx=16, pady=(0, 8))
        r2 = tk.Frame(tab_name, bg=CARD)
        r2.pack(fill="x", padx=16, pady=6)
        tk.Label(r2, text="名称：", bg=CARD, fg=FG).pack(side="left")
        e_n2 = ttk.Entry(r2, width=22)
        e_n2.pack(side="left", padx=(2, 10))
        tk.Label(r2, text="标识（MP_WXS_/数字/biz/微信号）：", bg=CARD, fg=FG).pack(side="left")
        e_id = ttk.Entry(r2, width=30)
        e_id.pack(side="left", padx=(2, 10))

        out_name = tk.Text(tab_name, height=6, wrap="word", font=FONT_MAIN, bg=SOFT_GREY, relief="flat")
        out_name.pack(fill="x", padx=16, pady=8)

        def say_name(t):
            out_name.insert("end", t + "\n")
            out_name.see("end")

        def do_manual():
            nm, ident = e_n2.get().strip(), e_id.get().strip()
            if not nm:
                say_name("请填写公众号名称")
                messagebox.showinfo("手动添加", "请填写公众号名称", parent=win)
                return
            if not ident:
                say_name("请填写标识：MP_WXS_ 开头 ID、纯数字 fakeid、biz 或微信号")
                messagebox.showinfo("手动添加", "请填写公众号标识（MP_WXS_/数字/biz/微信号）", parent=win)
                return
            fn = getattr(core, "add_mp_manual", None)
            if callable(fn):
                try:
                    res = fn(nm, ident)
                except Exception as e:
                    say_name(f"手动添加失败：{e}")
                    messagebox.showerror("手动添加失败", str(e)[:200], parent=win)
                    return
                # add_mp_manual 返回值容错：(ok,msg) / dict / bool / 新增数 / ID 字符串 / None
                if isinstance(res, (tuple, list)):
                    if res and isinstance(res[0], bool):
                        ok = res[0]
                        msg = str(res[1]) if len(res) > 1 and res[1] else (
                            f"已添加：{nm or ident}（{ident}）" if ok else "手动添加失败")
                    elif res:
                        ok, msg = True, f"已添加：{nm or ident}（{res[0]}）"
                    else:
                        ok, msg = True, f"已添加：{nm or ident}（{ident}）"
                elif isinstance(res, dict):
                    ok = bool(res.get("ok", True))
                    detail = str(res.get("msg") or res.get("message") or res.get("guidance") or "")
                    msg = f"{res.get('name') or nm}（{res.get('id') or ident}）"
                    msg = f"已添加：{msg}。{detail}" if detail else f"已添加：{msg}"
                elif isinstance(res, bool):
                    ok = res
                    msg = f"已添加：{nm or ident}（{ident}）" if ok else "手动添加失败，请检查标识是否正确"
                elif isinstance(res, int):
                    ok, msg = True, f"已添加：{nm or ident}（{ident}），新增 {res} 条（0 表示此前已订阅）"
                elif isinstance(res, str) and res:
                    ok, msg = True, f"已添加：{nm or ident}（{res}）"
                else:
                    ok, msg = True, f"已添加：{nm or ident}（{ident}）"
                say_name(msg)
                if ok:
                    e_id.delete(0, "end")
                    reload_mgr()
                    self.refresh_ui()
                else:
                    messagebox.showerror("手动添加失败", msg, parent=win)
                return
            # core 尚无 add_mp_manual 时的降级：仅 MP_WXS_/纯数字可直接入库。
            mid = "MP_WXS_" + ident if ident.isdigit() else ident
            if mid.startswith("MP_WXS_") and len(mid) >= 10:
                name = nm or mid.replace("MP_WXS_", "公众号_")
                core.add_mp_records([{"id": mid, "name": name, "tier": core.guess_tier(name)}])
                say_name(f"已添加：{name}（{mid}）")
                e_id.delete(0, "end")
                reload_mgr()
                self.refresh_ui()
            else:
                msg = ("当前版本暂不支持用 biz/微信号手动添加，请改用「搜索公众号」或"
                       "「粘贴链接」免登录添加（无需登录微信读书）。")
                say_name(msg)
                messagebox.showinfo("手动添加", msg, parent=win)

        ttk.Button(r2, text="手动添加", style="Accent.TButton", command=do_manual).pack(side="left")

        ttk.Separator(tab_name, orient="horizontal").pack(fill="x", padx=16, pady=12)
        tk.Label(tab_name, text="方式二：按名称匹配微信读书书架（可选，需已登录微信读书）",
                 font=FONT_BOLD, bg=CARD, fg=FG).pack(anchor="w", padx=16, pady=(0, 4))
        tk.Label(tab_name,
                 text=("已保存微信读书登录状态，可匹配书架中的公众号。" if core.get_cfg().get("weread_cookie")
                       else "未登录微信读书：书架匹配暂不可用，但不影响上面的免登录手动添加；"
                            "需要时到「微信读书扫码（可选）」页签登录。"),
                 bg=CARD, fg=MUTED, justify="left", wraplength=920).pack(anchor="w", padx=16, pady=(0, 6))
        r1 = tk.Frame(tab_name, bg=CARD)
        r1.pack(fill="x", padx=16)
        e_name = ttk.Entry(r1, width=28)
        e_name.pack(side="left")
        c_tier = ttk.Combobox(r1, values=("自动分级", "T1_5（AI/技术垂直）", "T2（综合媒体）"),
                              state="readonly", width=18)
        c_tier.set("自动分级")
        c_tier.pack(side="left", padx=8)

        def do_by_name():
            name = e_name.get().strip()
            if not name:
                say_name("请输入公众号名称")
                return
            if not core.get_cfg().get("weread_cookie"):
                say_name("未登录微信读书，书架匹配不可用（不阻断免登录添加）："
                         "请用上面的「手动添加」，或「搜索公众号 / 粘贴链接」；"
                         "需要书架同步时到「微信读书扫码（可选）」页签登录。")
                return
            say_name(f"正在查询微信读书书架，匹配「{name}」…")

            def job():
                try:
                    shelf = core.weread_shelf_mps(force=True)
                except Exception as e:
                    ui_call(win, lambda: say_name(
                        f"读取书架失败：{e}\n建议改用「搜索公众号 / 粘贴链接 / 手动添加」（均免登录），"
                        "或到「微信读书扫码（可选）」重新登录后重试"))
                    return
                k = name.lower()
                matched = [x for x in shelf if k in x["name"].lower() or x["name"].lower() in k]
                if not matched:
                    names = "、".join(x["name"] for x in shelf) or "（空）"
                    ui_call(win, lambda: say_name(f"书架中未找到「{name}」。\n当前书架公众号：{names}"))
                    return
                records = []
                for x in matched:
                    tier = None if c_tier.get() == "自动分级" else c_tier.get().split("（")[0].strip()
                    records.append({"id": x["id"], "name": x["name"], "tier": tier or core.guess_tier(x["name"])})
                n = core.add_mp_records(records)
                ui_call(win, lambda: (say_name(f"已匹配 {len(matched)} 个，新增 {n} 个：" +
                                               "、".join(x["name"] for x in matched)),
                                      reload_mgr(), self.refresh_ui()))
            threading.Thread(target=job, daemon=True).start()

        ttk.Button(r1, text="按名称匹配添加", command=do_by_name).pack(side="left", padx=4)

        # ===== Tab 3: 已订阅管理 =====
        tk.Label(tab_mgr, text="已订阅的公众号列表（支持 Ctrl/Shift 多选删除）", bg=CARD, fg=FG, font=FONT_BOLD).pack(anchor="w", padx=16, pady=(14, 6))
        mgr_list = tk.Listbox(tab_mgr, selectmode="extended", font=FONT_MAIN, activestyle="dotbox",
                              highlightthickness=1, highlightbackground=BORDER, bd=0)
        mgr_list.pack(fill="both", expand=True, padx=16)

        def reload_mgr():
            conn = sqlite3.connect(core.DB_PATH, timeout=30)
            rows = conn.execute("SELECT id,name,tier FROM mps ORDER BY rowid").fetchall()
            conn.close()
            mgr_list.delete(0, "end")
            for mid, name, tier in rows:
                mgr_list.insert("end", f"{name}    [{tier}]    （{mid}）")

        def del_mgr():
            idxs = mgr_list.curselection()
            if not idxs:
                messagebox.showinfo("提示", "请先选中要删除的公众号", parent=win)
                return
            conn = sqlite3.connect(core.DB_PATH, timeout=30)
            rows = conn.execute("SELECT id,name,tier FROM mps ORDER BY rowid").fetchall()
            n = 0
            for i in reversed(idxs):
                if i < len(rows):
                    conn.execute("DELETE FROM mps WHERE id=?", (rows[i][0],))
                    n += 1
            conn.commit()
            conn.close()
            core.log("已删除公众号", f"{n} 个")
            reload_mgr()

        def sync_all_mgr():
            def job():
                try:
                    shelf = core.weread_shelf_mps(force=True)
                    n = core.add_mp_records([{"id": x["id"], "name": x["name"], "tier": core.guess_tier(x["name"])}
                                             for x in shelf])
                    core.log("书架全量同步完成", f"书架 {len(shelf)} 个，新增 {n} 个")
                    ui_call(win, reload_mgr)
                except Exception as e:
                    core.log("书架同步失败", str(e)[:150])
            threading.Thread(target=job, daemon=True).start()

        mb_bar = tk.Frame(tab_mgr, bg=CARD)
        mb_bar.pack(fill="x", padx=16, pady=10)
        ttk.Button(mb_bar, text="删除选中", command=del_mgr).pack(side="left")
        ttk.Button(mb_bar, text="刷新列表", command=reload_mgr).pack(side="left", padx=6)
        ttk.Button(mb_bar, text="一键全量导入书架公众号", command=sync_all_mgr).pack(side="left", padx=6)
        tk.Label(tab_mgr, text="提示：删除公众号只会停止后续采集，已经入库的历史文章仍会保留。", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(anchor="w", padx=16, pady=(0, 8))

        # tab_index 语义（v1.6.3）：0 搜索（免登录，默认）/ 1 粘贴链接 / 2 手动添加 /
        # 3 已订阅管理 / 4 微信读书扫码（可选）。主界面「添加公众号」传 0 落免登录页，
        # 「公众号管理」传 3，扫码登录成功后传 4。
        try:
            tab_index = int(tab_index)
        except Exception:
            tab_index = 0
        tab_index = max(0, min(4, tab_index))
        nb.select(tab_index)
        reload_mgr()
        qr_started = {"done": False}

        def ensure_qr_started():
            """扫码页签首次显示时才启动二维码/读架，免登录页签打开不触发登录流程。"""
            if qr_started["done"]:
                return
            qr_started["done"] = True
            if core.get_cfg().get("weread_cookie"):
                qr_canvas.delete("all")
                qr_canvas.create_text(104, 104, text="已保存登录状态\n\n可点击下方「刷新二维码」重新授权",
                                      fill=MUTED, font=FONT_MAIN, justify="center")
                win.after(200, load_shelf_into_qr)
            else:
                v_qr_detail.set("可选：扫码登录后同步书架；不扫码也能用搜索/粘贴链接/手动添加")
                win.after(200, start_qr_flow)

        def _on_mp_tab_changed(_e=None):
            try:
                if nb.index(nb.select()) == 4:
                    ensure_qr_started()
            except Exception:
                pass

        nb.bind("<<NotebookTabChanged>>", _on_mp_tab_changed)
        if tab_index == 4:
            win.after(200, ensure_qr_started)

    # ---------------- 扫码登录独立窗口（仅刷新 Cookie） ----------------
    def qr_login_window(self):
        win = tk.Toplevel(self.root)
        win.title("微信扫码登录微信读书")
        win.geometry("340x420")
        win.transient(self.root)
        win.configure(bg=CARD)
        tk.Label(win, text="微信扫码自动获取 Cookie", bg=CARD, fg=FG, font=("Microsoft YaHei UI", 11, "bold")).pack(pady=(16, 4))
        tk.Label(win, text="扫码成功自动保存 Cookie，无需 F12 复制", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack()
        canvas = tk.Canvas(win, width=244, height=244, bg="white", highlightthickness=1, highlightbackground=BORDER)
        canvas.pack(pady=10)
        canvas.create_text(122, 122, text="正在生成…", fill=MUTED)
        v_st = tk.StringVar(value="正在连接…")
        tk.Label(win, textvariable=v_st, bg=CARD, fg=ACCENT, font=("Microsoft YaHei UI", 9, "bold"), wraplength=300).pack()
        holder = {"sess": None, "gen": 0}

        def refresh():
            if holder["sess"]:
                holder["sess"].stop()
            holder["gen"] += 1
            my_gen = holder["gen"]
            sess = WereadQRLogin()
            holder["sess"] = sess

            def work():
                try:
                    _, url = sess.start()
                except Exception as e:
                    ui_call(win, lambda: v_st.set(f"获取失败：{str(e)[:40]}"))
                    return

                def d():
                    if holder["gen"] != my_gen or not win.winfo_exists():
                        return
                    draw_qr(canvas, url, 244)
                    v_st.set("请用微信扫码，登录后自动展示公众号")
                ui_call(win, d)
                t0 = time.time()
                while not sess.stop_event.is_set() and time.time() - t0 < 300:
                    res = sess.check_once(timeout=40)
                    if sess.stop_event.is_set() or holder["gen"] != my_gen:
                        return
                    st = res.get("state")
                    if st == "scanned":
                        ui_call(win, lambda: v_st.set("已扫码，请在手机确认…"))
                    elif st == "ok":
                        core.save_cfg({"weread_cookie": res["cookie"]})
                        core.log("扫码更新 Cookie 成功")
                        def ok_done():
                            if not win.winfo_exists():
                                return
                            v_st.set("登录成功，正在打开公众号列表…")
                            self.add_mp_dialog(4)
                            win.after(300, win.destroy)
                        ui_call(win, ok_done)
                        return
                    elif st in ("error", "need_otp"):
                        ui_call(win, lambda m=res.get("msg", "失败"): v_st.set(m))
                        return
                    time.sleep(1.5)
            threading.Thread(target=work, daemon=True).start()

        def on_close():
            if holder["sess"]:
                holder["sess"].stop()
            win.destroy()
        win.protocol("WM_DELETE_WINDOW", on_close)
        ttk.Button(win, text="刷新二维码", command=refresh).pack(pady=6)
        refresh()

    # ---------------- 设置弹窗 ----------------
    def cookie_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("更新微信读书 Cookie")
        win.geometry("720x430")
        win.transient(self.root)
        tk.Label(win, text="可使用微信扫码自动获取 Cookie（可选，点击下方按钮）；也可在浏览器登录 weread.qq.com 后按 F12 手动复制。添加公众号本身无需登录，见公众号中心的搜索/粘贴链接/手动添加。",
                 wraplength=690, justify="left").pack(anchor="w", padx=12, pady=(12, 6))
        ttk.Button(win, text="打开微信扫码登录（自动获取 Cookie）", style="Accent.TButton",
                   command=lambda: (win.destroy(), self.qr_login_window())).pack(anchor="w", padx=12, pady=4)
        t = tk.Text(win, height=9, wrap="word", font=("Consolas", 9))
        t.pack(fill="both", expand=True, padx=12, pady=8)
        cur = core.get_cfg().get("weread_cookie", "")
        if cur:
            t.insert("1.0", cur)

        def save():
            ck = t.get("1.0", "end").strip()
            if not ck:
                return
            core.save_cfg({"weread_cookie": ck})
            core.log("Cookie 已手动更新")
            win.destroy()
            messagebox.showinfo("已保存", "微信读书 Cookie 已保存，下次采集自动生效。")

        ttk.Button(win, text="保存手动粘贴的 Cookie", command=save).pack(pady=(2, 10))

    def api_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("模型设置")
        win.geometry("720x660")
        win.transient(self.root)
        win.configure(bg=CARD)
        cfg = core.get_cfg()

        v_provider = tk.StringVar(value=cfg.get("llm_provider", "deepseek"))
        tk.Label(win, text="模型来源（本地模型无需任何 API Key）：", bg=CARD, fg=FG,
                 font=FONT_BOLD).pack(anchor="w", padx=16, pady=(14, 6))
        tk.Radiobutton(win, text="DeepSeek 云端（需要 API Key）", variable=v_provider, value="deepseek",
                       bg=CARD, fg=FG, anchor="w", padx=16).pack(fill="x")
        tk.Radiobutton(win, text="本地模型（Ollama / LM Studio / 任意 OpenAI 兼容端点，免 Key）",
                       variable=v_provider, value="ollama", bg=CARD, fg=FG, anchor="w", padx=16).pack(fill="x", pady=(2, 8))

        cloud = tk.Frame(win, bg=CARD)
        cloud.pack(fill="x", padx=16)
        tk.Label(cloud, text="DeepSeek API Key：", bg=CARD, fg=FG).pack(anchor="w")
        r1 = tk.Frame(cloud, bg=CARD)
        r1.pack(fill="x", pady=(2, 4))
        e_key = ttk.Entry(r1, width=52, show="*")
        e_key.insert(0, cfg.get("deepseek_api_key", ""))
        e_key.pack(side="left")
        show_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(r1, text="显示", variable=show_var,
                        command=lambda: e_key.configure(show="" if show_var.get() else "*")).pack(side="left", padx=8)
        r_base = tk.Frame(cloud, bg=CARD)
        r_base.pack(fill="x", pady=(4, 2))
        tk.Label(r_base, text="Base URL：", bg=CARD, fg=FG).pack(side="left")
        e_base = ttk.Entry(r_base, width=44)
        e_base.insert(0, cfg.get("deepseek_base_url") or core.DEFAULT_CFG["deepseek_base_url"])
        e_base.pack(side="left", padx=4)
        r_mod = tk.Frame(cloud, bg=CARD)
        r_mod.pack(fill="x", pady=(2, 4))
        tk.Label(r_mod, text="模型名称：", bg=CARD, fg=FG).pack(side="left")
        e_model = ttk.Entry(r_mod, width=22)
        e_model.insert(0, cfg.get("deepseek_model") or core.DEFAULT_CFG["deepseek_model"])
        e_model.pack(side="left", padx=4)
        tk.Label(r_mod, text="采集间隔（分钟）：", bg=CARD, fg=FG).pack(side="left", padx=(16, 0))
        e_poll = ttk.Entry(r_mod, width=8)
        e_poll.insert(0, str(cfg.get("poll_minutes", 30)))
        e_poll.pack(side="left", padx=4)

        local = tk.Frame(win, bg=CARD)
        local.pack(fill="x", padx=16, pady=(8, 4))
        tk.Label(local, text="本地服务地址：", bg=CARD, fg=FG).pack(anchor="w")
        r_l1 = tk.Frame(local, bg=CARD)
        r_l1.pack(fill="x", pady=(2, 4))
        e_lbase = ttk.Entry(r_l1, width=40)
        e_lbase.insert(0, cfg.get("local_base_url") or core.DEFAULT_CFG["local_base_url"])
        e_lbase.pack(side="left", padx=(4, 8))
        ttk.Button(r_l1, text="探测模型", command=lambda: probe_local()).pack(side="left")
        ttk.Button(r_l1, text="测试连通", command=lambda: test_local()).pack(side="left", padx=8)
        r_l2 = tk.Frame(local, bg=CARD)
        r_l2.pack(fill="x", pady=(2, 4))
        tk.Label(r_l2, text="本地模型：", bg=CARD, fg=FG).pack(side="left")
        cb_local = ttk.Combobox(r_l2, width=34, state="normal")
        cb_local.set(cfg.get("local_model", "") or "")
        cb_local.pack(side="left", padx=4)
        l_local = tk.Label(local, text="", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8),
                           justify="left", wraplength=660)
        l_local.pack(anchor="w", pady=(2, 0))

        def probe_local():
            url = e_lbase.get().strip() or core.DEFAULT_CFG["local_base_url"]
            l_local.configure(text="正在探测…", fg=MUTED)

            def worker():
                models, msg = core.detect_local_models(url)
                def show():
                    if models:
                        cb_local["values"] = models
                        if not cb_local.get().strip():
                            cb_local.set(models[0])
                        l_local.configure(text=msg + "：" + "、".join(models[:6]), fg=GREEN)
                    else:
                        l_local.configure(text=msg, fg=RED)
                self.root.after(0, show)
            threading.Thread(target=worker, daemon=True).start()

        def test_local():
            url = e_lbase.get().strip() or core.DEFAULT_CFG["local_base_url"]
            model = cb_local.get().strip()
            if not model:
                messagebox.showinfo("提示", "请先探测并选择本地模型", parent=win)
                return
            l_local.configure(text="正在测试本地模型…", fg=MUTED)

            def worker():
                try:
                    saved = dict(core.get_cfg())
                    saved.update({"llm_provider": "ollama", "local_base_url": url, "local_model": model})
                    core.save_cfg(saved)
                    text = core._llm_chat("只回复两个字：可用", max_tokens=32)
                    ok = bool(text and "可用" in text)
                    msg = f"本地模型 {model} 调用成功" if ok else (
                        f"已连通但返回异常：{str(text)[:60]}" if text else "调用失败，请检查模型名与服务地址")
                except Exception as e:
                    ok, msg = False, f"调用失败：{str(e)[:80]}"
                self.root.after(0, lambda: l_local.configure(text=msg, fg=GREEN if ok else RED))
            threading.Thread(target=worker, daemon=True).start()

        tk.Label(win, text="提示：本地模型需先安装 Ollama 并执行 ollama pull <模型>（如 qwen2.5:7b）；\n"
                           "DeepSeek 申请 Key：https://platform.deepseek.com",
                 bg=CARD, fg=MUTED, justify="left").pack(anchor="w", padx=16, pady=(10, 4))

        def save():
            try:
                poll = max(5, int(e_poll.get().strip() or "30"))
            except ValueError:
                messagebox.showerror("输入有误", "采集间隔必须是整数分钟（最小 5）", parent=win)
                return
            provider = v_provider.get()
            core.save_cfg({
                "llm_provider": provider,
                "deepseek_api_key": e_key.get().strip(),
                "deepseek_base_url": e_base.get().strip() or core.DEFAULT_CFG["deepseek_base_url"],
                "deepseek_model": e_model.get().strip() or core.DEFAULT_CFG["deepseek_model"],
                "local_base_url": e_lbase.get().strip() or core.DEFAULT_CFG["local_base_url"],
                "local_model": cb_local.get().strip(),
                "poll_minutes": poll,
            })
            used = cb_local.get().strip() if provider != "deepseek" else e_model.get().strip()
            core.log("模型设置已保存", f"来源 {provider}｜模型 {used}")
            win.destroy()
            messagebox.showinfo("已保存", "模型设置已保存，下一轮采集生效。")

        ttk.Button(win, text="保存设置", style="Accent.TButton", command=save).pack(pady=14)

    def _get_autostart(self):
        """是否已开启开机自启（跨平台）。"""
        try:
            return platform_utils.autostart_enabled()
        except Exception:
            return False

    def _set_autostart(self, enabled):
        """开关开机自启（跨平台：Windows 注册表 / macOS launchd / Linux autostart）。"""
        target_exe = sys.executable if getattr(sys, "frozen", False) else os.path.join(core.BASE, "AI热点助手.exe")
        if enabled:
            platform_utils.autostart_enable(target_exe)
        else:
            platform_utils.autostart_disable()
        return target_exe

    def schedule_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("定时与推送设置")
        win.geometry("720x950")
        win.minsize(680, 850)
        win.transient(self.root)
        win.configure(bg=CARD)
        try:
            win.iconbitmap(core.resource_path("app.ico"))
        except Exception:
            pass
        cfg = core.get_cfg()

        tk.Label(win, text="定时采集与推送设置", bg=CARD, fg=FG, font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w", padx=20, pady=(14, 4))

        v_mode = tk.StringVar(value=cfg.get("schedule_mode", "daily"))
        tk.Radiobutton(win, text="每天定时推送一次（推荐：平时不自动搜索）", variable=v_mode, value="daily",
                       bg=CARD, fg=FG, font=FONT_BOLD, anchor="w", padx=20).pack(fill="x", pady=(6, 0))
        r_t = tk.Frame(win, bg=CARD)
        r_t.pack(fill="x", padx=20, pady=(2, 6))
        tk.Label(r_t, text="每日推送时间（24小时制）：", bg=CARD, fg=FG).pack(side="left")
        e_time = ttk.Entry(r_t, width=10)
        e_time.insert(0, cfg.get("daily_time", "08:00"))
        e_time.pack(side="left", padx=6)
        tk.Label(r_t, text="（如 08:00；若 8 点电脑没开，11 点前打开软件会自动补推一次）", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(side="left")

        tk.Radiobutton(win, text="按固定间隔循环采集（适合白天持续追热点）", variable=v_mode, value="interval",
                       bg=CARD, fg=FG, font=FONT_BOLD, anchor="w", padx=20).pack(fill="x", pady=(4, 0))
        r_i = tk.Frame(win, bg=CARD)
        r_i.pack(fill="x", padx=20, pady=(2, 8))
        tk.Label(r_i, text="采集间隔（分钟）：", bg=CARD, fg=FG).pack(side="left")
        e_poll = ttk.Entry(r_i, width=10)
        e_poll.insert(0, str(cfg.get("poll_minutes", 60)))
        e_poll.pack(side="left", padx=6)

        ttk.Separator(win, orient="horizontal").pack(fill="x", padx=20, pady=6)
        v_auto = tk.BooleanVar(value=self._get_autostart())
        tk.Checkbutton(win, text="开机自动启动软件（确保早上 8 点电脑开着时软件已在后台运行）",
                       variable=v_auto, bg=CARD, fg=FG, font=FONT_BOLD, anchor="w", padx=20).pack(fill="x")

        v_local = tk.BooleanVar(value=cfg.get("push_local", True))
        tk.Checkbutton(win, text="到点电脑弹右下角通知卡片，并自动打开日报窗口（无需任何额外配置）",
                       variable=v_local, bg=CARD, fg=FG, font=FONT_BOLD, anchor="w", padx=20).pack(fill="x", pady=(4, 0))

        v_video = tk.BooleanVar(value=cfg.get("video_hot_enabled", True))
        tk.Checkbutton(win, text="采集视频热点（B 站热门视频 + 抖音热搜话题 + 头条热榜，含视频链接与视频摘要）",
                       variable=v_video, bg=CARD, fg=FG, font=FONT_BOLD, anchor="w", padx=20).pack(fill="x", pady=(8, 0))
        r_v = tk.Frame(win, bg=CARD)
        r_v.pack(fill="x", padx=20, pady=(2, 4))
        tk.Label(r_v, text="每个平台最多取：", bg=CARD, fg=FG).pack(side="left")
        e_vlim = ttk.Entry(r_v, width=8)
        e_vlim.insert(0, str(cfg.get("video_hot_limit", 12)))
        e_vlim.pack(side="left", padx=6)
        tk.Label(r_v, text="条　｜　视频热点会出现在日报「视频热点」区块", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(side="left")

        v_social = tk.BooleanVar(value=cfg.get("social_hot_enabled", True))
        tk.Checkbutton(win, text="采集社会热搜新闻（微博 / 知乎 / 头条 / 抖音热榜 + 澎湃 / 财联社 / 新浪 / 官媒）",
                       variable=v_social, bg=CARD, fg=FG, font=FONT_BOLD, anchor="w", padx=20).pack(fill="x", pady=(8, 0))
        r_s = tk.Frame(win, bg=CARD)
        r_s.pack(fill="x", padx=20, pady=(2, 4))
        tk.Label(r_s, text="每个来源最多取：", bg=CARD, fg=FG).pack(side="left")
        e_slim = ttk.Entry(r_s, width=8)
        e_slim.insert(0, str(cfg.get("social_limit", 12)))
        e_slim.pack(side="left", padx=6)
        tk.Label(r_s, text="条　｜　社会热搜会出现在日报「社会热搜新闻」区块", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(side="left")

        tk.Label(win, text="画面解读（可选，用于「看视频实操」）：填入 OpenAI 兼容多模态接口后，"
                           "软件会用视频封面图让模型解读画面并补充进摘要。",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8), justify="left", wraplength=650).pack(
                     anchor="w", padx=20, pady=(6, 2))
        r_vi = tk.Frame(win, bg=CARD)
        r_vi.pack(fill="x", padx=20)
        tk.Label(r_vi, text="接口地址：", bg=CARD, fg=FG).pack(side="left")
        e_vurl = ttk.Entry(r_vi, width=34)
        e_vurl.insert(0, cfg.get("vision_base_url", ""))
        e_vurl.pack(side="left", padx=6)
        tk.Label(r_vi, text="模型：", bg=CARD, fg=FG).pack(side="left", padx=(8, 0))
        e_vmodel = ttk.Entry(r_vi, width=18)
        e_vmodel.insert(0, cfg.get("vision_model", ""))
        e_vmodel.pack(side="left", padx=6)
        r_vk = tk.Frame(win, bg=CARD)
        r_vk.pack(fill="x", padx=20, pady=(4, 6))
        tk.Label(r_vk, text="API Key：", bg=CARD, fg=FG).pack(side="left")
        e_vkey = ttk.Entry(r_vk, width=48, show="*")
        e_vkey.insert(0, cfg.get("vision_api_key", ""))
        e_vkey.pack(side="left", padx=6)

        tk.Label(win, text="手机微信推送（可选，不开电脑软件看不到时推到手机）：", bg=CARD, fg=FG, font=FONT_BOLD).pack(anchor="w", padx=20, pady=(10, 4))
        v_push_enabled = tk.BooleanVar(value=self._wechat_push_enabled(cfg))
        tk.Checkbutton(win, text="微信推送总开关（关闭后定时/手动生成都不推微信，仅桌面提醒）",
                       variable=v_push_enabled, bg=CARD, fg=FG, font=FONT_BOLD,
                       anchor="w", padx=20).pack(fill="x")
        v_push_on_gen = tk.BooleanVar(value=bool(cfg.get("push_on_report_generated", True)))
        tk.Checkbutton(win, text="日报生成后自动推送到微信（手动生成/重新生成/定时生成均适用；总开关关闭时不推）",
                       variable=v_push_on_gen, bg=CARD, fg=FG, font=FONT_BOLD,
                       anchor="w", padx=20).pack(fill="x", pady=(4, 0))
        tk.Label(win, text="微信推送需配置下方渠道与 Key：Server酱 SendKey（sct.ftqq.com 微信扫码登录后复制），"
                           "PushPlus 填 Token，企业微信填群机器人 Webhook。未配置时日报只在电脑端弹窗提醒。",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8), justify="left",
                 wraplength=660).pack(anchor="w", padx=20, pady=(4, 6))
        ch_names = ["不推送（仅电脑提醒）", "Server酱 Turbo（推到微信服务通知，推荐）", "PushPlus（推到微信公众号）", "企业微信群机器人"]
        ch_vals = ["", "serverchan", "pushplus", "wecom"]
        cur_ch = cfg.get("push_wechat_channel") or ""
        cur_idx = ch_vals.index(cur_ch) if cur_ch in ch_vals else 0
        cb_ch = ttk.Combobox(win, values=ch_names, state="readonly", width=36)
        cb_ch.current(cur_idx)
        cb_ch.pack(anchor="w", padx=20)

        r_k = tk.Frame(win, bg=CARD)
        r_k.pack(fill="x", padx=20, pady=(8, 2))
        tk.Label(r_k, text="Key / Token：", bg=CARD, fg=FG).pack(side="left")
        e_key = ttk.Entry(r_k, width=48, show="*")
        e_key.insert(0, cfg.get("push_wechat_key", ""))
        e_key.pack(side="left", padx=6)
        sv = tk.BooleanVar(value=False)
        ttk.Checkbutton(r_k, text="显示", variable=sv,
                        command=lambda: e_key.configure(show="" if sv.get() else "*")).pack(side="left")

        help_lbl = tk.Label(win, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8), justify="left", wraplength=650)
        help_lbl.pack(fill="x", padx=20, pady=(6, 4))

        tips = {
            0: "提示：未选择推送渠道时不会推微信。想推到微信请选择 Server酱并填入 SendKey（或 PushPlus Token / 企业微信 Webhook），并打开上方微信推送总开关；推送还依赖电脑开机联网且本软件在运行（可最小化到任务栏）。",
            1: "获取方法：电脑浏览器打开 https://sct.ftqq.com ，微信扫码登录 → 复制你的 SendKey 粘贴到上面（免费版每天 5 条足够用）。",
            2: "获取方法：电脑浏览器打开 https://www.pushplus.plus ，微信扫码登录 → 复制一对的 Token 粘贴到上面。",
            3: "获取方法：企业微信群 → 右上角 ··· → 群机器人 → 添加机器人 → 复制 Webhook 地址粘贴到上面。",
        }

        def refresh_tip(_=None):
            help_lbl.configure(text=tips[cb_ch.current()])

        def on_channel_selected(_=None):
            refresh_tip()
            if cb_ch.current() > 0:
                v_push_enabled.set(True)
        cb_ch.bind("<<ComboboxSelected>>", on_channel_selected)
        refresh_tip()

        def do_save():
            ts = e_time.get().strip()
            if not re.match(r"^\d{1,2}:\d{2}$", ts):
                messagebox.showerror("格式有误", "每日推送时间请按 HH:MM 格式填写，如 08:00", parent=win)
                return False
            hh, mm = ts.split(":")
            ts_norm = f"{min(23, max(0, int(hh))):02d}:{min(59, max(0, int(mm))):02d}"
            try:
                poll = max(5, int(e_poll.get().strip() or "60"))
            except ValueError:
                messagebox.showerror("格式有误", "采集间隔必须是整数分钟", parent=win)
                return False
            core.save_cfg({
                "schedule_mode": v_mode.get(),
                "daily_time": ts_norm,
                "poll_minutes": poll,
                "push_local": bool(v_local.get()),
                "push_wechat_enabled": bool(v_push_enabled.get()),
                "push_on_report_generated": bool(v_push_on_gen.get()),
                "push_wechat_channel": ch_vals[cb_ch.current()],
                "push_wechat_key": e_key.get().strip(),
                "video_hot_enabled": bool(v_video.get()),
                "video_hot_limit": max(3, min(50, int(e_vlim.get().strip() or "12"))),
                "social_hot_enabled": bool(v_social.get()),
                "social_limit": max(3, min(50, int(e_slim.get().strip() or "12"))),
                "vision_base_url": e_vurl.get().strip(),
                "vision_api_key": e_vkey.get().strip(),
                "vision_model": e_vmodel.get().strip(),
            })
            try:
                self._set_autostart(v_auto.get())
            except Exception as ex:
                core.log("开机启动设置失败", str(ex)[:100])
            self.next_run_ts = self._compute_next_run_ts() if ts_norm else time.time() + 3600
            core.log("定时设置已保存", f"模式={v_mode.get()}，每天 {ts_norm} 推送" if v_mode.get() == "daily" else f"间隔 {poll} 分钟")
            self.refresh_ui()
            return True

        def save_and_close():
            if do_save():
                win.destroy()
                messagebox.showinfo("已保存", "定时与推送设置已生效。")

        def save_and_test_remote():
            if not do_save():
                return
            channel = ch_vals[cb_ch.current()]
            if not v_push_enabled.get() or not channel or not e_key.get().strip():
                messagebox.showerror(
                    "微信推送测试失败",
                    "尚未配置好微信推送：请打开「微信推送总开关」，选择推送渠道，并填入 "
                    "Server酱 SendKey（或 PushPlus Token / 企业微信 Webhook）后再测试。",
                    parent=win)
                return
            # 仅重新生成当前日报并推送（不触发全量采集），几秒内验证手机微信能否收到
            def job():
                ds = core.now_cst().strftime("%Y-%m-%d")
                try:
                    _, n = core.make_daily_report(ds)
                    self._mark_report_pushed(ds)
                    try:
                        ok, msg = core.push_daily_report_remote(ds, n, force=True)
                    except TypeError:
                        ok, msg = core.push_daily_report_remote(ds, n)
                except Exception as e:
                    ok, msg = False, f"微信推送测试失败：{str(e)[:150]}"
                core.log("推送测试", msg, state="done" if ok else "error")
                if ok:
                    self.root.after(0, lambda: messagebox.showinfo("微信推送测试成功", msg, parent=win))
                else:
                    self.root.after(0, lambda: messagebox.showerror("微信推送测试失败", msg, parent=win))
            threading.Thread(target=job, daemon=True).start()

        btns = tk.Frame(win, bg=CARD)
        btns.pack(fill="x", padx=20, pady=(6, 10))
        ttk.Button(btns, text="保存设置", style="Accent.TButton", command=save_and_close).pack(side="left", padx=(0, 10))
        ttk.Button(btns, text="保存并测试微信推送（生成今日日报并推送，不重新采集）", command=save_and_test_remote).pack(side="left", padx=4)
        ttk.Button(btns, text="测试完整定时流程（含采集+微信推送）", command=lambda: (do_save(), win.destroy(), self.trigger_full_push_test())).pack(side="left", padx=4)

    def help_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("使用指南")
        win.geometry("760x560")
        win.configure(bg=CARD)
        win.transient(self.root)
        txt = (
            "快速上手三步走\n\n"
            "1. 配置 AI 打分：点右上角「API Key 设置」填入 DeepSeek API Key（platform.deepseek.com 申请）。\n"
            "   不填 Key 也能采集 RSS 文章，只是没有 AI 评分和详细摘要。\n\n"
            "2. 添加公众号（默认免登录，都在「添加公众号」里）：\n"
            "   • 搜索公众号（免登录）：按名称搜索，选中结果即可添加。\n"
            "   • 粘贴链接（免登录）：复制目标公众号任意一篇文章的链接粘贴进去，\n"
            "     自动识别公众号 ID 与名称，无需 Cookie、无需先关注。\n"
            "   • 手动添加（免登录）：填名称 + MP_WXS_/数字/biz/微信号即可添加。\n"
            "   • 微信读书扫码（可选）：需要同步你在微信读书关注的书架时再扫码登录，\n"
            "     登录后可勾选书架公众号，Cookie 会自动保存。\n\n"
            "3. 定时推送（默认每天早上 8 点）：\n"
            "   • 默认「每天定时推送一次」模式，平时不自动反复搜索，避免打扰。\n"
            "   • 到点自动先采集最新资讯，再生成近 24 小时精选日报，电脑右下角弹通知卡片并打开日报。\n"
            "   • 手动生成/重新生成/定时完成都会弹窗提醒，可直接打开 HTML 日报。\n"
            "   • 在「定时与推送设置」里可修改推送时间、勾选开机自启，打开微信推送总开关并填入\n"
            "     Server酱 SendKey / PushPlus Token / 企业微信 Webhook，把日报推到手机微信。\n"
            "   • 点「立即采集并分析」可随时手动抓一轮；点「查看今日日报」查看精简可点击链接的日报。\n\n"
            "隐私说明：API Key 与 Cookie 仅保存在本软件所在目录的 config.json，不上传任何第三方。"
        )
        body = tk.Text(win, wrap="word", bg=CARD, fg=FG, relief="flat",
                       font=("Microsoft YaHei UI", 10), padx=20, pady=16,
                       highlightthickness=0, spacing3=4)
        sb = ttk.Scrollbar(win, orient="vertical", command=body.yview)
        body.configure(yscrollcommand=sb.set)
        body.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        body.insert("end", txt)
        body.configure(state="disabled")

    # ---------------- 关闭与退出 ----------------
    def on_close(self):
        """关闭窗口：优先最小化到系统托盘；托盘不可用时才退回任务栏。"""
        if getattr(self, "tray", None) is not None and self.tray.available:
            self.hide_to_tray()
            return
        ok = messagebox.askyesno("关闭窗口", "是否最小化到后台继续采集？\n\n选「是」：最小化到任务栏持续运行（推荐）\n选「否」：退出软件（停止采集）")
        if ok:
            self.root.iconify()
        else:
            self.quit_app()

    def _tray_poll(self):
        """在 Tk 主线程消费托盘回调（原生消息线程把命令投递到队列）。"""
        try:
            self.tray.poll()
        except Exception:
            pass
        try:
            self.root.after(120, self._tray_poll)
        except Exception:
            pass

    def show_from_tray(self):
        """从托盘/任务栏恢复主窗口（v1.6.5 丝滑重绘，防黑模块）。"""
        self._restore_window_smooth()

    def hide_to_tray(self):
        """隐藏主窗口到系统托盘（继续在后台采集与定时推送）。"""
        try:
            self.root.withdraw()
            if getattr(self, "tray", None):
                self.tray.notify("AI 热点助手", "已最小化到托盘：左键点击恢复窗口，右键图标可退出")
        except Exception:
            pass

    def quit_app(self):
        """真正退出软件（托盘菜单、任务栏关闭都走这里）。"""
        try:
            if getattr(self, "tray", None):
                self.tray.remove()
        except Exception:
            pass
        try:
            self.root.quit()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
        # 兜底：确保进程结束（onefile 打包下后台线程可能拖住退出）
        try:
            import threading as _t
            for t in list(_t.enumerate()):
                if t is not _t.current_thread() and t.daemon:
                    continue
            os._exit(0)
        except Exception:
            pass


if __name__ == "__main__":
    if not os.path.exists(core.CONFIG_PATH):
        core.save_json(core.CONFIG_PATH, core.DEFAULT_CFG)
    if not platform_utils.acquire_single_instance():
        # 已有实例在跑：告知用户去点托盘图标，避免出现多个托盘图标
        _r = tk.Tk()
        _r.withdraw()
        messagebox.showinfo("AI 热点助手",
                            "软件已经在运行了。\n\n"
                            "如果窗口不见了，请点击任务栏右下角（通知区域）的托盘图标：\n"
                            "· 左键点击 → 恢复主窗口\n· 右键点击 → 打开菜单（可退出软件）\n\n"
                            "如果通知区域没有图标，可右键任务栏空白处勾选「显示隐藏的图标」。")
        try:
            _r.destroy()
        except Exception:
            pass
        sys.exit(0)
    core.init_db()
    enable_dpi_awareness()
    root = tk.Tk()
    App(root)
    root.mainloop()
