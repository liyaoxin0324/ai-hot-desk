#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""系统托盘图标。

设计要点（踩坑记录）：
- **不能把 Shell_NotifyIcon 的回调消息挂在 Tk 窗口上**。Tk 自己的消息循环会先
  取走并丢弃未知消息（WM_TRAY 被当成无关消息丢掉），表现为「图标出现了但右击
  没反应、也退不出去」。正确做法是自建原生窗口类 + 独立线程跑 GetMessage 消息
  循环，回调消息进队列，再由 Tk 主线程定时取队列执行 UI 动作。
- 弹出菜单前必须 SetForegroundWindow，菜单结束后 PostMessage(WM_NULL)，
  否则菜单在部分系统上无法正确关闭。
- 「退出」必须真的结束进程（root.destroy 之外还要兜底退出主循环）。

平台支持：
- Windows：shell32 Shell_NotifyIconW（纯 ctypes，零第三方依赖）。
- macOS / Linux：可选依赖 pystray（pip install pystray pillow）；未安装时
  available=False，主程序自动降级为最小化到任务栏。
"""
import ctypes
import os
import queue
import sys
import threading

IS_WINDOWS = sys.platform.startswith("win")

WM_APP = 0x8000
WM_TRAY = WM_APP + 20
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B
WM_DESTROY = 0x0002
WM_NULL = 0x0000

NIM_ADD, NIM_DELETE, NIM_MODIFY, NIM_SETVERSION = 0, 2, 1, 4
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_SHOWTIP = 1, 2, 4, 0x80
NIIF_INFO = 0x01
NOTIFYICON_VERSION_4 = 4

MF_STRING, MF_SEPARATOR = 0x0, 0x800
TPM_RIGHTBUTTON, TPM_RETURNCMD, TPM_NONOTIFY = 0x0002, 0x0100, 0x0080

MENU_SHOW, MENU_COLLECT, MENU_REPORT, MENU_QUIT = 1001, 1002, 1003, 1004


class TrayIcon:
    """跨平台托盘图标门面（对外接口保持稳定）。"""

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
        self._queue = queue.Queue()
        if IS_WINDOWS:
            self._impl = _WindowsTray(self)
        else:
            self._impl = _PystrayTray(self)

    # ---------------- 对外接口 ----------------
    @property
    def available(self):
        return self._impl is not None and self._impl.available

    def add(self):
        if not self._impl:
            return False
        try:
            self._added = self._impl.add()
        except Exception:
            self._added = False
        return self._added

    def remove(self):
        if not self._impl:
            return False
        try:
            self._impl.remove()
        except Exception:
            pass
        self._added = False
        return True

    def notify(self, title, message, timeout=6000):
        """气泡提示（Windows 原生支持；其它平台静默忽略）。"""
        if self._impl and hasattr(self._impl, "notify"):
            try:
                self._impl.notify(title, message, timeout)
            except Exception:
                pass

    def poll(self):
        """在 Tk 主线程里取回调命令并执行（主程序定时调用）。"""
        got = False
        while True:
            try:
                cmd = self._queue.get_nowait()
            except queue.Empty:
                break
            got = True
            self._dispatch(cmd)
        return got

    # ---------------- 回调分发 ----------------
    def _dispatch(self, cmd):
        try:
            if cmd == MENU_SHOW and self.on_show:
                self.on_show()
            elif cmd == MENU_COLLECT and self.on_collect:
                self.on_collect()
            elif cmd == MENU_REPORT and self.on_report:
                self.on_report()
            elif cmd == MENU_QUIT and self.on_quit:
                self.on_quit()
        except Exception:
            pass


class _WindowsTray:
    """Windows 原生托盘：独立窗口类 + 独立线程消息循环。"""

    def __init__(self, owner):
        self.owner = owner
        self.available = False
        self._hwnd = None
        self._icon = None
        self._data = None
        self._thread = None
        self._ready = threading.Event()
        self._wndproc = None
        self._user32 = ctypes.windll.user32
        self._shell32 = ctypes.windll.shell32
        self._kernel32 = ctypes.windll.kernel32
        self._setup()

    # ---------------- ctypes 声明 ----------------
    def _setup(self):
        from ctypes import wintypes
        u, s = self._user32, self._shell32

        class WNDCLASS(ctypes.Structure):
            _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p),
                        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

        class NOTIFYICONDATAW(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT),
                        ("hIcon", wintypes.HICON), ("szTip", wintypes.WCHAR * 128),
                        ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                        ("szInfo", wintypes.WCHAR * 256), ("uTimeoutOrVersion", wintypes.UINT),
                        ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
                        ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]

        class MSG(ctypes.Structure):
            _fields_ = [("hwnd", wintypes.HWND), ("message", wintypes.UINT),
                        ("wParam", ctypes.c_size_t), ("lParam", ctypes.c_size_t),
                        ("time", wintypes.DWORD), ("pt", wintypes.POINT)]

        self.WNDCLASS, self.NOTIFYICONDATAW, self.MSG = WNDCLASS, NOTIFYICONDATAW, MSG
        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT,
                                      ctypes.c_size_t, ctypes.c_size_t)
        self.WNDPROC = WNDPROC

        k = self._kernel32
        u.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
        u.RegisterClassW.restype = wintypes.ATOM
        u.CreateWindowExW.restype = wintypes.HWND
        u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                      wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                      wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
        u.DefWindowProcW.restype = ctypes.c_longlong
        u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t]
        u.GetMessageW.restype = ctypes.c_int
        u.GetMessageW.argtypes = [ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        u.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
        u.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
        u.PostQuitMessage.argtypes = [ctypes.c_int]
        u.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_size_t]
        u.DestroyWindow.argtypes = [wintypes.HWND]
        u.LoadImageW.restype = wintypes.HANDLE
        u.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                 wintypes.INT, wintypes.INT, wintypes.UINT]
        u.DestroyIcon.argtypes = [wintypes.HANDLE]
        u.CreatePopupMenu.restype = wintypes.HMENU
        u.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
        u.TrackPopupMenu.restype = wintypes.UINT
        u.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, wintypes.HWND, ctypes.c_void_p]
        u.DestroyMenu.argtypes = [wintypes.HMENU]
        u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        u.SetForegroundWindow.argtypes = [wintypes.HWND]
        s.Shell_NotifyIconW.restype = wintypes.BOOL
        s.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
        k.GetModuleHandleW.restype = wintypes.HMODULE
        k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

    # ---------------- 窗口过程 ----------------
    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        u = self._user32
        if msg == WM_TRAY:
            # NOTIFYICON_VERSION_4：LOWORD(lParam)=鼠标事件，HIGHORD(lParam)=图标 ID
            event = lparam & 0xFFFF
            if event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                self._show_menu(hwnd)
            elif event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self.owner._queue.put(MENU_SHOW)
            return 0
        if msg == WM_DESTROY:
            u.PostQuitMessage(0)
            return 0
        return u.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _show_menu(self, hwnd):
        u = self._user32
        try:
            menu = u.CreatePopupMenu()
            u.AppendMenuW(menu, MF_STRING, MENU_SHOW, "显示主窗口")
            u.AppendMenuW(menu, MF_STRING, MENU_COLLECT, "立即采集并分析")
            u.AppendMenuW(menu, MF_STRING, MENU_REPORT, "生成今日日报")
            u.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            u.AppendMenuW(menu, MF_STRING, MENU_QUIT, "退出软件")
            pt = ctypes.wintypes.POINT()
            u.GetCursorPos(ctypes.byref(pt))
            u.SetForegroundWindow(hwnd)
            cmd = u.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_RETURNCMD | TPM_NONOTIFY,
                                   pt.x, pt.y, 0, hwnd, None)
            u.DestroyMenu(menu)
            u.PostMessageW(hwnd, WM_NULL, 0, 0)  # 让菜单能正确关闭
            if cmd:
                self.owner._queue.put(int(cmd))
        except Exception:
            pass

    # ---------------- 生命周期 ----------------
    def add(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        self._ready.wait(5)
        if not self._hwnd:
            return False
        self.available = True
        return True

    def _run(self):
        u = self._user32
        hinst = self._kernel32.GetModuleHandleW(None)
        self._wndproc = self.WNDPROC(self._wnd_proc)
        wc = self.WNDCLASS()
        wc.lpfnWndProc = ctypes.cast(self._wndproc, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = "AIHotDeskTrayWindow"
        u.RegisterClassW(ctypes.byref(wc))
        hwnd = u.CreateWindowExW(0, "AIHotDeskTrayWindow", "AIHotDeskTray", 0,
                                  0, 0, 0, 0, None, None, hinst, None)
        self._hwnd = hwnd
        self._ready.set()
        if not hwnd:
            return
        self._add_icon()
        msg = self.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u.TranslateMessage(ctypes.byref(msg))
            u.DispatchMessageW(ctypes.byref(msg))

    def _add_icon(self):
        s = self._shell32
        data = self.NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(self.NOTIFYICONDATAW)
        data.hWnd = self._hwnd
        data.uID = 1
        data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_SHOWTIP
        data.uCallbackMessage = WM_TRAY
        icon = self._load_icon()
        if icon:
            data.hIcon = icon
            self._icon = icon
        data.szTip = self.owner.title[:127]
        self._data = data
        s.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data))
        ver = self.NOTIFYICONDATAW()
        ver.cbSize = ctypes.sizeof(self.NOTIFYICONDATAW)
        ver.hWnd = self._hwnd
        ver.uID = 1
        ver.uTimeoutOrVersion = NOTIFYICON_VERSION_4
        s.Shell_NotifyIconW(NIM_SETVERSION, ctypes.byref(ver))

    def _load_icon(self):
        path = self.owner.icon_path
        if not path or not os.path.exists(path):
            return None
        try:
            # LR_LOADFROMFILE | LR_DEFAULTSIZE
            return self._user32.LoadImageW(None, path, 1, 0, 0, 0x0010 | 0x0040) or None
        except Exception:
            return None

    def remove(self):
        try:
            if self._data:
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
            self._data.dwInfoFlags = NIIF_INFO
            self._shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._data))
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
                self.owner._queue.put(MENU_SHOW)

            def on_collect(icon, item):
                self.owner._queue.put(MENU_COLLECT)

            def on_report(icon, item):
                self.owner._queue.put(MENU_REPORT)

            def on_quit(icon, item):
                self.owner._queue.put(MENU_QUIT)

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
