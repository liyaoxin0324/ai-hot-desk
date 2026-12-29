#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""凭据加密保管（v1.5.3 独立模块，仅标准库）。

Windows 上用 DPAPI（CryptProtectData / CryptUnprotectData，当前用户范围，
不使用 CRYPTPROTECT_LOCAL_MACHINE）加密 config.json 里的敏感字段，
密文以 ``dpapi:v1:<base64>`` 形式存回原字段，config 结构不变。

非 Windows（macOS / Linux）没有 DPAPI，本模块明确降级为**不加密**：
``encrypt_value`` 原样返回明文，``is_encryption_available()`` 返回 False，
调用方应在界面上如实提示用户「当前平台凭据未加密」。
在非 Windows 上读到 ``dpapi:v1:`` 密文（例如把 Windows 的 config 拷过来）
会抛 :class:`CredentialsVaultError`，绝不把密文当作凭据返回去用。

安全约定：
- 本模块不打日志、不 print，异常信息与迁移报告只含字段名，绝不含凭据内容。
- ``encrypt_config`` / ``decrypt_config`` 返回新 dict，不修改入参。
- 明文兼容：没有前缀的值解密时原样返回，老 config 可直接读。
- 已加密的值不会重复加密；空字符串不加密（保持 ""，便于判断未配置）。
"""
import base64
import binascii
import copy
import json
import os
import sys
import tempfile
from datetime import datetime

ENCRYPTED_PREFIX = "dpapi:v1:"

# desk_core.DEFAULT_CFG 中已知的敏感字段（显式列出，不只靠后缀猜）
KNOWN_SENSITIVE_KEYS = frozenset({
    "deepseek_api_key",
    "weread_cookie",
    "vision_api_key",
    "push_wechat_key",
})

# 字段名按 _ / - 切段后，任一段命中即视为敏感（段匹配避免误伤
# keywords / keyword_enabled / author 这类字段）
_SENSITIVE_SEGMENTS = frozenset({
    "cookie", "token", "secret", "password", "passwd",
    "credential", "credentials", "webhook",
})


class CredentialsVaultError(Exception):
    """加解密失败。信息中不包含凭据内容。"""


def is_sensitive_key(name):
    """判断 config 字段名是否属于凭据字段。

    规则：已知字段名单；或切段后含 cookie/token/secret/password 等段；
    或以 ``_key`` 结尾（如 api_key、push_wechat_key）；或就是 ``key``。
    ``keywords`` / ``keyword_enabled`` / ``deepseek_base_url`` 不命中。
    """
    if not isinstance(name, str) or not name:
        return False
    low = name.strip().lower()
    if low in KNOWN_SENSITIVE_KEYS:
        return True
    segments = [s for s in low.replace("-", "_").split("_") if s]
    if not segments:
        return False
    if segments[-1] == "key":
        return True
    return any(seg in _SENSITIVE_SEGMENTS for seg in segments)


def is_encrypted_value(value):
    return isinstance(value, str) and value.startswith(ENCRYPTED_PREFIX)


# ---------------------------------------------------------------- DPAPI 层

def is_encryption_available():
    """当前平台能否真正加密。仅 Windows 且 crypt32 可加载时为 True。"""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        ctypes.WinDLL("crypt32")
        return True
    except Exception:
        return False


def _dpapi_crypt(data, protect):
    """调用 CryptProtectData / CryptUnprotectData（当前用户范围）。

    仅 Windows 可用；其它平台抛 CredentialsVaultError。
    单独成函数便于测试 mock。data 为 bytes，返回 bytes。
    """
    if sys.platform != "win32":
        raise CredentialsVaultError("DPAPI 仅在 Windows 上可用，当前平台未加密")
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD),
                    ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    func = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    func.argtypes = [ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR,
                     ctypes.POINTER(DATA_BLOB), ctypes.c_void_p,
                     ctypes.c_void_p, wintypes.DWORD,
                     ctypes.POINTER(DATA_BLOB)]
    func.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(data, len(data)) if data else ctypes.create_string_buffer(1)
    blob_in = DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = DATA_BLOB()
    # CRYPTPROTECT_UI_FORBIDDEN=0x1；不加 LOCAL_MACHINE(0x4) 即当前用户范围，
    # 换一个 Windows 账号（或拷到别的机器）就解不开。
    ok = func(ctypes.byref(blob_in),
              "ai-hot-desk credential" if protect else None,
              None, None, None, 0x1, ctypes.byref(blob_out))
    if not ok:
        raise CredentialsVaultError(
            "DPAPI %s失败（Windows 错误码 %d）"
            % ("加密" if protect else "解密", ctypes.get_last_error()))
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _dpapi_encrypt_bytes(data):
    return _dpapi_crypt(data, protect=True)


def _dpapi_decrypt_bytes(data):
    return _dpapi_crypt(data, protect=False)


# ---------------------------------------------------------------- 值级 API

def encrypt_value(plain):
    """加密单个凭据值，返回 ``dpapi:v1:<base64>``。

    空值 / 已加密值原样返回（不重复加密）。
    非 Windows 降级：**不加密**，原样返回明文——调用方须先用
    :func:`is_encryption_available` 判断并向用户明示。
    """
    if not isinstance(plain, str) or plain == "" or is_encrypted_value(plain):
        return plain
    if not is_encryption_available():
        return plain
    cipher = _dpapi_encrypt_bytes(plain.encode("utf-8"))
    return ENCRYPTED_PREFIX + base64.b64encode(cipher).decode("ascii")


def decrypt_value(value):
    """解密单个凭据值。明文（无前缀）原样返回，兼容老 config。

    带前缀但当前平台无法解密、或密文损坏时抛 CredentialsVaultError，
    绝不把密文当明文凭据返回。
    """
    if not is_encrypted_value(value):
        return value
    if not is_encryption_available():
        raise CredentialsVaultError(
            "该凭据已用 Windows DPAPI 加密，当前平台无法解密；"
            "请在原 Windows 账号下运行，或重新填写凭据")
    payload = value[len(ENCRYPTED_PREFIX):]
    try:
        cipher = base64.b64decode(payload.encode("ascii"), validate=True)
    except (binascii.Error, ValueError, UnicodeEncodeError):
        raise CredentialsVaultError("凭据密文格式损坏（base64 无效）")
    plain = _dpapi_decrypt_bytes(cipher)
    try:
        return plain.decode("utf-8")
    except UnicodeDecodeError:
        raise CredentialsVaultError("凭据解密结果不是有效文本")


# ---------------------------------------------------------------- config 级

def _walk_config(cfg, transform, sensitive_keys):
    """递归处理 dict（含嵌套 dict / list 里的 dict），返回 (新对象, 报告)。"""
    report = {"encrypted": [], "already_encrypted": [],
              "skipped_empty": [], "decrypted": [], "plaintext": []}

    def is_sens(key):
        if sensitive_keys is not None:
            return key in sensitive_keys
        return is_sensitive_key(key)

    def rec(node, path):
        if isinstance(node, dict):
            out = {}
            for k, v in node.items():
                p = "%s.%s" % (path, k) if path else str(k)
                if isinstance(v, str) and is_sens(k):
                    new_v, kind = transform(v)
                    out[k] = new_v
                    report[kind].append(p)
                else:
                    out[k] = rec(v, p)
            return out
        if isinstance(node, list):
            return [rec(v, path) for v in node]
        return copy.deepcopy(node)

    return rec(cfg, ""), report


def encrypt_config_with_report(cfg, sensitive_keys=None):
    """加密 config 中全部敏感字段，返回 (新 config, 字段名报告)。

    报告只含字段名清单：encrypted / already_encrypted / skipped_empty。
    非 Windows 时 encrypted 为空、明文字段列在 plaintext 中（未加密）。
    不修改入参。
    """
    available = is_encryption_available()

    def transform(v):
        if v == "":
            return v, "skipped_empty"
        if is_encrypted_value(v):
            return v, "already_encrypted"
        if not available:
            return v, "plaintext"
        return encrypt_value(v), "encrypted"

    new_cfg, report = _walk_config(cfg, transform, sensitive_keys)
    report.pop("decrypted", None)
    return new_cfg, report


def encrypt_config(cfg, sensitive_keys=None):
    """返回敏感字段已加密的新 config（不修改入参）。"""
    return encrypt_config_with_report(cfg, sensitive_keys)[0]


def decrypt_config_with_report(cfg, sensitive_keys=None):
    """解密 config 中全部敏感字段，返回 (新 config, 字段名报告)。

    明文字段原样保留并列在 plaintext 中（兼容老 config）。
    任一密文解不开时抛 CredentialsVaultError，不返回半成品。
    """
    def transform(v):
        if v == "":
            return v, "skipped_empty"
        if is_encrypted_value(v):
            return decrypt_value(v), "decrypted"
        return v, "plaintext"

    new_cfg, report = _walk_config(cfg, transform, sensitive_keys)
    report.pop("encrypted", None)
    report.pop("already_encrypted", None)
    return new_cfg, report


def decrypt_config(cfg, sensitive_keys=None):
    """返回敏感字段已解密的新 config（不修改入参，明文兼容）。"""
    return decrypt_config_with_report(cfg, sensitive_keys)[0]


# ---------------------------------------------------------------- 文件迁移

def _atomic_write_bytes(path, data):
    """同目录临时文件 + fsync + os.replace，失败不留半截文件。"""
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".cfg-tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def migrate_config_file(path):
    """把 config 文件里的明文凭据就地迁移为 DPAPI 密文。

    流程：读原文件 → 加密 → 带时间戳备份 ``<path>.bak.<时间戳>`` →
    原子写 → 回读解密校验与原值一致；任一步失败则用原内容回滚并抛错，
    绝不丢失原值。报告只含字段名，不含任何凭据内容。

    返回报告 dict：
    ``{path, status, migrated, encryption_available, backup_path,
       encrypted_fields, already_encrypted_fields, skipped_empty_fields,
       pending_plaintext_fields, warning}``
    status 取值：``migrated`` / ``no_change``（无明文待加密）/
    ``skipped_unavailable``（非 Windows，未改动文件）。

    注意：备份文件里是迁移前的**明文**凭据，确认新 config 可用后应删除；
    报告的 warning 字段会提醒这一点。
    文件不存在抛 FileNotFoundError；内容不是 JSON 对象抛 ValueError，
    两种情况都不改动任何文件。
    """
    with open(path, "rb") as f:
        original_bytes = f.read()
    try:
        cfg = json.loads(original_bytes.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise ValueError("config 文件不是有效的 JSON，未做任何改动：%s" % path)
    if not isinstance(cfg, dict):
        raise ValueError("config 文件顶层不是 JSON 对象，未做任何改动：%s" % path)

    available = is_encryption_available()
    new_cfg, rep = encrypt_config_with_report(cfg)
    report = {
        "path": path,
        "status": "no_change",
        "migrated": False,
        "encryption_available": available,
        "backup_path": None,
        "encrypted_fields": rep["encrypted"],
        "already_encrypted_fields": rep["already_encrypted"],
        "skipped_empty_fields": rep["skipped_empty"],
        "pending_plaintext_fields": rep["plaintext"],
        "warning": "",
    }
    if not available:
        if rep["plaintext"]:
            report["status"] = "skipped_unavailable"
            report["warning"] = ("当前平台无 DPAPI，凭据未加密、文件未改动；"
                                 "pending_plaintext_fields 为仍是明文的字段名")
        return report
    if not rep["encrypted"]:
        return report

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    backup_path = "%s.bak.%s" % (path, stamp)
    suffix = 1
    while os.path.exists(backup_path):
        suffix += 1
        backup_path = "%s.bak.%s.%d" % (path, stamp, suffix)
    # 先备份（独占创建，避免覆盖已有备份），备份失败则不碰原文件
    with open(backup_path, "xb") as f:
        f.write(original_bytes)
        f.flush()
        os.fsync(f.fileno())
    report["backup_path"] = backup_path

    try:
        payload = json.dumps(new_cfg, ensure_ascii=False, indent=2).encode("utf-8")
        _atomic_write_bytes(path, payload)
        # 回读校验：解密后必须与迁移前逐字段一致，否则回滚
        with open(path, encoding="utf-8") as f:
            check = json.load(f)
        if decrypt_config(check) != cfg:
            raise CredentialsVaultError("迁移后回读校验不一致")
    except BaseException as exc:
        # 回滚到迁移前内容；备份文件保留，供人工恢复
        try:
            _atomic_write_bytes(path, original_bytes)
        except Exception:
            raise CredentialsVaultError(
                "config 迁移失败且自动回滚失败，原内容在备份文件中：%s"
                % backup_path) from exc
        if isinstance(exc, CredentialsVaultError):
            raise CredentialsVaultError(
                "%s，已回滚为迁移前内容（备份：%s）" % (exc, backup_path)) from exc
        raise CredentialsVaultError(
            "config 迁移失败，已回滚为迁移前内容（备份：%s）" % backup_path) from exc

    report["status"] = "migrated"
    report["migrated"] = True
    report["warning"] = ("备份文件含迁移前的明文凭据，确认程序可正常读取后请删除：%s"
                         % backup_path)
    return report
