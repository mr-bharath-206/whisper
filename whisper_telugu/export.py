import argparse
from pathlib import Path


def main():
    from peft import PeftModel
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    parser = argparse.ArgumentParser(description="Merge a LoRA adapter into a local Whisper checkpoint")
    parser.add_argument("adapter", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    base = (args.adapter / "base_model.txt").read_text(encoding="utf-8").strip()
    model = WhisperForConditionalGeneration.from_pretrained(base)
    model = PeftModel.from_pretrained(model, str(args.adapter)).merge_and_unload()
    model.config.use_cache = True
    model.save_pretrained(args.output)
    WhisperProcessor.from_pretrained(args.adapter).save_pretrained(args.output)


if __name__ == "__main__":
    main()
