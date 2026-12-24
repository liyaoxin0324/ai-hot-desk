#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""微信读书纯 HTTP 扫码登录（仅依赖 Python 标准库）。

流程：
1. GET /api/auth/getLoginUid 获取 uid，生成 https://weread.qq.com/web/confirm?uid=<uid> 二维码
2. 用户用微信扫码并在手机上确认
3. 后台线程长轮询 /api/auth/getLoginInfo 获取登录态 Cookie
4. 多候选组合校验 + /web/login/renewal 续期，确保拿到可用 wr_skey
"""
import http.cookiejar
import json
import threading
import time
import urllib.parse
import urllib.request

BASE_URL = "https://weread.qq.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


class WereadQRLogin:
    def __init__(self):
        self.stop_event = threading.Event()
        self._reset_session()

    def _reset_session(self):
        self.cj = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))
        self.uid = ""
        self.qr_url = ""

    def _base_headers(self):
        return {
            "User-Agent": UA,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Origin": BASE_URL,
            "Referer": BASE_URL + "/",
        }

    def stop(self):
        self.stop_event.set()

    def _jar_dict(self):
        return {c.name: c.value for c in self.cj if c.value}

    def _nojar_opener(self):
        return urllib.request.build_opener()

    def start(self):
        """获取登录 uid 与二维码链接（可在后台线程调用）。"""
        self.stop_event.clear()
        self._reset_session()
        req = urllib.request.Request(BASE_URL + "/api/auth/getLoginUid", headers=self._base_headers())
        with self.opener.open(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        uid = str(data.get("uid") or (data.get("data") or {}).get("uid") or "").strip()
        if not uid:
            raise RuntimeError(f"获取登录 uid 失败：{str(data)[:120]}")
        self.uid = uid
        self.qr_url = f"{BASE_URL}/web/confirm?uid={uid}"
        return uid, self.qr_url

    def check_once(self, timeout=45):
        """轮询一次登录状态。返回 dict：
        state: waiting / scanned / ok / need_otp / error
        """
        if not self.uid or self.stop_event.is_set():
            return {"state": "cancelled"}
        qs = urllib.parse.urlencode({"uid": self.uid, "otp": ""})
        req = urllib.request.Request(f"{BASE_URL}/api/auth/getLoginInfo?{qs}", headers=self._base_headers())
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        except TimeoutError:
            return {"state": "waiting"}
        except urllib.error.URLError as e:
            if isinstance(getattr(e, "reason", None), TimeoutError) or "timed out" in str(e).lower():
                return {"state": "waiting"}
            return {"state": "error", "msg": f"网络异常：{e}"}
        except Exception as e:
            return {"state": "error", "msg": str(e)[:120]}

        if self.stop_event.is_set():
            return {"state": "cancelled"}

        inner = data.get("data") or {}
        succeed = data.get("succeed") or inner.get("succeed")
        logic_code = data.get("logicCode", inner.get("logicCode", ""))
        if not succeed:
            if logic_code == "NEED_OTP":
                return {"state": "need_otp", "msg": "微信要求额外验证码，请改用「粘贴 Cookie」方式"}
            if logic_code in ("LOGIN_TIMEOUT", 0, "0", None):
                return {"state": "waiting"}
            if logic_code == 1 or logic_code == "1" or data.get("scaned"):
                return {"state": "scanned"}
            return {"state": "waiting"}

        vid = str(data.get("webLoginVid") or data.get("vid") or data.get("userVid")
                  or inner.get("webLoginVid") or inner.get("vid") or inner.get("userVid") or "")
        access_token = (data.get("accessToken") or inner.get("accessToken")
                        or data.get("access_token") or inner.get("access_token") or "")
        refresh_token = (data.get("refreshToken") or inner.get("refreshToken")
                         or data.get("refresh_token") or inner.get("refresh_token") or "")

        if not vid:
            return {"state": "error", "msg": "登录返回缺少 vid"}

        cookie_dict = self._resolve_verified_cookie(vid, str(access_token), str(refresh_token))
        if not cookie_dict:
            return {"state": "error", "msg": "登录成功但 Cookie 校验未通过，请重新扫码"}
        cookie_str = "; ".join(f"{k}={v}" for k, v in cookie_dict.items())
        return {"state": "ok", "cookie": cookie_str, "vid": vid}

    def _verify_cookies(self, cookies):
        """请求真实书架接口验证 Cookie 是否可用（userVid 必须为空字符串）。"""
        ck = "; ".join(f"{k}={v}" for k, v in cookies.items())
        hdrs = self._base_headers()
        hdrs["Cookie"] = ck
        try:
            url = BASE_URL + "/web/shelf/sync?userVid=&synckey=0"
            req = urllib.request.Request(url, headers=hdrs)
            with self._nojar_opener().open(req, timeout=20) as r:
                j = json.loads(r.read().decode("utf-8", errors="ignore"))
            code = j.get("errCode", j.get("errcode", 0))
            if not code and ("books" in j or "bookCount" in j or "synckey" in j):
                return True
        except Exception:
            pass
        # 兜底：公众号文章列表接口
        try:
            url = BASE_URL + "/web/mp/articles?bookId=MP_WXS_3528995129&offset=0"
            req = urllib.request.Request(url, headers=hdrs)
            with self._nojar_opener().open(req, timeout=20) as r:
                j = json.loads(r.read().decode("utf-8", errors="ignore"))
            code = j.get("errCode", j.get("errcode", 0))
            if not code and ("reviews" in j or "articles" in j or "synckey" in j or j.get("bookId")):
                return True
        except Exception:
            pass
        return False

    def _renew_cookie(self, cookies):
        """用 wr_rt 调用 renewal 换新 wr_skey（模拟浏览器续期流程）。"""
        cj = http.cookiejar.CookieJar()
        for k, v in cookies.items():
            cj.set_cookie(http.cookiejar.Cookie(
                version=0, name=k, value=str(v), port=None, port_specified=False,
                domain="weread.qq.com", domain_specified=True, domain_initial_dot=False,
                path="/", path_specified=True, secure=False, expires=None,
                discard=True, comment=None, comment_url=None, rest={}, rfc2109=False,
            ))
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        hdrs = self._base_headers()
        hdrs["Content-Type"] = "application/json"
        body = json.dumps({"rq": "%2Fweb%2Fbook%2Fread", "ql": True}, separators=(",", ":")).encode("utf-8")
        req = urllib.request.Request(BASE_URL + "/web/login/renewal", data=body, headers=hdrs, method="POST")
        try:
            with op.open(req, timeout=20):
                pass
        except Exception:
            return None
        updated = dict(cookies)
        for c in cj:
            if c.name in ("wr_skey", "wr_vid", "wr_rt") and c.value:
                updated[c.name] = c.value
        return updated

    def _resolve_verified_cookie(self, vid, access_token, refresh_token):
        base = self._jar_dict()
        base["wr_vid"] = vid
        rt_enc = urllib.parse.quote(refresh_token, safe="") if refresh_token else ""
        short_skey = str(access_token or base.get("wr_skey") or "")
        base_no_tokens = {k: v for k, v in base.items() if k not in ("wr_skey", "wr_rt")}

        variants = [
            {},  # 原始 jar
            {"wr_skey": short_skey},
        ]
        for sk in [short_skey, refresh_token, base.get("wr_skey", "")]:
            if not sk:
                continue
            for rk in [rt_enc, refresh_token, base.get("wr_rt", "")]:
                v = {"wr_skey": sk}
                if rk:
                    v["wr_rt"] = rk
                variants.append(v)
        if rt_enc:
            variants.append({"wr_rt": rt_enc})
            variants.append({"wr_rt": refresh_token})

        seen = set()
        cands = []
        for v in variants:
            cand = dict(base_no_tokens)
            for k, val in v.items():
                if val:
                    cand[k] = val
            key = tuple(sorted(cand.items()))
            if key not in seen:
                seen.add(key)
                cands.append(cand)

        for _ in range(2):
            for cand in cands:
                if self._verify_cookies(cand):
                    return cand
                if cand.get("wr_rt") and not self.stop_event.is_set():
                    renewed = self._renew_cookie(cand)
                    if renewed and self._verify_cookies(renewed):
                        return renewed
            time.sleep(1.5)
        return None
