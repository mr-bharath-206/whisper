import json
import io
from unittest.mock import patch

import pytest

from whisper_telugu.assistant import browser_request, simple_app_request, train_request, train_task, yes
from whisper_telugu.browser import payment_item, public_url, railway_site, redact, sensitive_item
from whisper_telugu.planner import Planner, ROUTER
from whisper_telugu.travel import travel_details
from whisper_telugu.voice import Voice


def test_sensitive_and_payment_controls():
    assert sensitive_item({"type": "password", "name": ""})
    assert sensitive_item({"name": "Enter OTP"})
    assert payment_item({"name": "Pay ₹ 400"})
    assert payment_item({"name": "Proceed to Payment"})
    assert payment_item({"name": "Card number"})
    assert not payment_item({"name": "Check availability"})


def test_reject_private_and_non_https_urls():
    assert not public_url("http://example.com")
    assert not public_url("https://127.0.0.1")
    assert not public_url("https://user:pass@example.com")
    assert not public_url("file:///C:/Windows")


def test_confirmation_and_redaction():
    assert yes("అవును") and yes("yes")
    assert not yes("no") and not yes("yes but change the date")
    assert "123456" not in redact("code 123456")
    assert "test@example.com" not in redact("test@example.com")


def test_planner_validates_actions():
    raw = json.dumps({"action": "ask", "target": "", "value": "", "message": "Where from?"})
    assert Planner.validate(raw)["action"] == "ask"
    with pytest.raises(RuntimeError):
        Planner.validate('{"action":"pay"}')


def test_train_booking_opens_site_then_asks_from_screen():
    from unittest.mock import MagicMock

    class Voice:
        def __init__(self):
            self.said = []

        def say(self, message):
            self.said.append(message)

        def listen(self):
            return "Hyderabad"

    voice = Voice()
    voice.vision = False
    planner = MagicMock()
    planner.decide.side_effect = [
        {"action": "ask", "target": "", "value": "", "message": "Which station is shown as From?"},
        {"action": "fill", "target": "0", "value": "Hyderabad", "message": ""},
        {"action": "done", "target": "", "value": "", "message": "From station is filled."},
    ]
    browser = MagicMock()
    browser.is_alive.return_value = True
    browser.blocked_railway = False
    browser.snapshot.return_value = {
        "url": "https://www.irctc.co.in/nget/train-search",
        "title": "IRCTC",
        "text": "From To Date",
        "items": [{"id": 0, "tag": "input", "type": "text", "name": "From", "autocomplete": ""}],
    }
    with patch("whisper_telugu.assistant.make_browser", return_value=browser), patch(
        "whisper_telugu.assistant.time.sleep"
    ), patch("whisper_telugu.assistant.check_abort"), patch("whisper_telugu.assistant.webbrowser.open") as opened:
        train_task(voice, "Book a train", planner, session=None)
    browser.act.assert_any_call(
        {"action": "navigate", "target": "", "value": "https://www.irctc.co.in/nget/train-search"}, {}
    )
    assert any("Which station is shown as From?" in line for line in voice.said)
    assert not any("Which station or city are you leaving from?" in line for line in voice.said)
    assert any("will not make the payment" in line for line in voice.said)
    opened.assert_not_called()
    browser.close.assert_called_once()


def test_mixed_journey_details():
    details = travel_details("హైదరాబాద్ నుంచి విజయవాడకి రేపు ట్రైన్ టికెట్ బుక్ చెయ్")
    assert details["origin"] == "హైదరాబాద్"
    assert details["destination"] == "విజయవాడ"
    assert details["date"] == "రేపు"
    assert train_request("Book a train ticket")
    assert not train_request("Check train ticket status")
    assert railway_site("https://www.irctc.co.in/nget")


def test_voice_prompt_accepts_typed_message():
    with patch("builtins.input", return_value="Book a train ticket"):
        assert Voice(speak=False).listen() == "Book a train ticket"


@patch.dict("os.environ", {"ASSISTANT_BACKEND": "gemini"})
def test_gemini_structured_request_with_image():
    response = {"status": "completed", "steps": [{"type": "model_output", "content": [{"type": "text", "text": json.dumps({
        "action": "app", "target": "calculator", "value": "", "message": ""})}]}]}
    with patch("whisper_telugu.planner.gemini_key", return_value="test-key"), patch(
        "whisper_telugu.planner.urllib.request.urlopen", return_value=io.BytesIO(json.dumps(response).encode())
    ) as request:
        action = Planner().decide(ROUTER, "Open calculator", image=b"test-image")
    assert action["action"] == "app"
    payload = json.loads(request.call_args.args[0].data)
    assert payload["input"][1]["mime_type"] == "image/png"


def test_browser_routing():
    assert browser_request("Open Chrome and search for weather")
    assert browser_request("Go to youtube.com")
    assert simple_app_request("open calculator") == "calculator"
