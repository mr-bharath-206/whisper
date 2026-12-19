import argparse
import json
import sys
from pathlib import Path

from .audio import SAMPLE_RATE, reduce_noise

MODEL_CACHE = str(Path(__file__).resolve().parent.parent / "models")


BILINGUAL_PROMPT = (
    "నమస్తే, open Chrome, open Gmail, search YouTube, play song, pause, "
    "full screen, next video, Hyderabad weather, Telugu మరియు English mixed commands."
)


def transcribe_audio(model, audio, language="auto", denoise=True):
    if denoise:
        audio = reduce_noise(audio)
    segments, info = model.transcribe(
        audio,
        language=None if language == "auto" else language,
        task="transcribe",
        multilingual=language == "auto",
        initial_prompt=BILINGUAL_PROMPT if language == "auto" else None,
        beam_size=5,
        vad_filter=True,
        vad_parameters={"threshold": 0.45, "min_silence_duration_ms": 450, "speech_pad_ms": 250},
        no_speech_threshold=0.65,
        condition_on_previous_text=False,
    )
    return list(segments), info


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Transcribe Telugu, English and mixed speech")
    parser.add_argument("audio", type=Path)
    parser.add_argument("--model", default="small", help="faster-whisper model name or CTranslate2 directory")
    parser.add_argument("--language", choices=["auto", "te", "en"], default="auto")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--compute-type", default="int8")
    parser.add_argument("--no-denoise", action="store_true")
    parser.add_argument("--json", action="store_true", help="Emit timestamped JSON")
    args = parser.parse_args()
    if not args.audio.is_file():
        parser.error(f"Audio file not found: {args.audio}")

    from faster_whisper import WhisperModel
    from faster_whisper.audio import decode_audio

    audio = decode_audio(str(args.audio), sampling_rate=SAMPLE_RATE)
    if not len(audio):
        parser.error("Audio file contains no samples")
    model = WhisperModel(args.model, device=args.device, compute_type=args.compute_type, download_root=MODEL_CACHE)
    segments, info = transcribe_audio(model, audio, args.language, not args.no_denoise)
    rows = [{"start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()}
            for s in segments]
    if args.json:
        print(json.dumps({"language": info.language, "segments": rows}, ensure_ascii=False, indent=2))
    else:
        print(" ".join(s["text"] for s in rows))


if __name__ == "__main__":
    main()
