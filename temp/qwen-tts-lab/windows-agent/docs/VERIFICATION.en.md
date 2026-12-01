# Verification — 2026-10-12 KST

[한국어](VERIFICATION.md) · **English**

Performed on the development Mac, before transfer to the Windows host.

| Check | Result |
|---|---|
| Python application, agent, places, worker-boundary and pipeline tests | 72 passed; 16 additional subtests |
| Browser controller/DOM contract tests | 15 passed |
| Real Qwen-Agent 0.0.34 and OpenAI SDK tool parsing | Passed using simulated model SSE, Photon and web-search responses |
| Public-area network smoke, no API key | Photon resolved fixed test coordinates 37.5700,126.9769 to 서울특별시 종로1가; bounded DDGS search returned five locality-matched sources with at least five named restaurants |
| Real ffmpeg M4A/AAC and WebM/Opus decode | Passed |
| Worker subprocess timeout/termination | Passed |
| Linux x86_64 / Python 3.12 package resolution | Web, ASR and TTS lockfiles resolved; CUDA13.0 wheels selected |
| HTTPS certificate creation, SAN validation, chain verification, CA reuse | Passed using temporary certificates |
| Browser visual check | Rendered at 390 × 844; settings dialog opens/closes; screenshot in iphone-preview.jpg |
| Source shell syntax and whitespace | Passed |
| Reference audio | Exact 16s, PCM16 mono24kHz, expected SHA256 |

The test suite explicitly substitutes network/model responses. Production code
has no fake-mode switch. The separate live search smoke used fixed public-area
test coordinates, not the user's current location. No real microphone permission
or physical iPhone geolocation was used for development verification. Search
snippets remain third-party claims; source links are shown and distances are not
invented. Five source snippets do not prove an end-to-end generated five-place answer.

Not yet executed: Windows/WSL installation, PowerShell LAN forwarding, RTX5070
ASR/TTS/LLM inference, an actual model selection over live search results, or
physical iPhone recording/playback. Run README's setup, doctor and smoke commands on
that host to complete those checks. GPU latency and simultaneous model memory
have not been claimed or extrapolated from the Mac.

One non-failing warning comes from Qwen-Agent's transitive DashScope import
about a deprecated cloud Assistants API. The application uses local Ollama;
it does not invoke that cloud API.

Cloudflare model capabilities and prices were read through the cf CLI and the
user-provided dashboard. No Cloudflare inference, billing change, key creation
or deployment was performed. The runtime in this package remains local Qwen.
