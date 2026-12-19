import base64
import io
import json
from unittest.mock import patch
from PIL import Image

from whisper_telugu.planner import DEFAULT_VISION_MODEL, Planner, BROWSER


@patch.dict("os.environ", {"ASSISTANT_BACKEND": "local"})
def test_local_vision_sends_image_only_to_ollama():
    action = {"action": "click", "target": "2", "value": "", "message": ""}
    image = io.BytesIO()
    Image.new("RGB", (1200, 800), "white").save(image, format="PNG")
    with patch("whisper_telugu.planner.ollama_has_model", return_value=True), patch(
        "whisper_telugu.planner.gemini_key"
    ) as cloud_key, patch("whisper_telugu.planner.urllib.request.urlopen",
                          return_value=io.BytesIO(json.dumps({"message": {"content": json.dumps(action)}}).encode())) as request:
        planner = Planner()
        assert planner.vision_model == DEFAULT_VISION_MODEL
        assert planner.decide(BROWSER, "Click the search button", image=image.getvalue()) == action
        sent = request.call_args.args[0]
        body = json.loads(sent.data)
        assert sent.full_url == "http://127.0.0.1:11434/api/chat"
        resized = Image.open(io.BytesIO(base64.b64decode(body["messages"][-1]["images"][0])))
        assert resized.size == (768, 512)
        assert body["format"]["properties"]["action"]["enum"]
        cloud_key.assert_not_called()
