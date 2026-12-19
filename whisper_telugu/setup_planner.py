from .planner import CT2_MODEL, LOCAL_MODEL


def main():
    from huggingface_hub import snapshot_download
    snapshot_download("Qwen/Qwen3-1.7B", local_dir=str(LOCAL_MODEL),
                      allow_patterns=["*.json", "*.safetensors", "*.txt", "*.jinja", "*.model"])
    (LOCAL_MODEL / "READY").write_text("Qwen/Qwen3-1.7B\n", encoding="utf-8")
    if not (CT2_MODEL / "model.bin").is_file():
        from ctranslate2.converters import TransformersConverter
        TransformersConverter(str(LOCAL_MODEL)).convert(str(CT2_MODEL), quantization="int8")
    (CT2_MODEL / "READY").write_text("Qwen/Qwen3-1.7B int8\n", encoding="utf-8")
    print(f"Local planner ready at {CT2_MODEL}")


if __name__ == "__main__":
    main()
