"""Non-activating Windows computer-control overlay.

Renders a thin iOS system-blue screen edge, a frosted dark pill banner,
and a soft blue cursor halo using Win32 UpdateLayeredWindow.
"""

import argparse
import ctypes
from ctypes import wintypes
import math
import os
import signal
import sys
import time

from PIL import Image, ImageDraw, ImageFilter, ImageFont

# Win32 constants
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOACTIVATE = 0x08000000

SW_SHOWNOACTIVATE = 4
HWND_TOPMOST = wintypes.HWND(-1)
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040

ULW_ALPHA = 0x00000002
AC_SRC_OVER = 0x00
AC_SRC_ALPHA = 0x01
DIB_RGB_COLORS = 0
BI_RGB = 0
PM_REMOVE = 0x0001
WM_DESTROY = 0x0002
WM_QUIT = 0x0012
WM_NCHITTEST = 0x0084
HTTRANSPARENT = -1

SM_CXSCREEN = 0
SM_CYSCREEN = 1

WDA_EXCLUDEFROMCAPTURE = 0x00000011
SYNCHRONIZE = 0x00100000
WAIT_TIMEOUT = 0x00000102
VK_ESCAPE = 0x1B

DEFAULT_TEXT = "Assistant is using your computer  •  Esc to cancel"

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [
        ("BlendOp", ctypes.c_ubyte),
        ("BlendFlags", ctypes.c_ubyte),
        ("SourceConstantAlpha", ctypes.c_ubyte),
        ("AlphaFormat", ctypes.c_ubyte),
    ]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", wintypes.DWORD * 3)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", wintypes.UINT),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", wintypes.DWORD),
        ("pt", POINT),
    ]


def _rgba_to_premultiplied_bgra(image: Image.Image) -> bytes:
    """Convert an RGBA PIL Image to top-down premultiplied BGRA bytes for Win32."""
    rgba = image.convert("RGBA")
    alpha = rgba.getchannel("A")
    black = Image.new("RGBA", rgba.size, (0, 0, 0, 255))
    premult = Image.alpha_composite(black, rgba)
    r, g, b, _ = premult.split()
    return Image.merge("RGBA", (b, g, r, alpha)).tobytes()


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for path in (
        "C:/Windows/Fonts/segoeuib.ttf",
        "C:/Windows/Fonts/seguisb.ttf",
        "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ):
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _edge_alpha(dist: float, thickness: int) -> int:
    """Smooth vignette falloff from the screen edge (dist=0) inward."""
    if dist >= thickness:
        return 0
    t = 1.0 - max(0.0, dist) / float(thickness)
    # Bright crisp rim right along the edge + wide soft atmospheric glow inward
    rim = 245.0 * (t ** 10.0)
    glow = 175.0 * (t ** 2.35)
    return min(255, max(0, int(round(rim + glow))))


def render_edge_images(width: int, height: int, thickness: int) -> dict[str, tuple[int, int, Image.Image]]:
    """Render 4 non-overlapping system-blue edge strips with seamless corners."""
    thickness = max(16, min(thickness, width // 3, height // 3))
    # iOS system blue, brightening to a pale rim at the very edge.
    cyan = (10, 132, 255)
    core = (186, 220, 255)

    def color_for_alpha(a: int, dist: float) -> tuple[int, int, int, int]:
        if a <= 0:
            return (0, 0, 0, 0)
        blend = max(0.0, 1.0 - dist / max(1.0, thickness * 0.14)) ** 2
        r = int(round(cyan[0] + (core[0] - cyan[0]) * blend))
        g = int(round(cyan[1] + (core[1] - cyan[1]) * blend))
        b = int(round(cyan[2] + (core[2] - cyan[2]) * blend))
        return (r, g, b, a)

    # 1D vertical strip (1 x thickness) for top edge, flipped for bottom
    top_strip = Image.new("RGBA", (1, thickness))
    for y in range(thickness):
        top_strip.putpixel((0, y), color_for_alpha(_edge_alpha(y, thickness), y))
    top_img = top_strip.resize((width, thickness), Image.Resampling.NEAREST)

    # Corner tile (thickness x thickness) blending x/y glow smoothly (no diagonal seam)
    corner = Image.new("RGBA", (thickness, thickness))
    cpx = corner.load()
    for y in range(thickness):
        ay = _edge_alpha(y, thickness) / 255.0
        for x in range(thickness):
            ax = _edge_alpha(x, thickness) / 255.0
            a = int(round((1.0 - (1.0 - ax) * (1.0 - ay)) * 255.0))
            d = min(x, y)
            cpx[x, y] = color_for_alpha(min(255, a), d)

    top_img.paste(corner, (0, 0))
    top_img.paste(corner.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (width - thickness, 0))

    bottom_img = top_img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)

    # Middle vertical strips (no overlap with top/bottom -> clean zero-seam corners)
    mid_h = max(1, height - 2 * thickness)
    left_strip = Image.new("RGBA", (thickness, 1))
    for x in range(thickness):
        left_strip.putpixel((x, 0), color_for_alpha(_edge_alpha(x, thickness), x))
    left_img = left_strip.resize((thickness, mid_h), Image.Resampling.NEAREST)
    right_img = left_img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)

    return {
        "top": (0, 0, top_img),
        "bottom": (0, height - thickness, bottom_img),
        "left": (0, thickness, left_img),
        "right": (width - thickness, thickness, right_img),
    }


def render_banner_image(text: str = DEFAULT_TEXT, scale: float = 1.0) -> Image.Image:
    """Render a crisp 2x-supersampled iOS dark-material pill banner."""
    ss = 2
    s = scale * ss
    font_size = max(14, int(round(14.5 * s)))
    font = _load_font(font_size)

    probe = Image.new("RGBA", (10, 10), (0, 0, 0, 0))
    probe_draw = ImageDraw.Draw(probe)
    bbox = probe_draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]

    pad_x = int(round(22 * s))
    pad_y = int(round(11 * s))
    glow_pad = int(round(26 * s))

    pill_w = text_w + pad_x * 2
    pill_h = text_h + pad_y * 2
    radius = pill_h // 2

    total_w = pill_w + glow_pad * 2
    total_h = pill_h + glow_pad * 2
    x0, y0 = glow_pad, glow_pad
    x1, y1 = x0 + pill_w, y0 + pill_h

    canvas = Image.new("RGBA", (total_w, total_h), (0, 0, 0, 0))

    # Soft drop shadow, kept inside the padding so the corners stay clear.
    shadow = Image.new("RGBA", (total_w, total_h), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        (x0, y0 + int(round(2 * s)), x1, y1 + int(round(3 * s))),
        radius=radius, fill=(0, 0, 0, 150),
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=int(round(8 * s))))
    canvas = Image.alpha_composite(canvas, shadow)

    # iOS dark grouped fill (#1C1C1E) with a faint top highlight.
    mask = Image.new("L", (pill_w, pill_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, pill_w - 1, pill_h - 1), radius=radius, fill=255)
    grad_strip = Image.new("RGBA", (1, pill_h))
    for y in range(pill_h):
        t = y / max(1, pill_h - 1)
        shade = int(round(40 * (1 - t) + 28 * t))
        grad_strip.putpixel((0, y), (shade, shade, int(shade + 2), 242))
    canvas.paste(grad_strip.resize((pill_w, pill_h), Image.Resampling.NEAREST), (x0, y0), mask)

    border_layer = Image.new("RGBA", (total_w, total_h), (0, 0, 0, 0))
    ImageDraw.Draw(border_layer).rounded_rectangle(
        (x0, y0, x1 - 1, y1 - 1),
        radius=radius,
        outline=(255, 255, 255, 46),
        width=max(1, int(round(s))),
    )
    canvas = Image.alpha_composite(canvas, border_layer)

    tx = x0 + pad_x - bbox[0]
    ty = y0 + pad_y - bbox[1]
    txt_layer = Image.new("RGBA", (total_w, total_h), (0, 0, 0, 0))
    td = ImageDraw.Draw(txt_layer)
    td.text((tx, ty), text, font=font, fill=(255, 255, 255, 255))
    canvas = Image.alpha_composite(canvas, txt_layer)

    return canvas.resize((max(1, total_w // ss), max(1, total_h // ss)), Image.Resampling.LANCZOS)


def render_cursor_halo(scale: float = 1.0) -> Image.Image:
    """Render a soft system-blue radial halo centered on the cursor."""
    size = max(84, int(round(132 * scale)))
    if size % 2:
        size += 1
    center = size / 2.0

    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    px = img.load()
    max_r = size * 0.47
    for y in range(size):
        dy = y + 0.5 - center
        for x in range(size):
            dx = x + 0.5 - center
            r = math.hypot(dx, dy)
            if r >= max_r:
                continue
            t = 1.0 - r / max_r
            alpha = 180.0 * (t ** 2.0)
            core_t = max(0.0, 1.0 - r / (size * 0.17))
            red = int(round(10 + 170 * (core_t ** 2)))
            green = int(round(132 + 80 * (core_t ** 2)))
            blue = 255
            px[x, y] = (red, green, blue, min(255, int(round(alpha))))

    ring_layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    ring_r = int(round(18 * scale))
    c = size // 2
    ImageDraw.Draw(ring_layer).ellipse(
        (c - ring_r, c - ring_r, c + ring_r, c + ring_r),
        outline=(10, 132, 255, 200),
        width=max(2, int(round(2 * scale))),
    )
    ring_layer = ring_layer.filter(ImageFilter.GaussianBlur(radius=max(1, scale * 1.2)))
    return Image.alpha_composite(img, ring_layer)


class _LayeredWindow:
    """Thin wrapper over a Win32 click-through, non-activating layered popup."""

    def __init__(self, user32, gdi32, kernel32, class_name, hinstance, x, y, image: Image.Image):
        self.user32 = user32
        self.gdi32 = gdi32
        self.kernel32 = kernel32
        self.width, self.height = image.size
        self.x, self.y = x, y

        ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        self.hwnd = user32.CreateWindowExW(
            ex_style, class_name, "", WS_POPUP, x, y, self.width, self.height,
            None, None, hinstance, None,
        )
        if not self.hwnd:
            raise OSError("Failed to create overlay window.")

        # Hide the overlay from screen captures while keeping it visible on monitor.
        try:
            user32.SetWindowDisplayAffinity(self.hwnd, WDA_EXCLUDEFROMCAPTURE)
        except Exception:
            pass

        self._hdc_screen = user32.GetDC(None)
        self._hdc_mem = gdi32.CreateCompatibleDC(self._hdc_screen)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.width
        bmi.bmiHeader.biHeight = -self.height  # top-down DIB
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = BI_RGB

        bits = ctypes.c_void_p()
        self._hbitmap = gdi32.CreateDIBSection(
            self._hdc_mem, ctypes.byref(bmi), DIB_RGB_COLORS, ctypes.byref(bits), None, 0
        )
        if not self._hbitmap or not bits:
            raise OSError("Failed to create DIB section for overlay.")

        self._old_obj = gdi32.SelectObject(self._hdc_mem, self._hbitmap)
        raw = _rgba_to_premultiplied_bgra(image)
        ctypes.memmove(bits, raw, len(raw))

        self.present(255)
        user32.ShowWindow(self.hwnd, SW_SHOWNOACTIVATE)

    def present(self, alpha: int = 255):
        pt_dst = POINT(self.x, self.y)
        sz = SIZE(self.width, self.height)
        pt_src = POINT(0, 0)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, max(0, min(255, alpha)), AC_SRC_ALPHA)
        self.user32.UpdateLayeredWindow(
            self.hwnd, self._hdc_screen, ctypes.byref(pt_dst), ctypes.byref(sz),
            self._hdc_mem, ctypes.byref(pt_src), 0, ctypes.byref(blend), ULW_ALPHA,
        )

    def move(self, x: int, y: int):
        if x == self.x and y == self.y:
            return
        self.x, self.y = x, y
        self.user32.SetWindowPos(
            self.hwnd, HWND_TOPMOST, x, y, 0, 0,
            SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )

    def set_alpha(self, alpha: int):
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, max(0, min(255, alpha)), AC_SRC_ALPHA)
        self.user32.UpdateLayeredWindow(
            self.hwnd, None, None, None, None, None, 0, ctypes.byref(blend), ULW_ALPHA,
        )

    def destroy(self):
        if self.hwnd:
            self.user32.DestroyWindow(self.hwnd)
            self.hwnd = None
        if self._hdc_mem and self._old_obj:
            self.gdi32.SelectObject(self._hdc_mem, self._old_obj)
            self._old_obj = None
        if self._hbitmap:
            self.gdi32.DeleteObject(self._hbitmap)
            self._hbitmap = None
        if self._hdc_mem:
            self.gdi32.DeleteDC(self._hdc_mem)
            self._hdc_mem = None
        if self._hdc_screen:
            self.user32.ReleaseDC(None, self._hdc_screen)
            self._hdc_screen = None


def _setup_win32():
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        try:
            user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass

    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wintypes.ATOM
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.UpdateLayeredWindow.argtypes = [
        wintypes.HWND, wintypes.HDC, ctypes.POINTER(POINT), ctypes.POINTER(SIZE),
        wintypes.HDC, ctypes.POINTER(POINT), wintypes.COLORREF,
        ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
    ]
    user32.UpdateLayeredWindow.restype = wintypes.BOOL
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
    user32.GetCursorPos.restype = wintypes.BOOL
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.PeekMessageW.argtypes = [
        ctypes.POINTER(MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT,
    ]
    user32.PeekMessageW.restype = wintypes.BOOL
    user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    try:
        user32.GetDpiForSystem.argtypes = []
        user32.GetDpiForSystem.restype = wintypes.UINT
    except AttributeError:
        pass

    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.DeleteDC.restype = wintypes.BOOL
    gdi32.CreateDIBSection.argtypes = [
        wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
        ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
    ]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    gdi32.SelectObject.restype = wintypes.HGDIOBJ
    gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    gdi32.DeleteObject.restype = wintypes.BOOL

    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    return user32, gdi32, kernel32


def run_overlay(
    parent_pid: int | None = None,
    text: str = DEFAULT_TEXT,
    demo_seconds: float | None = None,
    frame_only: bool = False,
):
    if os.name != "nt":
        return

    user32, gdi32, kernel32 = _setup_win32()
    parent = kernel32.OpenProcess(SYNCHRONIZE, False, parent_pid) if parent_pid else None
    running = True

    def _stop(_signum=None, _frame=None):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)

    @WNDPROC
    def wndproc(hwnd, msg, wparam, lparam):
        if msg == WM_NCHITTEST:
            return HTTRANSPARENT
        if msg == WM_DESTROY:
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    hinstance = kernel32.GetModuleHandleW(None)
    class_name = f"WhisperAssistantOverlay_{os.getpid()}"
    wc = WNDCLASSW()
    wc.lpfnWndProc = wndproc
    wc.hInstance = hinstance
    wc.lpszClassName = class_name
    user32.RegisterClassW(ctypes.byref(wc))

    screen_w = user32.GetSystemMetrics(SM_CXSCREEN)
    screen_h = user32.GetSystemMetrics(SM_CYSCREEN)
    try:
        dpi = user32.GetDpiForSystem() or 96
    except AttributeError:
        dpi = 96
    scale = max(1.0, dpi / 96.0)

    windows: list[_LayeredWindow] = []
    edges: list[_LayeredWindow] = []
    try:
        thickness = max(78, int(round(min(screen_w, screen_h) * 0.11)))
        for _name, (x, y, img) in render_edge_images(screen_w, screen_h, thickness).items():
            win = _LayeredWindow(user32, gdi32, kernel32, class_name, hinstance, x, y, img)
            windows.append(win)
            edges.append(win)

        banner = None
        halo = None
        offset_x = offset_y = 0
        pos = POINT()
        if not frame_only:
            banner_img = render_banner_image(text=text, scale=scale)
            bx = max(0, (screen_w - banner_img.width) // 2)
            by = max(0, int(round(4 * scale)))
            banner = _LayeredWindow(user32, gdi32, kernel32, class_name, hinstance, bx, by, banner_img)
            windows.append(banner)

            halo_img = render_cursor_halo(scale=scale)
            user32.GetCursorPos(ctypes.byref(pos))
            offset_x = int(round(4 * scale)) - halo_img.width // 2
            offset_y = int(round(7 * scale)) - halo_img.height // 2
            halo = _LayeredWindow(
                user32, gdi32, kernel32, class_name, hinstance,
                pos.x + offset_x, pos.y + offset_y, halo_img,
            )
            windows.append(halo)

        msg = MSG()
        start_time = time.monotonic()
        last_pulse = 0.0
        while running:
            while user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                if msg.message == WM_QUIT:
                    running = False
                    break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))

            if parent and kernel32.WaitForSingleObject(parent, 0) != WAIT_TIMEOUT:
                break
            now = time.monotonic()
            if demo_seconds is not None:
                if now - start_time >= demo_seconds:
                    break
                if user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000:
                    break

            if halo is not None and user32.GetCursorPos(ctypes.byref(pos)):
                halo.move(pos.x + offset_x, pos.y + offset_y)

            # Gentle DWM breathing pulse on the edge glow (~15 Hz, negligible CPU)
            if now - last_pulse >= 0.065:
                last_pulse = now
                pulse = 225 + int(round(30 * math.sin((now - start_time) * 2.2)))
                for edge in edges:
                    edge.set_alpha(pulse)

            time.sleep(0.016)
    finally:
        for win in windows:
            win.destroy()
        if parent:
            kernel32.CloseHandle(parent)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Computer-control glowing screen overlay")
    parser.add_argument("parent_pid", nargs="?", type=int, help="Parent process ID to watch")
    parser.add_argument("--text", default=DEFAULT_TEXT, help="Banner text")
    parser.add_argument("--demo", type=float, default=None, help="Preview overlay for N seconds (Esc closes)")
    parser.add_argument("--frame-only", action="store_true", help="Show only the glowing cyan screen border")
    args = parser.parse_args(argv)
    run_overlay(parent_pid=args.parent_pid, text=args.text, demo_seconds=args.demo, frame_only=args.frame_only)


if __name__ == "__main__":
    main()
