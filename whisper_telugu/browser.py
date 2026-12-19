import ipaddress
import os
import re
import socket
from pathlib import Path
from urllib.parse import quote_plus, urlsplit

PROFILE = Path(__file__).resolve().parent.parent / ".chrome-assistant-profile"
IRCTC = "https://www.irctc.co.in/nget/train-search"
SECRET = re.compile(r"password|passcode|one.time|\botp\b|captcha|cvv|cvc|card number|"
                    r"account number|upi pin|bank pin|security code|aadhaar", re.I)
PAY = re.compile(r"\bpay\b|make payment|proceed to payment|payment gateway|చెల్లించ|పేమెంట్", re.I)
COMMIT = re.compile(r"\bbook\b|reserve|place order|submit|send|delete|remove|purchase|save|"
                    r"confirm|checkout|check out|buy now|publish|install|overwrite|format|share|apply", re.I)


def public_url(url):
    try:
        parts = urlsplit(url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            return False
        if parts.port not in (None, 443):
            return False
        addresses = socket.getaddrinfo(parts.hostname, 443, type=socket.SOCK_STREAM)
        return bool(addresses) and all(ipaddress.ip_address(a[4][0]).is_global for a in addresses)
    except (ValueError, OSError):
        return False


def railway_site(url):
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    return host == "irctc.co.in" or host.endswith(".irctc.co.in")


SNAPSHOT = """() => {
  document.querySelectorAll('[data-voice-id]').forEach(e => e.removeAttribute('data-voice-id'));
  const nodes = [...document.querySelectorAll('a,button,input,select,textarea,[role=button],[role=combobox]')];
  const items = [];
  for (const e of nodes) {
    const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    if (!r.width || !r.height || s.visibility === 'hidden' || e.disabled || e.type === 'hidden') continue;
    if (items.length >= 100) break;
    const id = items.length;
    e.setAttribute('data-voice-id', String(id));
    const labels = e.labels ? [...e.labels].map(x => x.innerText).join(' ') : '';
    const name = [e.getAttribute('aria-label'), labels, e.getAttribute('placeholder'),
      e.getAttribute('title'), ['A','BUTTON'].includes(e.tagName) || e.getAttribute('role') === 'button' ? e.innerText : '']
      .filter(Boolean).join(' ').slice(0, 160);
    items.push({id, tag:e.tagName.toLowerCase(), type:e.type || '', autocomplete:e.autocomplete || '', name,
      options:e.tagName === 'SELECT' ? [...e.options].map(o => o.text).slice(0, 60) : []});
  }
  return {url:location.origin + location.pathname, title:document.title.slice(0, 150),
    text:(document.body?.innerText || '').slice(0, 6500), items};
}"""


def redact(text):
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[email]", text)
    return re.sub(r"\b\d{6,}\b", "[number]", text)


def sensitive_item(item):
    return (item.get("type", "").lower() == "password" or
            item.get("autocomplete", "").lower() in ("current-password", "new-password", "one-time-code") or
            bool(SECRET.search(item.get("name", ""))))


def payment_item(item):
    return bool(item.get("autocomplete", "").lower().startswith("cc-") or PAY.search(item.get("name", "")) or SECRET.search(item.get("name", "")) and
                re.search(r"card number|cvv|cvc|upi pin|bank pin", item.get("name", ""), re.I))


def payment_page(snapshot):
    path = urlsplit(snapshot.get("url", "")).path.lower()
    title = snapshot.get("title", "").lower()
    return bool(re.search(r"/(?:payment|payments|pay|checkout)(?:/|$)", path) or
                re.search(r"payment gateway|payment page|make payment|pay now", title))


class Browser:
    def __init__(self):
        from .control_indicator import ControlIndicator
        self.indicator = ControlIndicator()
        self.playwright = self.context = self.page = None
        self.blocked_railway = False
        self.attached = False
        self.targets = {}
        self.guarded_pages = []
        self.physical = None

    def start(self):
        self.indicator.start()
        from playwright.sync_api import sync_playwright
        self.playwright = sync_playwright().start()
        endpoint = os.environ.get("CHROME_CDP_URL", "").strip()
        if endpoint:
            parts = urlsplit(endpoint)
            if parts.scheme != "http" or parts.hostname not in ("127.0.0.1", "localhost"):
                raise ValueError("Chrome debugging endpoint must be local HTTP.")
            self.connection = self.playwright.chromium.connect_over_cdp(endpoint)
            self.context = self.connection.contexts[0]
            self.attached = True
        else:
            self.context = self.playwright.chromium.launch_persistent_context(
                str(PROFILE), channel="chrome", headless=False, no_viewport=True)

        def guard(route):
            req = route.request
            if req.is_navigation_request() and not public_url(req.url):
                route.abort()
            else:
                route.continue_()

        self.guard = guard
        if not self.attached:
            self.context.route("**/*", guard)
        self.page = self.context.new_page() if self.attached else (self.context.pages[0] if self.context.pages else self.context.new_page())
        self.guard_page(self.page)
        if os.name == "nt":
            from .physical import ChromeInput
            self.physical = ChromeInput()
            self.page.bring_to_front()
            self.physical.navigate(self.page, "https://www.bing.com")
        else:
            self.page.goto("https://www.bing.com", wait_until="domcontentloaded", timeout=60000)

    def navigate(self, url):
        if self.physical:
            self.page.bring_to_front()
            self.physical.navigate(self.page, url)
        else:
            self.page.goto(url, wait_until="domcontentloaded", timeout=60000)

    def guard_page(self, page):
        if self.attached and page not in self.guarded_pages:
            page.route("**/*", self.guard)
            self.guarded_pages.append(page)

    def snapshot(self):
        parts = urlsplit(self.page.url)
        if parts.scheme not in ("https", "about"):
            raise ValueError("Chrome internal and non-HTTPS pages require manual handling.")
        data = {"url": f"{parts.scheme}://{parts.netloc}{parts.path}", "title": self.page.title(), "text": "", "items": [], "tabs": []}
        self.targets = {}
        for frame_index, frame in enumerate(self.page.frames[:8]):
            try:
                part = frame.evaluate(SNAPSHOT)
            except Exception:
                continue
            data["text"] += ("\n" if frame_index else "") + redact(part["text"][:6500 if frame_index == 0 else 1500])
            for item in part["items"]:
                local_id = item["id"]
                item["id"] = len(data["items"])
                item["frame"] = frame_index
                item["name"] = redact(item["name"])
                item["options"] = [redact(o) for o in item["options"]]
                self.targets[item["id"]] = (frame, local_id)
                data["items"].append(item)
                if len(data["items"]) >= 180:
                    break
            if len(data["items"]) >= 180:
                break
        if self.context:
            for i, page in enumerate(self.context.pages):
                try:
                    data["tabs"].append({"id": i, "title": redact(page.title())[:100], "active": page == self.page})
                except Exception:
                    continue
        return data

    def screenshot(self):
        return self.page.screenshot(type="png", timeout=10000)

    def act(self, action, snapshot):
        kind, target, value = action["action"], action["target"], action["value"]
        if kind == "new_tab":
            if value and not public_url(value):
                raise ValueError("Only public HTTPS pages are allowed.")
            self.page = self.context.new_page()
            self.guard_page(self.page)
            if value:
                self.navigate(value)
            return
        if kind in ("switch_tab", "close_tab"):
            pages = self.context.pages
            if not target.isdigit() or int(target) >= len(pages):
                raise ValueError("Invalid tab ID.")
            tab = pages[int(target)]
            if kind == "switch_tab":
                self.page = tab
                self.guard_page(tab)
                tab.bring_to_front()
            else:
                tab.close()
                self.page = self.context.pages[-1] if self.context.pages else self.context.new_page()
                self.guard_page(self.page)
            return
        if kind == "scroll":
            if value not in ("up", "down"):
                raise ValueError("Scroll must be up or down.")
            if self.physical:
                self.page.bring_to_front()
                self.physical.scroll(self.page, value)
            else:
                self.page.mouse.wheel(0, 700 if value == "down" else -700)
            return
        if kind == "back":
            if self.physical:
                self.page.bring_to_front()
                self.physical.keys(self.page, "%{LEFT}")
                self.page.wait_for_timeout(1000)
            else:
                self.page.go_back(wait_until="domcontentloaded", timeout=30000)
            return
        if kind == "press":
            keys = {"Tab": "Tab", "Escape": "Escape", "ArrowDown": "ArrowDown", "ArrowUp": "ArrowUp"}
            if value not in keys:
                raise ValueError("This key requires manual handling.")
            if self.physical:
                self.page.bring_to_front()
                physical_keys = {"Tab": "{TAB}", "Escape": "{ESC}", "ArrowDown": "{DOWN}", "ArrowUp": "{UP}"}
                self.physical.keys(self.page, physical_keys[value])
            else:
                self.page.keyboard.press(keys[value])
            return
        if kind in ("navigate", "search"):
            url = value if kind == "navigate" else "https://www.bing.com/search?q=" + quote_plus(value)
            if not public_url(url):
                raise ValueError("Only public HTTPS addresses are allowed.")
            self.navigate(url)
            return
        if not target.isdigit():
            raise ValueError("Invalid element ID.")
        item = next((i for i in snapshot["items"] if i["id"] == int(target)), None)
        if item is None or sensitive_item(item) or payment_item(item):
            raise ValueError("This control requires manual handling.")
        frame, local_id = self.targets[int(target)]
        locator = frame.locator(f'[data-voice-id="{local_id}"]')
        if kind == "click":
            if not item.get("name", "").strip():
                raise ValueError("Unnamed controls require manual handling.")
            if self.physical:
                self.page.bring_to_front()
                self.physical.click(self.page, locator)
            else:
                locator.click(timeout=10000)
        elif kind == "fill" and item["tag"] in ("input", "textarea") and item.get("type", "").lower() not in ("file", "submit", "button", "checkbox", "radio"):
            if self.physical:
                self.page.bring_to_front()
                self.physical.click(self.page, locator)
                if not locator.evaluate("(e) => e.ownerDocument.activeElement === e"):
                    raise ValueError("The input did not receive focus.")
                self.physical.keys(self.page, "^a")
                self.physical.type_text(self.page, value)
            else:
                locator.fill(value, timeout=10000)
        elif kind == "select" and item["tag"] == "select":
            if self.physical:
                options = item.get("options", [])
                if options.count(value) != 1:
                    raise ValueError("The option must match one visible label.")
                self.page.bring_to_front()
                self.physical.click(self.page, locator)
                self.physical.keys(self.page, "{HOME}" + "{DOWN}" * options.index(value) + "{ENTER}")
            else:
                locator.select_option(label=value, timeout=10000)
        else:
            raise ValueError("Unsupported action or control.")

    def close(self):
        self.indicator.close()
        if self.attached:
            for page in self.guarded_pages:
                try:
                    page.unroute("**/*", self.guard)
                except Exception:
                    pass
        elif self.context:
            self.context.close()
        if self.playwright:
            self.playwright.stop()
