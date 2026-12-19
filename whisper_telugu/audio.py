import numpy as np
from scipy import ndimage, signal

SAMPLE_RATE = 16000


def bandpass_speech(audio: np.ndarray, low_hz: float = 85.0, high_hz: float = 7600.0) -> np.ndarray:
    """Remove low-frequency fan/AC/traffic rumble and ultrasonic hiss while preserving speech."""
    audio = np.asarray(audio, dtype=np.float32)
    if len(audio) < 64:
        return audio.copy()
    nyquist = SAMPLE_RATE / 2.0
    high = min(high_hz, nyquist - 100.0)
    sos = signal.butter(4, [low_hz / nyquist, high / nyquist], btype="bandpass", output="sos")
    return signal.sosfiltfilt(sos, audio).astype(np.float32)


def adaptive_threshold(noise_samples, min_threshold: float = 0.011, multiplier: float = 2.5, max_threshold: float = 0.09) -> float:
    """Compute a speech RMS threshold from ambient room noise samples."""
    if not noise_samples:
        return min_threshold
    floor = float(np.median(np.asarray(noise_samples, dtype=np.float32)))
    return float(min(max_threshold, max(min_threshold, floor * multiplier)))


def normalize_speech(audio: np.ndarray, target_peak: float = 0.85, max_gain: float = 6.0) -> np.ndarray:
    """Gently normalize speech level without excessively amplifying silence."""
    audio = np.asarray(audio, dtype=np.float32)
    if not len(audio):
        return audio.copy()
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-4:
        return audio.copy()
    gain = min(max_gain, target_peak / peak)
    if gain <= 1.05:
        return audio.copy()
    return np.clip(audio * gain, -1.0, 1.0).astype(np.float32)


def reduce_noise(audio: np.ndarray, strength: float = 0.72) -> np.ndarray:
    """Bandpass-filter rumble/hiss and apply a smoothed spectral gate for noisy speech."""
    if not 0 <= strength <= 1:
        raise ValueError("strength must be between 0 and 1")
    audio = np.asarray(audio, dtype=np.float32)
    if audio.ndim != 1:
        raise ValueError("audio must be mono")
    if len(audio) < 512 or strength == 0:
        return audio.copy()
    filtered = bandpass_speech(audio)
    _, _, spectrum = signal.stft(filtered, fs=SAMPLE_RATE, nperseg=512, noverlap=384)
    power = np.abs(spectrum) ** 2
    energy = power.mean(axis=0)
    quiet = energy <= np.quantile(energy, 0.20)
    noise = power[:, quiet].mean(axis=1, keepdims=True)
    # Slightly stronger floor suppression in noisy rooms while avoiding metallic artifacts
    gain = np.maximum(0.14, 1 - strength * noise / (power + 1e-10))
    gain = ndimage.uniform_filter(gain, size=(3, 3), mode="nearest")
    _, cleaned = signal.istft(spectrum * gain, fs=SAMPLE_RATE, nperseg=512, noverlap=384)
    result = cleaned[:len(audio)].astype(np.float32)
    return normalize_speech(result)


def add_noise(audio: np.ndarray, rng: np.random.Generator, snr_db: float) -> np.ndarray:
    """Mix white or low-frequency noise at the requested RMS SNR."""
    audio = np.asarray(audio, dtype=np.float32)
    if not len(audio):
        return audio.copy()
    noise = rng.normal(size=len(audio)).astype(np.float32)
    if rng.random() < 0.5:
        noise = signal.lfilter([1.0], [1.0, -0.92], noise).astype(np.float32)
    speech_rms = np.sqrt(np.mean(audio ** 2))
    noise_rms = np.sqrt(np.mean(noise ** 2))
    if speech_rms < 1e-6 or noise_rms < 1e-6:
        return audio.copy()
    mixed = audio + noise * (speech_rms / (noise_rms * 10 ** (snr_db / 20)))
    peak = np.max(np.abs(mixed))
    return (mixed / max(1.0, float(peak))).astype(np.float32)
