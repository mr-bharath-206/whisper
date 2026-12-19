import os
import re
import io
from pathlib import Path

from .browser import payment_item, redact, sensitive_item

BLOCKED = re.compile(r"terminal|powershell|command prompt|cmd\.exe|registry|regedit|task scheduler|"
                     r"credential|password|security|bank|wallet|payment|chrome|edge|firefox|brave|"
                     r"visual studio|python|wsl|console|control panel|windows settings", re.I)
CONTROL_TYPES = {"Button", "MenuItem", "ListItem", "Edit", "ComboBox", "CheckBox", "RadioButton",
                 "TabItem", "TreeItem", "Text"}


def shortcuts():
    roots = [Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
             Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs"]
    found = {}
    for root in roots:
        if root.is_dir():
            for path in root.rglob("*.lnk"):
                if not BLOCKED.search(path.stem):
                    found.setdefault(path.stem.casefold(), path)
    return found


def launch_shortcut(name):
    path = shortcuts().get(name.casefold().strip())
    if not path:
        raise ValueError("No matching permitted Start menu shortcut was found.")
    os.startfile(str(path))


class Desktop:
    def __init__(self):
        from pywinauto import Desktop as WinDesktop
        self.backend = WinDesktop(backend="uia")
        self.window = None
        self.controls = {}
        self.windows = {}

    def screenshot(self):
        try:
            if not self.window or not self.window.is_active():
                return None
            image = self.window.capture_as_image()
            image.thumbnail((1600, 1000))
            output = io.BytesIO()
            image.save(output, format="PNG")
            return output.getvalue()
        except Exception:
            return None

    def snapshot(self):
        self.windows = {}
        windows = []
        for w in self.backend.windows():
            try:
                title = w.window_text().strip()
                if title and not BLOCKED.search(title) and w.is_visible():
                    index = len(windows)
                    self.windows[index] = w
                    windows.append({"id": index, "title": redact(title[:120])})
            except Exception:
                continue
        self.controls = {}
        controls = []
        if self.window:
            import time
            deadline = time.monotonic() + 1.2
            queue = [(self.window, 0)]
            visited = 0
            while queue and visited < 280 and len(controls) < 90 and time.monotonic() < deadline:
                node, depth = queue.pop(0)
                if depth >= 5:
                    continue
                try:
                    children = node.children()
                except Exception:
                    continue
                for control in children:
                    visited += 1
                    if visited > 280 or len(controls) >= 90 or time.monotonic() >= deadline:
                        break
                    queue.append((control, depth + 1))
                    try:
                        info = control.element_info
                        kind = info.control_type
                        if kind not in CONTROL_TYPES or not control.is_visible() or not control.is_enabled():
                            continue
                        password = bool(info.element.CurrentIsPassword)
                        # Edit values are never included in the snapshot.
                        name = info.name or ""
                        item = {"id": len(controls), "tag": kind.lower(), "type": "password" if password else "",
                                "name": redact(name[:160])}
                        self.controls[item["id"]] = control
                        controls.append(item)
                    except Exception:
                        continue
        return {"windows": windows, "controls": controls,
                "selected": redact(self.window.window_text()) if self.window else None}

    def act(self, action, snapshot):
        from .physical import check_abort
        check_abort()
        kind, target, value = action["action"], action["target"], action["value"]
        if not target.isdigit():
            raise ValueError("Invalid desktop control id")
        index = int(target)
        if kind == "window":
            if index not in self.windows:
                raise ValueError("Unknown window")
            self.window = self.windows[index]
            self.window.set_focus()
            return
        item = next((i for i in snapshot["controls"] if i["id"] == index), None)
        if not item or sensitive_item(item) or payment_item(item):
            raise ValueError("This control requires manual handling")
        control = self.controls[index]
        if kind == "click" and item["tag"] != "text":
            from .physical import smooth_move
            self.window.set_focus()
            try:
                rect = control.rectangle()
                smooth_move((rect.left + rect.right) / 2, (rect.top + rect.bottom) / 2)
            except Exception:
                pass
            control.click_input()
        elif kind == "fill" and item["tag"] == "edit":
            from pywinauto.keyboard import send_keys
            from .physical import literal_keys, smooth_move
            literal_keys(value)
            self.window.set_focus()
            try:
                rect = control.rectangle()
                smooth_move((rect.left + rect.right) / 2, (rect.top + rect.bottom) / 2)
            except Exception:
                pass
            control.click_input()
            if not control.has_keyboard_focus():
                raise ValueError("The edit control did not receive focus.")
            send_keys("^a")
            for start in range(0, len(value), 16):
                check_abort()
                if not control.has_keyboard_focus():
                    raise ValueError("The edit control lost focus.")
                send_keys(literal_keys(value[start:start + 16]), with_spaces=True, pause=0.01)
        elif kind == "select" and item["tag"] == "combobox":
            control.select(value)
        else:
            raise ValueError("Unsupported desktop control")
