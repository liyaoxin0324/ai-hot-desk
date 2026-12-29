#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跨平台适配层：数据目录、开机自启、提示音、平台能力探测。

Windows：开机自启用注册表 HKCU\\...\\Run；提示音用 winsound。
macOS  ：数据目录 ~/Library/Application Support/AIHotDesk；自启用 launchd plist；
         提示音用 afplay。
Linux  ：数据目录 ~/.config/ai-hot-desk；自启用 XDG autostart .desktop；
         提示音用 paplay / canberra / 终端 bell。
"""
import os
import platform
import subprocess
import sys

IS_WINDOWS = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
PLATFORM_NAME = {"win32": "Windows", "darwin": "macOS", "linux": "Linux"}.get(sys.platform, sys.platform)

APP_SLUG = "ai-hot-desk"
APP_TITLE = "AI 热点助手"


def default_data_dir():
    """各平台的数据/配置目录（Windows 保持 exe 同级，其余放用户目录）。"""
    home = os.path.expanduser("~")
    if IS_MAC:
        return os.path.join(home, "Library", "Application Support", APP_TITLE)
    if IS_LINUX:
        return os.path.join(home, ".config", APP_SLUG)
    return os.path.join(home, APP_TITLE)


def _exe_path():
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable)
    return os.path.abspath(sys.argv[0])


# ------------------------- 开机自启 -------------------------

def _win_autostart_enable(target):
    import winreg
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                         r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
    with key:
        winreg.SetValueEx(key, "AIHotDesk", 0, winreg.REG_SZ, f'"{target}"')
    return True


def _win_autostart_disable():
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
        with key:
            winreg.DeleteValue(key, "AIHotDesk")
    except FileNotFoundError:
        pass
    return True


def _win_autostart_enabled():
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                             r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
        with key:
            return bool(winreg.QueryValueEx(key, "AIHotDesk")[0])
    except Exception:
        return False


def _mac_plist_path():
    return os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", "com.a hotdesk.plist".replace(" ", ""))


def _mac_autostart_enable(target):
    path = _mac_plist_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    plist = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0"><dict>\n'
        '  <key>Label</key><string>com.aihotdesk</string>\n'
        f'  <key>ProgramArguments</key><array><string>{target}</string></array>\n'
        '  <key>RunAtLoad</key><true/>\n'
        '  <key>KeepAlive</key><false/>\n'
        '</dict></plist>\n'
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(plist)
    try:
        subprocess.run(["launchctl", "load", "-w", path], capture_output=True, timeout=10)
    except Exception:
        pass
    return True


def _mac_autostart_disable():
    path = _mac_plist_path()
    try:
        subprocess.run(["launchctl", "unload", "-w", path], capture_output=True, timeout=10)
    except Exception:
        pass
    try:
        os.remove(path)
    except OSError:
        pass
    return True


def _mac_autostart_enabled():
    return os.path.exists(_mac_plist_path())


def _linux_desktop_path():
    return os.path.join(os.path.expanduser("~"), ".config", "autostart", f"{APP_SLUG}.desktop")


def _linux_autostart_enable(target):
    path = _linux_desktop_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    content = (
        "[Desktop Entry]\nType=Application\nName=AI 热点助手\n"
        f"Exec={target}\nX-GNOME-Autostart-enabled=true\nTerminal=false\n"
    )
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return True


def _linux_autostart_disable():
    try:
        os.remove(_linux_desktop_path())
    except OSError:
        pass
    return True


def _linux_autostart_enabled():
    return os.path.exists(_linux_desktop_path())


def autostart_enable(target=None):
    """开启开机自启，返回是否成功。"""
    target = target or _exe_path()
    try:
        if IS_WINDOWS:
            return _win_autostart_enable(target)
        if IS_MAC:
            return _mac_autostart_enable(target)
        if IS_LINUX:
            return _linux_autostart_enable(target)
    except Exception:
        return False
    return False


def autostart_disable():
    try:
        if IS_WINDOWS:
            return _win_autostart_disable()
        if IS_MAC:
            return _mac_autostart_disable()
        if IS_LINUX:
            return _linux_autostart_disable()
    except Exception:
        return False
    return False


def autostart_enabled():
    try:
        if IS_WINDOWS:
            return _win_autostart_enabled()
        if IS_MAC:
            return _mac_autostart_enabled()
        if IS_LINUX:
            return _linux_autostart_enabled()
    except Exception:
        return False
    return False


# ------------------------- 提示音 -------------------------

def beep():
    """播放一声提示音（跨平台，失败静默）。"""
    try:
        if IS_WINDOWS:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONASTERISK)
            return True
        if IS_MAC:
            subprocess.run(["afplay", "/System/Library/Sounds/Ping.aiff"],
                           capture_output=True, timeout=5)
            return True
        for cmd in (["paplay", "/usr/share/sounds/freedesktop/stereo/message.oga"],
                    ["canberra-gtk-play", "-i", "message-new"],
                    ["aplay", "-q", "/usr/share/sounds/alsa/Front_Center.wav"]):
            try:
                r = subprocess.run(cmd, capture_output=True, timeout=5)
                if r.returncode == 0:
                    return True
            except Exception:
                continue
        print("\a", end="", flush=True)
        return True
    except Exception:
        return False


def open_in_browser(url):
    """跨平台打开链接。"""
    try:
        import webbrowser
        return webbrowser.open(url)
    except Exception:
        return False


def open_path(path):
    """跨平台打开本地文件/目录。"""
    try:
        if IS_WINDOWS:
            os.startfile(path)
        elif IS_MAC:
            subprocess.run(["open", path], capture_output=True, timeout=10)
        else:
            subprocess.run(["xdg-open", path], capture_output=True, timeout=10)
        return True
    except Exception:
        return False


# ------------------------- 单实例保护 -------------------------

_SINGLE_HANDLE = None


def acquire_single_instance(name="Local\\AIHotDeskSingleInstance"):
    """尝试获取单实例锁。返回 True 表示本进程是首个实例。

    避免重复启动导致多个托盘图标、多个定时任务同时采集。
    """
    global _SINGLE_HANDLE
    if not IS_WINDOWS:
        return True
    try:
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.CreateMutexW.restype = ctypes.c_void_p
        k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, ctypes.c_wchar_p]
        k.GetLastError.restype = wintypes.DWORD
        handle = k.CreateMutexW(None, False, name)
        if not handle:
            return True
        if k.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            k.CloseHandle(handle)
            return False
        _SINGLE_HANDLE = handle  # 保持句柄，进程存活期间锁一直有效
        return True
    except Exception:
        return True
