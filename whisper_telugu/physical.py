"""Windows mouse and keyboard input for the assistant's Chrome window."""

import ctypes
from ctypes import wintypes
import os
import threading
import time

_ABORT_LOCK = threading.Lock()
_ABORT_REQUESTED = False
_IGNORE_UNTIL = 0.0


def reset_abort():
    global _ABORT_REQUESTED
    with _ABORT_LOCK:
        _ABORT_REQUESTED = False


def ignore_escape_for(seconds=0.25):
    global _IGNORE_UNTIL
    with _ABORT_LOCK:
        _IGNORE_UNTIL = max(_IGNORE_UNTIL, time.monotonic() + seconds)


def _escape_is_down() -> bool:
    if os.name != "nt":
        return False
    return bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)


def check_abort():
    global _ABORT_REQUESTED
    with _ABORT_LOCK:
        ignoring = time.monotonic() < _IGNORE_UNTIL
        latched = _ABORT_REQUESTED
    if not ignoring and (latched or _escape_is_down()):
        with _ABORT_LOCK:
            _ABORT_REQUESTED = False
        raise KeyboardInterrupt("Escape pressed")


class EscapeWatcher:
    """Polls Escape in the background so quick taps are never missed."""

    def __init__(self, interval=0.025):
        self.interval = interval
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        if os.name != "nt" or self._thread is not None:
            return
        reset_abort()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        global _ABORT_REQUESTED
        # Wait briefly if Escape is already held from a previous cancel.
        while not self._stop.is_set() and _escape_is_down():
            time.sleep(self.interval)
        while not self._stop.is_set():
            with _ABORT_LOCK:
                ignoring = time.monotonic() < _IGNORE_UNTIL
            if not ignoring and _escape_is_down():
                with _ABORT_LOCK:
                    _ABORT_REQUESTED = True
            time.sleep(self.interval)

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=0.5)
            self._thread = None


def wait_for_finish_or_esc(prompt="Press Esc anywhere or Enter in this window when finished with Chrome: "):
    """Wait until the user presses Esc anywhere (even inside Chrome) or Enter in the console."""
    print(prompt, flush=True)
    if os.name != "nt":
        try:
            input()
        except EOFError:
            pass
        return False
    import msvcrt
    # Flush stale Enter/keystrokes
    while msvcrt.kbhit():
        msvcrt.getwch()
    while _escape_is_down():
        time.sleep(0.03)
    while True:
        with _ABORT_LOCK:
            latched = _ABORT_REQUESTED
            ignoring = time.monotonic() < _IGNORE_UNTIL
        if not ignoring and (latched or _escape_is_down()):
            reset_abort()
            print("Cancelled with Escape.", flush=True)
            return True
        if msvcrt.kbhit():
            ch = msvcrt.getwch()
            if ch in ("\r", "\n"):
                return False
            if ch == "\x1b":
                reset_abort()
                print("Cancelled with Escape.", flush=True)
                return True
        time.sleep(0.04)


def smooth_move_points(start, end, steps=18):
    """Return eased integer cursor coordinates from start to end."""
    x0, y0 = start
    x1, y1 = end
    if steps <= 1:
        return [(round(x1), round(y1))]
    points = []
    for i in range(1, steps + 1):
        t = i / steps
        eased = t * t * (3.0 - 2.0 * t)
        points.append((round(x0 + (x1 - x0) * eased), round(y0 + (y1 - y0) * eased)))
    return points


def smooth_move(target_x, target_y, duration=0.22, steps=18):
    """Glide the Windows cursor smoothly to (target_x, target_y), abortable with Escape."""
    if os.name != "nt":
        return
    user32 = ctypes.windll.user32
    pos = wintypes.POINT()
    if not user32.GetCursorPos(ctypes.byref(pos)):
        user32.SetCursorPos(int(round(target_x)), int(round(target_y)))
        return
    distance = ((target_x - pos.x) ** 2 + (target_y - pos.y) ** 2) ** 0.5
    if distance < 4:
        return
    path = smooth_move_points((pos.x, pos.y), (target_x, target_y), steps=steps)
    delay = duration / len(path) if duration > 0 else 0
    for x, y in path:
        check_abort()
        user32.SetCursorPos(x, y)
        if delay:
            time.sleep(delay)


def literal_keys(text):
    """Escape pywinauto's key notation so supplied text remains literal."""
    if any(ord(c) < 32 or ord(c) > 0xffff for c in text):
        raise ValueError("Control characters and non-BMP characters require manual typing.")
    return "".join("{" + c + "}" if c in "+^%~(){}" else c for c in text)


class ChromeInput:
    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("Physical Chrome control requires Windows.")
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        try:
            self.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            pass
        self.user32.GetForegroundWindow.restype = wintypes.HWND
        self.user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]

    def foreground(self, page):
        deadline = time.monotonic() + 20
        announced = False
        while time.monotonic() < deadline:
            check_abort()
            hwnd = self.user32.GetForegroundWindow()
            name = ctypes.create_unicode_buffer(256)
            self.user32.GetClassNameW(hwnd, name, len(name))
            title = ctypes.create_unicode_buffer(1024)
            self.user32.GetWindowTextW(hwnd, title, len(title))
            page_title = page.title()
            if name.value == "Chrome_WidgetWin_1" and (not page_title or title.value.startswith(page_title)):
                return hwnd
            if not announced:
                print("Click the assistant's Chrome window to continue. Waiting up to 20 seconds.", flush=True)
                announced = True
            time.sleep(0.25)
        raise RuntimeError("Chrome did not receive focus. No keyboard or mouse input was sent.")

    def keys(self, page, keys):
        from pywinauto.keyboard import send_keys
        check_abort()
        self.foreground(page)
        send_keys(keys, with_spaces=True, pause=0.01)

    def type_text(self, page, text):
        literal_keys(text)
        for start in range(0, len(text), 16):
            self.keys(page, literal_keys(text[start:start + 16]))

    def navigate(self, page, url):
        self.keys(page, "^l")
        self.type_text(page, url)
        with page.expect_navigation(wait_until="domcontentloaded", timeout=60000):
            self.keys(page, "{ENTER}")

    def point(self, page, x, y):
        hwnd = self.foreground(page)
        rect = wintypes.RECT()
        origin = wintypes.POINT(0, 0)
        if not self.user32.GetClientRect(hwnd, ctypes.byref(rect)) or not self.user32.ClientToScreen(hwnd, ctypes.byref(origin)):
            raise RuntimeError("Could not locate the Chrome window.")
        viewport = page.evaluate("({width: innerWidth, height: innerHeight, ratio: devicePixelRatio})")
        scale = (rect.right - rect.left) / viewport["width"]
        if abs(scale - viewport["ratio"]) > 0.05:
            raise ValueError("Chrome's layout changed. Close the side panel or handle this control manually.")
        if not 0 <= x < viewport["width"] or not 0 <= y < viewport["height"]:
            raise ValueError("The target is outside the visible Chrome viewport.")
        return (round(origin.x + x * scale),
                round(origin.y + rect.bottom - viewport["height"] * scale + y * scale))

    def click(self, page, locator):
        from pywinauto import mouse
        check_abort()
        locator.click(trial=True, timeout=10000)
        box = locator.bounding_box(timeout=10000)
        if not box:
            raise ValueError("The control is not visible.")
        point = self.point(page, box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        smooth_move(point[0], point[1])
        mouse.click(coords=point)

    def scroll(self, page, direction):
        from pywinauto import mouse
        check_abort()
        size = page.evaluate("({width: innerWidth, height: innerHeight})")
        point = self.point(page, size["width"] / 2, size["height"] / 2)
        mouse.scroll(coords=point, wheel_dist= -5 if direction == "down" else 5)
