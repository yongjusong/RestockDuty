# Development Environment Guide

이 문서는 RestockDuty 프로젝트를 처음 보는 사람을 위해 작성한 개발 환경 소개 문서다.

목표는 두 가지다.

- 이 프로젝트가 왜 Docker를 쓰는지 이해한다.
- 어떤 파일과 프로세스가 어떤 역할을 하는지 큰 그림을 잡는다.

## 1. 이 프로젝트는 무엇을 하는가

RestockDuty는 면세점 상품 페이지의 재고 상태를 감시하는 로컬 프로젝트다.

구성은 크게 두 부분이다.

- Docker 안에서 실행되는 `changedetection.io`
- 로컬 Python 프로세스로 실행되는 `scheduler`

간단히 말하면:

1. `changedetection.io`가 웹페이지를 주기적으로 확인한다.
2. Python 스케줄러가 그 감시 설정을 시간대별로 조절한다.
3. 재고 변화가 의미 있게 감지되면 Telegram 알림을 보낸다.
4. 현재 상태는 로컬 대시보드로 확인할 수 있다.

## 2. 왜 Docker를 쓰는가

이 프로젝트에서 Docker는 "웹 감시 엔진"을 안정적으로 실행하기 위해 사용한다.

`changedetection.io`는 외부 서비스가 아니라, 내 컴퓨터 안에서 돌아가는 웹 애플리케이션이다. Docker를 쓰면 다음 장점이 있다.

- 설치가 단순하다. 복잡한 서버 의존성을 직접 맞출 필요가 없다.
- 실행 환경이 일정하다. 다른 Mac에서도 같은 이미지로 비슷하게 동작한다.
- 데이터 저장 위치가 명확하다. 컨테이너를 다시 띄워도 감시 이력은 로컬 폴더에 남는다.

이 프로젝트는 Docker를 "프로젝트 전체를 통째로 컨테이너화"하는 용도로 쓰지 않는다.
Python 스케줄러는 로컬 가상환경에서 직접 실행하고, `changedetection.io`만 Docker로 띄운다.

## 3. 전체 구조 한눈에 보기

실행 구조는 아래처럼 보면 된다.

```text
Lotte Duty Free product page
        |
        v
changedetection.io (Docker)
        |
        | API
        v
Python scheduler (local .venv)
        |
        +--> Telegram alerts
        +--> Local dashboard
        +--> Persistent state file
```

핵심은 역할 분리다.

- Docker 컨테이너는 웹페이지를 가져오고 기록하는 쪽
- Python 스케줄러는 정책, 알림, 상태 관리 쪽

## 4. Docker 컨테이너는 무엇이 있나

`docker-compose.yml`에는 서비스가 2개 있다.

### `changedetection`

이 컨테이너가 실제 감시 엔진이다.

역할:

- 감시 대상 URL 저장
- 주기적인 페이지 확인
- 변경 기록 보관
- API 제공
- 웹 UI 제공

접속 주소:

- `http://127.0.0.1:5000`

데이터 저장 위치:

- `data/changedetection`

즉, 컨테이너를 지웠다가 다시 띄워도 이 폴더에 데이터가 남아 있으면 감시 이력은 유지된다.

### `sockpuppetbrowser`

이 컨테이너는 브라우저 렌더링이 필요한 경우를 위한 보조 브라우저다.

역할:

- JavaScript가 필요한 페이지 렌더링
- anti-bot 대응 시 browser mode 백업 역할

평소에는 `html_requests` 모드가 기본이고, 필요할 때만 browser mode로 넘어간다.

## 5. Python 쪽은 무엇을 하나

Python 코드는 `src/restock_monitor/` 아래에 있다.

각 파일 역할은 다음처럼 이해하면 된다.

- `scheduler.py`
  프로젝트의 중심이다. changedetection API를 호출하고, 정책을 적용하고, 알림을 보낸다.

- `changedetection.py`
  changedetection.io API 전용 클라이언트다. watch 생성, 수정, snapshot 조회를 담당한다.

- `config.py`
  `.env`, `config/selectors.yaml`, `config/schedule_policy.yaml`을 읽어서 실행 설정을 만든다.

- `time_profiles.py`
  시간대별 정책 엔진이다. 평일/주말/휴일/임시 모드/boost 모드를 결정한다.

- `telegram.py`
  Telegram 메시지 전송과 `/test`, `/status` 명령 처리를 맡는다.

- `dashboard.py`
  현재 모니터링 상태를 보여주는 로컬 HTTP 대시보드다.

- `state.py`
  마지막 체크 시각, 마지막 알림, 오류 수, 현재 모드 같은 로컬 상태를 JSON 파일로 저장한다.

- `page_state.py`
  저장된 HTML에서 재고 관련 상태만 뽑아내는 파서다.

- `resilience.py`
  403, anti-bot, backend failover 같은 복구 로직을 판단한다.

- `http.py`
  재시도와 exponential backoff가 들어간 공용 HTTP 클라이언트다.

## 6. 실행할 때 실제로 무슨 일이 일어나나

보통은 `./scripts/run_monitor.sh`를 실행한다.

이 스크립트는 다음 순서로 움직인다.

1. `.env`를 읽는다.
2. Docker Desktop이 켜져 있는지 확인한다.
3. `docker compose up -d`로 컨테이너를 올린다.
4. `.venv`가 없으면 Python 가상환경을 만든다.
5. `python -m restock_monitor`로 스케줄러를 실행한다.
6. 스케줄러가 예기치 않게 죽으면 다시 시작한다.

즉, 초보자 입장에서는 `run_monitor.sh`를 "전체 실행 스크립트"로 생각하면 된다.

## 7. 설정 파일은 어디에 있고 무엇을 담나

### `.env`

운영 값이 들어가는 파일이다.

예:

- `CHD_API_KEY`
- `PRODUCT_URL`
- `WATCH_TITLE`
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `WATCH_FETCH_BACKEND`

이 파일은 비밀값과 개인 설정이 들어가므로 보통 Git에 올리지 않는다.

### `config/selectors.yaml`

어떤 DOM selector를 감시할지 정리한 파일이다.

핵심 목적:

- 페이지 전체 텍스트 비교를 피한다
- 재고 상태와 가장 가까운 buy button 영역만 감시한다

### `config/schedule_policy.yaml`

시간대별 감시 정책을 정의하는 파일이다.

예:

- 평일 오전에는 공격적으로 체크
- 밤에는 느리게 체크
- 주말은 별도 정책
- 특정 휴일은 override

코드를 바꾸지 않고 감시 전략만 조정할 수 있게 만든 파일이라고 보면 된다.

## 8. 상태 파일은 왜 필요한가

이 프로젝트는 `data/state/scheduler_state.json` 파일에 상태를 저장한다.

여기에 저장되는 정보 예시:

- 현재 watch UUID
- 마지막 체크 시각
- 마지막 알림 시각
- 마지막 재고 상태
- 현재 fetch backend
- 최근 24시간 오류 이벤트
- manual boost / temporary aggressive 만료 시각

이 파일 덕분에 앱을 껐다 켜도 다음이 유지된다.

- 중복 알림 방지
- 현재 모드 기억
- 대시보드 정보 유지
- boost나 임시 모드의 남은 시간 유지

## 9. 초보자가 자주 보는 주소

- changedetection UI: `http://127.0.0.1:5000`
- local dashboard: `http://127.0.0.1:8787`

의미는 다르다.

- `5000` 포트는 감시 엔진 자체의 관리 화면
- `8787` 포트는 이 프로젝트가 만든 요약 대시보드

## 10. 평소 운영은 어떻게 하나

가장 기본 흐름은 이렇다.

### 처음 한 번

```bash
cp .env.example .env
docker compose up -d
```

그 다음 브라우저에서 changedetection UI에 들어가 API 키를 확인하고 `.env`의 `CHD_API_KEY`에 넣는다.

### 검증 실행

```bash
PYTHONPATH=src ./.venv/bin/python -m restock_monitor --once --verbose
```

이 명령은 설정이 맞는지 한 번만 확인할 때 쓴다.

### 장기 실행

```bash
./scripts/run_monitor.sh
```

이 명령은 실제 운영용이다.

### 상태 보기

- 대시보드 확인
- changedetection watch 상태 확인
- 필요하면 Telegram `/status` 사용

### 특수 운영 명령

수동 boost 60분:

```bash
PYTHONPATH=src ./.venv/bin/python -m restock_monitor boost 60
```

2시간 임시 aggressive:

```bash
PYTHONPATH=src ./.venv/bin/python -m restock_monitor --aggressive-for-2h --once
```

## 11. 테스트는 어떻게 보나

테스트는 `tests/` 폴더에 있다.

분류 예시:

- 설정 로딩 테스트
- 정책 엔진 테스트
- Telegram 포맷 테스트
- changedetection 클라이언트 테스트
- boost 동작 테스트
- dashboard 계산 테스트

실행:

```bash
PYTHONPATH=src ./.venv/bin/python -m unittest discover -s tests -v
```

초보자라면 여기서 중요한 포인트는 하나다.

"코드를 바꾼 뒤 테스트가 계속 통과하는지 먼저 본다."

## 12. launchd는 왜 있나

macOS에서는 `launchd`로 자동 시작을 붙일 수 있다.

관련 파일:

- `launchd/com.yongju.restockduty.monitor.plist.template`
- `scripts/install_launchd.sh`
- `scripts/uninstall_launchd.sh`

이 기능을 쓰면 로그인 후 자동으로:

- Docker를 켠다
- changedetection 컨테이너를 올린다
- Python 스케줄러를 시작한다

즉, 수동 실행 대신 "백그라운드 서비스"처럼 운영할 수 있다.

## 13. 초보자가 가장 자주 헷갈리는 점

### "Docker만 띄우면 끝인가?"

아니다.

Docker는 changedetection.io를 띄우는 용도다.
정책, Telegram, 대시보드, boost, 상태 저장은 Python 스케줄러가 담당한다.

### "Python만 실행하면 되나?"

그것도 아니다.

Python 스케줄러는 changedetection API에 의존하므로, Docker 쪽이 먼저 살아 있어야 한다.

### "왜 둘로 나눴나?"

역할이 다르기 때문이다.

- 웹 감시 엔진은 changedetection.io가 잘한다.
- 정책과 운영 로직은 Python 코드로 직접 제어하는 편이 유연하다.

## 14. 이 프로젝트를 한 문장으로 설명하면

Docker 안의 changedetection.io를 감시 엔진으로 쓰고, 로컬 Python 스케줄러가 그 엔진을 시간대 정책, 복구 로직, 알림, 대시보드와 연결해 운영하는 구조다.
