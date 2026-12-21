# 작업 규칙 (AI 코딩 도구 공통)

## 코드와 데이터 위치
- 코드는 이 레포에만 둔다. `Documents\stockDB\src`, `tools`, `tests`, `insider_tracker`, `_deploy` 는 옮기기 전 옛 코드다. 고치거나 실행하지 말고, zip 으로 코드를 주고받지도 않는다.
- 데이터는 PC 의 `Documents\stockDB\data` 에 있다(`market.duckdb` 등). 코드는 환경변수 `STOCKDB_DATA` 로 찾는다(`collectors/stockdb/src/universe/config.py`). DB·원본 자료는 커밋하지 않는다.
- DuckDB 는 쓰는 쪽이 하나만 될 수 있다. 예약 작업이 도는 동안(평일 15:40~, 20:15~) DB 에 쓰지 않는다. 읽기는 `read_only=True`.

## 작업 방식
- PC 의 `Documents\equity_research_dashboard` 폴더(main)는 예약 작업 전용이다. 여기서 추적 파일을 고치면 `local_publish.py` 가 게시를 멈춘다.
- 수정은 별도 clone·worktree 의 브랜치에서 하고 main 에 병합한다. main 에는 PC·Actions 가 자동 커밋하므로 push 전에 최신 main 을 받는다.
- 테스트: 시세·대시보드 수집기는 `collectors/stockdb` 에서 `python -m pytest tests`, 나머지는 레포 루트에서 `python -m pytest tests`.

## 시세 기준
- 한국 시세는 키움만 쓴다(`collectors/stockdb/src/prices/kiwoom_kr.py`, 테이블 `prices_kiwoom`).
  - `REG`: 정규장 종가(15:30 종가 단일가까지의 1분봉). 화면·지표는 모두 이것을 기준으로 한다(`prices_daily`, source `kiwoom`).
  - `AL`: 시간외·NXT 까지 포함한 통합 마지막 체결가. 기록만 하고 표시에 쓰지 않는다.
  - `KRX`: 키움 일봉. 2026-09-14 이전 REG 가 없는 날의 대체값.
- 키움 키는 키움 포털에 등록된 IP 에서만 동작하므로 한국 시세 수집·지표 계산·게시는 PC 가 한다(`run_daily.bat` → `local_publish.py`). GitHub Actions 는 한국을 계산하지 않고 해외·매크로만 맡는다. 클라우드 xval 스킬도 DB 없이 PC 가 쓴 `xval` 파일만 비교한다.

## 보안
- `.env`, 토큰, 앱키를 커밋하거나 로그·출력에 찍지 않는다(`KIWOOM_APPKEY`, `KIWOOM_SECRETKEY`, `GH_TOKEN` 은 사용자 환경변수).
- 커밋 작성자는 `leehc9415 <leehc9415@users.noreply.github.com>` 로 한다. 실제 이메일을 쓰지 않는다.

## 실수 방지
- 예약 작업이 실행 중일 때 `.bat` 파일을 고치지 않는다(cmd 가 실행 중인 파일을 줄 단위로 다시 읽는다).
- `.bat`·`.ps1` 은 CRLF 줄바꿈을 유지한다(`.gitattributes`).
- 실행 기록: `Documents\stockDB\logs\daily.log`.
