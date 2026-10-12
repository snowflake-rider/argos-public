# 한 끼 찾아줘 — RTX 5070 / WSL2

iPhone에서 “근처 식당 다섯 개 찾아줘”라고 말하면, Windows가 음성을
인식하고 Qwen-Agent로 주변 지역을 웹 검색한 뒤 **19–35초에서 잘라 둔
16초 참조 WAV의 목소리**로 답합니다. Safari 화면에 식당 이름과 검색
출처 링크도 나옵니다. **검색용 API 키는 필요하지 않습니다.**

```text
iPhone 녹음 + GPS
  → HTTPS API
  → Qwen3-ASR 0.6B
  → Qwen3 4B Q4 + Qwen-Agent → 지역명 확인 + 웹 검색
  → Qwen3-TTS 1.7B Base + assets/reference-19-35.wav
  → iPhone에서 답변 재생 + 식당 목록
```

**현재 검증 범위:** Mac에서 서버·실제 Qwen-Agent 패키지의 도구 호출·화면
테스트를 완료했습니다. Linux x86_64/Python 3.12 CUDA 의존성도 해결했습니다.
RTX 5070의 실제 추론과 실물 iPhone 녹음은 아직 확인하지
않았습니다. 이 ZIP에는 실행 코드와 참조 음성이 들어 있으며, 모델은 설치 시
공식 저장소에서 다운로드합니다. 가짜 식당이나 미리 만든 응답을 반환하는
운영 모드는 없습니다.

## 1. Windows 준비

- Windows의 최신 NVIDIA 드라이버와 WSL2 Ubuntu 24.04, Python 3.12.
- WSL에서 `nvidia-smi`로 GPU가 보여야 합니다. 명령을 찾지 못하면
  `/usr/lib/wsl/lib/nvidia-smi`도 확인합니다.
- WSL 안에는 Linux NVIDIA 디스플레이 드라이버를 설치하지 않습니다.
- 초기 설치에는 여러 GB의 패키지·모델 다운로드와 충분한 디스크 공간이
  필요합니다. Windows PC는 요청을 받을 동안 켜 두세요.

ZIP을 Windows에서 풀고 **폴더 전체를 WSL의 홈 디렉터리**로 복사합니다.
아래 명령은 복사한 `qwen-voice-agent` 폴더 안에서 실행합니다.
Windows `/mnt/c` 경로보다 WSL 홈에 두는 것이 모델 로딩에 적합합니다.

```bash
cd ~/qwen-voice-agent
bash scripts/setup.sh
```

설치 스크립트는 ffmpeg/sox, 세 개의 가상환경, 전용 Ollama 실행 파일을
준비하고 CUDA 동작을 검사합니다. ASR과 TTS 모델도 미리 다운로드합니다.
Qwen 대화 모델은 `start.sh`의 첫 실행에서 받습니다.

검색 서비스 가입이나 API 키 입력 과정은 없습니다. 설치 시 생성되는
`VOICE_ACCESS_TOKEN`은 개인 서버에 iPhone을 연결할 때 쓰는 연결 키입니다.

## 2. iPhone HTTPS 연결

Safari의 마이크와 위치 기능에는 **신뢰할 수 있는 HTTPS**가 필요합니다.
아래 두 경로 중 사용하는 네트워크에 맞는 하나를 선택합니다.

### 이미 Windows와 iPhone에서 Tailscale을 쓰는 경우

외부 LTE/5G에서도 같은 tailnet을 통해 쓸 수 있는 경로입니다. 이 패키지는
새 VPN 클라이언트나 네트워크 설정을 자동 설치하지 않습니다.

WSL 터미널에서:

```bash
bash scripts/start.sh --http-local
```

Windows PowerShell에서 `http://localhost:8443`에 페이지가 열리는지 먼저
확인한 뒤, 기존 Tailscale을 사용하는 경우 다음 명령으로 HTTPS를 연결합니다.
기존 Serve 설정이 있다면 `tailscale serve status`로 확인하고 충돌을 피하세요.

```powershell
tailscale serve status
tailscale serve --bg --https=8443 http://127.0.0.1:8443
```

Tailscale이 표시하는 `https://PC이름.tailnet이름.ts.net:8443` 주소를 iPhone
Safari에서 엽니다. HTTPS 인증서 설정이 안 된 tailnet이면 명령이 안내하는
관리자 설정이 필요합니다. 이 경로는 아래의 로컬 인증서 설치와 LAN 포트
전달을 사용하지 않습니다. 중단은 `tailscale serve --https=8443 off`입니다.

### 같은 Wi-Fi에서 직접 연결하는 경우

1. Windows에서 `ipconfig`로 PC의 LAN IPv4를 확인합니다. 아래 예시의
   `192.168.1.20`을 **실제 Windows 주소**로 바꿉니다.

2. WSL에서 HTTPS 인증서를 만들고 서버를 시작합니다.

   ```bash
   .venv/bin/python scripts/create-cert.py --host 192.168.1.20
   bash scripts/start.sh
   ```

3. Windows **관리자 PowerShell**에서 Windows 쪽 압축 해제 폴더로 이동하여
   아래를 실행합니다. `-Distro`는 `wsl -l -v`에서 확인한 이름입니다.
   이 명령은 지정 주소의 8443 포트만 WSL로 전달하고, Windows의 **Private
   네트워크 / 같은 서브넷**에만 해당 방화벽 규칙을 추가합니다.

   ```powershell
   .\scripts\connect-iphone.ps1 -ListenAddress 192.168.1.20 -Distro Ubuntu-24.04
   ```

4. WSL의 `var/tls/qwen-voice-ca.cer` **파일 하나만** iPhone에 옮겨 엽니다.
   프로파일을 설치하고, **설정 → 일반 → 정보 → 인증서 신뢰 설정**에서
   `Qwen Voice Local CA`의 전체 신뢰를 켭니다. `ca.key`, `server.key`는 PC에
   둡니다. 이 CA는 개인 서버의 HTTPS에만 쓰며 공개 배포 파일에는 넣지 않습니다.

5. 같은 Wi-Fi의 Safari에서 `https://192.168.1.20:8443`을 엽니다.
   인증서 경고가 남으면 주소·인증서 신뢰 설정을 확인하세요. 경고를 우회한
   상태를 마이크가 동작하는 상태로 간주하지 않습니다.

WSL 주소가 바뀌면 PowerShell 명령을 다시 실행합니다. Windows LAN 주소가
바뀌면 새 주소로 인증서를 다시 만들고 전달 설정도 갱신합니다. 기존 CA는
유지하므로 iPhone에서 CA를 재설치할 필요는 없습니다.

이 LAN 경로를 제거하려면 같은 PowerShell 명령에 `-Remove`를 추가합니다.
인터넷 공유기의 포트 포워딩은 이 구성에 필요하지 않습니다.

## 3. 말하기

WSL에서 다음 명령으로 **iPhone 연결 키**를 확인합니다.

```bash
.venv/bin/python scripts/configure.py --show-token
```

Safari 화면 오른쪽 위 **연결 설정**에 이 값을 넣습니다. 연결 키는 현재
탭의 세션 저장소에만 보관됩니다.

마이크 버튼을 누르고 위치와 마이크 권한을 허용한 다음,
**“근처 식당 다섯 개 찾아줘”**라고 말하세요. 버튼을 다시 누르면 전송됩니다.
음성인식 → 검색 → 음성합성 상태가 표시되고, **답변 듣기**로 복제 목소리를
재생할 수 있습니다. Safari의 자동 재생 제한 때문에 첫 재생은 직접 누릅니다.
글로 요청하는 입력창도 같은 검색·음성합성 흐름을 사용합니다.

- 입력은 최대 30초/8MB, 글은 300자입니다. AAC 인코딩 패딩은 0.1초 허용합니다.
- 현재 GPS를 Photon/OpenStreetMap으로 지역명으로 바꾼 뒤, 그 지역의
  식당을 웹 검색합니다. 검색 근거가 있는 식당을 최대 5곳 안내합니다.
- 웹 검색은 거리순 장소 목록이 아닙니다. 정확한 거리·도보 시간·평점·
  영업 여부는 생성하지 않습니다. 방문 전 출처에서 위치와 영업 여부를 확인하세요.
- 현재 버전의 도구는 “현재 위치 주변 식당 5곳” 전용입니다. 가격·메뉴·영업 중
  필터 등은 구현되어 있지 않아 보장하지 않습니다.
- 모델은 GPU를 순서대로 사용하고 작업마다 메모리를 반환합니다. 두 명의
  동시 요청은 받지 않습니다. 최초 로딩과 음성합성 지연은 PC에서 측정해야 합니다.
- 실제 Qwen-Agent가 검색 도구를 호출하고 검색 결과에서 식당을 고릅니다.
  결과에 없는 이름이나 출처를 제거한 다음, 화면과 같은 목록을 음성으로 읽습니다.
- 무료 웹 검색이 차단되거나 응답하지 않으면 오류를 표시합니다. CAPTCHA를
  우회하거나 가짜 목록으로 채우지 않습니다. 잠시 후 다시 시도할 수 있습니다.

## 확인과 문제 해결

서버를 켠 상태에서 두 번째 WSL 터미널을 열어:

```bash
.venv/bin/python scripts/doctor.py
```

`ready: true`는 설치·CUDA·모델 서버 연결 검사 통과이며, 실시간 검색과 실제
TTS 완료를 대신하지 않습니다. 실제 처리는 아래 명령으로 별도 확인합니다.
좌표는 자신이 검색할 실제 위치로 넣습니다.

```bash
.venv/bin/python scripts/smoke.py --latitude 37.5 --longitude 127.0 --text '근처 식당 다섯 개 찾아줘'
# 음성인식까지 포함하려면 직접 녹음한 파일을 지정합니다.
.venv/bin/python scripts/smoke.py --latitude 37.5 --longitude 127.0 --audio /path/to/request.m4a
```

`--http-local`로 시작했다면 smoke 명령에 `--url http://127.0.0.1:8443`을
추가합니다. 성공 시 생성 WAV가 `var/smoke-answer.wav`에 저장됩니다.

검색 없이 목소리만 먼저 확인하려면:

```bash
.venv-tts/bin/python workers/tts.py --text-file assets/voice-test.txt --output var/voice-test.wav --reference assets/reference-19-35.wav --reference-text assets/reference-19-35.txt
```

이 문장은 Mac 비교 때 쓴 “안녕! 오늘도 신나게 출발해 보자. 준비됐으면 나를
따라와!”입니다. CUDA의 원본 BF16 모델은 Mac MLX 8bit 실행과 샘플이 달라질
수 있으므로, Windows에서 목소리와 속도를 다시 비교하세요.

GPU/추론 실패 시 위 worker 명령을 WSL 터미널에서 직접 실행하면 원래 오류를
확인할 수 있습니다. 웹 API는 내부 경로·키가 노출되지 않도록 오류를 요약합니다.
서버 종료는 실행 중인 터미널에서 **Ctrl-C**입니다. 이 런처가 시작한 전용
Ollama만 함께 종료하며 기존 Argos 서비스와 다른 Ollama는 건드리지 않습니다.

## 데이터와 파일

음성·LLM·TTS 처리는 Windows 안에서 합니다. 지역명 확인 때 현재 좌표를
Photon에 보내고, 웹 검색에는 지역명과 식당 검색어를 보냅니다. 전체 GPS 이동
기록을 사용하지 않습니다. 입력 녹음은 인식 후 지우고, 실패한 입력은
요청 종료 때 지웁니다. 생성 음성과 결과는 완료 후 15분간 보관하며 정리 주기
1분 이내에 삭제됩니다. 서버가 꺼져 있는 동안에는 정리가 실행되지 않아 다음
실행에서 정리됩니다. 진행 중 대화 기록은 영구 DB에 저장하지 않습니다.

Photon은 개인용 요청에 사용하는 공개 서비스입니다. 호출을 제한하고 지역명을
짧게 캐시합니다. 많은 사용자에게 배포할 때는 자체 Photon 서버 등으로
`PHOTON_URL`을 변경하세요. [Photon 이용 안내](https://github.com/komoot/photon#demo-server).
지역명 데이터: [© OpenStreetMap contributors](https://www.openstreetmap.org/copyright).
검색 엔진은 `.env`의 `WEB_SEARCH_BACKEND`로 선택합니다.

| 파일/폴더 | 역할 |
|---|---|
| `voice_agent/app.py` | 인증·업로드·작업 조회·WAV 전달 |
| `voice_agent/pipeline.py` | GPU 단계 순차 실행과 시간 제한 |
| `voice_agent/agent.py`, `places.py` | Qwen-Agent 도구 호출·지역명 확인·웹 검색·출처 검증 |
| `workers/` | 공식 CUDA ASR/TTS 모델 실행 |
| `web/` | Safari 녹음·GPS·목록·재생 |
| `assets/reference-19-35.*` | 사용자 제공 16초 목소리와 일치하는 대사 |
| `var/` | 로컬 인증서·임시 작업·검증 출력, 배포 ZIP에서 제외 |
| `.env` | 개인 키, 배포 ZIP에서 제외 |

## 개발 검증

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest -q
node --test web/app.test.cjs
```

단위 테스트의 모델·검색 응답과 오디오 출력은 명시적으로 모의 처리합니다.
운영 서버에는 모의 처리 모드가 없습니다. 의존성은 `requirements-*.lock`,
ASR/TTS 모델은 `workers/common.py`의 커밋으로 고정합니다.

## 공식 문서

Cloudflare 모델을 쓰는 대안과 비교 가격은
[Cloudflare 선택 메모](docs/CLOUDFLARE-OPTION.md)에 정리했습니다.
현재 패키지의 실행 모델은 로컬 Qwen입니다.

- [Qwen-Agent](https://github.com/QwenLM/Qwen-Agent)
- [Qwen3-ASR](https://github.com/QwenLM/Qwen3-ASR), [Qwen3-TTS](https://github.com/QwenLM/Qwen3-TTS#voice-clone)
- [Ollama 모델](https://ollama.com/library/qwen3:4b-instruct-2507-q4_K_M)
- [DDGS 웹 검색](https://github.com/deedy5/ddgs), [Photon 지역명 조회](https://github.com/komoot/photon)
- [PyTorch CUDA 설치](https://pytorch.org/get-started/previous-versions/)
- [NVIDIA WSL CUDA](https://docs.nvidia.com/cuda/wsl-user-guide/index.html)
- [Microsoft WSL 네트워크](https://learn.microsoft.com/en-us/windows/wsl/networking)
- [Tailscale Serve](https://tailscale.com/docs/reference/tailscale-cli/serve)
- [Safari 마이크의 HTTPS 요건](https://developer.mozilla.org/en-US/docs/Web/API/MediaDevices/getUserMedia)
- [iPhone 로컬 인증서 신뢰](https://support.apple.com/en-us/102390)
