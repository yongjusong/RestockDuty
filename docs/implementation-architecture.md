# Implementation And Architecture

이 문서는 RestockDuty의 현재 구현 구조를 운영자와 초보 개발자가 함께 이해할 수 있도록 정리한다.

## 1. 시스템 목표

RestockDuty는 롯데면세점 상품 페이지에서 구매 가능 상태가 되었는지 감시한다. 현재 운영 기준은 재고 수량이 아니다.

구매 가능 상태는 다음 조건으로 판단한다.

- 상품 상세 페이지의 구매 버튼 영역에서 `재입고알림` 또는 `일시품절` 신호가 사라진다.
- 같은 구매 버튼 영역에서 `바로구매` 또는 `Order now` 계열 버튼이 나타난다.

이 기준을 쓰는 이유는 재고 수치나 페이지 전체 텍스트보다 실제 구매 가능 버튼 상태가 더 직접적인 신호이기 때문이다.

## 2. 실행 구조

```text
Lotte Duty Free product page
        |
        v
changedetection.io (Docker)
        |
        | local API
        v
Python scheduler
        |
        +--> page_state parser
        +--> Telegram alerts
        +--> local dashboard
        +--> JSON state file
```

Docker는 `changedetection.io`와 browser fallback용 `sockpuppetbrowser`만 실행한다. Python 스케줄러는 로컬 `.venv`에서 실행된다.

## 3. 주요 컴포넌트

`changedetection.io`

상품 페이지를 주기적으로 가져오고 HTML history snapshot을 저장한다. Python 스케줄러는 changedetection API를 통해 watch를 생성하거나 갱신한다.

`src/restock_monitor/scheduler.py`

전체 실행 루프다. 스케줄 정책을 해석하고, changedetection watch 설정을 적용하고, latest snapshot을 읽어 페이지 상태를 갱신한다. Telegram 명령 처리와 알림 중복 억제도 여기서 연결된다.

`src/restock_monitor/changedetection.py`

changedetection API 클라이언트다. watch 생성, watch 갱신, interval 변경, fetch backend 전환, latest snapshot 조회를 담당한다.

`src/restock_monitor/page_state.py`

HTML snapshot에서 상품명, 바로구매 버튼 존재 여부, 재입고알림/품절 신호 존재 여부, 가격 텍스트를 추출한다. 현재 구매 가능 판단은 장바구니 버튼이 아니라 바로구매 버튼을 기준으로 한다.

`src/restock_monitor/time_profiles.py`

`config/schedule_policy.yaml`을 읽어 평일, 주말, 휴일, temporary aggressive, manual boost 정책을 계산한다.

`src/restock_monitor/telegram.py`

Telegram 알림과 `/test`, `/status` 응답 메시지를 만든다. 실제 전송은 retry/backoff가 들어간 HTTP 클라이언트를 사용한다.

`src/restock_monitor/dashboard.py`

`http://127.0.0.1:8787`에서 현재 운영 상태를 보여주는 로컬 대시보드와 `/api/status.json`을 제공한다.

`src/restock_monitor/state.py`

`data/state/scheduler_state.json`에 상태를 저장한다. 마지막 관측 상태, 마지막 알림, 정책 override, active fetch backend, 최근 오류 이벤트가 여기에 남는다.

`src/restock_monitor/resilience.py`

403, anti-bot 문구, changedetection watch 오류를 보고 `html_requests`와 `html_webdriver` 사이의 전환 여부를 판단한다.

## 4. changedetection watch 설정

현재 watch는 `restock_diff`를 사용하지 않는다. 재고 수량 추출이 목적이 아니기 때문이다.

스케줄러가 강제하는 핵심 설정은 다음과 같다.

- `processor=text_json_diff`
- `notification_muted=true`
- `include_filters=config/selectors.yaml`
- `fetch_backend=WATCH_FETCH_BACKEND`
- `time_between_check_use_default=false`

changedetection은 HTML snapshot 저장과 selector 기반 변경 감시에 집중하고, 실제 알림 판단은 Python의 `page_state.py`가 담당한다.

## 5. Selector 정책

Selector는 `config/selectors.yaml`에 있다.

중요한 selector는 다음 범주다.

- 바로구매 버튼: `.buyBtn.product_buyBtn` 안의 `cartLayerPop(..., '2', ...)` 또는 `cartPopup('cartForm', '2')`
- 재입고알림 버튼: `.buyBtn.product_buyBtn` 안의 `loginClick('restock', ...)`
- 품절 문구: `.buyBtn.product_buyBtn > span.btn_type4.col4`

페이지 전체 텍스트를 보지 않는 이유는 가격, 프로모션, 리뷰, 추천 영역 변경이 불필요한 알림을 만들 수 있기 때문이다.

## 6. 알림 조건

스케줄러는 이전 snapshot에서 추출한 상태와 새 snapshot 상태를 비교한다.

알림 사유는 현재 다음과 같다.

- `button appeared`: 이전에는 바로구매 버튼이 없었고, 지금은 있다.
- `sold-out text removed`: 이전에는 품절/재입고알림 신호가 있었고, 지금은 없다.
- `price changed`: 이전 가격과 현재 가격이 다르다.

현재 사용자가 중요하게 보는 신호는 앞의 두 가지다. 가격 변화는 보조 정보로 남아 있다.

## 7. 스케줄 정책

스케줄은 `config/schedule_policy.yaml`에서 읽는다. 코드 수정 없이 시간대별 감시 강도를 바꿀 수 있다.

지원하는 정책은 다음과 같다.

- 평일 스케줄
- 주말 스케줄
- 특정 날짜 holiday override
- 2시간 temporary aggressive override
- 수동 `boost <minutes>` override

manual boost는 고정 20초 간격으로 동작하고, 만료 후 일반 정책으로 자동 복귀한다.

## 8. 상태와 재시작

상태 파일은 `data/state/scheduler_state.json`이다.

저장되는 핵심 정보는 다음과 같다.

- changedetection watch UUID
- 마지막 체크 시각
- 마지막 처리 snapshot 시각
- 마지막 관측 상품 상태
- 마지막 알림 시각과 알림 signature
- 현재 active fetch backend
- manual boost와 temporary aggressive 만료 시각
- 최근 24시간 오류 이벤트

이 파일 덕분에 재부팅이나 프로세스 재시작 후에도 중복 알림을 줄이고, 이전 운영 상태를 이어갈 수 있다.

## 9. 운영 진입점

일반 운영은 다음 명령으로 시작한다.

```bash
./scripts/run_monitor.sh
```

이 스크립트는 Docker Desktop 준비, `docker compose up -d`, `.venv` 준비, Python 스케줄러 실행을 순서대로 처리한다. 스케줄러가 비정상 종료하면 일정 조건에서 재시작한다.

한 번만 검증할 때는 다음 명령을 쓴다.

```bash
PYTHONPATH=src ./.venv/bin/python -m restock_monitor --once --verbose
```

## 10. 운영 화면과 명령

changedetection UI:

```text
http://127.0.0.1:5000
```

RestockDuty 대시보드:

```text
http://127.0.0.1:8787
```

Telegram 명령:

- `/test`: 테스트 알림 전송
- `/status`: 현재 모드, 마지막 체크, 구매 버튼 상태, 품절 신호, 마지막 알림 반환

## 11. Git에 올리지 않는 데이터

`.env`, `logs/`, `data/state/`, `data/changedetection/`은 로컬 운영 데이터다. 특히 `data/changedetection/secret.txt`와 snapshot 파일은 GitHub에 올리지 않는다.

코드, 설정 템플릿, selector 정책, schedule 정책, 문서, 테스트만 repository에 남긴다.
