import json

import numpy as np
import pytest

from whisper_telugu.audio import add_noise, reduce_noise
from whisper_telugu.evaluate import edit_distance, normalize
from whisper_telugu.train import read_manifest


def test_denoise_preserves_shape_and_finiteness():
    audio = np.random.default_rng(0).normal(0, 0.1, 16001).astype(np.float32)
    result = reduce_noise(audio)
    assert result.shape == audio.shape
    assert np.isfinite(result).all()
    assert np.array_equal(reduce_noise(audio, 0), audio)


def test_noise_is_repeatable_and_bounded():
    audio = np.full(16000, 0.1, dtype=np.float32)
    a = add_noise(audio, np.random.default_rng(1), 10)
    b = add_noise(audio, np.random.default_rng(1), 10)
    assert np.array_equal(a, b)
    assert np.max(np.abs(a)) <= 1.00001
    assert not np.array_equal(a, audio)


def test_unicode_metrics():
    assert normalize("నమస్తే, Hello!") == "నమస్తే hello"
    assert edit_distance("hello world".split(), "hello there".split()) == 1


def test_manifest_paths(tmp_path):
    (tmp_path / "clip.wav").touch()
    manifest = tmp_path / "manifest.jsonl"
    manifest.write_text(json.dumps({"audio": "clip.wav", "text": "Hello", "language": "en"}), encoding="utf-8")
    assert read_manifest(manifest)[0]["audio"] == str(tmp_path / "clip.wav")
    manifest.write_text(json.dumps({"audio": "clip.wav", "text": "Hello", "language": "xx"}), encoding="utf-8")
    with pytest.raises(ValueError):
        read_manifest(manifest)
