from unittest.mock import MagicMock, patch

from PIL import Image

from whisper_telugu.assistant import desktop_task
from whisper_telugu.indicator import (
    _rgba_to_premultiplied_bgra,
    render_banner_image,
    render_cursor_halo,
    render_edge_images,
)
from whisper_telugu.physical import smooth_move_points


def test_premultiplied_bgra_conversion():
    img = Image.new("RGBA", (2, 1))
    img.putpixel((0, 0), (200, 100, 50, 128))
    img.putpixel((1, 0), (255, 0, 0, 0))
    raw = _rgba_to_premultiplied_bgra(img)
    assert len(raw) == 8
    # Pixel 0: premultiplied BGRA (alpha=128)
    b, g, r, a = raw[:4]
    assert a == 128
    assert b < g < r
    assert 20 <= b <= 30 and 45 <= g <= 55 and 95 <= r <= 105
    # Pixel 1: fully transparent -> zeroed color channels
    assert raw[4:] == bytes((0, 0, 0, 0))


def test_edge_images_cover_screen_without_overlap():
    w, h, t = 800, 500, 60
    edges = render_edge_images(w, h, t)
    assert set(edges) == {"top", "bottom", "left", "right"}
    assert edges["top"][2].size == (w, t)
    assert edges["bottom"][2].size == (w, t)
    assert edges["left"][2].size == (t, h - 2 * t)
    assert edges["right"][2].size == (t, h - 2 * t)
    assert edges["top"][2].getpixel((w // 2, 0))[3] > 200
    assert edges["top"][2].getpixel((w // 2, t - 1))[3] == 0
    # Smooth corner glow has bright corner alpha and zero inner corner alpha
    assert edges["top"][2].getpixel((0, 0))[3] == 255
    assert edges["top"][2].getpixel((t - 1, t - 1))[3] == 0


def test_banner_and_cursor_halo_render():
    banner = render_banner_image(scale=1.0)
    assert banner.mode == "RGBA"
    assert banner.width > 200 and banner.height > 40
    assert banner.getpixel((banner.width // 2, banner.height // 2))[3] > 200
    assert banner.getpixel((0, 0))[3] == 0

    halo = render_cursor_halo(scale=1.0)
    assert halo.mode == "RGBA"
    assert halo.width == halo.height and halo.width % 2 == 0
    c = halo.width // 2
    assert halo.getpixel((c, c))[3] > 150
    assert halo.getpixel((0, 0))[3] == 0


def test_smooth_move_points_reaches_target():
    pts = smooth_move_points((10, 20), (210, 120), steps=10)
    assert len(pts) == 10
    assert pts[-1] == (210, 120)
    xs = [p[0] for p in pts]
    assert xs == sorted(xs)


def test_desktop_task_starts_and_closes_indicator():
    voice = MagicMock()
    voice.vision = False
    planner = MagicMock()
    planner.vision_model = ""
    planner.decide.return_value = {"action": "done", "target": "", "value": "", "message": "Done."}
    desktop = MagicMock()
    desktop.snapshot.return_value = {"windows": [], "controls": [], "selected": None}
    indicator = MagicMock()

    with patch("whisper_telugu.assistant.Desktop", return_value=desktop), patch(
        "whisper_telugu.assistant.ControlIndicator", return_value=indicator
    ), patch("whisper_telugu.assistant.check_abort"):
        desktop_task(voice, planner, "Check Notepad")

    indicator.start.assert_called_once()
    indicator.close.assert_called_once()
