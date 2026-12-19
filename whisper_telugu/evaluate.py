import argparse
import json
import unicodedata
from collections import defaultdict

from .train import read_manifest


def normalize(text):
    text = unicodedata.normalize("NFC", text).lower()
    return " ".join("".join(" " if unicodedata.category(c).startswith("P") else c
                            for c in text).split())


def edit_distance(reference, hypothesis):
    previous = list(range(len(hypothesis) + 1))
    for i, ref in enumerate(reference, 1):
        current = [i]
        for j, hyp in enumerate(hypothesis, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (ref != hyp)))
        previous = current
    return previous[-1]


def main():
    from faster_whisper import WhisperModel
    from faster_whisper.audio import decode_audio
    from .audio import SAMPLE_RATE
    from .transcribe import MODEL_CACHE, transcribe_audio

    parser = argparse.ArgumentParser(description="Evaluate a held-out JSONL manifest")
    parser.add_argument("manifest")
    parser.add_argument("--model", default="small")
    parser.add_argument("--no-denoise", action="store_true")
    args = parser.parse_args()
    rows = read_manifest(args.manifest)
    model = WhisperModel(args.model, device="cpu", compute_type="int8", download_root=MODEL_CACHE)
    totals = defaultdict(lambda: [0, 0, 0, 0, 0])
    for row in rows:
        audio = decode_audio(row["audio"], sampling_rate=SAMPLE_RATE)
        segments, _ = transcribe_audio(model, audio, denoise=not args.no_denoise)
        ref = normalize(row["text"])
        hyp = normalize(" ".join(s.text for s in segments))
        words, predicted = ref.split(), hyp.split()
        chars, predicted_chars = ref.replace(" ", ""), hyp.replace(" ", "")
        counts = [edit_distance(words, predicted), len(words),
                  edit_distance(chars, predicted_chars), len(chars), 1]
        for group in {"all", row.get("group", row["language"])}:
            totals[group] = [a + b for a, b in zip(totals[group], counts)]
    result = {group: {"wer": w / max(1, n), "cer": c / max(1, m), "clips": k}
              for group, (w, n, c, m, k) in totals.items()}
    print(json.dumps(result, indent=2, ensure_ascii=True))


if __name__ == "__main__":
    main()
