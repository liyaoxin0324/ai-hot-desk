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
from weread_qr import WereadQRLogin

APP_VERSION = "1.5.4"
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
                "kraft": "牛皮纸", "mist": "雾蓝", "lavender": "薰衣草"}
try:
    _THEME_NAME = core.get_cfg().get("theme", "light")
except Exception:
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
        self._build_ui()
        self._sync_view_buttons()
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
        threading.Thread(target=self._scheduler, daemon=True).start()
        self.root.after(300, self.refresh_ui)
        if not core.get_cfg().get("deepseek_api_key"):
            self.root.after(700, lambda: messagebox.showinfo(
                "首次使用提示",
                "欢迎使用 AI 热点助手！\n\n1. 先点击右上角「API Key 设置」填入 DeepSeek API Key（用于 AI 打分和详细摘要）。\n"
                "2. 想添加公众号：点「添加公众号」，用手机微信扫码授权即可自动登录并勾选公众号；"
                "也可以直接粘贴任意公众号文章链接添加（无需 Cookie）。"))
        threading.Timer(3.0, self._initial_cycle).start()

    # ---------------- UI 构建 ----------------
    def _build_ui(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TButton", padding=(12, 7), font=("Microsoft YaHei UI", 9),
                        background=CARD, foreground=FG, bordercolor=BORDER, focusthickness=0)
        style.map("TButton", background=[("active", SOFT_BLUE)])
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
        style.configure("TCombobox", padding=5, fieldbackground=INPUT, background=CARD, foreground=FG, bordercolor=BORDER)
        style.configure("TEntry", fieldbackground=INPUT, foreground=FG, bordercolor=BORDER)
        style.configure("TNotebook", background=BG)
        style.configure("Vertical.TScrollbar", background=SOFT_GREY, troughcolor=BG, bordercolor=BORDER)
        style.configure("TNotebook", background=CARD, borderwidth=0)
        style.configure("TNotebook.Tab", padding=(16, 9), font=("Microsoft YaHei UI", 9))
        style.map("TNotebook.Tab", foreground=[("selected", ACCENT)])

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
        mset.add_cascade(label="背景主题（重启生效）", menu=mtheme)
        mset.add_command(label="学习收藏", command=self.learning_dialog)
        mset.add_command(label="RSS 源管理（自定义/OPML）", command=self.sources_dialog)
        mset.add_command(label="通道健康状态", command=self.health_dialog)
        mset.add_command(label="趋势周报 / 费用 / 去重", command=self.trends_dialog)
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
            command=self.toggle_theme)
        self._theme_btn.pack(side="right", padx=6, pady=6)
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
            ("◷", "运行状态", self.v_state, self.v_step),
            ("✦", "热点精选 / 文章总数", self.v_cnt, "实时更新"),
            ("◈", "公众号 / RSS 信息源", self.v_src, "实时更新"),
            ("⏱", "下次自动采集 / 推送", self.v_next, "定时自动执行"),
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
                     anchor="w").pack(anchor="w", padx=16, pady=(4, 14))

        # 工具栏（视图切换 + 操作）
        bar_box = tk.Frame(self.root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        bar_box.pack(fill="x", padx=18, pady=(0, 12))
        bar1 = tk.Frame(bar_box, bg=CARD)
        bar1.pack(fill="x", padx=16, pady=(12, 6))
        ttk.Button(bar1, text="＋ 添加公众号", command=lambda: self.add_mp_dialog(0)).pack(side="left")
        ttk.Button(bar1, text="公众号管理", command=lambda: self.add_mp_dialog(4)).pack(side="left", padx=8)
        ttk.Button(bar1, text="抓取视频热点", command=self.trigger_video_hot).pack(side="left")
        ttk.Button(bar1, text="抓取社会热搜", command=self.trigger_social_hot).pack(side="left", padx=8)
        ttk.Button(bar1, text="关键词订阅", command=self.keyword_dialog).pack(side="left")
        ttk.Separator(bar1, orient="vertical").pack(side="left", fill="y", padx=12, pady=2)
        ttk.Button(bar1, text="生成今日日报", command=self.trigger_report).pack(side="left")
        ttk.Button(bar1, text="查看日报", command=lambda: self.view_report()).pack(side="left", padx=8)
        ttk.Button(bar1, text="定时与推送设置", command=self.schedule_dialog).pack(side="left")
        ttk.Button(bar1, text="源管理", command=self.sources_dialog).pack(side="left", padx=8)
        ttk.Button(bar1, text="健康", command=self.health_dialog).pack(side="left")
        ttk.Button(bar1, text="周报", command=self.trends_dialog).pack(side="left", padx=8)
        ttk.Button(bar1, text="数据目录", command=lambda: platform_utils.open_path(core.BASE)).pack(side="right")

        bar2 = tk.Frame(bar_box, bg=CARD)
        bar2.pack(fill="x", padx=16, pady=(0, 12))
        self.v_filter = tk.StringVar(value="精选热点")
        self._view_buttons = []
        views = [("精选热点", "精选热点（AI筛选）"), ("社会热搜", "社会热搜新闻"),
                 ("视频热点", "视频热点（热门视频/话题）"), ("关键词", "关键词命中"),
                 ("公众号", "仅公众号文章"), ("全部", "全部文章（最新入库）"),
                 ("★ 收藏", "我的收藏"), ("● 未读", "未读内容")]
        for text, value in views:
            b = tk.Button(bar2, text=text, bg=CARD, fg=MUTED, bd=0, relief="flat",
                          font=("Microsoft YaHei UI", 9, "bold"), padx=14, pady=6, cursor="hand2",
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
        se = ttk.Entry(bar2, textvariable=self.v_search, width=24)
        se.pack(side="left", padx=(6, 8))
        se.bind("<KeyRelease>", lambda e: self.refresh_articles(force=True))
        self.search_entry = se
        ttk.Button(bar2, text="清空", style="Soft.TButton",
                   command=lambda: (self.v_search.set(""), self.refresh_articles(force=True))).pack(side="left")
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
        tk.Label(lh, text="悬停看摘要　双击打开原文 / 视频", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9)).pack(side="right")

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
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(12, 0), pady=(0, 14))
        sb.pack(side="right", fill="y", padx=(0, 12), pady=(0, 14))
        self.lbl_empty = tk.Label(left, text="🌱 这里还空着\n点「立即采集」抓取今日热点，或切换上方视图看看",
                                  bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 11), justify="center")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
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
        self.detail.pack(fill="both", expand=True, padx=16, pady=(6, 16))
        self.detail.configure(state="disabled")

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
                    self.root.deiconify()
                self.root.lift()
            except Exception:
                pass
            remote_enabled = bool(core.get_cfg().get("push_wechat_channel") and core.get_cfg().get("push_wechat_key"))
            extra = f"手机推送：{msg}" if remote_enabled else "已保存到本地日报目录，点击可查看原文链接"
            self._show_toast_card("☀ 今日 AI 热点日报已送达", f"{date_str} · 精选 {n} 条", extra)
            self.view_report(date_str)
        if not ok and core.get_cfg().get("push_wechat_channel"):
            messagebox.showwarning("手机远程推送未成功", f"{msg}\n\n桌面日报已正常生成，可检查推送 Key 是否正确。")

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
        conn = sqlite3.connect(core.DB_PATH, timeout=30)
        rows = conn.execute(
            f"SELECT id,score,source,title,published,url,summary,body,source_type,heat,analyzed,favorite,read_at,cover "
            f"FROM articles {where} {order} LIMIT 500", params).fetchall()
        conn.close()
        kw = self.v_search.get().strip()
        if kw:
            ids = None
            if search_trends is not None:
                try:
                    res = search_trends.search(core.DB_PATH, kw, limit=1000)
                    ids = {r["id"] for r in res.get("results", [])}
                except Exception:
                    ids = None
            if ids is not None:
                rows = [r for r in rows if r[0] in ids]
            else:
                k = kw.lower()
                rows = [r for r in rows if k in f"{r[3]}\n{r[2]}\n{r[6] or ''}".lower()]
        return rows[:400]

    def set_view(self, value):
        """切换顶部视图（分段控件）。"""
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
        try:
            st = dict(core.STATUS)
            conn = sqlite3.connect(core.DB_PATH, timeout=30)
            total = conn.execute("SELECT count(*) FROM articles").fetchone()[0]
            sel = conn.execute("SELECT count(*) FROM articles WHERE selected=1").fetchone()[0]
            mp_n = conn.execute("SELECT count(*) FROM mps").fetchone()[0]
            conn.close()
            st_cn = STATE_CN.get(st["state"], st["state"])
            self.v_state.set(st_cn)
            self.v_step.set((st.get("step", "") + " " + (st.get("detail", "")[:18])).strip() or "-")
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
        self.root.after(2000, self.refresh_ui)

    def refresh_articles(self, force=False):
        rows = self.query_articles()
        sel = self.tree.selection()
        cur_iid = sel[0] if sel else None
        self.art_map = {r[0]: r for r in rows}
        existing = set(self.tree.get_children())
        want = {r[0] for r in rows}
        self.lbl_count.configure(text=f"显示 {len(rows)} 条")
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
                self.tree.selection_set(rows[0][0])
                self.on_select()
        if getattr(self, "v_card", None) is not None and self.v_card.get():
            self._render_cards(rows)
        elif getattr(self, "_card_frame", None) is not None:
            self._card_frame.place_forget()

    def on_select(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        r = self.art_map.get(sel[0])
        if not r:
            return
        self.cur_row = r
        try:
            if len(r) > 12 and not r[12]:
                core.set_article_flag(r[0], read=True)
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
        self._hide_tip()
        row_id = self.tree.identify_row(event.y)
        if not row_id:
            return
        self._tip_after = self.root.after(450, lambda: self._show_tip(row_id, event.x_root, event.y_root))

    def _show_tip(self, row_id, x, y):
        r = self.art_map.get(row_id)
        if not r or not self.root.winfo_exists():
            return
        tip = tk.Toplevel(self.root)
        tip.overrideredirect(True)
        tip.attributes("-topmost", True)
        frame = tk.Frame(tip, bg=TIP_BG, highlightbackground=TIP_FG, highlightthickness=1)
        frame.pack()
        tk.Label(frame, text=r[3], bg=TIP_BG, fg=FG, font=FONT_BOLD, wraplength=520, justify="left").pack(anchor="w", padx=10, pady=(8, 4))
        s = (r[6] or "")[:260]
        if s:
            tk.Label(frame, text=s, bg=TIP_BG, fg=MUTED, font=("Microsoft YaHei UI", 9), wraplength=520, justify="left").pack(anchor="w", padx=10, pady=(0, 8))
        tip.geometry(f"+{x + 14}+{y + 16}")
        self._tip = tip

    def _hide_tip(self):
        if self._tip_after:
            try:
                self.root.after_cancel(self._tip_after)
            except Exception:
                pass
            self._tip_after = None
        if self._tip:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None


    # ---------------- v1.5.3：卡片视图/源管理/健康/周报 ----------------
    def _render_cards(self, rows):
        if getattr(self, "_card_frame", None) is None:
            fr = tk.Frame(self._left_panel, bg=CARD)
            cv = tk.Canvas(fr, bg=CARD, highlightthickness=0)
            sb = ttk.Scrollbar(fr, orient="vertical", command=cv.yview)
            inner = tk.Frame(cv, bg=CARD)
            inner.bind("<Configure>", lambda e: cv.configure(scrollregion=cv.bbox("all")))
            cv.create_window((0, 0), window=inner, anchor="nw")
            cv.configure(yscrollcommand=sb.set)
            cv.pack(side="left", fill="both", expand=True)
            sb.pack(side="right", fill="y")
            self._card_frame, self._card_inner = fr, inner
        for w in self._card_inner.winfo_children():
            w.destroy()
        self._card_frame.place(x=8, y=52, relwidth=0.985, relheight=0.92)
        self._card_frame.lift()
        for i, r in enumerate(rows[:60]):
            card = tk.Frame(self._card_inner, bg=CARD, highlightbackground=BORDER,
                            highlightthickness=1, cursor="hand2")
            card.grid(row=i // 2, column=i % 2, sticky="nsew", padx=6, pady=6)
            self._card_inner.columnconfigure(i % 2, weight=1)
            color = TYPE_COLORS.get(r[8], ACCENT)
            head = tk.Canvas(card, height=54, bg=color, highlightthickness=0)
            head.pack(fill="x")
            head.create_text(14, 27, text=(r[2] or "热点")[:12], anchor="w",
                             fill="white", font=("Microsoft YaHei UI", 11, "bold"))
            head.create_text(14, 44, text=("有封面" if len(r) > 13 and r[13] else TYPE_LABELS.get(r[8], "资讯")),
                             anchor="w", fill="white", font=("Microsoft YaHei UI", 8))
            tk.Label(card, text=r[3], bg=CARD, fg=FG, wraplength=300, justify="left",
                     font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w", padx=12, pady=(8, 2))
            tk.Label(card, text=f"{r[1]:.1f} 分 · {core.fmt_pub_display(r[4])}", bg=CARD, fg=MUTED,
                     font=("Microsoft YaHei UI", 8)).pack(anchor="w", padx=12, pady=(0, 10))
            def _pick(_e=None, rid=r[0]):
                if rid in self.art_map:
                    self.tree.selection_set(rid)
                    self.on_select()
            for w in (card, head):
                w.bind("<Button-1>", _pick)
                w.bind("<Double-1>", lambda e: self.open_url())

    def _dialog_text(self, title, text, w=760, h=560):
        win = tk.Toplevel(self.root)
        win.title(title)
        win.geometry(f"{w}x{h}")
        win.configure(bg=CARD)
        txt = tk.Text(win, wrap="word", bg=CARD, fg=FG, font=("Microsoft YaHei UI", 10))
        txt.pack(fill="both", expand=True, padx=14, pady=14)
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
        self._dialog_text("通道健康状态", "\n".join(lines))

    def trends_dialog(self):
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
        win = self._dialog_text("趋势周报 / 费用 / 去重", "\n".join(parts) or "暂无数据")
        def _maint():
            try:
                r = search_trends.db_maintenance(core.DB_PATH)
                messagebox.showinfo("数据库维护", f"完成：{r}")
            except Exception as e:
                messagebox.showerror("数据库维护", str(e))
        ttk.Button(win, text="数据库维护（清理日志+优化）", command=_maint).pack(pady=(0, 12))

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
    def set_theme(self, name):
        """选择背景主题并持久化，重启后全界面生效。"""
        if name not in THEMES:
            return
        if name == self.theme:
            messagebox.showinfo("背景主题", f"当前已是「{THEME_LABELS[name]}」主题。")
            return
        core.save_cfg({"theme": name})
        self.theme = name
        if hasattr(self, "_theme_var"):
            self._theme_var.set(name)
        if hasattr(self, "_theme_btn"):
            self._theme_btn.configure(text=f"🎨 {THEME_LABELS[name]}")
        messagebox.showinfo("主题已切换",
                            f"已切换为「{THEME_LABELS[name]}」主题，重启软件后生效。")

    def toggle_theme(self):
        """顶部按钮 / Ctrl+D：在全部背景主题间循环切换。"""
        names = list(THEME_LABELS)
        nxt = names[(names.index(self.theme) + 1) % len(names)] \
            if self.theme in names else "light"
        self.set_theme(nxt)

    def _focus_search(self):
        try:
            self.search_entry.focus_set()
            self.search_entry.select_range(0, "end")
        except Exception:
            pass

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
            self.tree.selection_set(row_id)
            self.on_select()
        m = tk.Menu(self.root, tearoff=0)
        m.add_command(label="打开原文 / 视频", command=self.open_url)
        m.add_command(label="复制链接", command=self.copy_link)
        m.add_command(label="收藏 / 取消收藏", command=self.toggle_favorite)
        m.add_command(label="存入学习收藏", command=self.save_to_learning)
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
            p, n = core.make_daily_report()
            core.log("日报已生成", f"{os.path.basename(p)}，{n} 条")
            self.root.after(0, lambda: self.view_report())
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
        win.configure(bg=CARD)

        bar = tk.Frame(win, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        bar.pack(fill="x", padx=12, pady=(10, 8))
        tk.Label(bar, text="日报日期：", bg=CARD, fg=FG).pack(side="left")
        dvar = tk.StringVar(value=date_str)
        dates = sorted([fn[:-3] for fn in os.listdir(core.REPORT_DIR) if fn.endswith(".md")], reverse=True)
        if date_str not in dates:
            dates.insert(0, date_str)
        dcb = ttk.Combobox(bar, textvariable=dvar, values=dates, width=13)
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

        state = {"raw": "", "link_seq": 0}

        def render_md(md_text):
            t.configure(state="normal")
            t.delete("1.0", "end")
            state["raw"] = md_text
            for raw_line in md_text.splitlines():
                if not raw_line.strip():
                    t.insert("end", "\n")
                    continue
                if raw_line.startswith("   "):
                    t.insert("end", raw_line.strip() + "\n", ("brief",))
                    continue
                line = raw_line.rstrip()
                if line.startswith("# "):
                    t.insert("end", line[2:] + "\n", ("h1",))
                    continue
                if line.startswith("## "):
                    t.insert("end", line[3:] + "\n", ("h2",))
                    continue
                if line.startswith("> "):
                    t.insert("end", line[2:] + "\n", ("quote",))
                    continue
                line_tag = ("item",)
                if line.startswith("- "):
                    line = "• " + line[2:]
                pos = 0
                pattern = re.compile(r"\[([^\]]+)\]\((https?://[^)]+)\)|`([^`]+)`|\*\*([^*]+)\*\*")
                for m in pattern.finditer(line):
                    if m.start() > pos:
                        t.insert("end", line[pos:m.start()], line_tag)
                    if m.group(2):
                        url = m.group(2)
                        state["link_seq"] += 1
                        tag = f"link_{state['link_seq']}"
                        t.tag_configure(tag, foreground=ACCENT, underline=True)
                        t.tag_bind(tag, "<Button-1>", lambda e, u=url: platform_utils.open_path(u))
                        t.tag_bind(tag, "<Enter>", lambda e: t.configure(cursor="hand2"))
                        t.tag_bind(tag, "<Leave>", lambda e: t.configure(cursor=""))
                        t.insert("end", m.group(1), line_tag + (tag,))
                    elif m.group(3):
                        t.insert("end", m.group(3), line_tag + ("code",))
                    elif m.group(4):
                        t.insert("end", m.group(4), line_tag + ("bold",))
                    pos = m.end()
                if pos < len(line):
                    t.insert("end", line[pos:], line_tag)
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
                render_md(open(fp, encoding="utf-8").read())
            else:
                messagebox.showinfo("提示", f"没有找到 {ds} 的日报", parent=win)

        def regen():
            try:
                core.make_daily_report(core.now_cst().strftime("%Y-%m-%d"))
                dvar.set(core.now_cst().strftime("%Y-%m-%d"))
                load_d()
            except Exception as e:
                messagebox.showerror("失败", str(e), parent=win)

        def copy_md():
            win.clipboard_clear()
            win.clipboard_append(state["raw"])
            messagebox.showinfo("已复制", "Markdown 原文已复制到剪贴板", parent=win)

        ttk.Button(bar, text="加载", command=load_d).pack(side="left", padx=4)
        ttk.Button(bar, text="重新生成今日", command=regen).pack(side="left", padx=4)
        ttk.Button(bar, text="复制 Markdown", command=copy_md).pack(side="right")
        ttk.Button(bar, text="打开所在目录", command=lambda: platform_utils.open_path(core.REPORT_DIR)).pack(side="right", padx=6)
        render_md(open(p, encoding="utf-8").read())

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
        win.geometry("980x680")
        win.minsize(900, 620)
        win.transient(self.root)
        win.configure(bg=CARD)
        self._dialog_icon(win)

        mp_header = tk.Frame(win, bg=SOFT_BLUE, highlightbackground=BORDER, highlightthickness=1)
        mp_header.pack(fill="x", padx=16, pady=(14, 10))
        tk.Label(mp_header, text="公众号中心", bg=SOFT_BLUE, fg=FG,
                 font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w", padx=14, pady=(10, 2))
        tk.Label(mp_header, text="扫码后自动同步微信读书书架 · 已添加公众号即时标记 · 无需手动复制 Cookie",
                 bg=SOFT_BLUE, fg=MUTED, font=("Microsoft YaHei UI", 9)).pack(anchor="w", padx=14, pady=(0, 10))
        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=12, pady=(0, 10))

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

        # ===== Tab 0: 扫码授权 + 勾选 =====
        tab_qr = tk.Frame(nb, bg=CARD)
        nb.add(tab_qr, text="  微信扫码·勾选公众号（推荐）  ")
        tk.Label(tab_qr, text="说明：扫码授权用于登录微信读书以同步「我关注的公众号」。如果目标公众号不在书架，请用第 2 个页签「粘贴文章链接」，免登录直接添加全网任意公众号。",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8), wraplength=930, justify="left").pack(side="bottom", anchor="w", padx=14, pady=(2, 8))
        body_qr = tk.Frame(tab_qr, bg=CARD)
        body_qr.pack(fill="both", expand=True)

        left_qr = tk.Frame(body_qr, bg=SOFT_GREY, highlightbackground=BORDER, highlightthickness=1, width=290)
        left_qr.pack(side="left", fill="y", padx=(6, 10), pady=8)
        left_qr.pack_propagate(False)
        tk.Label(left_qr, text="① 手机微信扫码授权", bg=SOFT_GREY, fg=FG, font=FONT_BOLD).pack(pady=(12, 4))
        tk.Label(left_qr, text="登录微信读书接口以读取关注的公众号", bg=SOFT_GREY, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(pady=(0, 8))
        qr_canvas = tk.Canvas(left_qr, width=244, height=244, bg="white", highlightthickness=1, highlightbackground=BORDER)
        qr_canvas.pack(pady=4)
        qr_canvas.create_text(122, 122, text="正在生成二维码…", fill=MUTED, font=FONT_MAIN)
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
        btn_qr.pack(pady=(4, 8))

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
        qr_empty = tk.Label(lb_frame, text="公众号列表将在这里显示\n\n扫码成功后自动加载；如果书架为空，\n可在微信读书关注公众号后点「重新读取」。",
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
                        v_qr_detail.set("请扫码重新登录，或点「不扫码·直接读书架」重试")
                        qr_empty.configure(text="读取失败\n\n请扫描左侧二维码重新登录，\n或切换到「粘贴文章链接」免登录添加。")
                        qr_empty.lift()
                    ui_call(win, failed)
                    return

                def done():
                    if qr_state["load_gen"] != load_gen:
                        return
                    qr_state["items"] = items
                    v_qr_status.set(f"已同步 {len(items)} 个公众号" if items else "书架中暂无公众号")
                    v_qr_detail.set("未添加的已默认勾选，确认后点击右下角添加" if items else "请先在微信读书关注公众号，然后重新读取")
                    qr_empty.configure(text="书架中暂无公众号\n\n请先在微信读书关注公众号后重新读取，\n或使用「粘贴文章链接」直接添加。")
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
            qr_canvas.create_text(122, 122, text="正在获取二维码…", fill=MUTED, font=FONT_MAIN)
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
                    draw_qr(qr_canvas, url, 244)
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

        # ===== Tab 1: 粘贴文章链接（免登录） =====
        tab_link = tk.Frame(nb, bg=CARD)
        nb.add(tab_link, text="  粘贴文章链接（免登录·免关注）  ")
        tk.Label(tab_link, text="粘贴任意公众号文章链接，自动反查公众号名称与 ID（支持一次粘贴多条）",
                 bg=CARD, fg=FG, font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", padx=16, pady=(14, 4))
        tk.Label(tab_link, text="获取方法：在微信里打开该公众号任意一篇文章 → 右上角「···」→「复制链接」→ 回到这里 Ctrl+V 粘贴。\n"
                                "优点：无需 Cookie、无需先在微信读书关注、可以添加全网任意公众号！",
                 bg=CARD, fg=MUTED, justify="left", wraplength=920).pack(anchor="w", padx=16, pady=(0, 8))
        t_links = tk.Text(tab_link, height=6, wrap="word", font=("Consolas", 10), bg=INPUT, fg=FG,
                          highlightthickness=1, highlightbackground=BORDER, relief="flat")
        t_links.pack(fill="x", padx=16)

        res_head = tk.Frame(tab_link, bg=CARD)
        res_head.pack(fill="x", padx=16, pady=(10, 4))
        tk.Label(res_head, text="解析结果", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 10, "bold")).pack(side="left")
        tk.Label(res_head, text="选中一行后可读取原文、打开公众号主页或复制 ID", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 9)).pack(side="right")

        res_tree = ttk.Treeview(tab_link, columns=("name", "id", "status"), show="headings", height=6)
        for cid, txt, w in (("name", "公众号名称", 240), ("id", "公众号 ID", 230), ("status", "状态", 300)):
            res_tree.heading(cid, text=txt)
            res_tree.column(cid, width=w, anchor="w")
        res_tree.tag_configure("odd", background=CARD)
        res_tree.tag_configure("even", background=ROW_ALT)
        res_tree.pack(fill="x", padx=16)
        link_records = {}

        act_link = tk.Frame(tab_link, bg=CARD)
        act_link.pack(fill="x", padx=16, pady=8)
        preview = tk.Text(tab_link, height=9, wrap="word", font=FONT_MAIN, bg=INPUT, fg=FG, relief="flat",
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
                messagebox.showinfo("提示", "请先粘贴至少一个公众号文章链接", parent=win)
                return
            res_tree.delete(*res_tree.get_children())
            link_records.clear()
            preview.configure(state="normal")
            preview.delete("1.0", "end")
            preview.insert("end", "正在解析链接…\n")
            preview.configure(state="disabled")

            def job():
                results = core.add_mps_from_text_urls(txt)
                extra = core.parse_link_details(txt)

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
                    preview.configure(state="disabled")
                ui_call(win, show)
            threading.Thread(target=job, daemon=True).start()

        lb1 = tk.Frame(tab_link, bg=CARD)
        lb1.pack(fill="x", padx=16, pady=(8, 6))
        ttk.Button(lb1, text="解析并添加", style="Accent.TButton", command=run_link_parse).pack(side="left")
        ttk.Button(lb1, text="清空输入", style="Soft.TButton", command=lambda: t_links.delete("1.0", "end")).pack(side="left", padx=8)

        # ===== Tab 3: 搜索公众号（多通道） =====
        tab_search = tk.Frame(nb, bg=CARD)
        nb.add(tab_search, text="  搜索公众号（多通道）  ")
        tk.Label(tab_search, text="按名称搜索公众号：同时查询「已订阅列表」「微信读书书架」「搜狗微信」",
                 bg=CARD, fg=FG, font=FONT_BOLD).pack(anchor="w", padx=16, pady=(14, 4))
        tk.Label(tab_search, text="也可以直接粘贴公众号主页链接（mp.weixin.qq.com/mp/profile_ext?action=home&__biz=...），"
                                  "软件会自动解析出公众号 ID 并添加。",
                 bg=CARD, fg=MUTED, justify="left", wraplength=920).pack(anchor="w", padx=16, pady=(0, 8))
        r_s = tk.Frame(tab_search, bg=CARD)
        r_s.pack(fill="x", padx=16)
        e_sname = ttk.Entry(r_s, width=30)
        e_sname.pack(side="left")
        ttk.Button(r_s, text="搜索", style="Accent.TButton", command=lambda: do_search(e_sname.get().strip())).pack(side="left", padx=8)
        ttk.Button(r_s, text="按主页链接添加", command=lambda: do_home(e_sname.get().strip())).pack(side="left")

        lbl_sinfo = tk.Label(tab_search, text="", bg=CARD, fg=MUTED, justify="left", wraplength=920)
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
                r = found_records.get(sel[i])
                if not r:
                    continue
                if r["id"].startswith("sogou:"):
                    messagebox.showinfo(
                        "需要手动添加",
                        f"「{r['name']}」来自搜狗微信（微信号：{r.get('wechat_id') or '未知'}）。\n"
                        "搜狗只提供名称与微信号，无法反查公众号 ID。\n"
                        "请在微信「搜一搜」里用该微信号找到公众号，再回到「粘贴文章链接」页签添加。",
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
        tk.Label(bar_s, text="提示：搜狗通道只给名称与微信号，需在微信里搜微信号完成添加",
                 bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(side="left", padx=12)

        # ===== Tab 2: 书架名称匹配 / 手动 ID =====
        tab_name = tk.Frame(nb, bg=CARD)
        nb.add(tab_name, text="  按名称匹配书架 / 手动ID  ")
        tk.Label(tab_name, text="方式一：按名称匹配微信读书书架（需已关注该公众号，且 Cookie 有效）",
                 font=FONT_BOLD, bg=CARD, fg=FG).pack(anchor="w", padx=16, pady=(14, 6))
        r1 = tk.Frame(tab_name, bg=CARD)
        r1.pack(fill="x", padx=16)
        e_name = ttk.Entry(r1, width=28)
        e_name.pack(side="left")
        c_tier = ttk.Combobox(r1, values=("自动分级", "T1_5（AI/技术垂直）", "T2（综合媒体）"),
                              state="readonly", width=18)
        c_tier.set("自动分级")
        c_tier.pack(side="left", padx=8)

        out_name = tk.Text(tab_name, height=7, wrap="word", font=FONT_MAIN, bg=SOFT_GREY, relief="flat")
        out_name.pack(fill="x", padx=16, pady=8)

        def say_name(t):
            out_name.insert("end", t + "\n")
            out_name.see("end")

        def do_by_name():
            name = e_name.get().strip()
            if not name:
                say_name("请输入公众号名称")
                return
            say_name(f"正在查询微信读书书架，匹配「{name}」…")

            def job():
                try:
                    shelf = core.weread_shelf_mps(force=True)
                except Exception as e:
                    ui_call(win, lambda: say_name(f"读取书架失败：{e}\n建议改用「微信扫码·勾选公众号」或「粘贴文章链接」"))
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
                ui_call(win, lambda: say_name(f"已匹配 {len(matched)} 个，新增 {n} 个：" + "、".join(x["name"] for x in matched)))
            threading.Thread(target=job, daemon=True).start()

        ttk.Button(r1, text="按名称添加", command=do_by_name).pack(side="left", padx=4)

        ttk.Separator(tab_name, orient="horizontal").pack(fill="x", padx=16, pady=12)
        tk.Label(tab_name, text="方式二：手动填 MP_WXS_ ID 或纯数字 fakeid", font=FONT_BOLD, bg=CARD, fg=FG).pack(anchor="w", padx=16)
        r2 = tk.Frame(tab_name, bg=CARD)
        r2.pack(fill="x", padx=16, pady=6)
        e_id = ttk.Entry(r2, width=28)
        e_id.insert(0, "MP_WXS_")
        e_id.pack(side="left")
        e_n2 = ttk.Entry(r2, width=20)
        e_n2.pack(side="left", padx=8)

        def do_manual():
            mid, nm = e_id.get().strip(), e_n2.get().strip()
            if mid.isdigit():
                mid = "MP_WXS_" + mid
            if not mid.startswith("MP_WXS_") or len(mid) < 10:
                say_name("需要 MP_WXS_ 开头的 ID（或纯数字编号）")
                return
            if not nm:
                nm = mid.replace("MP_WXS_", "公众号_")
            core.add_mp_records([{"id": mid, "name": nm, "tier": core.guess_tier(nm)}])
            say_name(f"已添加：{nm}（{mid}）")
            e_n2.delete(0, "end")

        ttk.Button(r2, text="手动添加", command=do_manual).pack(side="left")

        # ===== Tab 3: 已添加公众号管理 =====
        tab_mgr = tk.Frame(nb, bg=CARD)
        nb.add(tab_mgr, text="  已添加公众号管理  ")
        tk.Label(tab_mgr, text="当前订阅的公众号列表（支持 Ctrl/Shift 多选删除）", bg=CARD, fg=FG, font=FONT_BOLD).pack(anchor="w", padx=16, pady=(14, 6))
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

        nb.select(tab_index)
        reload_mgr()
        if tab_index == 0:
            if core.get_cfg().get("weread_cookie"):
                qr_canvas.delete("all")
                qr_canvas.create_text(122, 122, text="已保存登录状态\n\n可点击下方「刷新二维码」重新授权",
                                      fill=MUTED, font=FONT_MAIN, justify="center")
                win.after(200, load_shelf_into_qr)
            else:
                v_qr_detail.set("登录后会自动读取公众号，无需手动复制 Cookie")
                win.after(200, start_qr_flow)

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
                            self.add_mp_dialog(0)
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
        tk.Label(win, text="推荐直接使用微信扫码自动获取（点击下方按钮）；也可在浏览器登录 weread.qq.com 后按 F12 手动复制 Cookie：",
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
        win.geometry("700x860")
        win.minsize(660, 760)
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
            0: "提示：手机推送依赖电脑在早上 8 点处于开机联网且本软件在运行（可最小化到任务栏）。",
            1: "获取方法：电脑浏览器打开 https://sct.ftqq.com ，微信扫码登录 → 复制你的 SendKey 粘贴到上面（免费版每天 5 条足够用）。",
            2: "获取方法：电脑浏览器打开 https://www.pushplus.plus ，微信扫码登录 → 复制一对的 Token 粘贴到上面。",
            3: "获取方法：企业微信群 → 右上角 ··· → 群机器人 → 添加机器人 → 复制 Webhook 地址粘贴到上面。",
        }

        def refresh_tip(_=None):
            help_lbl.configure(text=tips[cb_ch.current()])
        cb_ch.bind("<<ComboboxSelected>>", refresh_tip)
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
            # 仅重新生成当前日报并推送（不触发全量采集），几秒内验证手机微信能否收到
            def job():
                ds = core.now_cst().strftime("%Y-%m-%d")
                _, n = core.make_daily_report(ds)
                ok, msg = core.push_daily_report_remote(ds, n)
                core.log("推送测试", msg, state="done" if ok else "error")
                self.root.after(0, lambda: messagebox.showinfo("推送测试结果" if ok else "推送测试失败", msg, parent=win))
            threading.Thread(target=job, daemon=True).start()

        btns = tk.Frame(win, bg=CARD)
        btns.pack(fill="x", padx=20, pady=(6, 10))
        ttk.Button(btns, text="保存设置", style="Accent.TButton", command=save_and_close).pack(side="left", padx=(0, 10))
        ttk.Button(btns, text="保存并测试手机推送（不重采集）", command=save_and_test_remote).pack(side="left", padx=4)
        ttk.Button(btns, text="测试完整定时流程（含采集）", command=lambda: (do_save(), win.destroy(), self.trigger_full_push_test())).pack(side="left", padx=4)

    def help_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("使用指南")
        win.geometry("740x540")
        win.transient(self.root)
        txt = (
            "快速上手三步走\n\n"
            "1. 配置 AI 打分：点右上角「API Key 设置」填入 DeepSeek API Key（platform.deepseek.com 申请）。\n"
            "   不填 Key 也能采集 RSS 文章，只是没有 AI 评分和详细摘要。\n\n"
            "2. 添加公众号（三种方式任选，都在「添加公众号」里）：\n"
            "   • 微信扫码授权（推荐）：用手机微信扫弹窗里的二维码，登录后自动列出你在微信读书关注的\n"
            "     全部公众号，点击勾选你需要的即可，Cookie 也会自动保存。\n"
            "   • 粘贴文章链接（最省事、免登录）：复制目标公众号任意一篇文章的链接粘贴进去，\n"
            "     自动识别公众号 ID 与名称，无需 Cookie、无需先关注。\n"
            "   • 名称匹配书架 / 手动 ID：适合已熟悉微信读书接口的用户。\n\n"
            "3. 定时推送（默认每天早上 8 点）：\n"
            "   • 默认「每天定时推送一次」模式，平时不自动反复搜索，避免打扰。\n"
            "   • 到点自动先采集最新资讯，再生成近 24 小时精选日报，电脑右下角弹通知卡片并打开日报。\n"
            "   • 在「定时与推送设置」里可修改推送时间、勾选开机自启，或填入 Server酱 / PushPlus / 企业微信\n"
            "     Key 把日报推到手机微信。\n"
            "   • 点「立即采集并分析」可随时手动抓一轮；点「查看今日日报」查看精简可点击链接的日报。\n\n"
            "隐私说明：API Key 与 Cookie 仅保存在本软件所在目录的 config.json，不上传任何第三方。"
        )
        tk.Label(win, text=txt, justify="left", anchor="nw", font=("Microsoft YaHei UI", 10),
                 wraplength=700, padx=20, pady=18).pack(fill="both", expand=True)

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
        """从托盘恢复主窗口。"""
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            self.refresh_ui()
        except Exception:
            pass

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
