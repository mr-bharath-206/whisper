"""Test the local vision planner with a synthetic page. No mouse input is sent."""

import io
import json

from PIL import Image, ImageDraw, ImageFont

from .planner import BROWSER, Planner, SCHEMA, SYSTEM


def main():
    planner = Planner()
    if not planner.vision_model:
        raise SystemExit("The local vision model is not available in Ollama.")
    image = Image.new("RGB", (800, 450), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 24)
    except OSError:
        font = ImageFont.load_default()
    draw.rectangle((80, 90, 540, 145), outline="black", width=2)
    draw.rectangle((560, 90, 710, 145), fill="navy")
    draw.text((580, 102), "Search", fill="white", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    context = json.dumps({
        "goal": "Click the Search button.",
        "page": {"title": "Test page", "items": [
            {"id": 0, "tag": "input", "name": "Search query"},
            {"id": 1, "tag": "button", "name": "Search"}
        ]}
    })
    allowed = ["ask", "click", "fill", "select", "search", "navigate", "new_tab", "switch_tab", "close_tab",
               "scroll", "back", "press", "handoff", "done"]
    schema = {**SCHEMA, "properties": {**SCHEMA["properties"], "action": {"type": "string", "enum": allowed}}}
    raw = planner.vision_decide([{"role": "system", "content": SYSTEM + BROWSER},
                                 {"role": "user", "content": context}], schema, buffer.getvalue())
    print("Synthetic response:", repr(raw), flush=True)
    action = planner.validate(raw, allowed)
    print(json.dumps(action, ensure_ascii=False))
    if action["action"] != "click" or action["target"] != "1":
        raise SystemExit("The model did not select the expected button.")
    print("Local vision planning passed. No mouse or keyboard input was sent.")


if __name__ == "__main__":
    main()
