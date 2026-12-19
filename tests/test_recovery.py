import io
import json
import urllib.error
from unittest.mock import patch

import pytest

from whisper_telugu.assistant import direct_search
from whisper_telugu.physical import literal_keys
from whisper_telugu.planner import GeminiUnavailable, Planner, ROUTER


def response():
    action = {"action": "app", "target": "calculator", "value": "", "message": ""}
    return io.BytesIO(json.dumps({"status": "completed", "steps": [
        {"type": "model_output", "content": [{"type": "text", "text": json.dumps(action)}]}
    ]}).encode())


def error(code):
    return urllib.error.HTTPError("https://example.com", code, "test", {}, None)


@patch.dict("os.environ", {"ASSISTANT_BACKEND": "gemini"})
def test_503_retries_then_uses_fallback():
    with patch("whisper_telugu.planner.gemini_key", return_value="test"), patch(
        "whisper_telugu.planner.urllib.request.urlopen", side_effect=[error(503), error(503), response()]
    ) as request, patch("whisper_telugu.planner.time.sleep"):
        planner = Planner()
        assert planner.decide(ROUTER, "Open calculator")["action"] == "app"
        models = [json.loads(call.args[0].data)["model"] for call in request.call_args_list]
        assert models == [models[0], models[0], planner.gemini_fallback]
        assert planner.gemini_model == planner.gemini_fallback


@patch.dict("os.environ", {"ASSISTANT_BACKEND": "gemini"})
def test_auth_failure_is_not_retried():
    with patch("whisper_telugu.planner.gemini_key", return_value="test"), patch(
        "whisper_telugu.planner.urllib.request.urlopen", side_effect=error(401)
    ) as request:
        with pytest.raises(RuntimeError, match="401"):
            Planner().decide(ROUTER, "Open calculator")
        assert request.call_count == 1


@patch.dict("os.environ", {"ASSISTANT_BACKEND": "gemini"})
def test_exhausted_cloud_raises_without_local_model():
    with patch("whisper_telugu.planner.gemini_key", return_value="test"), patch(
        "whisper_telugu.planner.urllib.request.urlopen", side_effect=error(503)
    ), patch("whisper_telugu.planner.time.sleep"):
        planner = Planner()
        planner.ct2_model = planner.hf_model = None
        with pytest.raises(GeminiUnavailable):
            planner.decide(ROUTER, "Open calculator")


@pytest.mark.parametrize(("command", "query"), [
    ("Open Chrome and search for Hyderabad weather", "Hyderabad weather"),
    ("search for", ""),
    ("search in Chrome", ""),
    ("Hyderabad search chey", "Hyderabad"),
    ("సెర్చ్ చేయి హైదరాబాద్ వాతావరణం", "హైదరాబాద్ వాతావరణం"),
    ("search for trains then book a ticket", None),
    ("searchlight", None),
])
def test_direct_search(command, query):
    assert direct_search(command) == query


def test_literal_keys_cannot_trigger_shortcuts():
    assert literal_keys("a+^%~(){}") == "a{+}{^}{%}{~}{(}{)}{{}{}}"
    with pytest.raises(ValueError):
        literal_keys("hello\n")
