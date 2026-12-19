"""Control the user's real installed Google Chrome using Windows UI Automation and visible mouse movement.

No separate blank profile, no cookie copying, and no remote-debugging flags are used.
The user's existing Chrome profile (including logins like Gmail) is opened normally.
"""

import ctypes
from ctypes import wintypes
import io
import json
import os
import re
import subprocess
import time
from urllib.parse import quote_plus, urlsplit
import urllib.request
import warnings

from .browser import payment_item, public_url, redact, sensitive_item
from .control_indicator import ControlIndicator
from .physical import check_abort, ignore_escape_for, literal_keys, smooth_move

CHROME_PATHS = (
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Google", "Chrome", "Application", "chrome.exe"),
    os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"), "Google", "Chrome", "Application", "chrome.exe"),
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "Application", "chrome.exe"),
)

CONTROL_TYPES = {
    "Button",
    "Hyperlink",
    "Edit",
    "ComboBox",
    "CheckBox",
    "RadioButton",
    "TabItem",
    "MenuItem",
    "ListItem",
}

TAG_MAP = {
    "Hyperlink": "a",
    "Button": "button",
    "Edit": "input",
    "ComboBox": "select",
    "CheckBox": "input",
    "RadioButton": "input",
    "TabItem": "tab",
    "MenuItem": "button",
    "ListItem": "li",
}


def find_chrome_executable() -> str:
    for path in CHROME_PATHS:
        if path and os.path.isfile(path):
            return path
    raise RuntimeError("Google Chrome was not found on this computer.")


def _pid_executable_name(pid: int) -> str:
    if not pid or os.name != "nt":
        return ""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value).lower()
        return ""
    finally:
        kernel32.CloseHandle(handle)


def _hwnd_is_chrome(hwnd) -> bool:
    if not hwnd or os.name != "nt":
        return False
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return _pid_executable_name(pid.value) == "chrome.exe"


def _import_pywinauto_desktop():
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Revert to STA COM threading mode", category=UserWarning)
        from pywinauto import Desktop as WinDesktop
    return WinDesktop


def normalize_bar_url(value: str) -> str:
    value = (value or "").strip()
    if not value:
        return ""
    if "://" in value:
        return value
    if "." in value.split("/")[0] and " " not in value:
        return "https://" + value
    return ""


_YT_NAV_NAMES = {
    "home", "shorts", "subscriptions", "you", "history", "search", "filters",
    "sign in", "skip navigation", "youtube home", "playlists", "downloads",
    "music", "library", "watch later", "liked videos", "trending", "live",
    "news", "sports", "gaming", "settings", "report history", "help",
    "send feedback", "about", "press", "copyright", "contact us", "creators",
    "advertise", "developers", "terms", "privacy", "policy", "sponsored",
    "ad", "visit site", "shop now", "learn more", "watch now", "all",
    "videos", "unwatched", "watched", "recently uploaded", "courses",
}
_YT_STOP_WORDS = {"the", "a", "an", "on", "in", "of", "for", "to", "and", "or", "youtube", "play", "search", "video", "song"}


def score_youtube_candidate(title: str, query: str, top: int, left: int, width: int, height: int = 24) -> float:
    """Score a visible Chrome UIA element as a matching YouTube video result. Returns <0 if disqualified."""
    clean = " ".join((title or "").split()).strip()
    low = clean.lower()
    if len(clean) < 4 or low in _YT_NAV_NAMES:
        return -1.0
    if top < 145 or left < 120 or width < 140 or height < 14 or height > 180:
        return -1.0
    if low.startswith("@") or re.fullmatch(r"[\d:.\s]+", clean):
        return -1.0
    if any(marker in low for marker in ("sponsored", "visit site", "shop now", "ad ·", "ad •")):
        return -1.0
    # Skip channel-only or tiny metadata strings
    if re.fullmatch(r"[\d,.kmb]+\s+views?.*", low) or re.fullmatch(r"\d+\s+(?:second|minute|hour|day|week|month|year)s?\s+ago", low):
        return -1.0

    q_norm = " ".join(re.findall(r"[\w\u0c00-\u0c7f]+", (query or "").lower()))
    t_norm = " ".join(re.findall(r"[\w\u0c00-\u0c7f]+", low))
    q_tokens = [tok for tok in q_norm.split() if tok not in _YT_STOP_WORDS] or q_norm.split()
    t_tokens = set(t_norm.split())

    score = 0.0
    if q_norm and q_norm in t_norm:
        score += 10.0
    if q_tokens:
        matched = sum(1 for tok in q_tokens if tok in t_tokens or any(tok in w for w in t_tokens))
        score += 8.0 * (matched / len(q_tokens))
    else:
        score += 1.0

    if any(k in low for k in ("official", "lyrical", "full video", "full song", "audio", "music video")):
        score += 0.8
    if "short" not in q_norm and ("#shorts" in low or " shorts " in f" {low} "):
        score -= 3.0
    # Prefer results higher up on the page when relevance ties
    score += max(0.0, 2.0 - max(0, top - 160) / 300.0)
    return score


def parse_youtube_watch_candidates(html: str) -> list[tuple[str, str]]:
    """Extract (video_id, title) pairs from public YouTube search results HTML."""
    results = []
    seen = set()
    # Match videoRenderer blocks with videoId followed closely by title runs text
    pattern = re.compile(
        r'"videoRenderer"\s*:\s*\{\s*"videoId"\s*:\s*"([A-Za-z0-9_-]{11})".{0,1500}?"title"\s*:\s*\{\s*"runs"\s*:\s*\[\s*\{\s*"text"\s*:\s*"((?:\\.|[^"\\])+)"',
        re.S,
    )
    for match in pattern.finditer(html or ""):
        vid = match.group(1)
        if vid in seen:
            continue
        seen.add(vid)
        raw_title = match.group(2)
        try:
            title = json.loads(f'"{raw_title}"')
        except ValueError:
            title = raw_title
        results.append((vid, title))
        if len(results) >= 12:
            break
    return results


def fetch_best_youtube_watch_url(query: str) -> tuple[str, str]:
    """Return (watch_url, title) for the best matching public YouTube video result."""
    search_url = "https://www.youtube.com/results?search_query=" + quote_plus(query)
    req = urllib.request.Request(
        search_url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0.0.0 Safari/537.36"},
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            html = resp.read(2_500_000).decode("utf-8", errors="ignore")
    except Exception:
        return ("", "")
    candidates = parse_youtube_watch_candidates(html)
    if not candidates:
        return ("", "")
    best = ("", "")
    best_score = -1.0
    for index, (vid, title) in enumerate(candidates):
        sc = score_youtube_candidate(title, query, top=200 + index * 120, left=300, width=400, height=30)
        if sc > best_score:
            best_score = sc
            best = (f"https://www.youtube.com/watch?v={vid}", title)
    return best


class NativeChrome:
    """Operates the user's real Chrome window with smooth visible mouse glides and clicks."""

    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("Native Chrome mouse control requires Windows.")
        self.indicator = ControlIndicator()
        self.backend = None
        self.window = None
        self.blocked_railway = False
        self.controls = {}
        self.tabs = {}

    def _find_chrome_window(self):
        for win in self.backend.windows():
            try:
                if win.element_info.class_name != "Chrome_WidgetWin_1":
                    continue
                if not win.is_visible():
                    continue
                if not _hwnd_is_chrome(win.handle):
                    continue
                title = win.window_text().strip()
                if title:
                    return win
            except Exception:
                continue
        return None

    def _ensure_foreground(self):
        check_abort()
        if not self.window:
            raise RuntimeError("Chrome window is not attached.")
        try:
            if self.window.is_minimized():
                self.window.restore()
            self.window.set_focus()
        except Exception:
            pass
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline:
            check_abort()
            try:
                hwnd = ctypes.windll.user32.GetForegroundWindow()
                name = ctypes.create_unicode_buffer(256)
                ctypes.windll.user32.GetClassNameW(hwnd, name, len(name))
                if name.value == "Chrome_WidgetWin_1" and _hwnd_is_chrome(hwnd):
                    return hwnd
            except Exception:
                pass
            time.sleep(0.1)
        raise RuntimeError("Chrome did not receive focus. No mouse or keyboard input was sent.")

    def _walk_elements(self, root=None, max_depth=8, max_nodes=350, max_seconds=1.2):
        """Bounded breadth-first UIA traversal so large pages never hang."""
        root = root or self.window
        if not root:
            return
        deadline = time.monotonic() + max_seconds
        queue = [(root, 0)]
        visited = 0
        while queue and visited < max_nodes and time.monotonic() < deadline:
            check_abort()
            node, depth = queue.pop(0)
            if depth >= max_depth:
                continue
            try:
                children = node.children()
            except Exception:
                continue
            for child in children:
                visited += 1
                yield child
                if visited >= max_nodes or time.monotonic() >= deadline:
                    return
                queue.append((child, depth + 1))

    def _find_document(self):
        if not self.window:
            return self.window
        for ctrl in self._walk_elements(self.window, max_depth=6, max_nodes=140, max_seconds=0.6):
            try:
                if ctrl.element_info.control_type == "Document":
                    rect = ctrl.rectangle()
                    if rect.width() > 300 and rect.height() > 200:
                        return ctrl
            except Exception:
                continue
        return self.window

    def click_youtube_result(
        self, query: str, timeout: float = 6.0, planner=None, allow_vision: bool = False
    ) -> str:
        """Click and play the best matching YouTube video via Vision -> Deep UIA -> direct watch URL."""
        from pywinauto import mouse
        self._ensure_foreground()

        # Layer 1: Fast Gemini visual grounding when screenshot consent is enabled
        if allow_vision and planner is not None and getattr(planner, "gemini", ""):
            time.sleep(1.5)
            check_abort()
            image = self.screenshot()
            if image:
                hit = planner.locate_on_screen(
                    image,
                    f"The YouTube video thumbnail or title matching '{query}' (prefer full official video/song, not ads or shorts)",
                )
                check_abort()
                if hit.get("found"):
                    rect = self.window.rectangle()
                    w = rect.right - rect.left
                    h = rect.bottom - rect.top
                    x = round(rect.left + (hit["x"] / 1000.0) * w)
                    y = round(rect.top + (hit["y"] / 1000.0) * h)
                    # Never click Chrome's tab strip or window controls
                    if rect.left + 80 <= x <= rect.right - 20 and rect.top + 125 <= y <= rect.bottom - 20:
                        smooth_move(x, y, duration=0.35, steps=24)
                        check_abort()
                        mouse.click(coords=(x, y))
                        return hit.get("title") or query

        # Layer 2: Deep Chrome UIA scan inside Document (YouTube #video-title sits ~14-16 levels deep)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            check_abort()
            doc = self._find_document()
            best_score = -1.0
            best_ctrl = None
            best_title = ""
            for ctrl in self._walk_elements(doc, max_depth=22, max_nodes=850, max_seconds=1.8):
                try:
                    info = ctrl.element_info
                    kind = info.control_type
                    if kind not in ("Hyperlink", "Text", "Button"):
                        continue
                    name = (info.name or "").strip()
                    if len(name) < 4:
                        continue
                    rect = ctrl.rectangle()
                    if rect.width() < 120 or rect.height() < 14 or rect.height() > 180:
                        continue
                    if rect.top < 145 or rect.left < 120:
                        continue
                    sc = score_youtube_candidate(name, query, rect.top, rect.left, rect.width(), rect.height())
                    if kind == "Hyperlink":
                        sc += 1.5
                    elif kind == "Button":
                        sc -= 1.0
                    if sc > best_score:
                        best_score = sc
                        best_ctrl = ctrl
                        best_title = name
                except Exception:
                    continue
            if best_ctrl is not None and best_score >= 2.0:
                try:
                    rect = best_ctrl.rectangle()
                    self._click_rect_center(rect, duration=0.35)
                    return best_title
                except Exception:
                    pass
            time.sleep(0.45)

        # Layer 3: Direct YouTube watch URL fallback (guaranteed playback even if UIA hides DOM)
        check_abort()
        watch_url, title = fetch_best_youtube_watch_url(query)
        if watch_url and public_url(watch_url):
            self._focus_and_type_address_bar(watch_url, press_enter=True)
            return title or query
        return ""

    def _find_address_bar(self):
        if not self.window:
            return None
        try:
            for ctrl in self._walk_elements(max_depth=8, max_nodes=180, max_seconds=0.6):
                try:
                    info = ctrl.element_info
                    if info.control_type != "Edit":
                        continue
                    name = (info.name or "").lower()
                    if "address" in name or "search bar" in name:
                        rect = ctrl.rectangle()
                        if rect.width() > 80 and rect.height() > 14:
                            return ctrl
                except Exception:
                    continue
        except Exception:
            pass
        return None

    def _current_url(self, bar=None) -> str:
        bar = bar or self._find_address_bar()
        if not bar:
            return ""
        try:
            val = bar.get_value()
        except Exception:
            try:
                val = bar.iface_value.CurrentValue
            except Exception:
                return ""
        return normalize_bar_url(val)

    def _click_rect_center(self, rect, duration=0.28):
        from pywinauto import mouse
        check_abort()
        x = round((rect.left + rect.right) / 2)
        y = round((rect.top + rect.bottom) / 2)
        smooth_move(x, y, duration=duration, steps=22)
        check_abort()
        mouse.click(coords=(x, y))

    def _type_literal(self, text: str, pause: float = 0.02):
        from pywinauto.keyboard import send_keys
        literal_keys(text)
        for start in range(0, len(text), 12):
            check_abort()
            send_keys(literal_keys(text[start:start + 12]), with_spaces=True, pause=pause)

    def _focus_and_type_address_bar(self, text: str, press_enter: bool = True):
        from pywinauto.keyboard import send_keys
        self._ensure_foreground()
        bar = self._find_address_bar()
        if bar is not None:
            self._click_rect_center(bar.rectangle(), duration=0.28)
        else:
            rect = self.window.rectangle()
            smooth_move(round(rect.left + rect.width() * 0.38), round(rect.top + 58), duration=0.28, steps=22)
            send_keys("^l")
        time.sleep(0.08)
        check_abort()
        send_keys("^a")
        time.sleep(0.04)
        self._type_literal(text, pause=0.02)
        if press_enter:
            time.sleep(0.06)
            check_abort()
            send_keys("{ENTER}")

    def start(self, launch_url: str | None = None):
        WinDesktop = _import_pywinauto_desktop()
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except Exception:
            pass
        self.indicator.start()
        self.backend = WinDesktop(backend="uia")
        self.window = self._find_chrome_window()
        if self.window is None:
            exe = find_chrome_executable()
            args = [exe]
            if launch_url:
                args.append(launch_url)
            subprocess.Popen(args)
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                check_abort()
                self.window = self._find_chrome_window()
                if self.window is not None:
                    break
                time.sleep(0.3)
        if self.window is None:
            raise RuntimeError("Could not find the Google Chrome window after launching it.")
        try:
            if self.window.is_minimized():
                self.window.restore()
            self.window.maximize()
        except Exception:
            pass
        self._ensure_foreground()
        time.sleep(0.35)

    def is_alive(self) -> bool:
        if not self.window:
            return False
        try:
            return bool(self.window.is_visible()) and _hwnd_is_chrome(self.window.handle)
        except Exception:
            return False

    def visual_click(self, x_norm: int, y_norm: int):
        """Smoothly glide the real mouse to normalized (0..1000) coords inside Chrome and click."""
        from pywinauto import mouse
        self._ensure_foreground()
        rect = self.window.rectangle()
        w = rect.right - rect.left
        h = rect.bottom - rect.top
        x = round(rect.left + (max(0, min(1000, int(x_norm))) / 1000.0) * w)
        y = round(rect.top + (max(0, min(1000, int(y_norm))) / 1000.0) * h)
        if not (rect.left + 10 <= x <= rect.right - 10 and rect.top + 80 <= y <= rect.bottom - 10):
            raise ValueError("Target is outside Chrome's safe content area.")
        smooth_move(x, y, duration=0.3, steps=22)
        check_abort()
        mouse.click(coords=(x, y))

    def visual_fill(self, x_norm: int, y_norm: int, text: str):
        """Click normalized (0..1000) coords inside Chrome, clear existing text, and type."""
        from pywinauto.keyboard import send_keys
        self.visual_click(x_norm, y_norm)
        time.sleep(0.08)
        send_keys("^a")
        self._type_literal(text, pause=0.02)

    def focus_video_area(self):
        """Ensure keyboard focus is on the main page/player rather than the search box."""
        self._ensure_foreground()
        rect = self.window.rectangle()
        x = round(rect.left + (rect.right - rect.left) * 0.42)
        y = round(rect.top + (rect.bottom - rect.top) * 0.45)
        smooth_move(x, y, duration=0.18, steps=12)
        from pywinauto import mouse
        mouse.click(coords=(x, y))

    def send_media_key(self, key: str, focus_player: bool = False):
        """Send a safe browser/media control key while keeping Chrome focused."""
        from pywinauto.keyboard import send_keys
        key_map = {
            "f": "f",
            "k": "k",
            "m": "m",
            "j": "j",
            "l": "l",
            "Space": " ",
            "F11": "{F11}",
            "F5": "{F5}",
            "Escape": "{ESC}",
            "Next": "+n",
            "Prev": "+p",
            "ArrowUp": "{UP}",
            "ArrowDown": "{DOWN}",
            "ArrowLeft": "{LEFT}",
            "ArrowRight": "{RIGHT}",
        }
        if key not in key_map:
            raise ValueError(f"Unsupported media key: {key}")
        self._ensure_foreground()
        if focus_player:
            # Press Escape first only when exiting fullscreen; otherwise click player center?
            # Actually clicking the player pauses/plays on YouTube, so only use direct keys!
            pass
        if key == "Escape":
            ignore_escape_for(0.45)
        send_keys(key_map[key])

    def snapshot(self):
        check_abort()
        self.controls = {}
        self.tabs = {}
        if not self.window:
            raise RuntimeError("Chrome window is not attached.")
        try:
            title = self.window.window_text().strip()
        except Exception:
            title = ""

        items = []
        tabs = []
        text_chunks = []
        url = ""
        bar_found = None
        for ctrl in self._walk_elements(max_depth=10, max_nodes=320, max_seconds=1.2):
            if len(items) >= 90:
                break
            check_abort()
            try:
                info = ctrl.element_info
                kind = info.control_type
                name = (info.name or "").strip()
                if kind == "Edit" and not bar_found and ("address" in name.lower() or "search bar" in name.lower()):
                    bar_found = ctrl
                    url = self._current_url(bar=bar_found)
                if kind == "Text":
                    if name and len(text_chunks) < 100:
                        text_chunks.append(redact(name[:200]))
                    continue
                if kind not in CONTROL_TYPES or not ctrl.is_visible() or not ctrl.is_enabled():
                    continue
                rect = ctrl.rectangle()
                if rect.width() < 4 or rect.height() < 4:
                    continue
                if kind == "TabItem" and name:
                    tab_id = len(tabs)
                    self.tabs[tab_id] = ctrl
                    tabs.append({"id": tab_id, "title": redact(name[:100]), "active": False})
                password = False
                if kind == "Edit":
                    try:
                        password = bool(info.element.CurrentIsPassword)
                    except Exception:
                        password = False
                item = {
                    "id": len(items),
                    "tag": TAG_MAP.get(kind, kind.lower()),
                    "type": "password" if password else "",
                    "autocomplete": "",
                    "name": redact(name[:160]),
                    "options": [],
                }
                self.controls[item["id"]] = ctrl
                items.append(item)
            except Exception:
                continue

        parts = urlsplit(url) if url else None
        safe_url = f"{parts.scheme}://{parts.netloc}{parts.path}" if parts and parts.scheme in ("http", "https") else ""
        return {
            "url": safe_url,
            "title": redact(title[:150]),
            "text": "\n".join(text_chunks)[:6500],
            "items": items,
            "tabs": tabs,
        }

    def screenshot(self):
        if not self.window:
            return None
        try:
            from PIL import ImageGrab
            rect = self.window.rectangle()
            bbox = (max(0, rect.left), max(0, rect.top), max(1, rect.right), max(1, rect.bottom))
            image = ImageGrab.grab(bbox=bbox)
            image.thumbnail((1600, 1000))
            buf = io.BytesIO()
            image.save(buf, format="PNG")
            return buf.getvalue()
        except Exception:
            return None

    def act(self, action, snapshot):
        from pywinauto import mouse
        from pywinauto.keyboard import send_keys
        check_abort()
        kind, target, value = action["action"], action["target"], action["value"]

        if kind == "search":
            self._focus_and_type_address_bar(value, press_enter=True)
            time.sleep(0.9)
            return

        if kind == "navigate":
            if not public_url(value):
                raise ValueError("Only public HTTPS addresses are allowed.")
            self._focus_and_type_address_bar(value, press_enter=True)
            time.sleep(0.9)
            return

        if kind == "new_tab":
            self._ensure_foreground()
            send_keys("^t")
            time.sleep(0.25)
            if value:
                if not public_url(value):
                    raise ValueError("Only public HTTPS pages are allowed.")
                self._focus_and_type_address_bar(value, press_enter=True)
            return

        if kind in ("switch_tab", "close_tab"):
            if not target.isdigit() or int(target) not in self.tabs:
                raise ValueError("Invalid tab ID.")
            tab = self.tabs[int(target)]
            self._ensure_foreground()
            self._click_rect_center(tab.rectangle(), duration=0.25)
            if kind == "close_tab":
                time.sleep(0.1)
                send_keys("^w")
            return

        if kind == "scroll":
            if value not in ("up", "down"):
                raise ValueError("Scroll must be up or down.")
            self._ensure_foreground()
            rect = self.window.rectangle()
            x = round((rect.left + rect.right) / 2)
            y = round((rect.top + rect.bottom) / 2)
            smooth_move(x, y, duration=0.2, steps=14)
            mouse.scroll(coords=(x, y), wheel_dist=-6 if value == "down" else 6)
            return

        if kind == "back":
            self._ensure_foreground()
            send_keys("%{LEFT}")
            time.sleep(0.6)
            return

        if kind == "press":
            physical_keys = {
                "Tab": "{TAB}",
                "Escape": "{ESC}",
                "ArrowDown": "{DOWN}",
                "ArrowUp": "{UP}",
                "ArrowLeft": "{LEFT}",
                "ArrowRight": "{RIGHT}",
                "Space": " ",
                "f": "f",
                "k": "k",
                "m": "m",
                "j": "j",
                "l": "l",
                "F11": "{F11}",
                "F5": "{F5}",
                "Enter": "{ENTER}",
            }
            if value not in physical_keys:
                raise ValueError("This key requires manual handling.")
            self._ensure_foreground()
            if value == "Escape":
                ignore_escape_for(0.45)
            send_keys(physical_keys[value])
            return

        if not target.isdigit() or int(target) not in self.controls:
            raise ValueError("Invalid element ID.")
        idx = int(target)
        item = next((i for i in snapshot["items"] if i["id"] == idx), None)
        if item is None or sensitive_item(item) or payment_item(item):
            raise ValueError("This control requires manual handling.")
        ctrl = self.controls[idx]
        self._ensure_foreground()
        if kind == "click":
            if not item.get("name", "").strip():
                raise ValueError("Unnamed controls require manual handling.")
            self._click_rect_center(ctrl.rectangle(), duration=0.28)
        elif kind == "fill":
            self._click_rect_center(ctrl.rectangle(), duration=0.28)
            time.sleep(0.08)
            send_keys("^a")
            self._type_literal(value, pause=0.02)
        elif kind == "select":
            try:
                ctrl.select(value)
            except Exception:
                self._click_rect_center(ctrl.rectangle(), duration=0.28)
                time.sleep(0.1)
                self._type_literal(value, pause=0.02)
                send_keys("{ENTER}")
        else:
            raise ValueError("Unsupported action or control.")

    def close(self):
        self.indicator.close()
