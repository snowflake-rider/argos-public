# Qwen3-TTS voice clone experiment

Runs the 1.7B Base 8-bit MLX model locally on this Mac. Model weights are in
the Hugging Face cache; the isolated Python environment is in
`~/.local/share/argos-qwen-tts/.venv`. Audio is processed locally.

From this directory:

```sh
./qwen-tts --text '안녕! 오늘도 신나게 출발해 보자. 준비됐으면 나를 따라와!' --verify --include-control
```

The default compares two real reference-conditioned cloning modes:

- `audio-only.wav`: extracts the speaker embedding, without requiring a transcript.
- `with-transcript.wav`: uses the speaker embedding and reference audio/text together.
- `control.wav` (with `--include-control`): no reference, as a comparison baseline.

The reference is `../../doraemon_ko_qwen_reference.wav`. `reference.txt` is an
**unconfirmed transcription**, especially the first interjection. The audio-only
mode avoids this transcript uncertainty. To provide a different reference:

```sh
./qwen-tts --mode audio-only --ref-audio /path/to/voice.wav --text '새로운 문장입니다.'
./qwen-tts --mode with-transcript --ref-audio /path/to/voice.wav --ref-text-file /path/to/transcript.txt --text '새로운 문장입니다.'
```

Each run creates a new `outputs/` directory with PCM16 mono WAVs, the target
text, and `report.json`. The report records model revision, runtime, reference
hash, generation time, token-limit/silence checks, and optional ASR. Speaker
embedding cosine values are relative diagnostics, not identity percentages.
Audible likeness still needs listening to the reference and generated files.

No Argos runtime service, sensor, database, or iOS app is changed.

Sources: [Qwen voice cloning](https://github.com/QwenLM/Qwen3-TTS#voice-clone),
[MLX voice cloning](https://github.com/Blaizzy/mlx-audio/blob/main/docs/guides/voice-cloning.md),
[model](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit).
