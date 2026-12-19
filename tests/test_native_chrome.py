from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from whisper_telugu.assistant import browser_request, handle_command, make_browser
from whisper_telugu.browser import Browser
from whisper_telugu.native_chrome import NativeChrome, normalize_bar_url


def test_normalize_bar_url():
    assert normalize_bar_url("mail.google.com/mail/u/0/#inbox") == "https://mail.google.com/mail/u/0/#inbox"
    assert normalize_bar_url("https://example.com") == "https://example.com"
    assert normalize_bar_url("hyderabad weather") == ""
    assert normalize_bar_url("") == ""


@patch.dict("os.environ", {"CHROME_CDP_URL": "", "ASSISTANT_CHROME_MODE": ""})
def test_make_browser_defaults_to_native_on_windows():
    with patch("whisper_telugu.assistant.os.name", "nt"):
        assert isinstance(make_browser(), NativeChrome)


@patch.dict("os.environ", {"ASSISTANT_CHROME_MODE": "playwright", "CHROME_CDP_URL": ""})
def test_make_browser_honors_playwright_override():
    assert isinstance(make_browser(), Browser)


@patch.dict("os.environ", {"CHROME_CDP_URL": "http://127.0.0.1:9222"})
def test_make_browser_honors_cdp_url():
    assert isinstance(make_browser(), Browser)


def test_native_chrome_opens_irctc_and_blocks_non_https():
    chrome = NativeChrome()
    chrome.window = MagicMock()
    with patch.object(chrome, "_focus_and_type_address_bar") as bar, patch(
        "whisper_telugu.native_chrome.public_url", return_value=True
    ), patch("whisper_telugu.native_chrome.time.sleep"), patch("whisper_telugu.native_chrome.check_abort"):
        chrome.act(
            {"action": "navigate", "target": "", "value": "https://www.irctc.co.in/nget/train-search"},
            {"items": []},
        )
    bar.assert_called_once_with("https://www.irctc.co.in/nget/train-search", press_enter=True)
    assert chrome.blocked_railway is False
    with pytest.raises(ValueError, match="HTTPS"):
        chrome.act({"action": "navigate", "target": "", "value": "http://example.com"}, {"items": []})


def test_native_chrome_clicks_with_smooth_mouse_move():
    chrome = NativeChrome()
    chrome.window = MagicMock()
    ctrl = MagicMock()
    ctrl.rectangle.return_value = SimpleNamespace(left=100, top=200, right=200, bottom=240)
    chrome.controls = {0: ctrl}
    snapshot = {"items": [{"id": 0, "tag": "button", "type": "", "autocomplete": "", "name": "Compose"}]}

    with patch.object(chrome, "_ensure_foreground"), patch(
        "whisper_telugu.native_chrome.smooth_move"
    ) as move, patch("pywinauto.mouse.click") as click, patch("whisper_telugu.native_chrome.check_abort"):
        chrome.act({"action": "click", "target": "0", "value": ""}, snapshot)

    move.assert_called_once()
    assert move.call_args.args[:2] == (150, 220)
    click.assert_called_once_with(coords=(150, 220))


def test_native_chrome_rejects_sensitive_control():
    chrome = NativeChrome()
    chrome.window = MagicMock()
    chrome.controls = {0: MagicMock()}
    snapshot = {"items": [{"id": 0, "tag": "input", "type": "password", "autocomplete": "", "name": "Password"}]}

    with patch.object(chrome, "_ensure_foreground"), patch("whisper_telugu.native_chrome.check_abort"):
        with pytest.raises(ValueError, match="manual"):
            chrome.act({"action": "fill", "target": "0", "value": "secret"}, snapshot)


def test_find_chrome_window_ignores_non_chrome_processes():
    chrome = NativeChrome()
    other = MagicMock()
    other.element_info.class_name = "Chrome_WidgetWin_1"
    other.is_visible.return_value = True
    other.handle = 111
    other.window_text.return_value = "Visual Studio Code"

    real = MagicMock()
    real.element_info.class_name = "Chrome_WidgetWin_1"
    real.is_visible.return_value = True
    real.handle = 222
    real.window_text.return_value = "Inbox - Gmail - Google Chrome"

    chrome.backend = MagicMock()
    chrome.backend.windows.return_value = [other, real]

    with patch("whisper_telugu.native_chrome._hwnd_is_chrome", side_effect=lambda h: h == 222):
        assert chrome._find_chrome_window() is real


def test_youtube_search_routing_and_not_google():
    from whisper_telugu.assistant import direct_search, should_autoplay_youtube, youtube_search
    assert youtube_search("search youtube for Telugu songs") == "Telugu songs"
    assert youtube_search("search for Telugu songs on youtube") == "Telugu songs"
    assert youtube_search("open youtube and search for lo-fi beats") == "lo-fi beats"
    assert youtube_search("search youtube for Naa Ready and play") == "Naa Ready"
    assert youtube_search("play AR Rahman songs on youtube") == "AR Rahman songs"
    assert youtube_search("youtube lo Telugu songs search chey") == "Telugu songs"
    assert youtube_search("యూట్యూబ్‌లో తెలుగు పాటలు సెర్చ్ చేయి") == "తెలుగు పాటలు"
    assert youtube_search("search youtube") == ""
    assert youtube_search("search bvrit in youtube") == "bvrit"
    assert should_autoplay_youtube("play AR Rahman songs on youtube") is True
    assert should_autoplay_youtube("search youtube for Naa Ready and play") is True
    assert should_autoplay_youtube("search youtube for Telugu songs") is False
    assert should_autoplay_youtube("search bvrit in youtube") is False
    assert should_autoplay_youtube("just search youtube for Telugu songs") is False
    assert direct_search("search youtube for Telugu songs") is None
    assert direct_search("search for Telugu songs on youtube") is None

    voice = MagicMock()
    voice.vision = True
    planner = MagicMock()
    fake_browser = MagicMock()
    fake_browser.click_youtube_result.return_value = "Telugu Hits Jukebox"
    with patch("whisper_telugu.assistant.make_browser", return_value=fake_browser), patch(
        "whisper_telugu.assistant.wait_for_finish_or_esc", return_value=True
    ):
        handle_command(voice, planner, "search bvrit in youtube")
        handle_command(voice, planner, "play AR Rahman songs on youtube")
    assert fake_browser.act.call_args_list[0].args == (
        {"action": "navigate", "target": "", "value": "https://www.youtube.com/results?search_query=bvrit"}, {},
    )
    fake_browser.click_youtube_result.assert_called_once_with(
        "AR Rahman songs", planner=planner, allow_vision=True
    )
    assert fake_browser.close.call_count == 2


def test_parse_youtube_watch_candidates():
    from whisper_telugu.native_chrome import parse_youtube_watch_candidates
    sample = (
        '{"videoRenderer":{"videoId":"dQw4w9WgXcQ","thumbnail":{},"title":{"runs":[{"text":"Naa Ready Official Video"}]}}}'
        '{"videoRenderer":{"videoId":"abc123def45","title":{"runs":[{"text":"Other \\"Clip\\""}]}}}'
    )
    parsed = parse_youtube_watch_candidates(sample)
    assert parsed == [
        ("dQw4w9WgXcQ", "Naa Ready Official Video"),
        ("abc123def45", 'Other "Clip"'),
    ]


def test_native_chrome_vision_click_and_watch_url_fallback():
    chrome = NativeChrome()
    chrome.window = MagicMock()
    chrome.window.rectangle.return_value = SimpleNamespace(left=0, top=0, right=1280, bottom=720)
    planner = MagicMock()
    planner.gemini = "key"
    planner.locate_on_screen.return_value = {"found": True, "x": 350, "y": 400, "title": "Naa Ready Song"}

    with patch.object(chrome, "_ensure_foreground"), patch.object(
        chrome, "screenshot", return_value=b"png"
    ), patch("whisper_telugu.native_chrome.smooth_move") as move, patch(
        "pywinauto.mouse.click"
    ) as click, patch("whisper_telugu.native_chrome.time.sleep"), patch(
        "whisper_telugu.native_chrome.check_abort"
    ):
        clicked = chrome.click_youtube_result("Naa Ready", planner=planner, allow_vision=True)

    assert clicked == "Naa Ready Song"
    move.assert_called_once()
    click.assert_called_once_with(coords=(448, 288))

    # When both vision (disabled) and UIA find nothing, fall back to direct watch URL
    with patch.object(chrome, "_ensure_foreground"), patch.object(
        chrome, "_find_document", return_value=chrome.window
    ), patch.object(
        chrome, "_walk_elements", return_value=[]
    ), patch(
        "whisper_telugu.native_chrome.fetch_best_youtube_watch_url",
        return_value=("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "Naa Ready Full Song"),
    ), patch.object(chrome, "_focus_and_type_address_bar") as nav, patch(
        "whisper_telugu.native_chrome.time.sleep"
    ), patch("whisper_telugu.native_chrome.check_abort"):
        clicked = chrome.click_youtube_result("Naa Ready", timeout=0.05, allow_vision=False)

    assert clicked == "Naa Ready Full Song"
    nav.assert_called_once_with("https://www.youtube.com/watch?v=dQw4w9WgXcQ", press_enter=True)


def test_youtube_candidate_scoring_prefers_matching_video_over_ads_and_nav():
    from whisper_telugu.native_chrome import score_youtube_candidate
    assert score_youtube_candidate("Home", "Naa Ready", 200, 300, 200, 30) < 0
    assert score_youtube_candidate("Sponsored · Buy headphones", "Naa Ready", 220, 400, 320, 40) < 0
    assert score_youtube_candidate("Naa Ready", "Naa Ready", 80, 400, 320, 30) < 0  # header
    assert score_youtube_candidate("Naa Ready", "Naa Ready", 220, 50, 220, 30) < 0  # sidebar
    full = score_youtube_candidate("Naa Ready - Leo | Thalapathy Vijay | Official Lyric Video", "Naa Ready", 240, 360, 420, 36)
    short = score_youtube_candidate("Naa Ready dance #shorts", "Naa Ready", 240, 360, 420, 36)
    unrelated = score_youtube_candidate("Top 10 Cooking Recipes", "Naa Ready", 240, 360, 420, 36)
    assert full > short > unrelated


def test_native_chrome_clicks_best_youtube_result():
    chrome = NativeChrome()
    chrome.window = MagicMock()

    nav = MagicMock()
    nav.element_info.control_type = "Hyperlink"
    nav.element_info.name = "Subscriptions"
    nav.rectangle.return_value = SimpleNamespace(left=20, top=250, right=180, bottom=280, width=lambda: 160, height=lambda: 30)

    ad = MagicMock()
    ad.element_info.control_type = "Hyperlink"
    ad.element_info.name = "Sponsored - Learn More"
    ad.rectangle.return_value = SimpleNamespace(left=320, top=210, right=720, bottom=250, width=lambda: 400, height=lambda: 40)

    song = MagicMock()
    song.element_info.control_type = "Hyperlink"
    song.element_info.name = "Naa Ready Full Video Song | Leo | Anirudh"
    song.rectangle.return_value = SimpleNamespace(left=320, top=320, right=760, bottom=360, width=lambda: 440, height=lambda: 40)

    with patch.object(chrome, "_ensure_foreground"), patch.object(
        chrome, "_find_document", return_value=chrome.window
    ), patch.object(
        chrome, "_walk_elements", return_value=[nav, ad, song]
    ), patch.object(
        chrome, "_click_rect_center"
    ) as click_rect, patch("whisper_telugu.native_chrome.check_abort"):
        clicked = chrome.click_youtube_result("Naa Ready", timeout=2.0)

    assert clicked == "Naa Ready Full Video Song | Leo | Anirudh"
    click_rect.assert_called_once()


def test_gmail_routing_and_open_command():
    from whisper_telugu.assistant import quick_site_url
    assert browser_request("open gmail")
    assert browser_request("check youtube")
    assert quick_site_url("open youtube") == "https://www.youtube.com/"
    assert quick_site_url("go to wikipedia.org") == "https://wikipedia.org"
    assert quick_site_url("open calculator") is None
    assert quick_site_url("open irctc.co.in") is None
    voice = MagicMock()
    fake_browser = MagicMock()
    with patch("whisper_telugu.assistant.make_browser", return_value=fake_browser), patch(
        "whisper_telugu.assistant.wait_for_finish_or_esc", return_value=False
    ):
        handle_command(voice, None, "open gmail")
    fake_browser.start.assert_called_once()
    fake_browser.act.assert_called_once_with(
        {"action": "navigate", "target": "", "value": "https://mail.google.com/"}, {}
    )
    fake_browser.close.assert_called_once()


def test_latched_escape_triggers_abort_and_resets():
    from whisper_telugu import physical
    physical.reset_abort()
    physical._ABORT_REQUESTED = True
    try:
        with pytest.raises(KeyboardInterrupt, match="Escape"):
            physical.check_abort()
        with patch("whisper_telugu.physical._escape_is_down", return_value=False):
            physical.check_abort()
    finally:
        physical.reset_abort()


def test_persistent_session_keeps_chrome_open_for_followups():
    from whisper_telugu.assistant import followup_media_action
    assert followup_media_action("make full screen") == ("fullscreen", "")
    assert followup_media_action("exit full screen") == ("key", "Escape")
    assert followup_media_action("pause") == ("key", "k")
    assert followup_media_action("play video") == ("key", "k")
    assert followup_media_action("next video") == ("key", "Next")
    assert followup_media_action("mute") == ("key", "m")
    assert followup_media_action("scroll down") == ("scroll", "down")
    assert followup_media_action("done") == ("close_session", "")
    assert followup_media_action("play the video below") is None

    voice = MagicMock()
    voice.vision = True
    planner = MagicMock()
    fake_browser = MagicMock()
    fake_browser.is_alive.return_value = True
    fake_browser._current_url.return_value = "https://www.youtube.com/watch?v=3wDiqlTNlfQ"
    fake_browser.click_youtube_result.return_value = "Naa Ready"
    session = {"browser": None}

    with patch("whisper_telugu.assistant.make_browser", return_value=fake_browser):
        handle_command(voice, planner, "play Naa Ready on youtube", session=session)
        assert session["browser"] is fake_browser
        fake_browser.close.assert_not_called()

        handle_command(voice, planner, "make full screen", session=session)
        fake_browser.send_media_key.assert_called_with("f")
        fake_browser.close.assert_not_called()

        handle_command(voice, planner, "pause", session=session)
        fake_browser.send_media_key.assert_called_with("k")
        fake_browser.close.assert_not_called()

        handle_command(voice, planner, "done", session=session)
        fake_browser.close.assert_called_once()
        assert session["browser"] is None


def test_browser_task_visual_click_and_fill_on_active_session():
    from whisper_telugu.assistant import browser_task
    voice = MagicMock()
    voice.vision = True
    planner = MagicMock()
    planner.decide.side_effect = [
        {"action": "click_visual", "target": "", "value": "the video below the player", "message": ""},
        {"action": "done", "target": "", "value": "", "message": "Playing the video below."},
    ]
    planner.locate_on_screen.return_value = {"found": True, "x": 750, "y": 500, "title": "Next Telugu Song"}

    fake_browser = MagicMock()
    fake_browser.is_alive.return_value = True
    fake_browser.blocked_railway = False
    fake_browser.snapshot.return_value = {"url": "https://www.youtube.com/watch?v=123", "title": "YouTube", "text": "", "items": []}
    fake_browser.screenshot.return_value = b"png"
    session = {"browser": fake_browser}

    with patch("whisper_telugu.assistant.time.sleep"), patch("whisper_telugu.assistant.check_abort"):
        browser_task(voice, planner, "play the video below", session=session)

    fake_browser.visual_click.assert_called_once_with(750, 500)
    fake_browser.close.assert_not_called()
    assert session["browser"] is fake_browser


@patch.dict("os.environ", {"ASSISTANT_BACKEND": ""})
def test_planner_auto_uses_fast_gemini_when_key_exists():
    from whisper_telugu.planner import Planner
    with patch("whisper_telugu.planner.gemini_key", return_value="saved-key"):
        planner = Planner()
    assert planner.backend == "gemini"
    assert planner.gemini_model == "gemini-3.1-flash-lite"
    assert planner.gemini_fallback == "gemini-flash-lite-latest"
