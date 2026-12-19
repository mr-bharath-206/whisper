import argparse
import json
import random
from pathlib import Path

import numpy as np

from .audio import SAMPLE_RATE, add_noise


def read_manifest(path):
    path = Path(path).resolve()
    rows = []
    for line_number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row.get("text"), str) or not row["text"].strip():
            raise ValueError(f"{path}:{line_number}: nonempty text required")
        if row.get("language") not in ("te", "en"):
            raise ValueError(f"{path}:{line_number}: language must be te or en")
        audio = (path.parent / row["audio"]).resolve()
        if not audio.is_file():
            raise FileNotFoundError(audio)
        rows.append({**row, "audio": str(audio)})
    if not rows:
        raise ValueError(f"Empty manifest: {path}")
    return rows


def main():
    import torch
    from peft import LoraConfig, get_peft_model
    from torch.utils.data import DataLoader, Dataset
    from transformers import WhisperForConditionalGeneration, WhisperProcessor
    from faster_whisper.audio import decode_audio

    parser = argparse.ArgumentParser(description="Fine-tune multilingual Whisper with LoRA")
    parser.add_argument("--train", required=True)
    parser.add_argument("--valid", required=True)
    parser.add_argument("--output", default="outputs/adapter")
    parser.add_argument("--base", default="openai/whisper-small")
    parser.add_argument("--device", choices=["cpu", "cuda"], default="cpu")
    parser.add_argument("--epochs", type=int, default=3)
    parser.add_argument("--accumulation", type=int, default=8)
    parser.add_argument("--lr", type=float, default=1e-4)
    parser.add_argument("--noise-prob", type=float, default=0.5)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if args.epochs < 1 or args.accumulation < 1 or not 0 <= args.noise_prob <= 1:
        parser.error("epochs and accumulation must be positive and noise-prob must be in [0, 1]")
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    train_rows, valid_rows = read_manifest(args.train), read_manifest(args.valid)
    if {r["audio"] for r in train_rows} & {r["audio"] for r in valid_rows}:
        parser.error("Training and validation audio paths overlap")
    processor = WhisperProcessor.from_pretrained(args.base)
    model = WhisperForConditionalGeneration.from_pretrained(args.base)
    if not model.config.vocab_size > 51864:
        raise ValueError("Use a multilingual Whisper checkpoint")
    model.config.use_cache = False
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
    model = get_peft_model(model, LoraConfig(
        r=8, lora_alpha=16, lora_dropout=0.05, target_modules=["q_proj", "v_proj"],
        bias="none",
    )).to(args.device)
    rng = np.random.default_rng(args.seed)

    class Clips(Dataset):
        def __init__(self, rows, augment):
            self.rows, self.augment = rows, augment

        def __len__(self):
            return len(self.rows)

        def __getitem__(self, index):
            row = self.rows[index]
            audio = decode_audio(row["audio"], sampling_rate=SAMPLE_RATE)
            if not 0 < len(audio) <= 30 * SAMPLE_RATE:
                raise ValueError(f"Clip must be 0–30 seconds: {row['audio']}")
            if self.augment and rng.random() < args.noise_prob:
                audio = add_noise(audio, rng, float(rng.uniform(5, 25)))
            features = processor.feature_extractor(audio, sampling_rate=SAMPLE_RATE,
                                                   return_tensors="pt").input_features[0]
            tokenizer = processor.tokenizer
            tokenizer.set_prefix_tokens(language=row["language"], task="transcribe", predict_timestamps=False)
            labels = tokenizer(row["text"]).input_ids
            if len(labels) > model.config.max_target_positions:
                raise ValueError(f"Transcript too long: {row['audio']}")
            return features, torch.tensor(labels[1:], dtype=torch.long)

    def collate(batch):
        features, labels = zip(*batch)
        return torch.stack(features), torch.nn.utils.rnn.pad_sequence(labels, batch_first=True, padding_value=-100)

    train = DataLoader(Clips(train_rows, True), batch_size=1, shuffle=True, collate_fn=collate)
    valid = DataLoader(Clips(valid_rows, False), batch_size=1, collate_fn=collate)
    optimizer = torch.optim.AdamW((p for p in model.parameters() if p.requires_grad), lr=args.lr)
    output = Path(args.output)
    output.mkdir(parents=True, exist_ok=True)
    best = float("inf")
    for epoch in range(args.epochs):
        model.train()
        optimizer.zero_grad(set_to_none=True)
        total = 0.0
        for step, (features, labels) in enumerate(train):
            group_start = (step // args.accumulation) * args.accumulation
            group_size = min(args.accumulation, len(train) - group_start)
            loss = model(input_features=features.to(args.device), labels=labels.to(args.device)).loss
            total += loss.detach().item()
            (loss / group_size).backward()
            if (step + 1) % args.accumulation == 0 or step + 1 == len(train):
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
                optimizer.zero_grad(set_to_none=True)
        model.eval()
        val_loss = 0.0
        with torch.no_grad():
            for features, labels in valid:
                val_loss += model(input_features=features.to(args.device), labels=labels.to(args.device)).loss.item()
        val_loss /= len(valid)
        print(f"epoch={epoch + 1} train_loss={total / len(train):.4f} valid_loss={val_loss:.4f}", flush=True)
        if val_loss < best:
            best = val_loss
            model.save_pretrained(output)
            processor.save_pretrained(output)
            (output / "base_model.txt").write_text(args.base, encoding="utf-8")


if __name__ == "__main__":
    main()
