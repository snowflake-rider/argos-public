# argos-presentation

**한국어** · [English](README.en.md)

Argos 발표용 슬라이드와 질의응답(Q&A defense) 준비 문서.

| 경로 | 내용 |
| --- | --- |
| [index.html](index.html) | 슬라이드 19장. 파일 하나이고 외부 의존성이 없다 |
| [qa-defense/](qa-defense/00-overview.md) | 컴포넌트별 소스코드 분석 문서 8개. `00-overview.md` 에서 시작한다 |

## 슬라이드 보기

`index.html` 을 브라우저로 연다.

| 키 | 동작 |
| --- | --- |
| `→` `Space` `Enter`, 화면 오른쪽 클릭 | 다음 장 |
| `←` `Backspace`, 화면 왼쪽 클릭 | 이전 장 |
| `Home` / `End` | 처음 / 끝 |
| `P` | 인쇄 (PDF 로 저장하면 한 장이 한 쪽) |

주소 끝에 `#7` 처럼 번호를 붙이면 그 장에서 시작한다. 색은 시스템의 밝은/어두운 모드를 따른다.

## 기준

Argos 저장소의 커밋 `83db76c` 와 별도 저장소(`argos-pi`, `argos-ios`, `argos-stm32`, `argos-osrm`)의
2026-10-12 작업 트리를 읽고 썼다. 소스를 읽기만 한 분석이다. 테스트 실행, Pi·DB 접속, 실행 중인
컨테이너와의 대조는 하지 않았다.

`qa-defense/` 문서의 코드 링크(`../../mac-server/...`, `../../argos-pi/...`)는 이 폴더가 Argos
프로젝트 루트 바로 아래(`Argos/argos-presentation/`)에 있을 때 열린다.

슬라이드의 숫자는 `qa-defense/` 문서에서 옮긴 것이다. 코드가 바뀌면 문서를 먼저 고치고 슬라이드를 맞춘다.
