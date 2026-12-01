# Qwen3-TTS voice clone experiment

[한국어](README.md) · **English**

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

## Windows voice agent

[windows-agent/README.md](windows-agent/README.md) contains the RTX 5070 / WSL2
version: iPhone Safari recording and GPS, Qwen-Agent restaurant search, and
voice replies using the 16-second reference. It includes setup scripts and
separate CUDA environments. Windows hardware validation is still pending;
the Mac clone experiment below remains independently usable.

## Verified run — 2026-10-12 KST

Files: [outputs/20261012-120245](outputs/20261012-120245/).

Target: “안녕! 오늘도 신나게 출발해 보자. 준비됐으면 나를 따라와!”

| Mode | Audio duration | Generation time |
| --- | ---: | ---: |
| Audio only | 5.36 s | 4.36 s |
| Audio and provisional transcript | 4.32 s | 2.65 s |
| No-reference control | 7.92 s | 2.11 s |

All three WAVs are mono 24 kHz PCM16, non-silent, with finite samples, zero
clipping and natural termination before the 600-token cap. Whisper large-v3
turbo transcribed each output to the target text exactly after removing
spaces and punctuation. This checks content; it does not establish a perfect
perceptual match to the original character voice. Full measurements and
transcriptions are saved in that directory's `report.json`.

## 16-second reference comparison — 2026-10-12 KST

Files: [outputs/20261012-125113](outputs/20261012-125113/).

The new reference is the requested 19–35 s excerpt, stored at
`/Users/alexpereira/Downloads/doraemon_moon_namsook_19-35_qwen_reference.wav`.
Its matching transcript is in `reference-19-35.txt`, checked against Whisper
and Qwen ASR, with the proper name normalized to 노진구. It has not been
manually verified by listening.

```sh
./qwen-tts --ref-audio /Users/alexpereira/Downloads/doraemon_moon_namsook_19-35_qwen_reference.wav --ref-text-file reference-19-35.txt --mode compare --verify
```

The target sentence, model revision, runtime, language, seed (42), temperature
(0.7), and token cap (600) match the previous run.

| Mode | Previous reference (4.59 s) | New reference (16 s) |
| --- | ---: | ---: |
| Audio only | 5.36 s | 7.68 s |
| Audio and transcript | 4.32 s | 6.56 s |

Both new outputs passed the same WAV, termination, and ASR content checks.
`compare-audio-only.wav` and `compare-with-transcript.wav` each play the
previous result, one second of silence, then the new result. Original PCM
samples are preserved without gain changes. `comparison.json` records the
settings, source reports, timing, and hashes. The source recordings differ
in dialogue and recording conditions as well as duration, so this comparison
does not isolate the effect of reference length alone.

No Argos runtime service, sensor, database, or iOS app is changed.

Sources: [Qwen voice cloning](https://github.com/QwenLM/Qwen3-TTS#voice-clone),
[MLX voice cloning](https://github.com/Blaizzy/mlx-audio/blob/main/docs/guides/voice-cloning.md),
[model](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit).
