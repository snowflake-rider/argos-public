# Cloudflare 모델 선택 메모 — 2026-10-12

현재 설치 패키지는 **WSL의 로컬 Qwen + 무료 웹 검색**을 사용합니다.
아래는 클라우드 모델로 바꿀 때의 선택지이며, Cloudflare 추론을 실행하거나
결제 설정을 변경하지 않았습니다. 이 패키지에 Cloudflare 호출 코드는 아직 없습니다.

## 가격과 역할

Cloudflare CLI의 실제 모델 목록과 공식 문서에서 확인한 달러 가격입니다.
단위는 **100만 토큰당**, 캐시·무료 할당·검색 도구 비용 제외입니다.

| 모델 | 입력 | 출력 | 도구 호출 |
|---|---:|---:|---|
| `@cf/ibm-granite/granite-4.0-h-micro` | $0.017 | $0.112 | 지원 |
| `@cf/qwen/qwen3-30b-a3b-fp8` | $0.0509 | $0.335 | 지원 |
| `@cf/zai-org/glm-4.7-flash` | $0.0605 | $0.40 | 지원 |
| `meta/muse-spark-1.3` | $1.25 | $4.25 | 지원; 내장 웹 검색도 지원 |

처음 시험할 후보는 **Qwen3 30B A3B**입니다. 저렴한 토큰 가격과 도구 호출
지원을 기준으로 한 선택이며, 한국어 식당 검색 품질·지연을 실측해 비교한
결론은 아닙니다. 가격을 최우선으로 하면 Granite도 비교할 수 있습니다.

예를 들어 한 요청의 전체 모델 사용량이 입력 1,000 + 출력 300토큰이면,
Qwen은 1,000회에 약 $0.1514, Granite는 $0.0506, Muse는 $2.525입니다.
실제 에이전트는 여러 번 모델을 호출하고 검색 결과도 입력하므로 사용량은
달라집니다. 추론 모델의 추가 생성 토큰도 비용에 반영됩니다.

Qwen/Granite는 이 앱의 웹 검색 도구를 연결해야 합니다. 모델 자체가
무료 검색 엔진을 내장한 것은 아닙니다. Workers AI는 일반 결제 경로에서
하루 10,000 Neurons의 무료 할당이 있지만 계정의 다른 사용량과 공유합니다.
AI Gateway 선불 크레딧 경로의 요금·무료 할당은 별도로 확인해야 합니다.

## 가능한 흐름

```text
iPhone 음성 + 현재 GPS
  → Windows Qwen-ASR
  → Cloudflare Qwen + Windows 지역 웹 검색 도구
  → 출처에 있는 식당 최대 5곳과 한국어 답변
  → Windows Qwen-TTS + 원본 16초 참조 WAV
  → iPhone 재생
```

EmbeddingGemma 2는 입력을 벡터로 변환합니다. 미리 정의한 “식당 검색”,
“기기 상태 확인” 같은 의도와 유사도를 비교한 뒤 **애플리케이션 코드가**
해당 워크플로를 호출하는 구성은 가능합니다. 식당 검색 한 가지 기능만
제공하는 현재 앱에는 별도의 임베딩 모델이나 벡터 DB가 필요하지 않습니다.
분류를 추가해도 원래 요청 문장을 보존해 다음 모델에 전달해야 합니다.

Muse의 내장 `web_search`는 Responses API를 사용하며, 문서의 위치 입력은
국가·도시·지역 같은 대략적 위치입니다. GPS를 프롬프트에 넣는 것만으로
정확한 반경·거리순 장소 검색이 되지는 않습니다. 전체 이동 기록 대신
이번 검색의 현재 위치와 지역명만 전달하는 흐름이 적합합니다.

## 확인한 공식 출처

- [Cloudflare Qwen 모델](https://developers.cloudflare.com/ai/models/@cf/qwen/qwen3-30b-a3b-fp8/)
- [Cloudflare Granite 모델](https://developers.cloudflare.com/ai/models/@cf/ibm-granite/granite-4.0-h-micro/)
- [Cloudflare GLM 모델](https://developers.cloudflare.com/ai/models/@cf/zai-org/glm-4.7-flash/)
- [Workers AI 요금·무료 할당](https://developers.cloudflare.com/workers-ai/platform/pricing/)
- [Cloudflare 외부 모델 호출](https://developers.cloudflare.com/ai-gateway/usage/rest-api/)
- [Meta 검색과 위치](https://dev.meta.ai/docs/search-grounding)
- [EmbeddingGemma 2 모델 카드](https://ai.google.dev/gemma/docs/embeddinggemma/model_card_2)

Muse 가격·`meta/muse-spark-1.3` 식별자·내장 웹 검색 호출 예제는 사용자가
제공한 Cloudflare 대시보드 페이지에서 확인했습니다. 공개 모델 목록에
없는 항목도 있으므로 실제 호출 권한과 비용은 배포 전에 재확인합니다.
