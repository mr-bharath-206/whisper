import argparse
import json
import os
import re
import subprocess
import sys
import time
import warnings
import webbrowser
from datetime import datetime, timedelta, timezone
from urllib.parse import quote_plus

warnings.filterwarnings("ignore", message="Revert to STA COM threading mode", category=UserWarning)

from .browser import Browser, COMMIT, IRCTC, payment_item, payment_page, sensitive_item
from .control_indicator import ControlIndicator
from .desktop import Desktop, launch_shortcut
from .physical import check_abort, wait_for_finish_or_esc
from .planner import BROWSER, DESKTOP, ROUTER, Planner
from .transcribe import MODEL_CACHE
from .voice import Voice

APPS = {"notepad": ["notepad.exe"], "calculator": ["calc.exe"], "explorer": ["explorer.exe"]}


def open_app(name):
    if name == "browser":
        webbrowser.open("https://www.bing.com")
    elif name in APPS:
        subprocess.Popen(APPS[name])
    else:
        raise ValueError("Unknown app")


def request_app(voice, name):
    name = name.lower().strip()
    if name in APPS or name == "browser":
        open_app(name)
    else:
        voice.say(f"May I open the Start menu shortcut for {name}?")
        if not yes(voice.listen()):
            return False
        try:
            launch_shortcut(name)
        except ValueError as exc:
            voice.say(str(exc))
            return False
    voice.say(f"Opened {name}.")
    return True


def yes(value):
    return value.strip().lower().strip(" .!।") in {"yes", "y", "ok", "okay", "అవును", "సరే", "అవునండి"}


def train_request(text):
    text = text.lower()
    if any(word in text for word in ("cancel", "refund", "status", "availability", "రద్దు")):
        return False
    return (any(word in text for word in ("train", "ట్రైన్", "రైలు")) and
            any(word in text for word in ("book", "ticket", "బుక్", "టికెట్", "టిక్కెట్")))


def browser_request(text):
    return bool(re.search(r"https?://|\b(?:chrome|google chrome|browser|website|web page|search the web|gmail|youtube)\b|"
                          r"\b[\w-]+\.(?:com|in|org|net|io)\b|క్రోమ్|బ్రౌజర్|జీమెయిల్", text, re.I))


def should_autoplay_youtube(text):
    """Open a video only when the user asked to play, watch, or listen.

    "search bvrit in youtube" stays on the results. "play song on youtube"
    and "search Naa Ready and play" still open the best match.
    """
    cleaned = text.replace("\u200c", "").replace("\u200d", "")
    if re.search(r"\b(?:play|watch|listen)\b|ప్లే", cleaned, re.I):
        return True
    if re.search(r"\b(?:search|find)\b|సెర్చ్|సర్చ్", cleaned, re.I):
        return False
    return False


def youtube_search(text):
    """Return a YouTube search query, empty string to ask, or None if not a YouTube search."""
    cleaned = text.replace("\u200c", "").replace("\u200d", "").strip().rstrip(".?!")
    cleaned = re.sub(r"^(?:open|launch)\s+(?:google\s+)?chrome\s+(?:and\s+)?", "", cleaned, flags=re.I)
    cleaned = re.sub(r"^(?:only|just)\s+", "", cleaned, flags=re.I)
    if not re.search(r"\byoutube\b|యూట్యూబ్", cleaned, re.I):
        return None
    if re.search(r"\b(?:then|download|subscribe|comment|like|upload|log in|sign in)\b", cleaned, re.I):
        return None
    patterns = (
        r"(?:open\s+)?youtube(?:\s+(?:and|to))?\s+(?:search|find|play|watch|listen)(?:\s+(?:to|for))?\s+(.+)",
        r"(?:search|find|play|watch|listen)(?:\s+to)?(?:\s+(?:on|in))?\s+youtube(?:\s+for)?\s+(.+)",
        r"(?:search|find|play|watch|listen)(?:\s+(?:to|for))?\s+(.+?)\s+(?:on|in)\s+youtube",
        r"(?:youtube|యూట్యూబ్)(?:\s*(?:lo|లో))?\s+(.+?)\s+(?:search|సెర్చ్|సర్చ్|play|ప్లే)\s*(?:చెయ్|చేయి|chey|cheyyi)?",
        r"(?:youtube|యూట్యూబ్)(?:\s*(?:lo|లో))?\s+(?:search|సెర్చ్|సర్చ్|play|ప్లే)\s*(?:చెయ్|చేయి|chey|cheyyi)?\s*(.+)",
    )
    for pattern in patterns:
        match = re.fullmatch(pattern, cleaned, re.I)
        if match:
            query = match.group(1).strip()
            query = re.sub(r"^(?:for|to|chey|cheyyi|చెయ్|చేయి)\s+", "", query, flags=re.I).strip()
            query = re.sub(r"\s+(?:and\s+(?:play|open|click)(?:\s+it)?|(?:on|in)\s+youtube)$", "", query, flags=re.I).strip()
            return query
    if re.fullmatch(r"(?:search|find)(?:\s+(?:on|in))?\s+youtube(?:\s+for)?", cleaned, re.I):
        return ""
    return None


def direct_search(text):
    """Return a query for a simple search, an empty string to ask, or None for other tasks."""
    text = text.strip().rstrip(".?!")
    text = re.sub(r"^(?:open|launch)\s+(?:google\s+)?chrome\s+(?:and\s+)?", "", text, flags=re.I)
    if re.search(r"\byoutube\b|యూట్యూబ్", text, re.I):
        return None
    if re.search(r"\b(?:then|click|book|buy|download|send|submit|purchase|open|log in|sign in)\b", text, re.I):
        return None
    match = re.fullmatch(r"(?:search(?:\s+(?:the web|google|chrome))?|google)(?:\s+|$)(?:for(?:\s+|$))?(.*)", text, re.I)
    if not match:
        match = re.fullmatch(r"(?:chrome(?:\s+lo)?\s+)?(.+?)\s+(?:search|సెర్చ్)\s*(?:చెయ్|చేయి|chey|cheyyi)?", text, re.I)
    if not match:
        match = re.fullmatch(r"(?:సెర్చ్|సర్చ్)\s*(?:చెయ్|చేయి)?\s*(.*)", text)
    if not match:
        return None
    query = re.sub(r"\s+(?:in|on)\s+(?:google\s+)?chrome$", "", match.group(1), flags=re.I).strip()
    query = re.sub(r"^(?:chey|cheyyi|చెయ్|చేయి)(?:\s+|$)", "", query, flags=re.I).strip()
    if query.lower() in ("in chrome", "on chrome", "the web", "google", "chrome"):
        return ""
    return query


def get_or_start_browser(session):
    if session is None:
        browser = make_browser()
        browser.start()
        return browser, True
    existing = session.get("browser")
    if existing is not None:
        alive = existing.is_alive() if hasattr(existing, "is_alive") else True
        if alive:
            return existing, False
        try:
            existing.close()
        except Exception:
            pass
        session["browser"] = None
    browser = make_browser()
    browser.start()
    session["browser"] = browser
    return browser, False


def close_session(session):
    if not session:
        return
    browser = session.pop("browser", None)
    session["browser"] = None
    if browser is not None:
        try:
            browser.close()
        except Exception:
            pass


def followup_media_action(text):
    """Map fast follow-up commands for an active Chrome/video session to (kind, value)."""
    t = text.strip().lower().rstrip(".!?")
    t = re.sub(r"^(?:please\s+|can you\s+|now\s+|make\s+it\s+|make\s+)", "", t)
    if t in ("close overlay", "stop overlay", "stop control", "release", "done", "end task", "finish", "exit overlay"):
        return ("close_session", "")
    if t in ("full screen", "fullscreen", "video full screen", "maximize video", "big screen", "ఫుల్ స్క్రీన్"):
        return ("fullscreen", "")
    if t in ("exit full screen", "exit fullscreen", "close full screen", "normal screen", "small screen"):
        return ("key", "Escape")
    if t in ("pause", "pause video", "pause song", "stop video", "resume", "resume video", "play", "play video", "unpause", "పాజ్"):
        return ("key", "k")
    if t in ("mute", "unmute", "mute video", "unmute video", "మ్యూట్"):
        return ("key", "m")
    if t in ("skip", "forward", "forward 10 seconds", "skip 10 seconds", "seek forward", "fast forward"):
        return ("key", "l")
    if t in ("rewind", "back 10 seconds", "rewind 10 seconds", "seek back"):
        return ("key", "j")
    if t in ("next", "next video", "next song", "play next", "play next video", "play next song", "తదుపరి పాట"):
        return ("key", "Next")
    if t in ("previous", "previous video", "previous song", "last video", "prev"):
        return ("key", "Prev")
    if t in ("volume up", "louder", "increase volume", "sound up"):
        return ("volume", "ArrowUp")
    if t in ("volume down", "quieter", "decrease volume", "sound down"):
        return ("volume", "ArrowDown")
    if t in ("scroll down", "go down", "page down", "down", "కిందికి స్క్రోల్"):
        return ("scroll", "down")
    if t in ("scroll up", "go up", "page up", "up", "పైకి స్క్రోల్"):
        return ("scroll", "up")
    if t in ("go back", "back", "previous page"):
        return ("back", "")
    if t in ("refresh", "reload", "reload page"):
        return ("key", "F5")
    if t in ("new tab", "open new tab"):
        return ("new_tab", "")
    return None


def run_followup_action(voice, browser, action, session):
    kind, value = action
    if kind == "close_session":
        close_session(session)
        voice.say("Stopped overlay. Chrome is still open.")
        return
    if kind == "fullscreen":
        url = ""
        if hasattr(browser, "_current_url"):
            try:
                url = browser._current_url() or ""
            except Exception:
                url = ""
        key = "f" if ("youtube.com" in url.lower() or "youtu.be" in url.lower() or not url) else "F11"
        if hasattr(browser, "send_media_key"):
            browser.send_media_key(key)
        else:
            browser.act({"action": "press", "target": "", "value": key}, {})
        voice.say("Full screen toggled.")
    elif kind == "key":
        if hasattr(browser, "send_media_key"):
            browser.send_media_key(value)
        else:
            browser.act({"action": "press", "target": "", "value": value}, {})
        voice.say("Done.")
    elif kind == "volume":
        for _ in range(2):
            if hasattr(browser, "send_media_key"):
                browser.send_media_key(value)
            else:
                browser.act({"action": "press", "target": "", "value": value}, {})
        voice.say("Volume adjusted.")
    elif kind in ("scroll", "back", "new_tab"):
        browser.act({"action": kind, "target": "", "value": value}, {})
        voice.say("Done.")


def youtube_search_task(voice, query, autoplay=True, planner=None, session=None):
    if not query:
        voice.say("What should I play on YouTube? యూట్యూబ్‌లో ఏం ప్లే చేయాలి?")
        query = voice.listen().strip()
        if not query:
            return
    url = "https://www.youtube.com/results?search_query=" + quote_plus(query)
    browser, owned = get_or_start_browser(session)
    try:
        browser.act({"action": "navigate", "target": "", "value": url}, {})
        if autoplay and hasattr(browser, "click_youtube_result"):
            voice.say(f"Searching YouTube for {query} and opening the best match.")
            clicked = browser.click_youtube_result(
                query,
                planner=planner,
                allow_vision=bool(getattr(voice, "vision", False)),
            )
            if clicked:
                voice.say(f"Playing {clicked[:90]}.")
            else:
                voice.say("YouTube search opened, but I could not find a matching video link to play.")
        else:
            voice.say("YouTube search opened in Chrome.")
        if owned:
            wait_for_finish_or_esc()
    finally:
        if owned:
            browser.close()


def make_browser():
    mode = os.environ.get("ASSISTANT_CHROME_MODE", "native").strip().lower()
    if os.name == "nt" and not os.environ.get("CHROME_CDP_URL", "").strip() and mode != "playwright":
        from .native_chrome import NativeChrome
        return NativeChrome()
    return Browser()


def direct_search_task(voice, query, session=None):
    if not query:
        voice.say("What should I search for? ఏం సెర్చ్ చేయాలి?")
        query = voice.listen().strip()
        if not query:
            return
    browser, owned = get_or_start_browser(session)
    try:
        browser.act({"action": "search", "target": "", "value": query}, {})
        voice.say("Search opened in Chrome.")
        if owned:
            wait_for_finish_or_esc()
    finally:
        if owned:
            browser.close()


def open_chrome_task(voice, session=None):
    browser, owned = get_or_start_browser(session)
    try:
        voice.say("Chrome is open.")
        if owned:
            wait_for_finish_or_esc()
    finally:
        if owned:
            browser.close()


def simple_app_request(text):
    lowered = text.lower().strip()
    for name, aliases in {"calculator": ("calculator", "క్యాలిక్యులేటర్"), "notepad": ("notepad", "నోట్ ప్యాడ్"),
                          "explorer": ("file explorer",)}.items():
        if any(a in lowered for a in aliases) and any(v in lowered for v in ("open", "launch", "తెరువు", "ఓపెన్")):
            if len(lowered.split()) <= 4:
                return name
    return None


def manual_pause(voice, message):
    voice.say(message)
    return input("After finishing in the browser, press Enter to continue, or type stop: ").strip().lower() != "stop"


def browser_task(voice, planner, goal, session=None):
    owned = False
    history = []
    last_action = None
    repeats = 0
    try:
        try:
            browser, owned = get_or_start_browser(session)
        except Exception as exc:
            voice.say(f"The assistant browser could not open the site ({str(exc).splitlines()[0]}). Please continue in your normal browser.")
            webbrowser.open("https://www.bing.com")
            return
        for step in range(25):
            check_abort()
            try:
                snapshot = browser.snapshot()
            except ValueError as exc:
                if not manual_pause(voice, str(exc) + " Switch to a public HTTPS tab in Chrome to continue."):
                    return
                continue
            items = snapshot["items"]
            if payment_page(snapshot) or any(payment_item(i) for i in items):
                voice.say("Payment is ready or required. Please review the details and complete payment yourself in Chrome. I will stop here.")
                if owned:
                    wait_for_finish_or_esc()
                return
            if any(sensitive_item(i) for i in items):
                if not manual_pause(voice, "Please complete login or verification yourself in Chrome. Do not speak your password or code."):
                    return
                continue
            context = json.dumps({"goal": goal, "date_in_india": datetime.now(timezone(timedelta(hours=5, minutes=30))).date().isoformat(),
                                  "recent_steps": history[-10:], "page": snapshot}, ensure_ascii=False)
            image = browser.screenshot() if getattr(voice, "vision", False) else None
            action = planner.decide(BROWSER, context, image=image)
            check_abort()
            kind = action["action"]
            signature = (kind, action["target"], action["value"], snapshot["url"], snapshot["text"][:500])
            repeats = repeats + 1 if signature == last_action else 0
            last_action = signature
            print(f"Chrome step {step + 1}: {kind}", flush=True)
            if repeats >= 2:
                voice.say("I am repeating the same step. Please continue in Chrome manually or give me another instruction.")
                if owned:
                    wait_for_finish_or_esc()
                return
            if kind == "ask":
                voice.say(action["message"])
                answer = voice.listen()
                if not answer:
                    continue
                goal += "\nUser clarification: " + answer
            elif kind == "handoff":
                if not manual_pause(voice, action["message"] or "Please complete this step in Chrome yourself."):
                    return
            elif kind == "done":
                voice.say(action["message"] or "The requested step is complete.")
                if owned:
                    wait_for_finish_or_esc()
                return
            elif kind in ("click_visual", "fill_visual"):
                if not getattr(voice, "vision", False) or not hasattr(browser, "visual_click"):
                    history.append({"action": kind, "result": "Visual clicking requires screenshot consent (y at startup)."})
                    continue
                desc = action["value"] if kind == "click_visual" else action["target"]
                if not image:
                    image = browser.screenshot()
                hit = planner.locate_on_screen(image, desc)
                check_abort()
                if not hit.get("found"):
                    history.append({"action": kind, "target": desc, "result": "Target not found on screen; try scrolling."})
                    continue
                label = hit.get("title") or desc
                if kind == "click_visual" and COMMIT.search(label):
                    voice.say(f"Please review in Chrome. May I click {label}? Say yes to continue.")
                    if not yes(voice.listen()):
                        voice.say("Stopped before confirming.")
                        return
                try:
                    if kind == "click_visual":
                        browser.visual_click(hit["x"], hit["y"])
                    else:
                        browser.visual_fill(hit["x"], hit["y"], action["value"])
                    time.sleep(0.5)
                    history.append({"action": kind, "target": label[:80], "result": "ok"})
                except Exception as exc:
                    history.append({"action": kind, "target": desc, "result": str(exc)[:200]})
            elif kind in {"click", "fill", "select", "search", "navigate", "new_tab", "switch_tab", "close_tab", "scroll", "back", "press"}:
                item = next((i for i in items if str(i["id"]) == action["target"]), {})
                if kind == "close_tab" or (kind == "click" and COMMIT.search(item.get("name", ""))):
                    voice.say(f"Please review the details in Chrome. May I {kind} {item.get('name', action['target'] or 'this control')}? Say yes to continue.")
                    if not yes(voice.listen()):
                        voice.say("Stopped before confirming.")
                        if owned:
                            wait_for_finish_or_esc()
                        return
                try:
                    browser.act(action, snapshot)
                    history.append({"action": kind, "target": action["target"], "result": "ok"})
                except Exception as exc:
                    history.append({"action": kind, "target": action["target"], "result": str(exc)[:200]})
            else:
                history.append({"result": "Unsupported browser action"})
        voice.say("I reached the step limit. Tell me how to continue in Chrome.")
        if owned:
            wait_for_finish_or_esc()
    finally:
        if owned:
            browser.close()


def desktop_task(voice, planner, goal):
    desktop = Desktop()
    indicator = ControlIndicator()
    history = []
    indicator.start()
    try:
        for _ in range(35):
            check_abort()
            snapshot = desktop.snapshot()
            if any(sensitive_item(i) or payment_item(i) for i in snapshot["controls"]):
                voice.say("This window contains sensitive controls. Please finish this step yourself.")
                return
            context = json.dumps({"goal": goal, "desktop": snapshot, "recent_steps": history[-8:]}, ensure_ascii=False)
            image = desktop.screenshot() if getattr(voice, "vision", False) and planner.vision_model else None
            action = planner.decide(DESKTOP, context, image=image)
            kind = action["action"]
            if kind == "ask":
                voice.say(action["message"])
                reply = voice.listen()
                if reply:
                    goal += "\nUser clarification: " + reply
                continue
            if kind in ("done", "handoff"):
                voice.say(action["message"] or "Please continue in the application.")
                return
            if kind == "app":
                if not request_app(voice, action["target"]):
                    return
                history.append({"action": "app", "result": "opened"})
                continue
            if kind not in ("window", "click", "fill", "select"):
                continue
            item = next((i for i in snapshot["controls"] if str(i["id"]) == action["target"]), {})
            if kind == "fill" or (kind == "click" and COMMIT.search(item.get("name", ""))):
                voice.say(f"May I {kind} {item.get('name', 'this control')}? This can change your work. Say yes to continue.")
                if not yes(voice.listen()):
                    voice.say("Stopped before making that change.")
                    return
            try:
                desktop.act(action, snapshot)
                history.append({"action": kind, "target": action["target"], "result": "ok"})
            except Exception as exc:
                history.append({"action": kind, "result": str(exc)[:200]})
        voice.say("I could not finish within the step limit. Please continue in the application.")
    finally:
        indicator.close()


def train_task(voice, goal, planner=None, session=None):
    voice.say("Opening the official IRCTC site. I will look at the page and ask you for each detail to fill in. I will not make the payment.")
    booking_goal = (
        "Book a train ticket on the open IRCTC page. Look at the visible form and ask the user, "
        "one field at a time, for any detail needed to fill it, such as from station, to station, "
        "date, class, quota, train, passenger name, age, gender, or berth. Fill only the answer "
        "the user just gave. Continue through search and passenger details. Ask the user before "
        "clicking Book or Continue. Stop when payment is required. Never enter card, UPI, or bank "
        "details and never click Pay. User request: " + goal
    )
    if not planner:
        if not webbrowser.open(IRCTC):
            voice.say("Please open " + IRCTC)
        voice.say("No planner is configured, so I cannot read the page. Please fill the form yourself. I will not make the payment.")
        return
    local_session = session is None
    if session is None:
        session = {"browser": None}
    try:
        try:
            browser, _owned = get_or_start_browser(session)
            browser.act({"action": "navigate", "target": "", "value": IRCTC}, {})
            time.sleep(1.5)
        except Exception as exc:
            voice.say(f"I could not open IRCTC in the assistant browser ({str(exc).splitlines()[0]}). Opening it in your normal browser.")
            webbrowser.open(IRCTC)
            return
        browser_task(voice, planner, booking_goal, session=session)
    finally:
        if local_session:
            close_session(session)


def basic_command(voice, command):
    lower = command.lower()
    aliases = {"notepad": ("notepad", "నోట్ ప్యాడ్"), "calculator": ("calculator", "క్యాలిక్యులేటర్"),
               "explorer": ("file explorer", "explorer"), "browser": ("browser", "బ్రౌజర్")}
    for app, words in aliases.items():
        if any(w in lower for w in words) and any(w in lower for w in ("open", "తెరువు", "ఓపెన్")):
            open_app(app)
            voice.say(f"Opened {app}.")
            return
    voice.say("Basic mode supports opening the browser, Notepad, Calculator, Explorer and IRCTC. Configure a planner for more tasks.")


QUICK_SITES = {
    "gmail": "https://mail.google.com/",
    "జీమెయిల్": "https://mail.google.com/",
    "youtube": "https://www.youtube.com/",
    "యూట్యూబ్": "https://www.youtube.com/",
    "google": "https://www.google.com/",
    "whatsapp": "https://web.whatsapp.com/",
    "chatgpt": "https://chatgpt.com/",
}


def quick_site_url(command):
    cleaned = command.strip().rstrip(".!?")
    match = re.fullmatch(r"(?:open|launch|go\s+to)\s+(?:my\s+|the\s+)?([\w.-]+)", cleaned, re.I)
    if not match:
        match = re.fullmatch(r"([\w\u0c00-\u0c7f.-]+)\s*(?:తెరువు|ఓపెన్\s*చెయ్|ఓపెన్\s*చేయి)", cleaned, re.I)
    if not match:
        return None
    key = match.group(1).lower()
    if key in QUICK_SITES:
        return QUICK_SITES[key]
    if re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+", key) and not re.search(r"irctc", key):
        return "https://" + key
    return None


def handle_command(voice, planner, command, session=None):
    active_browser = session.get("browser") if session else None
    if active_browser is not None and (not hasattr(active_browser, "is_alive") or active_browser.is_alive()):
        media = followup_media_action(command)
        if media is not None:
            run_followup_action(voice, active_browser, media, session)
            return
    if re.fullmatch(r"(?:open|launch|start)\s+(?:google\s+)?chrome[.!]?|(?:క్రోమ్|క్రోము)\s*(?:తెరువు|ఓపెన్ చెయ్)", command.strip(), re.I):
        open_chrome_task(voice, session=session)
        return
    site_url = quick_site_url(command)
    if site_url:
        browser, owned = get_or_start_browser(session)
        try:
            browser.act({"action": "navigate", "target": "", "value": site_url}, {})
            voice.say(f"Opened {site_url} in your Chrome.")
            if owned:
                wait_for_finish_or_esc()
        finally:
            if owned:
                browser.close()
        return
    yt_query = youtube_search(command)
    if yt_query is not None:
        youtube_search_task(voice, yt_query, autoplay=should_autoplay_youtube(command), planner=planner, session=session)
        return
    query = direct_search(command)
    if query is not None:
        direct_search_task(voice, query, session=session)
        return
    if train_request(command):
        train_task(voice, command, planner, session)
        return
    app = simple_app_request(command)
    if app:
        request_app(voice, app)
        return
    if not planner:
        basic_command(voice, command)
        return
    # If Chrome is already active, continue follow-up tasks directly on that open tab!
    if (active_browser is not None and (not hasattr(active_browser, "is_alive") or active_browser.is_alive())) or browser_request(command):
        browser_task(voice, planner, command, session=session)
        return
    context = command
    for _ in range(8):
        action = planner.decide(ROUTER, context)
        kind = action["action"]
        if kind == "ask":
            voice.say(action["message"])
            reply = voice.listen()
            if not reply:
                return
            context += "\nUser clarification: " + reply
            continue
        if kind == "app":
            request_app(voice, action["target"])
        elif kind == "desktop":
            desktop_task(voice, planner, context + "\n" + action["value"])
        elif kind == "train":
            train_task(voice, context, planner, session)
        elif kind == "browse":
            browser_task(voice, planner, context + "\n" + action["value"], session=session)
        elif kind == "answer":
            voice.say(action["message"])
        else:
            voice.say("I could not route that request.")
        return
    voice.say("I need a clearer request. Please try again.")


def main():
    parser = argparse.ArgumentParser(description="Telugu and English laptop voice assistant")
    parser.add_argument("--text", action="store_true", help="Type instead of using the microphone")
    parser.add_argument("--console", action="store_true", help="Use the console interface")
    parser.add_argument("--no-speech", action="store_true", help="Print replies without Windows speech synthesis")
    parser.add_argument("--no-vision", action="store_true", help="Disable screenshot-based planning")
    parser.add_argument("--basic", action="store_true", help="Use offline app opening and guided IRCTC mode")
    args = parser.parse_args()
    voice = Voice(text=args.text, speak=not args.no_speech)
    planner = None
    if not args.basic:
        try:
            planner = Planner()
        except RuntimeError:
            voice.say("No planner configured. Starting basic offline mode. See README for full automation setup.")
        if planner and planner.vision_model:
            print(f"Local vision planner: {planner.vision_model}. Screenshots stay on this computer.")
            voice.vision = not args.no_vision
        elif planner and planner.gemini:
            print(f"Fast cloud planner: {planner.gemini_model} (fallback: {planner.gemini_fallback or 'none'}).")
            print("Gemini receives your requests and visible browser or desktop text. API usage may incur charges.")
            print("Set ASSISTANT_BACKEND=local to stay offline.")
            if not args.no_vision:
                print("Chrome screenshots can contain private information. Do not open sensitive pages during assisted browsing.")
                voice.vision = yes(input("Send Chrome screenshots to Gemini for this session? [y/N] "))
        elif planner and planner.backend == "openai":
            print("Full mode sends transcripts and visible webpage or window text to OpenAI and may incur API charges. Do not speak passwords or payment details.")
            if not yes(input("Allow this for this session? [y/N] ")):
                return
        elif planner:
            print("Using the local text planner. Install the Ollama vision model for screenshot control.")
    if not args.text:
        from faster_whisper import WhisperModel
        voice.model = WhisperModel("small", device="cpu", compute_type="int8", download_root=MODEL_CACHE, local_files_only=True)
    if not args.console and not args.text and sys.platform == "win32":
        from .panel import run_panel
        run_panel(voice, planner, handle_command, close_session)
        return
    voice.say("Ready. Press Ctrl+C to exit.")
    session = {"browser": None}
    try:
        while True:
            if session.get("browser") is not None:
                print("Chrome session active — say follow-ups like 'full screen', 'pause', 'next video', 'play the video below', or 'done' / Esc to stop overlay.", flush=True)
            command = voice.listen()
            if not command:
                continue
            if command.lower() in ("exit", "quit", "stop", "ఆపు"):
                break
            try:
                handle_command(voice, planner, command, session=session)
            except KeyboardInterrupt as exc:
                if "Escape" in str(exc):
                    close_session(session)
                    voice.say("Cancelled with Escape. Chrome is still open.")
                else:
                    raise
            except (RuntimeError, ValueError, OSError) as exc:
                voice.say(f"This task stopped. {exc}")
    finally:
        close_session(session)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nAssistant stopped.")
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"Assistant stopped: {exc}")
