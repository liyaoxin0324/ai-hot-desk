#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI 热点助手 — Windows 原生桌面版（tkinter，非网页）"""
import os
import sqlite3
import subprocess
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import ttk, messagebox

import desk_core as core

STATE_CN = {"idle": "空闲", "running": "运行中", "done": "已完成", "error": "出错"}
BG = "#f4f6f9"
CARD = "#ffffff"
FG = "#1f2329"
MUTED = "#646a73"
ACCENT = "#2b6cb0"


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("AI 热点助手（本地桌面版）")
        self.root.geometry("1280x820")
        self.root.minsize(1024, 680)
        self.root.configure(bg=BG)
        try:
            ico = core.resource_path("app.ico")
            if os.path.exists(ico):
                self.root.iconbitmap(ico)
        except Exception:
            pass
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.next_run_ts = None
        self.last_log_len = 0
        self.last_mps_sig = ""
        self._build_ui()
        core.init_db()
        threading.Thread(target=self._scheduler, daemon=True).start()
        self.root.after(300, self.refresh_ui)
        if not core.get_cfg().get("deepseek_api_key"):
            self.root.after(600, lambda: messagebox.showinfo(
                "首次使用提示",
                "欢迎！首次使用请先点击顶部「API Key 设置」填入 DeepSeek API Key。\n\n"
                "如需采集公众号，请再点击「更新微信读书Cookie」粘贴网页版微信读书的 Cookie。\n"
                "仅看 RSS AI 资讯的话，配置好 API Key 即可直接使用。"))
        # 启动后延迟 3 秒做一轮增量采集（首屏先显示数据库已有热点）
        threading.Timer(3.0, self._initial_cycle).start()

    # ---------------- UI 构建 ----------------
    def _build_ui(self):
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        style.configure("TButton", padding=(10, 5), font=("Microsoft YaHei UI", 9))
        style.configure("Accent.TButton", background=ACCENT, foreground="white")
        style.configure("Treeview", rowheight=26, font=("Microsoft YaHei UI", 9))
        style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 9, "bold"))
        style.configure("TLabel", background=BG, foreground=FG, font=("Microsoft YaHei UI", 9))
        style.configure("Card.TLabel", background=CARD, foreground=FG)

        # 顶部菜单
        menubar = tk.Menu(self.root)
        mfile = tk.Menu(menubar, tearoff=0)
        mfile.add_command(label="立即采集并分析", command=self.trigger_run)
        mfile.add_command(label="生成今日日报", command=self.trigger_report)
        mfile.add_separator()
        mfile.add_command(label="退出软件", command=self.quit_app)
        menubar.add_cascade(label="文件", menu=mfile)
        self.root.config(menu=menubar)

        # 状态卡片行
        top = tk.Frame(self.root, bg=BG)
        top.pack(fill="x", padx=12, pady=(10, 6))
        self.v_state = tk.StringVar(value="空闲")
        self.v_step = tk.StringVar(value="启动中")
        self.v_cnt = tk.StringVar(value="-")
        self.v_src = tk.StringVar(value="-")
        self.v_next = tk.StringVar(value="-")
        cards = [
            ("运行状态", self.v_state), ("当前步骤", self.v_step),
            ("热点精选 / 文章总数", self.v_cnt), ("公众号 / RSS 源", self.v_src),
            ("下次自动采集", self.v_next),
        ]
        for i, (label, var) in enumerate(cards):
            f = tk.Frame(top, bg=CARD, highlightbackground="#e2e6ec", highlightthickness=1)
            f.grid(row=0, column=i, sticky="nsew", padx=4)
            top.columnconfigure(i, weight=1)
            tk.Label(f, text=label, bg=CARD, fg=MUTED, font=("Microsoft YaHei UI", 8)).pack(anchor="w", padx=10, pady=(6, 0))
            tk.Label(f, textvariable=var, bg=CARD, fg=FG, font=("Microsoft YaHei UI", 12, "bold"),
                     wraplength=210, justify="left").pack(anchor="w", padx=10, pady=(0, 8))

        # 操作按钮行
        bar = tk.Frame(self.root, bg=BG)
        bar.pack(fill="x", padx=12, pady=4)
        ttk.Button(bar, text="立即采集并分析", style="Accent.TButton", command=self.trigger_run).pack(side="left", padx=(0, 6))
        ttk.Button(bar, text="生成今日日报", command=self.trigger_report).pack(side="left", padx=6)
        ttk.Button(bar, text="查看今日日报", command=self.view_report).pack(side="left", padx=6)
        ttk.Button(bar, text="添加公众号", command=self.add_mp_dialog).pack(side="left", padx=(14, 4))
        ttk.Button(bar, text="从书架同步", command=self.sync_shelf).pack(side="left", padx=4)
        ttk.Button(bar, text="更新Cookie", command=self.cookie_dialog).pack(side="left", padx=4)
        ttk.Button(bar, text="API Key 设置", command=self.api_dialog).pack(side="left", padx=(10, 4))
        ttk.Button(bar, text="打开数据目录", command=lambda: os.startfile(core.BASE)).pack(side="right", padx=4)

        # 主区域
        main = ttk.PanedWindow(self.root, orient="horizontal")
        main.pack(fill="both", expand=True, padx=12, pady=(4, 6))

        left = tk.Frame(main, bg=CARD)
        right = tk.Frame(main, bg=CARD)
        main.add(left, weight=3)
        main.add(right, weight=2)

        lf = tk.Frame(left, bg=CARD)
        lf.pack(fill="x", padx=10, pady=(10, 4))
        tk.Label(lf, text="当前热点列表（双击打开原文）", bg=CARD, fg=FG,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(side="left")
        self.v_filter = tk.StringVar(value="精选热点（AI筛选）")
        cb = ttk.Combobox(lf, textvariable=self.v_filter, state="readonly", width=18,
                          values=("精选热点（AI筛选）", "仅公众号文章", "全部文章（最新入库）"))
        cb.pack(side="right")
        cb.bind("<<ComboboxSelected>>", lambda e: self.refresh_articles(force=True))

        cols = ("score", "source", "title", "published")
        self.tree = ttk.Treeview(left, columns=cols, show="headings", selectmode="browse")
        for cid, txt, w in (("score", "评分", 56), ("source", "来源", 140), ("title", "标题", 560), ("published", "时间", 170)):
            self.tree.heading(cid, text=txt)
            self.tree.column(cid, width=w, stretch=(cid == "title"))
        sb = ttk.Scrollbar(left, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(10, 0), pady=(0, 10))
        sb.pack(side="right", fill="y", padx=(0, 10), pady=(0, 10))
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Double-1>", lambda e: self.open_url())
        self.art_map = {}

        # 右侧详情
        tk.Label(right, text="热点详情", bg=CARD, fg=FG, font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", padx=10, pady=(10, 4))
        self.detail = tk.Text(right, height=11, wrap="word", bg="#fbfcfe", fg=FG, relief="flat",
                              font=("Microsoft YaHei UI", 10), padx=8, pady=8)
        self.detail.pack(fill="both", expand=False, padx=10)
        self.detail.configure(state="disabled")
        ttk.Button(right, text="打开原文链接", command=self.open_url).pack(anchor="w", padx=10, pady=6)

        # 公众号管理面板
        ttk.Separator(right, orient="horizontal").pack(fill="x", padx=10, pady=6)
        tk.Label(right, text="已添加公众号（可通过上方按钮增删）", bg=CARD, fg=FG,
                 font=("Microsoft YaHei UI", 11, "bold")).pack(anchor="w", padx=10, pady=(4, 4))
        self.mp_list = tk.Listbox(right, height=7, font=("Microsoft YaHei UI", 10), activestyle="dotbox")
        self.mp_list.pack(fill="both", expand=True, padx=10)
        mpb = tk.Frame(right, bg=CARD)
        mpb.pack(fill="x", padx=10, pady=(6, 10))
        ttk.Button(mpb, text="删除选中公众号", command=self.del_selected_mp).pack(side="left")
        ttk.Button(mpb, text="刷新", command=lambda: self.refresh_mps(force=True)).pack(side="left", padx=8)
        self.mp_items = []

        # 底部进度与日志
        bottom = tk.Frame(self.root, bg=BG)
        bottom.pack(fill="both", padx=12, pady=(0, 10))
        self.pbar = ttk.Progressbar(bottom, mode="indeterminate")
        self.pbar.pack(fill="x", pady=(0, 6))
        self.logbox = tk.Text(bottom, height=8, bg="#1e222a", fg="#d7dde8", relief="flat",
                              font=("Consolas", 9), state="disabled")
        self.logbox.pack(fill="both", expand=False)

    # ---------------- 后台调度 ----------------
    def _initial_cycle(self):
        if core.STATUS["state"] != "running":
            core.run_cycle()

    def _scheduler(self):
        last_report_day = ""
        self.next_run_ts = time.time() + 120
        while True:
            try:
                now = core.now_cst()
                # 每天 report_hour 点出日报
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
        conn = sqlite3.connect(core.DB_PATH, timeout=30)
        if mode.startswith("精选"):
            rows = conn.execute("SELECT id,score,source,title,published,url,summary,body FROM articles "
                                "WHERE selected=1 ORDER BY score DESC, rowid DESC LIMIT 300").fetchall()
        elif mode.startswith("仅公众号"):
            rows = conn.execute("SELECT id,score,source,title,published,url,summary,body FROM articles "
                                "WHERE source_type='mp' ORDER BY score DESC, rowid DESC LIMIT 300").fetchall()
        else:
            rows = conn.execute("SELECT id,score,source,title,published,url,summary,body FROM articles "
                                "ORDER BY rowid DESC LIMIT 300").fetchall()
        conn.close()
        return rows

    def refresh_ui(self):
        try:
            st = dict(core.STATUS)
            conn = sqlite3.connect(core.DB_PATH, timeout=30)
            total = conn.execute("SELECT count(*) FROM articles").fetchone()[0]
            sel = conn.execute("SELECT count(*) FROM articles WHERE selected=1").fetchone()[0]
            mp_n = conn.execute("SELECT count(*) FROM mps").fetchone()[0]
            conn.close()
            self.v_state.set(STATE_CN.get(st["state"], st["state"]))
            step_txt = st.get("step", "")
            if st.get("detail"):
                step_txt += " · " + st["detail"][:22]
            self.v_step.set(step_txt)
            self.v_cnt.set(f"{sel} / {total}")
            self.v_src.set(f"{mp_n} / {len(core.load_json(core.SOURCES_PATH, []))}")
            if st["state"] == "running":
                if not self._pbar_running:
                    self.pbar.start(60)
                    self._pbar_running = True
                self.next_run_ts = time.time() + max(5, int(core.get_cfg().get("poll_minutes", 30))) * 60
            elif getattr(self, "_pbar_running", False):
                self.pbar.stop()
                self._pbar_running = False
            if self.next_run_ts:
                rem = max(0, int(self.next_run_ts - time.time()))
                self.v_next.set(f"{rem // 60} 分 {rem % 60} 秒后")
            else:
                self.v_next.set("-")

            # 日志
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
            self.refresh_mps()
        except Exception:
            pass
        self.root.after(2000, self.refresh_ui)

    _pbar_running = False
    _last_log_text = ""

    def refresh_articles(self, force=False):
        rows = self.query_articles()
        sel = self.tree.selection()
        cur_iid = sel[0] if sel else None
        self.art_map = {r[0]: r for r in rows}
        existing = set(self.tree.get_children())
        want = {r[0] for r in rows}
        if force or existing != want:
            self.tree.delete(*self.tree.get_children())
            for r in rows:
                self.tree.insert("", "end", iid=r[0], values=(
                    f"{r[1]:.1f}", r[2], r[3][:90], str(r[4])[:16]))
            if cur_iid and cur_iid in want:
                self.tree.selection_set(cur_iid)
                self.tree.see(cur_iid)

    def refresh_mps(self, force=False):
        conn = sqlite3.connect(core.DB_PATH, timeout=30)
        rows = conn.execute("SELECT id,name,tier FROM mps ORDER BY rowid").fetchall()
        conn.close()
        sig = str(rows)
        if force or sig != self.last_mps_sig:
            self.last_mps_sig = sig
            self.mp_items = rows
            self.mp_list.delete(0, "end")
            for r in rows:
                self.mp_list.insert("end", f"{r[1]}   [{r[2]}]")

    def on_select(self, _event=None):
        sel = self.tree.selection()
        if not sel:
            return
        r = self.art_map.get(sel[0])
        if not r:
            return
        _, score, source, title, published, url, summary, body = r
        txt = f"{title}\n\n来源：{source}   评分：{score:.1f}   时间：{str(published)[:22]}\n\n"
        if summary:
            txt += f"【摘要】{summary}\n\n"
        if body and body[:400] not in (summary or ""):
            txt += f"【内容节选】{body[:600]}"
        self.detail.configure(state="normal")
        self.detail.delete("1.0", "end")
        self.detail.insert("end", txt)
        self.detail.configure(state="disabled")

    def open_url(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("提示", "请先选中一条热点")
            return
        r = self.art_map.get(sel[0])
        if r and r[5]:
            os.startfile(r[5])

    # ---------------- 后台任务包装 ----------------
    def run_bg(self, fn, msg=None):
        if msg:
            core.log("手动操作", msg)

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

    def view_report(self):
        date_str = core.now_cst().strftime("%Y-%m-%d")
        p = os.path.join(core.REPORT_DIR, f"{date_str}.md")
        if not os.path.exists(p):
            try:
                p, n = core.make_daily_report()
            except Exception as e:
                messagebox.showerror("错误", str(e))
                return
        txt = open(p, encoding="utf-8").read()
        win = tk.Toplevel(self.root)
        win.title(os.path.basename(p))
        win.geometry("820x700")
        t = tk.Text(win, wrap="word", font=("Microsoft YaHei UI", 10), padx=12, pady=12)
        t.pack(fill="both", expand=True)
        t.insert("end", txt)
        t.configure(state="disabled")

    def add_mp_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("添加公众号")
        win.geometry("640x560")
        win.transient(self.root)
        tk.Label(win, text="方式一：按名称添加（需先在微信读书里关注该公众号）",
                 font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w", padx=14, pady=(14, 4))
        r1 = tk.Frame(win)
        r1.pack(fill="x", padx=14)
        e_name = ttk.Entry(r1, width=28)
        e_name.pack(side="left")
        c_tier = ttk.Combobox(r1, values=("自动分级", "T1_5（AI/技术垂直）", "T2（综合媒体）"),
                              state="readonly", width=18)
        c_tier.set("自动分级")
        c_tier.pack(side="left", padx=8)

        out = tk.Text(win, height=14, wrap="word", font=("Microsoft YaHei UI", 9), bg="#f8fafc")
        out.pack(fill="both", expand=True, padx=14, pady=8)

        def say(t):
            out.insert("end", t + "\n")
            out.see("end")

        def do_by_name():
            name = e_name.get().strip()
            if not name:
                say("请输入公众号名称")
                return
            say(f"正在查询微信读书书架，匹配「{name}」…")

            def job():
                try:
                    shelf = core.weread_shelf_mps(force=True)
                except Exception as e:
                    self.root.after(0, lambda: say(f"读取书架失败：{e}"))
                    return
                k = name.lower()
                matched = [x for x in shelf if k in x["name"].lower() or x["name"].lower() in k]
                if not matched:
                    names = "、".join(x["name"] for x in shelf) or "（空）"
                    self.root.after(0, lambda: say(
                        f"书架中未找到「{name}」。请先在微信读书 App/网页关注该公众号，再重试。\n当前书架公众号：{names}"))
                    return
                records = []
                for x in matched:
                    tier = None if c_tier.get() == "自动分级" else c_tier.get().split("（")[0].strip()
                    records.append({"id": x["id"], "name": x["name"], "tier": tier or core.guess_tier(x["name"])})
                n = core.add_mp_records(records)
                self.root.after(0, lambda: (say(f"已匹配 {len(matched)} 个，新增 {n} 个：" + "、".join(x["name"] for x in matched)),
                                            self.refresh_mps(force=True)))
            threading.Thread(target=job, daemon=True).start()

        ttk.Button(r1, text="按名称添加", command=do_by_name).pack(side="left", padx=4)

        ttk.Separator(win, orient="horizontal").pack(fill="x", padx=14, pady=10)
        tk.Label(win, text="方式二：手动填 MP_WXS_ ID（可选）", font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w", padx=14)
        r2 = tk.Frame(win)
        r2.pack(fill="x", padx=14, pady=4)
        e_id = ttk.Entry(r2, width=26)
        e_id.insert(0, "MP_WXS_")
        e_id.pack(side="left")
        e_n2 = ttk.Entry(r2, width=16)
        e_n2.pack(side="left", padx=8)

        def do_manual():
            mid, nm = e_id.get().strip(), e_n2.get().strip()
            if not mid.startswith("MP_WXS_") or not nm:
                say("需要 MP_WXS_ 开头的 ID 和名称")
                return
            core.add_mp_records([{"id": mid, "name": nm, "tier": core.guess_tier(nm)}])
            say(f"已添加：{nm}")
            self.refresh_mps(force=True)

        ttk.Button(r2, text="手动添加", command=do_manual).pack(side="left")
        say("提示：先在微信读书 App/网页关注公众号并确保 Cookie 有效，然后可按名称匹配，或点主界面「从书架同步」一键加入。")

    def sync_shelf(self):
        def job():
            try:
                shelf = core.weread_shelf_mps(force=True)
                n = core.add_mp_records([{"id": x["id"], "name": x["name"], "tier": core.guess_tier(x["name"])}
                                         for x in shelf])
                core.log("书架同步完成", f"书架共 {len(shelf)} 个公众号，新增 {n} 个")
            except Exception as e:
                core.log("书架同步失败", str(e)[:200])
        self.run_bg(job, "正在从微信读书书架同步公众号…")

    def del_selected_mp(self):
        idx = self.mp_list.curselection()
        if not idx:
            messagebox.showinfo("提示", "请先在右侧列表选中一个公众号")
            return
        row = self.mp_items[idx[0]]
        if not messagebox.askyesno("确认", f"确定删除公众号「{row[1]}」吗？（历史已采集文章保留）"):
            return
        conn = sqlite3.connect(core.DB_PATH, timeout=30)
        conn.execute("DELETE FROM mps WHERE id=?", (row[0],))
        conn.commit()
        conn.close()
        core.log("已删除公众号", row[1])
        self.refresh_mps(force=True)

    def cookie_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("更新微信读书 Cookie")
        win.geometry("720x360")
        win.transient(self.root)
        tk.Label(win, text="微信读书授权过期时，在浏览器登录 weread.qq.com 后从开发者工具复制完整 Cookie 粘贴到这里：",
                 wraplength=680, justify="left").pack(anchor="w", padx=12, pady=(12, 6))
        t = tk.Text(win, height=10, wrap="word", font=("Consolas", 9))
        t.pack(fill="both", expand=True, padx=12)

        def save():
            ck = t.get("1.0", "end").strip()
            if not ck:
                return
            cfg = core.get_cfg()
            cfg["weread_cookie"] = ck
            core.save_json(core.CONFIG_PATH, cfg)
            core.log("Cookie 已更新", "下次采集生效")
            win.destroy()
            messagebox.showinfo("已保存", "微信读书 Cookie 已保存，下次采集自动生效。")

        ttk.Button(win, text="保存 Cookie", command=save).pack(pady=10)

    def api_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("API Key 与模型设置")
        win.geometry("640x430")
        win.transient(self.root)
        cfg = core.get_cfg()

        tk.Label(win, text="DeepSeek API Key（必填，用于 AI 筛选与中文摘要）：",
                 font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w", padx=16, pady=(14, 4))
        r1 = tk.Frame(win)
        r1.pack(fill="x", padx=16)
        e_key = ttk.Entry(r1, width=56, show="*")
        e_key.insert(0, cfg.get("deepseek_api_key", ""))
        e_key.pack(side="left")
        show_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(r1, text="显示", variable=show_var,
                        command=lambda: e_key.configure(show="" if show_var.get() else "*")).pack(side="left", padx=8)

        tk.Label(win, text="接口地址 Base URL：").pack(anchor="w", padx=16, pady=(12, 4))
        e_base = ttk.Entry(win, width=60)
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

        tk.Label(win, text="提示：模型填 deepseek-chat 或 deepseek-flash 等你的账号支持的模型；\n"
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
