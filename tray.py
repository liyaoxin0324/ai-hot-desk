#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""系统托盘图标。

- Windows：直接用 shell32 的 Shell_NotifyIconW（纯 ctypes，不引入任何第三方依赖）；
  右键菜单用 TrackPopupMenu 弹出，左键双击还原主窗口，消息在 tkinter 事件循环里
  定时泵取（PeekMessage/DispatchMessage）。
- macOS / Linux：优先用可选依赖 pystray（若用户已安装）；没装则优雅降级——
  available 返回 False，主程序退回「最小化到任务栏 / 后台隐藏」模式。
"""
import ctypes
import os
import sys
import threading

IS_WINDOWS = sys.platform.startswith("win")

WM_APP = 0x8000
WM_TRAY = WM_APP + 20
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

NIM_ADD, NIM_DELETE, NIM_MODIFY = 0, 2, 1
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MF_STRING, MF_SEPARATOR, MF_GRAYED = 0x0, 0x800, 1
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x0002, 0x0100

MENU_SHOW, MENU_COLLECT, MENU_REPORT, MENU_QUIT = 1001, 1002, 1003, 1004


class TrayIcon:
    """跨平台托盘图标门面。"""

    def __init__(self, root, title="AI 热点助手", icon_path="", on_show=None,
                 on_collect=None, on_report=None, on_quit=None):
        self.root = root
        self.title = title
        self.icon_path = icon_path
        self.on_show = on_show
        self.on_collect = on_collect
        self.on_report = on_report
        self.on_quit = on_quit
        self._impl = None
        self._added = False
        if IS_WINDOWS:
            self._impl = _WindowsTray(self)
        else:
            self._impl = _PystrayTray(self)

    # ---- 统一接口 ----
    @property
    def available(self):
        return self._impl is not None and self._impl.available

    def add(self):
        if not self._impl:
            return False
        try:
            self._impl.add()
            self._added = True
            return True
        except Exception:
            return False

    def remove(self):
        if not self._impl:
            return False
        try:
            self._impl.remove()
            self._added = False
            return True
        except Exception:
            return False

    def notify(self, title, message, timeout=6000):
        """气泡提示（Windows 原生支持；其它平台静默忽略）。"""
        if self._impl and hasattr(self._impl, "notify"):
            try:
                self._impl.notify(title, message, timeout)
            except Exception:
                pass

    # ---- 回调分发 ----
    def _dispatch(self, cmd):
        if cmd == MENU_SHOW and self.on_show:
            self.on_show()
        elif cmd == MENU_COLLECT and self.on_collect:
            self.on_collect()
        elif cmd == MENU_REPORT and self.on_report:
            self.on_report()
        elif cmd == MENU_QUIT and self.on_quit:
            self.on_quit()


class _WindowsTray:
    """Windows 原生托盘实现。"""

    def __init__(self, owner):
        self.owner = owner
        self.available = False
        self._data = None
        self._hwnd = None
        self._icon = None
        self._user32 = ctypes.windll.user32
        self._shell32 = ctypes.windll.shell32
        self._kernel32 = ctypes.windll.kernel32
        self._setup()

    # ---- ctypes 结构与原型 ----
    def _setup(self):
        from ctypes import wintypes
        u = self._user32

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT),
                        ("hIcon", wintypes.HICON), ("szTip", wintypes.WCHAR * 128),
                        ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                        ("szInfo", wintypes.WCHAR * 256), ("uTimeoutOrVersion", wintypes.UINT),
                        ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                        ("guidItem", GUID), ("hBalloonIcon", wintypes.HICON)]

        class MSG(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                        ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_size_t),
                        ("time", wintypes.DWORD), ("pt", wintypes.POINT)]

        self.NOTIFYICONDATAW = NOTIFYICONDATAW
        self.MSG = MSG
        u.GetParent.restype = wintypes.HWND
        u.GetParent.argtypes = [wintypes.HWND]
        u.LoadImageW.restype = wintypes.HANDLE
        u.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                 wintypes.INT, wintypes.INT, wintypes.UINT]
        u.DestroyIcon.argtypes = [wintypes.HANDLE]
        self._shell32.Shell_NotifyIconW.restype = wintypes.BOOL
        self._shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
        u.CreatePopupMenu.restype = wintypes.HMENU
        u.CreatePopupMenu.argtypes = []
        u.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        u.TrackPopupMenu.restype = wintypes.UINT
        u.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
        u.DestroyMenu.argtypes = [wintypes.HMENU]
        u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t]
        u.PeekMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT,
                                   wintypes.UINT, wintypes.UINT]
        u.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
        u.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
        u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]

    def _hwnd_of(self, widget):
        try:
            hwnd = widget.winfo_id()
            parent = self._user32.GetParent(hwnd)
            return parent or hwnd
        except Exception:
            return None

    def add(self):
        hwnd = self._hwnd_of(self.owner.root)
        if not hwnd:
            return False
        self._hwnd = hwnd
        data = self.NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(self.NOTIFYICONDATAW)
        data.hWnd = hwnd
        data.uID = 1
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        data.uCallbackMessage = WM_TRAY
        icon = self._load_icon()
        if icon:
            data.hIcon = icon
            self._icon = icon
        data.szTip = self.owner.title[:127]
        self._data = data
        if not self._shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data)):
            return False
        self.available = True
        self._schedule_pump()
        return True

    def _load_icon(self):
        path = self.owner.icon_path
        if not path or not os.path.exists(path):
            return None
        try:
            # LR_LOADFROMFILE | LR_DEFAULTSIZE
            h = self._user32.LoadImageW(None, path, 1, 0, 0, 0x0010 | 0x0040)
            return h or None
        except Exception:
            return None

    def remove(self):
        if not self._data:
            return False
        try:
            self._shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._data))
        except Exception:
            pass
        if self._icon:
            try:
                self._user32.DestroyIcon(self._icon)
            except Exception:
                pass
            self._icon = None
        self.available = False
        return True

    def notify(self, title, message, timeout=6000):
        if not self._data:
            return
        try:
            self._data.szInfoTitle = title[:63]
            self._data.szInfo = message[:255]
            self._data.uTimeoutOrVersion = timeout
            self._data.dwInfoFlags = 0x01  # NIIF_INFO
            self._shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._data))
        except Exception:
            pass

    def _schedule_pump(self):
        try:
            self.owner.root.after(60, self._pump)
        except Exception:
            pass

    def _pump(self):
        """从 tkinter 事件循环里泵取 Win32 消息（托盘回调走这里）。"""
        try:
            msg = self.MSG()
            while self._user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                if msg.message == WM_TRAY:
                    self._on_tray_message(msg)
                else:
                    self._user32.TranslateMessage(ctypes.byref(msg))
                    self._user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            pass
        self._schedule_pump()

    def _on_tray_message(self, msg):
        wparam = msg.wParam
        if wparam == WM_LBUTTONDBLCLK:
            self.owner._dispatch(MENU_SHOW)
        elif wparam in (WM_RBUTTONUP, WM_CONTEXTMENU):
            self._show_menu()

    def _show_menu(self):
        try:
            menu = self._user32.CreatePopupMenu()
            self._user32.AppendMenuW(menu, 0, MENU_SHOW, "显示主窗口")
            self._user32.AppendMenuW(menu, 0, MENU_COLLECT, "立即采集并分析")
            self._user32.AppendMenuW(menu, 0, MENU_REPORT, "生成今日日报")
            self._user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            self._user32.AppendMenuW(menu, 0, MENU_QUIT, "退出软件")
            pt = ctypes.wintypes.POINT()
            self._user32.GetCursorPos(ctypes.byref(pt))
            self._user32.SetForegroundWindow(self._hwnd)
            cmd = self._user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD,
                                               pt.x, pt.y, 0, self._hwnd, None)
            self._user32.DestroyMenu(menu)
            if cmd:
                self.owner._dispatch(int(cmd))
        except Exception:
            pass


class _PystrayTray:
    """macOS / Linux：使用可选依赖 pystray。"""

    def __init__(self, owner):
        self.owner = owner
        self.available = False
        self._icon = None
        try:
            import pystray
            from PIL import Image  # noqa: F401  (pystray 绘制图标需要)
            self._pystray = pystray
        except Exception:
            self._pystray = None

    def add(self):
        if not self._pystray:
            return False
        try:
            image = None
            path = self.owner.icon_path
            if path and os.path.exists(path):
                try:
                    from PIL import Image
                    image = Image.open(path).convert("RGB")
                except Exception:
                    image = None
            if image is None:
                image = self._make_fallback_image()

            def on_click(icon, item):
                self.owner._dispatch(MENU_SHOW)

            def on_collect(icon, item):
                self.owner._dispatch(MENU_COLLECT)

            def on_report(icon, item):
                self.owner._dispatch(MENU_REPORT)

            def on_quit(icon, item):
                self.owner._dispatch(MENU_QUIT)

            menu = self._pystray.Menu(
                self._pystray.MenuItem("显示主窗口", on_click),
                self._pystray.MenuItem("立即采集并分析", on_collect),
                self._pystray.MenuItem("生成今日日报", on_report),
                self._pystray.Menu.SEPARATOR,
                self._pystray.MenuItem("退出软件", on_quit),
            )
            self._icon = self._pystray.Icon("aihotdesk", image, self.owner.title, menu)
            self._icon.run_detached()
            self.available = True
            return True
        except Exception:
            self.available = False
            return False

    def _make_fallback_image(self):
        try:
            from PIL import Image, ImageDraw
            img = Image.new("RGB", (64, 64), (17, 24, 39))
            d = ImageDraw.Draw(img)
            d.ellipse((10, 10, 54, 54), fill=(37, 99, 235))
            return img
        except Exception:
            return None

    def remove(self):
        try:
            if self._icon:
                self._icon.stop()
                self._icon = None
            self.available = False
            return True
        except Exception:
            return False

    def notify(self, title, message, timeout=6000):
        try:
            if self._icon:
                self._icon.notify(message, title)
        except Exception:
            pass
