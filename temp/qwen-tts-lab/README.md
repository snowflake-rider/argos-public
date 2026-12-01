# Qwen3-TTS 음성 복제 실험

**한국어** · [English](README.en.md)

이 Mac에서 1.7B Base 8-bit MLX 모델을 로컬로 실행한다. 모델 가중치는 Hugging Face
캐시에 있고, 격리된 Python 환경은 `~/.local/share/argos-qwen-tts/.venv`에 있다.
오디오는 로컬에서 처리한다.

이 디렉터리에서:

```sh
./qwen-tts --text '안녕! 오늘도 신나게 출발해 보자. 준비됐으면 나를 따라와!' --verify --include-control
```

기본값은 참조 오디오를 조건으로 쓰는 실제 복제 모드 두 가지를 비교한다.

- `audio-only.wav`: 전사문 없이 화자 임베딩을 추출한다.
- `with-transcript.wav`: 화자 임베딩과 참조 오디오/텍스트를 함께 쓴다.
- `control.wav`(`--include-control` 사용 시): 참조 없이 만든 비교 기준이다.

참조는 `../../doraemon_ko_qwen_reference.wav`다. `reference.txt`는 **확인되지 않은
전사문**이며, 특히 첫 감탄사가 그렇다. audio-only 모드는 이 전사문의 불확실성을
피한다. 다른 참조를 쓰려면:

```sh
./qwen-tts --mode audio-only --ref-audio /path/to/voice.wav --text '새로운 문장입니다.'
./qwen-tts --mode with-transcript --ref-audio /path/to/voice.wav --ref-text-file /path/to/transcript.txt --text '새로운 문장입니다.'
```

실행할 때마다 PCM16 mono WAV, 대상 텍스트, `report.json`이 담긴 새 `outputs/`
디렉터리가 생긴다. 보고서에는 모델 리비전, 런타임, 참조 해시, 생성 시간, 토큰
한도/무음 검사, 선택적 ASR이 기록된다. 화자 임베딩 코사인 값은 상대적인 진단
지표이며, 동일인 일치 비율이 아니다. 귀로 느끼는 유사도는 여전히 참조 파일과 생성
파일을 들어 봐야 판단할 수 있다.

## Windows 음성 에이전트

[windows-agent/README.md](windows-agent/README.md)에는 RTX 5070 / WSL2 버전이
있다. iPhone Safari 녹음과 GPS, Qwen-Agent 식당 검색, 16초 참조를 쓴 음성 응답을
담고 있다. 설치 스크립트와 분리된 CUDA 환경이 들어 있다. Windows 하드웨어 검증은
아직 남아 있으며, 아래의 Mac 복제 실험은 따로 계속 쓸 수 있다.

## 검증된 실행 — 2026-10-12 KST

파일: [outputs/20261012-120245](outputs/20261012-120245/).

대상: “안녕! 오늘도 신나게 출발해 보자. 준비됐으면 나를 따라와!”

| 모드 | 오디오 길이 | 생성 시간 |
| --- | ---: | ---: |
| 오디오만 | 5.36 s | 4.36 s |
| 오디오와 임시 전사문 | 4.32 s | 2.65 s |
| 참조 없는 대조군 | 7.92 s | 2.11 s |

세 WAV 모두 mono 24 kHz PCM16이며, 무음이 아니고, 샘플이 유한하고, 클리핑이 없으며,
600토큰 상한 전에 자연스럽게 끝났다. Whisper large-v3 turbo는 공백과 문장 부호를
빼고 보면 각 출력을 대상 텍스트와 정확히 같게 전사했다. 이는 내용을 확인할 뿐이며,
원래 캐릭터 목소리와 지각적으로 완벽하게 일치한다는 뜻은 아니다. 전체 측정값과
전사문은 그 디렉터리의 `report.json`에 저장되어 있다.

## 16초 참조 비교 — 2026-10-12 KST

파일: [outputs/20261012-125113](outputs/20261012-125113/).

새 참조는 요청한 19–35초 구간이며,
`/Users/alexpereira/Downloads/doraemon_moon_namsook_19-35_qwen_reference.wav`에
저장되어 있다. 짝이 되는 전사문은 `reference-19-35.txt`에 있고, Whisper와 Qwen
ASR로 대조했으며, 고유 이름은 노진구로 정규화했다. 귀로 들어 직접 검증하지는
않았다.

```sh
./qwen-tts --ref-audio /Users/alexpereira/Downloads/doraemon_moon_namsook_19-35_qwen_reference.wav --ref-text-file reference-19-35.txt --mode compare --verify
```

대상 문장, 모델 리비전, 런타임, 언어, 시드(42), temperature(0.7), 토큰 상한(600)은
이전 실행과 같다.

| 모드 | 이전 참조 (4.59 s) | 새 참조 (16 s) |
| --- | ---: | ---: |
| 오디오만 | 5.36 s | 7.68 s |
| 오디오와 전사문 | 4.32 s | 6.56 s |

새 출력 두 개 모두 같은 WAV, 종료, ASR 내용 검사를 통과했다.
`compare-audio-only.wav`와 `compare-with-transcript.wav`는 각각 이전 결과, 1초
무음, 새 결과 순으로 재생된다. 원래 PCM 샘플은 게인 변경 없이 보존된다.
`comparison.json`에는 설정, 원본 보고서, 시간, 해시가 기록된다. 원본 녹음은 길이뿐
아니라 대사와 녹음 조건도 다르므로, 이 비교로 참조 길이만의 효과를 분리할 수는 없다.

Argos 런타임 서비스, 센서, 데이터베이스, iOS 앱은 바뀌지 않는다.

출처: [Qwen 음성 복제](https://github.com/QwenLM/Qwen3-TTS#voice-clone),
[MLX 음성 복제](https://github.com/Blaizzy/mlx-audio/blob/main/docs/guides/voice-cloning.md),
[모델](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-Base-8bit).
