# S&P 500 장중 수집기

실험용 연구 출력입니다. 검증되지 않은 가설에 기반하며 투자 권유나 매매 조언이 아닙니다. 데이터 출처와 기준 시각을 확인하세요.

## 별도 프로세스 배포

웹 서버는 장중 수집기를 시작하지 않는다. 기존 일봉 수집기와 일봉 SQLite는 그대로 유지된다. 장중 수집기는 공개 포트가 없는 단일 프로세스로 실행한다. 기존 운영 DB URL을 자동으로 가져오지 않는다.

| 위치 | 설정 |
| --- | --- |
| 초기화 및 워커 | QS_INTRADAY_WRITER_URL에 별도 PostgreSQL 연결 문자열 설정. 초기화 계정은 테이블 생성, 워커는 세 테이블 읽기와 쓰기 필요 |
| 워커 전용 시세 설정 | ALPACA_API_KEY, ALPACA_SECRET_KEY. 기존 일봉을 쓸 경우 기존 웹 설정도 유지 |
| 웹 API | QS_INTRADAY_READER_URL에 같은 DB의 조회 전용 계정 설정. qs_sip_scans, qs_sip_state SELECT만 필요 |
| 웹 API | QS_SP500_PRIVATE_TOKEN은 별도 무작위 32자 이상. 프론트에서 직접 입력하고 브라우저 공개 환경변수로 배포하지 않음 |

Python 3.12 저장소 루트에서 다음을 실행한다. 첫 명령은 의존성을 설치하고 두 번째는 새 테이블과 인덱스를 생성한다. 기존 운영 DB에는 자동 실행하지 않는다.

```bash
python -m pip install -r requirements.txt
python -m app.intraday.worker --init
python -m app.intraday.worker
python -m app.intraday.worker --loop
```

세 번째 명령은 1회 실행이다. 네 번째 명령은 매분 처리할 확정 봉을 확인한다. 외부 스케줄러로 1회 실행을 반복할 경우 루프는 생략한다. 컨테이너로 배포할 때는 아래처럼 실행한다. 호스트에 이미 설정한 변수만 전달한다.

```bash
docker build -f Dockerfile.intraday -t qs-intraday .
docker run --rm -e QS_INTRADAY_WRITER_URL qs-intraday --init
docker run --rm -e QS_INTRADAY_WRITER_URL -e ALPACA_API_KEY -e ALPACA_SECRET_KEY qs-intraday
```

로컬 시험에는 두 연결 문자열을 같은 절대 경로의 sqlite 파일로 지정할 수 있다. 예를 들어 sqlite:////tmp/qs-intraday.sqlite3 형식이다. 별도 서버 간 공유에는 PostgreSQL을 사용한다. PostgreSQL은 advisory lock으로 워커 중복 실행을 막는다. SQLite는 단일 워커만 실행한다.

## 동작 확인

- [Alpaca 과거 봉](https://docs.alpaca.markets/reference/stockbars)에서 SIP raw 15Min을 조회한다. NYSE 정규장 개장부터 폐장까지, 봉 종료 후 16분부터 대상이다. 첫 봉은 뉴욕 10시 01분, 정상 폐장 마지막 봉은 16시 16분부터다. 요청 종료는 봉 경계 1초 전이다.
- 최초 최대 24거래일을 날짜별로 적재한다. 이후 당일 마지막 봉 하나를 겹쳐 누락 구간을 따라잡는다. 같은 시점 재실행은 완료된 구간을 건너뛴다. 명시적인 --refresh는 현재 24거래일을 다시 읽고 최신 스캔과 최근 일봉 대조를 갱신한다. 이전 모든 신호를 다시 계산하지 않는다.
- 중복, 시간대 오류, 잘못된 OHLCV, 각 15분 구간 누락률 2% 초과 시 해당 날짜 트랜잭션을 취소한다. 이전 스캔은 남아 있고 차기 확정 시각부터 stale로 조회된다. 과거 누락이 계속되면 해당 일자부터 재시도가 필요하다. 결측은 채우지 않는다.
- 1시간은 개장 기준 4개 연속 봉만 쓴다. 마지막 30분은 제외한다. 두 간격 모두 직전 동일 시각 20회 거래량 모표준편차로 Z값을 계산한다. 단축장에 존재하지 않는 시간대는 건너뛴다. 결측·표준편차 0은 unscored다. 원시 거래량은 분할 영향을 받으며 종목 목록은 현재 기준으로 고정돼 있다.
- 폐장 30분 후 마지막 완료 세션의 정규장 OHLCV와 공급자 raw 일봉을 대조한다. 거래 포함 범위가 달라 차이가 생길 수 있다. 상세 차이는 qs_sip_state의 daily:YYYY-MM-DD에 저장하고 일봉 원본은 덮어쓰지 않는다.
- 15분마다 매번 실행하지 못한 경우 누락 봉을 보충하되 스캔은 최신 구간만 게시한다. 사후 보충한 과거 신호를 포워드 관측값으로 사용하지 않는다. 데이터 자동 삭제는 없으므로 용량과 보존 기한을 관리한다.

조회 시 기존 Bearer 토큰을 사용한다. GET /scanner/sp500/intraday?minutes=15 또는 minutes=60 응답의 start, end, expectedStart, collectedAt은 UTC다. 401은 토큰 불일치, 503은 토큰 미설정·조회 DB 연결 문제·첫 게시 전 상태를 detail로 구분한다. 기존 일봉 API는 변경되지 않는다.

```bash
python -m unittest discover -s tests -p test_intraday.py -v
```

로컬 검증은 합성 시세와 임시 SQLite를 사용한다. PostgreSQL 16 및 18은 기존 일회용 CI 서비스에서 검증한다. 실시간 구독, 유료 워커, 운영 마이그레이션 및 주문 연동은 포함하지 않는다.

## 운영 통신 및 수집률 확인

`python -m app.alpaca_probe`는 DB 없이 최신 확정 15분봉 한 구간을 실제 SIP로 조회한다. AAPL·MSFT·NVDA를 먼저 요청하고 응답을 검증할 수 있으면 동일한 구간에 전체 목록을 별도로 요청한다. 웹 서비스에서 기존 수집 조건을 충족하면 시작할 때 백그라운드에서 한 번 실행한다. 정상 시 표본 1회, 전체 6회이며 페이지와 재시도에 따라 늘어난다. 실패해도 일봉 루프는 실행된다.

- sip_probe의 phase=universe 행에서 barStart, valid, expected, missing, coveragePct를 확인한다. 한 구간의 제공 범위만 측정하며 워커가 DB에 저장했다는 의미는 없다.
- httpTotalMs는 HTTP 시도부터 응답 본문 읽기까지의 누적 시간이다. 오류 응답은 예외가 발생할 때까지 측정한다. successP50Ms, successP95Ms는 성공 요청만 집계하며 elapsedMs에는 재시도 대기와 검증도 포함된다. 한 번의 소수 요청에서 장기 지연 분포를 추정하지 않는다.
- 인증 또는 전송 오류로 검증을 끝내지 못하면 수집률은 null이다. 모든 요청이 성공하고 유효 봉이 하나도 없을 때만 0%다. 키, 요청 URL, 가격과 응답 원문은 로그에 남기지 않는다.
- intraday_published는 DB 커밋 후의 최신 봉 수집률과 계산 가능 수다. intraday_rejected는 누락 기준을 초과한 구간이다. intraday_complete와 intraday_failed는 일봉 대조까지 포함한 실행 단위 통신 결과다. 일봉 전용 실행은 sp500_snapshot_complete 또는 sp500_snapshot_failed에 기록한다.
