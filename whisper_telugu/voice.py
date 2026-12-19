import os
import subprocess
import sys

import numpy as np

from .audio import SAMPLE_RATE, adaptive_threshold


class Voice:
    def __init__(self, model=None, text=False, speak=True, on_say=None):
        self.model = model
        self.text = text
        self.speak = speak and sys.platform == "win32"
        self.on_say = on_say

    def say(self, message):
        print(f"\nAssistant: {message}", flush=True)
        if self.on_say:
            try:
                self.on_say(message)
            except Exception:
                pass
        if self.speak:
            env = {**os.environ, "VOICE_ASSISTANT_TEXT": message}
            script = "$v = New-Object -ComObject SAPI.SpVoice; $v.Speak($env:VOICE_ASSISTANT_TEXT) | Out-Null"
            try:
                subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                               env=env, check=True, timeout=90, capture_output=True)
            except (OSError, subprocess.SubprocessError):
                self.speak = False

    def listen_mic(self, stop_event=None, on_level=None, max_seconds=18.0):
        """Record Telugu/English/mixed speech with adaptive noise-floor calibration."""
        import sounddevice as sd
        from .transcribe import transcribe_audio

        blocksize = 1600  # 100 ms per block at 16 kHz
        max_blocks = max(20, int(max_seconds * 10))
        calib_blocks = 4  # ~0.4 s ambient noise calibration
        noise_samples = []
        threshold = 0.011
        frames = []
        speech = False
        silence = 0

        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=blocksize) as stream:
            for index in range(max_blocks):
                if stop_event is not None and stop_event.is_set():
                    break
                block, _ = stream.read(blocksize)
                block = block[:, 0].copy()
                frames.append(block)
                rms = float(np.sqrt(np.mean(block ** 2)))
                if index < calib_blocks:
                    noise_samples.append(rms)
                    if index == calib_blocks - 1:
                        threshold = adaptive_threshold(noise_samples)
                    continue
                if on_level:
                    try:
                        level = min(1.0, max(0.0, (rms - threshold * 0.4) / max(0.03, threshold * 4.0)))
                        on_level(level)
                    except Exception:
                        pass
                if rms >= threshold:
                    speech, silence = True, 0
                elif speech:
                    silence += 1
                # Stop cleanly ~1.1s after user finishes speaking, or ~5s if no speech starts
                if (speech and silence >= 11) or (not speech and index >= 50):
                    break

        if on_level:
            try:
                on_level(0.0)
            except Exception:
                pass
        if not frames or not speech or (stop_event is not None and stop_event.is_set()):
            return ""
        audio = np.concatenate(frames)
        if not speech and float(np.sqrt(np.mean(audio ** 2))) < threshold * 0.7:
            return ""
        segments, _ = transcribe_audio(self.model, audio, language="auto", denoise=True)
        return " ".join(s.text.strip() for s in segments).strip()

    def listen(self):
        if self.text:
            return input("You: ").strip()
        typed = input("Type a message and press Enter, or press Enter to speak: ").strip()
        if typed:
            return typed
        print("Listening (Telugu / English)...", flush=True)
        result = self.listen_mic()
        if not result:
            print("No speech detected.")
            return ""
        print(f"You: {result}", flush=True)
        return result
