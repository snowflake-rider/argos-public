# 고정한 렌더러와 의존성 라이선스

**한국어** · [English](DEPENDENCIES.en.md)

| 구성요소 | 버전 / 변경 불가 리비전 | 라이선스 / 참고 |
|---|---|---|
| MapLibre Native Qt | v3.0.0, `d929c783737120787b43417d9ef05da88da75dfd` | C++ 코어는 BSD-2-Clause. Qt Location/QML 플러그인은 LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only이며, 이 앱은 링크하지 않는다. |
| MapLibre Native 엔진 | gitlink `0a4e5a4474b54a36ffbe331a0f058124b5a4783a` | BSD-2-Clause. 벤더링된 의존성에는 각자의 고지가 있다. 서브모듈 트리는 전이적으로 고정된다. |
| Qt | Debian 13 Qt 6.8.2 (애플리케이션 최소 6.8) | Qt Quick/Core/Network/Concurrent/OpenGL: LGPL-3.0/GPL/상용 선택지. 모듈별 고지와 동적 링크 의무를 검토한다. |
| GStreamer | Debian 13 1.26.2, 기존 영상 경로 | 코어는 LGPL-2.1-or-later. 플러그인과 코덱 라이선스는 제각각이다. 디코더 번들링이나 라이선스 부여를 뜻하지 않는다. |
| SQLite | Debian 13 3.46.1 | 퍼블릭 도메인. WAL 내구성에는 제대로 동작하는 로컬 저장소 fsync가 필요하다. |
| ICU | Debian 13 76.1 | Unicode/ICU 라이선스. 렌더러 의존성. |
| 로컬 데모 스타일/지오메트리/GPX | 이 저장소의 `assets/demo/` | CC0-1.0. 직접 만든 가상의 픽스처이며, 제3자 지도 제작물이 없다. |

`build-maplibre.sh`는 정확한 Qt 릴리스 커밋을 체크아웃하고, `git submodule update --init --recursive`는 정확한 엔진/벤더 커밋을 체크아웃한다. 이 스크립트는 Qt Location을 끄고(비공개 Qt Location ABI를 피한다), v3.0.0 테스트 설정이 무조건 `Qt::OpenGLWidgets`를 참조하는 것을 만족시키기 위해서만 업스트림 위젯 옵션을 켠다. 애플리케이션은 위젯이나 Qt Location 플러그인이 아니라 `QMapLibre::Core`를 링크한다. `find_package(QMapLibre 3.0.0 EXACT)`는 맞지 않는 렌더러를 거부한다. 의존성 소스나 바이너리를 재배포할 때 업스트림 LICENSES/NOTICE 파일을 지우지 않는다. 배포할 때는 전이적인 `vendor/*/LICENSE*`를 감사한다. 이 표는 그 고지를 대신하지 않는다.

호환성: 업스트림은 6.8을 포함해 Qt >=6.5를 지원한다고 밝힌다. 이식 가능한 Qt 백엔드는 시스템 C++ 컴파일러, Qt network/SQL, ICU, OpenGL/GLES를 쓴다. `docs/TRACKING_VALIDATION.md`에 실제 x86_64와 ARM64 빌드 근거가 기록되어 있다. 클라우드 빌드 성공이 Raspberry Pi V3D, 실제 터치, 실제 카메라 가속을 검증하지는 않는다.

OS 보안 패키지 리비전은 올라갈 수 있다. Debian 보안 업데이트를 쓰고 배포마다 `dpkg-query -W` 결과를 기록한다. 기존 `dependency-versions.txt`는 이전 Pi 측정의 것이며, 이번 클라우드 실행의 것이 아니다. 이 마일스톤은 애플리케이션 전체에 재배포 라이선스를 부여하지 않는다. 바이너리를 배포하기 전에 기존 소스 소유권을 존중하고 의무를 검토한다.
