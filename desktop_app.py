#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 热点助手 — Windows 原生桌面版（tkinter，非网页，仅标准库）"""
import os
import re
import sqlite3
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

import desk_core as core
import qrcodegen
from weread_qr import WereadQRLogin

APP_VERSION = "1.1.0"
STATE_CN = {"idle": "空闲", "running": "运行中", "done": "已完成", "error": "出错"}
BG = "#F2F5F9"
CARD = "#FFFFFF"
BORDER = "#E2E8F0"
FG = "#1E293B"
MUTED = "#64748B"
ACCENT = "#2563EB"
ACCENT_HOVER = "#1D4ED8"
SOFT_BLUE = "#EFF6FF"
GREEN = "#16A34A"
RED = "#DC2626"
FONT_MAIN = ("Microsoft YaHei UI", 10)
FONT_BOLD = ("Microsoft YaHei UI", 10, "bold")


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
        self.root.geometry("1320x820")
        self.root.minsize(1040, 700)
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
        core.init_db()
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
        style.configure("TButton", padding=(11, 6), font=("Microsoft YaHei UI", 9),
                        background="#F8FAFC", foreground=FG, bordercolor="#CBD5E1", focusthickness=0)
        style.map("TButton", background=[("active", "#EEF2FF")])
        style.configure("Accent.TButton", padding=(12, 6), font=("Microsoft YaHei UI", 9, "bold"),
                        background=ACCENT, foreground="white", bordercolor=ACCENT, focusthickness=0)
        style.map("Accent.TButton", background=[("active", ACCENT_HOVER)])
        style.configure("Treeview", rowheight=33, font=("Microsoft YaHei UI", 10),
                        background=CARD, fieldbackground=CARD, foreground=FG, borderwidth=0)
        style.map("Treeview", background=[("selected", "#DBEAFE")], foreground=[("selected", "#1E3A8A")])
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"),
                        background="#F8FAFC", foreground="#475569", relief="flat", padding=(6, 7))
        style.map("Treeview.Heading", background=[("active", "#F1F5F9")])
        style.configure("TCombobox", padding=4)
        style.configure("TNotebook", background=CARD, borderwidth=0)
        style.configure("TNotebook.Tab", padding=(14, 8), font=("Microsoft YaHei UI", 9))
        style.map("TNotebook.Tab", foreground=[("selected", ACCENT)])

        # 顶部菜单
        menubar = tk.Menu(self.root)
        mfile = tk.Menu(menubar, tearoff=0)
        mfile.add_command(label="立即采集并分析", command=self.trigger_run)
        mfile.add_command(label="生成今日日报", command=self.trigger_report)
        mfile.add_command(label="查看今日日报", command=lambda: self.view_report())
        mfile.add_separator()
        mfile.add_command(label="退出软件", command=self.quit_app)
        menubar.add_cascade(label="文件", menu=mfile)
        mset = tk.Menu(menubar, tearoff=0)
        mset.add_command(label="API Key 设置", command=self.api_dialog)
        mset.add_command(label="更新微信读书 Cookie", command=self.cookie_dialog)
        mset.add_command(label="微信扫码登录微信读书", command=self.qr_login_window)
        menubar.add_cascade(label="设置", menu=mset)
        mhelp = tk.Menu(menubar, tearoff=0)
        mhelp.add_command(label="使用指南", command=self.help_dialog)
        mhelp.add_command(label="关于软件", command=lambda: messagebox.showinfo(
            "关于", f"AI 热点助手 v{APP_VERSION}\n\n纯本地桌面工具 · 仅 Python 标准库\n开源地址：https://github.com/liyaoxin0324/ai-hot-desk"))
        menubar.add_cascade(label="帮助", menu=mhelp)
        self.root.config(menu=menubar)

        # 顶部品牌栏
        header = tk.Frame(self.root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        header.pack(fill="x", padx=14, pady=(12, 8))
        left_h = tk.Frame(header, bg=CARD)
        left_h.pack(side="left", padx=14, pady=10)
        tk.Label(left_h, text="AI", bg=ACCENT, fg="white", font=("Microsoft YaHei UI", 13, "bold"),
                 width=3, height=1).pack(side="left")
        tf = tk.Frame(left_h, bg=CARD)
        tf.pack(side="left", padx=10)
        tk.Label(tf, text="AI 热点助手", bg=CARD, fg=FG, font=("Microsoft YaHei UI", 14, "bold")).pack(anchor="w")
        tk.Label(tf, text="AI 资讯与公众号热点聚合 · DeepSeek 智能精选与日报", bg=CARD, fg=MUTED,
                 font=("Microsoft YaHei UI", 8)).pack(anchor="w")
        ttk.Button(header, text="立即采集并分析", style="Accent.TButton", command=self.trigger_run).pack(side="right", padx=(6, 14), pady=14)
        ttk.Button(header, text="API Key 设置", command=self.api_dialog).pack(side="right", pady=14)
        ttk.Button(header, text="使用指南", command=self.help_dialog).pack(side="right", padx=6, pady=14)

        # 状态卡片行
        cards_row = tk.Frame(self.root, bg=BG)
        cards_row.pack(fill="x", padx=14, pady=(0, 8))
        self.v_state = tk.StringVar(value="空闲")
        self.v_step = tk.StringVar(value="启动中")
        self.v_cnt = tk.StringVar(value="-")
        self.v_src = tk.StringVar(value="-")
        self.v_next = tk.StringVar(value="-")
        specs = [
            ("运行状态", self.v_state, self.v_step),
            ("热点精选 / 文章总数", self.v_cnt, "实时更新"),
            ("公众号 / RSS 信息源", self.v_src, "实时更新"),
            ("下次自动采集", self.v_next, "定时自动执行"),
        ]
        for i, (label, var, sub) in enumerate(specs):
            f = tk.Frame(cards_row, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
            f.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 4, 0 if i == 3 else 4))
            cards_row.columnconfigure(i, weight=1)
            tk.Label(f, text=label, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(anchor="w", padx=12, pady=(7, 0))
            tk.Label(f, textvariable=var, bg=CARD, fg=FG, font=("Microsoft YaHei UI", 13, "bold"),
                     anchor="w").pack(anchor="w", padx=12, pady=(0, 2))
            sv = tk.StringVar(value=sub or "") if not isinstance(sub, tk.StringVar) else sub
            tk.Label(f, textvariable=sv, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8),
                     anchor="w").pack(anchor="w", padx=12, pady=(0, 7))

        # 工具栏（公众号管理与筛选搜索）
        bar_box = tk.Frame(self.root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        bar_box.pack(fill="x", padx=14, pady=(0, 8))
        bar1 = tk.Frame(bar_box, bg=CARD)
        bar1.pack(fill="x", padx=10, pady=(8, 4))
        ttk.Button(bar1, text="＋ 添加公众号", style="Accent.TButton",
                   command=lambda: self.add_mp_dialog(0)).pack(side="left", padx=(0, 6))
        ttk.Button(bar1, text="扫码授权·勾选公众号", command=lambda: self.add_mp_dialog(0)).pack(side="left", padx=4)
        ttk.Button(bar1, text="公众号管理", command=lambda: self.add_mp_dialog(3)).pack(side="left", padx=4)
        ttk.Button(bar1, text="更新Cookie", command=self.cookie_dialog).pack(side="left", padx=4)
        ttk.Separator(bar1, orient="vertical").pack(side="left", fill="y", padx=8, pady=3)
        ttk.Button(bar1, text="生成今日日报", command=self.trigger_report).pack(side="left", padx=4)
        ttk.Button(bar1, text="查看今日日报", command=lambda: self.view_report()).pack(side="left", padx=4)
        ttk.Button(bar1, text="打开数据目录", command=lambda: os.startfile(core.BASE)).pack(side="right")

        bar2 = tk.Frame(bar_box, bg=CARD)
        bar2.pack(fill="x", padx=10, pady=(4, 9))
        tk.Label(bar2, text="视图：", bg=CARD, fg=MUTED).pack(side="left")
        self.v_filter = tk.StringVar(value="精选热点（AI筛选）")
        cb = ttk.Combobox(bar2, textvariable=self.v_filter, state="readonly", width=18,
                          values=("精选热点（AI筛选）", "仅公众号文章", "全部文章（最新入库）"))
        cb.pack(side="left", padx=(2, 12))
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh_articles(force=True))

        tk.Label(bar2, text="排序：", bg=CARD, fg=MUTED).pack(side="left")
        self.v_sort = tk.StringVar(value="按评分优先")
        cs = ttk.Combobox(bar2, textvariable=self.v_sort, state="readonly", width=11,
                          values=("按评分优先", "按时间最新"))
        cs.pack(side="left", padx=(2, 12))
        cs.bind("<<ComboboxSelected>>", lambda e: self.refresh_articles(force=True))

        tk.Label(bar2, text="搜索：", bg=CARD, fg=MUTED).pack(side="left")
        self.v_search = tk.StringVar()
        se = ttk.Entry(bar2, textvariable=self.v_search, width=26)
        se.pack(side="left", padx=(2, 6))
        se.bind("<KeyRelease>", lambda e: self.refresh_articles(force=True))
        ttk.Button(bar2, text="清空", command=lambda: (self.v_search.set(""), self.refresh_articles(force=True))).pack(side="left")
        self.lbl_count = tk.Label(bar2, text="", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9))
        self.lbl_count.pack(side="right")

        # 底部进度与日志（先 pack 底部并 side=bottom，保证不会被主区域挤到窗口外）
        bottom = tk.Frame(self.root, bg=BG)
        bottom.pack(side="bottom", fill="x", padx=14, pady=(0, 10))
        pb_row = tk.Frame(bottom, bg=BG)
        pb_row.pack(fill="x", pady=(0, 4))
        self.pbar = ttk.Progressbar(pb_row, mode="indeterminate", length=160)
        self.pbar.pack(side="left", fill="x", expand=True, padx=(0, 10))
        self.lbl_running_hint = tk.Label(pb_row, text="", bg=BG, fg=MUTED, font=("Microsoft YaHei UI", 8))
        self.lbl_running_hint.pack(side="right")
        self.logbox = tk.Text(bottom, height=4, bg="#0F172A", fg="#CBD5E1", relief="flat",
                              font=("Consolas", 9), state="disabled", padx=8, pady=5)
        self.logbox.pack(fill="x")

        # 主区域
        main = ttk.PanedWindow(self.root, orient="horizontal")
        main.pack(fill="both", expand=True, padx=14, pady=(0, 8))

        left = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        right = tk.Frame(main, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        main.add(left, weight=3)
        main.add(right, weight=2)

        tk.Label(left, text="当前热点列表（完整标题 · 悬停看摘要 · 双击打开原文）", bg=CARD, fg=FG,
                 font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w", padx=12, pady=(10, 6))

        cols = ("score", "source", "title", "published")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="browse")
        for cid, txt, w, st in (("score", "评分", 62, False), ("source", "来源", 135, True),
                                ("title", "标题", 580, True), ("published", "发布时间", 130, False)):
            self.tree.heading(cid, text=txt)
            self.tree.column(cid, width=w, stretch=st, anchor="center" if cid == "score" else "w")
        self.tree.tag_configure("odd", background="#FFFFFF")
        self.tree.tag_configure("even", background="#F8FAFC")
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=(0, 10))
        sb.pack(side="right", fill="y", padx=(0, 8), pady=(0, 10))
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Double-1>", lambda e: self.open_url())
        self.tree.bind("<Motion>", self._on_motion)
        self.tree.bind("<Leave>", lambda e: self._hide_tip())

        # 右侧详情
        rh = tk.Frame(right, bg=CARD)
        rh.pack(fill="x", padx=14, pady=(10, 4))
        tk.Label(rh, text="热点详情", bg=CARD, fg=FG, font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        ttk.Button(rh, text="复制链接", command=self.copy_link).pack(side="right", padx=(6, 0))
        ttk.Button(rh, text="打开原文", style="Accent.TButton", command=self.open_url).pack(side="right")

        self.d_title = tk.Label(right, text="点击左侧任意一条热点查看详情", bg=CARD, fg=FG,
                                font=("Microsoft YaHei UI", 12, "bold"), wraplength=460, justify="left", anchor="nw")
        self.d_title.pack(fill="x", padx=14, pady=(4, 4))
        self.d_title.bind("<Configure>", lambda e: self.d_title.configure(wraplength=max(220, e.width - 4)))
        self.d_meta = tk.Label(right, text="", bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 9), anchor="w")
        self.d_meta.pack(fill="x", padx=14, pady=(0, 8))

        sum_box = tk.Frame(right, bg=SOFT_BLUE, highlightbackground="#DBEAFE", highlightthickness=1)
        sum_box.pack(fill="x", padx=14, pady=(0, 8))
        tk.Label(sum_box, text="AI 详细摘要", bg=SOFT_BLUE, fg=ACCENT,
                 font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=10, pady=(7, 2))
        self.d_sum = tk.Text(sum_box, height=6, wrap="word", bg=SOFT_BLUE, fg=FG, relief="flat",
                             font=("Microsoft YaHei UI", 10), padx=4, pady=2, state="disabled")
        self.d_sum.pack(fill="x", padx=8, pady=(0, 6))

        tk.Label(right, text="内容节选", bg=CARD, fg=FG, font=("Microsoft YaHei UI", 9, "bold")).pack(anchor="w", padx=14)
        self.detail = tk.Text(right, wrap="word", bg="#FAFBFD", fg="#334155", relief="flat",
                              font=("Microsoft YaHei UI", 10), padx=10, pady=8,
                              highlightbackground=BORDER, highlightthickness=1)
        self.detail.pack(fill="both", expand=True, padx=14, pady=(4, 12))
        self.detail.configure(state="disabled")

    # ---------------- 后台调度 ----------------
    def _initial_cycle(self):
        if core.STATUS["state"] != "running":
            core.run_cycle()

    def _scheduler(self):
        last_report_day = ""
        self.next_run_ts = time.time() + 180
        while True:
            try:
                now = core.now_cst()
                if now.hour == int(core.get_cfg().get("report_hour", 8)) and now.minute == 0:
                    if last_report_day != now.strftime("%Y-%m-%d"):
                        last_report_day = now.strftime("%Y-%m-%d")
                        try:
                            p, n = core.make_daily_report(last_report_day)
                            core.log("日报已生成", f"{os.path.basename(p)}，{n} 条")
                        except Exception as e:
                            core.log("日报生成失败", str(e)[:150])
                if self.next_run_ts and time.time() >= self.next_run_ts:
                    core.run_cycle()
                    interval = max(5, int(core.get_cfg().get("poll_minutes", 30))) * 60
                    self.next_run_ts = time.time() + interval
            except Exception as e:
                core.log("调度异常", str(e)[:150])
            time.sleep(10)

    # ---------------- 数据与刷新 ----------------
    def query_articles(self):
        mode = self.v_filter.get()
        if mode.startswith("精选"):
            where = "WHERE selected=1"
        elif mode.startswith("仅公众号"):
            where = "WHERE source_type='mp'"
        else:
            where = ""
        order = "ORDER BY score DESC, created_at DESC" if self.v_sort.get() == "按评分优先" else "ORDER BY rowid DESC"
        conn = sqlite3.connect(core.DB_PATH, timeout=30)
        rows = conn.execute(
            f"SELECT id,score,source,title,published,url,summary,body FROM articles {where} {order} LIMIT 500"
        ).fetchall()
        conn.close()
        kw = self.v_search.get().strip().lower()
        if kw:
            rows = [r for r in rows if kw in f"{r[3]}\n{r[2]}\n{r[6] or ''}".lower()]
        return rows[:400]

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
                self.next_run_ts = time.time() + max(5, int(core.get_cfg().get("poll_minutes", 30))) * 60
            else:
                if self._pbar_running:
                    self.pbar.stop()
                    self._pbar_running = False
                self.lbl_running_hint.configure(text=f"状态：{st_cn}", fg=MUTED)
            if self.next_run_ts:
                rem = max(0, int(self.next_run_ts - time.time()))
                self.v_next.set(f"{rem // 60} 分 {rem % 60} 秒后")

            if os.path.exists(core.LOG_PATH):
                with open(core.LOG_PATH, encoding="utf-8", errors="ignore") as f:
                    lines = f.readlines()[-80:]
                content = "".join(lines)
                if content != self._last_log_text:
                    self._last_log_text = content
                    self.logbox.configure(state="normal")
                    self.logbox.delete("1.0", "end")
                    self.logbox.insert("end", content)
                    self.logbox.see("end")
                    self.logbox.configure(state="disabled")

            self.refresh_articles()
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
        if force or existing != want:
            self.tree.delete(*self.tree.get_children())
            for i, r in enumerate(rows):
                self.tree.insert("", "end", iid=r[0], values=(
                    f"{r[1]:.1f}", r[2], r[3], core.fmt_pub_display(r[4])), tags=("odd" if i % 2 == 0 else "even",))
            if cur_iid and cur_iid in want:
                self.tree.selection_set(cur_iid)
                self.tree.see(cur_iid)
            elif not cur_iid and rows:
                self.tree.selection_set(rows[0][0])
                self.on_select()

    def on_select(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        r = self.art_map.get(sel[0])
        if not r:
            return
        self.cur_row = r
        _, score, source, title, published, url, summary, body = r
        self.d_title.configure(text=title or "")
        self.d_meta.configure(text=f"来源：{source}    ｜    评分：{score:.1f}    ｜    时间：{core.fmt_pub_display(published)}")
        sum_txt = summary.strip() if summary else "（该条尚未生成 AI 摘要，可查看下方原文内容节选或点击「打开原文」）"
        self.d_sum.configure(state="normal")
        self.d_sum.delete("1.0", "end")
        self.d_sum.insert("end", sum_txt)
        self.d_sum.configure(state="disabled")

        body_txt = (body or "").strip()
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
        frame = tk.Frame(tip, bg="#FFFBEB", highlightbackground="#FCD34D", highlightthickness=1)
        frame.pack()
        tk.Label(frame, text=r[3], bg="#FFFBEB", fg=FG, font=FONT_BOLD, wraplength=520, justify="left").pack(anchor="w", padx=10, pady=(8, 4))
        s = (r[6] or "")[:260]
        if s:
            tk.Label(frame, text=s, bg="#FFFBEB", fg="#475569", font=("Microsoft YaHei UI", 9), wraplength=520, justify="left").pack(anchor="w", padx=10, pady=(0, 8))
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

    def open_url(self):
        r = self.cur_row
        if not r:
            sel = self.tree.selection()
            r = self.art_map.get(sel[0]) if sel else None
        if r and r[5]:
            os.startfile(r[5])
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

    def trigger_report(self):
        def job():
            p, n = core.make_daily_report()
            core.log("日报已生成", f"{os.path.basename(p)}，{n} 条")
        self.run_bg(job, "正在生成今日日报…")

    # ---------------- 日报富文本阅读器 ----------------
    def view_report(self, date_str=None):
        date_str = date_str or core.now_cst().strftime("%Y-%m-%d")
        p = os.path.join(core.REPORT_DIR, f"{date_str}.md")
        if not os.path.exists(p):
            try:
                p, _ = core.make_daily_report(date_str)
            except Exception as e:
                messagebox.showerror("错误", str(e))
                return

        win = tk.Toplevel(self.root)
        win.title("AI 热点日报")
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
                    bg="#FFFFFF", fg=FG, relief="flat", spacing3=4)
        sb = ttk.Scrollbar(body_holder, orient="vertical", command=t.yview)
        t.configure(yscrollcommand=sb.set)
        t.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        t.tag_configure("h1", font=("Microsoft YaHei UI", 17, "bold"), foreground="#0F172A", spacing1=6, spacing3=12)
        t.tag_configure("h2", font=("Microsoft YaHei UI", 12, "bold"), foreground=ACCENT, spacing1=14, spacing3=6)
        t.tag_configure("quote", font=("Microsoft YaHei UI", 9), foreground=MUTED, background="#F8FAFC",
                        lmargin1=10, lmargin2=10, spacing1=6, spacing3=10)
        t.tag_configure("brief", font=("Microsoft YaHei UI", 9), foreground="#475569", lmargin1=26, lmargin2=26, spacing3=8)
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
                        t.tag_bind(tag, "<Button-1>", lambda e, u=url: os.startfile(u))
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
        ttk.Button(bar, text="打开所在目录", command=lambda: os.startfile(core.REPORT_DIR)).pack(side="right", padx=6)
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

        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=12, pady=(10, 4))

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

        left_qr = tk.Frame(body_qr, bg="#F8FAFC", highlightbackground=BORDER, highlightthickness=1, width=290)
        left_qr.pack(side="left", fill="y", padx=(6, 10), pady=8)
        left_qr.pack_propagate(False)
        tk.Label(left_qr, text="① 手机微信扫码授权", bg="#F8FAFC", fg=FG, font=FONT_BOLD).pack(pady=(12, 4))
        tk.Label(left_qr, text="登录微信读书接口以读取关注的公众号", bg="#F8FAFC", fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(pady=(0, 8))
        qr_canvas = tk.Canvas(left_qr, width=244, height=244, bg="white", highlightthickness=1, highlightbackground=BORDER)
        qr_canvas.pack(pady=4)
        qr_canvas.create_text(122, 122, text="正在生成二维码…", fill=MUTED, font=FONT_MAIN)
        v_qr_status = tk.StringVar(value="准备扫码…")
        tk.Label(left_qr, textvariable=v_qr_status, bg="#F8FAFC", fg=ACCENT, font=("Microsoft YaHei UI", 9, "bold"),
                 wraplength=260, justify="center").pack(pady=(8, 6))

        btn_qr = tk.Frame(left_qr, bg="#F8FAFC")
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
                           activestyle="none", selectbackground="#DBEAFE", selectforeground="#1E3A8A",
                           highlightthickness=1, highlightbackground=BORDER, bd=0)
        lsb = ttk.Scrollbar(lb_frame, orient="vertical", command=lb_qr.yview)
        lb_qr.configure(yscrollcommand=lsb.set)
        lb_qr.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")

        def apply_qr_filter(_e=None):
            kw = v_qr_search.get().strip().lower()
            ex = get_existing_ids()
            qr_state["filtered"] = [it for it in qr_state["items"] if kw in it["name"].lower() or kw in it["id"].lower()]
            lb_qr.selection_clear(0, "end")
            lb_qr.delete(0, "end")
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
            v_qr_status.set("正在读取微信读书书架…")

            def job():
                try:
                    shelf = core.weread_shelf_mps(force=True)
                    items = [{"id": x["id"], "name": x["name"]} for x in shelf]
                except Exception as e:
                    ui_call(win, lambda: v_qr_status.set(f"读取书架失败：{str(e)[:36]}\n请用微信扫码左侧二维码"))
                    return

                def done():
                    qr_state["items"] = items
                    v_qr_status.set(f"已获取书架：{len(items)} 个公众号")
                    apply_qr_filter()
                    if not items:
                        v_qr_status.set("书架里暂未发现公众号。\n可先在微信读书关注公众号后重试，或去第 2 个页签粘贴文章链接添加。")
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
                    v_qr_status.set("请用微信「扫一扫」扫描上方二维码")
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
                            v_qr_status.set("登录成功！正在读取你的公众号列表…")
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
        t_links = tk.Text(tab_link, height=8, wrap="word", font=("Consolas", 10), bg="#F8FAFC",
                          fg=FG, highlightthickness=1, highlightbackground=BORDER, relief="flat")
        t_links.pack(fill="x", padx=16)
        res_links = tk.Text(tab_link, wrap="word", font=FONT_MAIN, bg=CARD, fg=FG,
                            highlightthickness=1, highlightbackground=BORDER, relief="flat", state="disabled")
        res_links.tag_configure("ok", foreground=GREEN)
        res_links.tag_configure("err", foreground=RED)
        res_links.pack(fill="both", expand=True, padx=16, pady=8)

        def run_link_parse():
            txt = t_links.get("1.0", "end").strip()
            if not txt:
                messagebox.showinfo("提示", "请先粘贴至少一个公众号文章链接", parent=win)
                return
            res_links.configure(state="normal")
            res_links.delete("1.0", "end")
            res_links.insert("end", "正在解析链接…\n")
            res_links.configure(state="disabled")

            def job():
                results = core.add_mps_from_text_urls(txt)

                def show():
                    res_links.configure(state="normal")
                    res_links.delete("1.0", "end")
                    for ok, label, msg in results:
                        mark = "✔ 成功：" if ok else "✘ 失败："
                        res_links.insert("end", f"{mark}{label}（{msg}）\n", "ok" if ok else "err")
                    res_links.configure(state="disabled")
                ui_call(win, show)
            threading.Thread(target=job, daemon=True).start()

        lb1 = tk.Frame(tab_link, bg=CARD)
        lb1.pack(fill="x", padx=16, pady=(2, 6))
        ttk.Button(lb1, text="解析并添加", style="Accent.TButton", command=run_link_parse).pack(side="left")
        ttk.Button(lb1, text="清空输入", command=lambda: t_links.delete("1.0", "end")).pack(side="left", padx=8)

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

        out_name = tk.Text(tab_name, height=7, wrap="word", font=FONT_MAIN, bg="#F8FAFC", relief="flat")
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
                    draw_qr(canvas, url, 244)
                    v_st.set("请用微信扫码")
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
                            if win.winfo_exists():
                                v_st.set("登录成功，Cookie 已保存！")
                                win.after(1200, lambda: win.destroy() if win.winfo_exists() else None)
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
        win.title("API Key 与模型设置")
        win.geometry("660x450")
        win.transient(self.root)
        cfg = core.get_cfg()

        tk.Label(win, text="DeepSeek API Key（必填，用于 AI 筛选与中文摘要）：",
                 font=FONT_BOLD).pack(anchor="w", padx=16, pady=(14, 4))
        r1 = tk.Frame(win)
        r1.pack(fill="x", padx=16)
        e_key = ttk.Entry(r1, width=58, show="*")
        e_key.insert(0, cfg.get("deepseek_api_key", ""))
        e_key.pack(side="left")
        show_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(r1, text="显示", variable=show_var,
                        command=lambda: e_key.configure(show="" if show_var.get() else "*")).pack(side="left", padx=8)

        tk.Label(win, text="接口地址 Base URL：").pack(anchor="w", padx=16, pady=(12, 4))
        e_base = ttk.Entry(win, width=64)
        e_base.insert(0, cfg.get("deepseek_base_url") or core.DEFAULT_CFG["deepseek_base_url"])
        e_base.pack(anchor="w", padx=16)

        r2 = tk.Frame(win)
        r2.pack(fill="x", padx=16, pady=(12, 4))
        tk.Label(r2, text="模型名称：").pack(side="left")
        e_model = ttk.Entry(r2, width=22)
        e_model.insert(0, cfg.get("deepseek_model") or core.DEFAULT_CFG["deepseek_model"])
        e_model.pack(side="left", padx=(4, 18))
        tk.Label(r2, text="采集间隔（分钟）：").pack(side="left")
        e_poll = ttk.Entry(r2, width=8)
        e_poll.insert(0, str(cfg.get("poll_minutes", 30)))
        e_poll.pack(side="left", padx=4)

        tk.Label(win, text="提示：模型填 deepseek-chat 或你的账号支持的型号（如 deepseek-flash）；\n"
                          "接口兼容 OpenAI Chat Completions 格式。申请 Key：https://platform.deepseek.com",
                 fg=MUTED, justify="left").pack(anchor="w", padx=16, pady=(12, 4))

        def save():
            try:
                poll = max(5, int(e_poll.get().strip() or "30"))
            except ValueError:
                messagebox.showerror("输入有误", "采集间隔必须是整数分钟（最小 5）", parent=win)
                return
            core.save_cfg({
                "deepseek_api_key": e_key.get().strip(),
                "deepseek_base_url": e_base.get().strip() or core.DEFAULT_CFG["deepseek_base_url"],
                "deepseek_model": e_model.get().strip() or core.DEFAULT_CFG["deepseek_model"],
                "poll_minutes": poll,
            })
            core.log("API 设置已保存", f"模型 {e_model.get().strip()}，间隔 {poll} 分钟")
            win.destroy()
            messagebox.showinfo("已保存", "API 设置已保存，下一轮采集生效。")

        ttk.Button(win, text="保存设置", style="Accent.TButton", command=save).pack(pady=14)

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
            "3. 查看热点与日报：\n"
            "   • 列表支持「精选 / 仅公众号 / 全部」切换、关键词搜索、评分或时间排序。\n"
            "   • 鼠标悬停在标题上可预览摘要；单击右侧看详情；双击直接打开原文。\n"
            "   • 点「生成今日日报」再「查看今日日报」，可看到精简排版、标题可点击的日报。\n\n"
            "隐私说明：API Key 与 Cookie 仅保存在本软件所在目录的 config.json，不上传任何第三方。"
        )
        tk.Label(win, text=txt, justify="left", anchor="nw", font=("Microsoft YaHei UI", 10),
                 wraplength=700, padx=20, pady=18).pack(fill="both", expand=True)

    # ---------------- 关闭与退出 ----------------
    def on_close(self):
        ok = messagebox.askyesno("关闭窗口", "是否最小化到后台继续采集？\n\n选「是」：最小化到任务栏持续运行（推荐）\n选「否」：退出软件（停止采集）")
        if ok:
            self.root.iconify()
        else:
            self.quit_app()

    def quit_app(self):
        self.root.destroy()


if __name__ == "__main__":
    if not os.path.exists(core.CONFIG_PATH):
        core.save_json(core.CONFIG_PATH, core.DEFAULT_CFG)
    core.init_db()
    root = tk.Tk()
    App(root)
    root.mainloop()
