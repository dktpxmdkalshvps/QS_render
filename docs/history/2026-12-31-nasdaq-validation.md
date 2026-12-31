# QuantScreen NASDAQ-100 검증 이력
작성일 2026-12-31 (한국 시간)

## 범위
Alpaca SIP 조회, NASDAQ-100 목록 검증, Render 백엔드 임시 적재 준비를 구분해 확인했다. 운영 테이블과 배포 설정은 변경하지 않았다.

## 진행 이력
1. Render quant-backend의 12월 30일 로그에서 Alpaca 401 두 건을 확인했다.
2. 환경변수 갱신 후 12월 31일 11:53 KST 배포 로그에서 SIP 3/3 및 S&P 500 503/503 수신을 확인했다. 전체 조회는 6회, 약 1.51초였다. 특정 완료 15분 구간만 검사했다.
3. QS_render PR #16에 백엔드 3종목 일봉 임시 적재·롤백 진단을 추가했다.
4. 사용자 요청에 따라 NASDAQ-100 우선으로 변경했다. 기존 목록 101개는 12월 22일 Wikipedia 기반 스냅샷이며 공식 최신 구성은 미검증이다.
5. PR #16에 선택형 NASDAQ SIP 조회 진단을 추가했다. 100개 단위 배치와 누락 검사를 사용한다.
6. 이번 오프라인 모의 검사에서 실제 목록을 사용해 100+1 배치, 101/101 수신 및 누락 시 실패를 확인했다. 테스트 API는 가짜 응답이며 실제 Alpaca 요청은 실행하지 않았다.

## 검증 상태
| 항목 | 상태 |
| --- | --- |
| Alpaca 인증 | 기존 S&P 로그에서 200 확인 |
| NASDAQ 모의 테스트 | 2건 통과 |
| NASDAQ 실제 Alpaca 조회 | 미실행 |
| Render 임시 적재 | 코드 준비, 실제 미실행 |
| NASDAQ 전체 DB 적재 | 미구현 |
| 공식 최신 목록 교차 검증 | 미완료 |
| 운영 DB 변경 | 없음 |

## CI
PR #16 커밋 8856331의 Research screen contracts, Public data integrity, Theme PostgreSQL integration은 성공했다. 이후 커밋 결과는 별도 확인이 필요하다.

## 실행 조건
QS_RUN_NASDAQ_PROBE=1은 백엔드 시작 시 조회 진단을 실행한다. QS_RUN_BACKEND_PROBE=1은 별도의 3종목 일봉 임시 적재 진단을 실행한다. 두 플래그는 기본 비활성화이며 실행 후 해제해야 한다. 운영 자동 배포에 영향을 줄 수 있어 병합 및 환경변수 변경은 수행하지 않았다.

## 남은 작업
- Nasdaq 공식 구성과 101개 티커를 대조하고 목록 기준일을 갱신한다.
- 배포된 백엔드에서 NASDAQ SIP 진단을 실행하고 누락 및 HTTP 상태를 확인한다.
- 임시 DB 적재와 롤백을 실제로 확인한다. 운영 스키마와 최소 권한·TLS는 별도 점검한다.
- 검증된 NASDAQ 수집기를 연결하고 화면 및 데이터 정합성을 대조한다.

## 링크
- https://github.com/dktpxmdkalshvps/QS_render/pull/16
- https://github.com/dktpxmdkalshvps/QuantScreen/pull/21
- https://dashboard.render.com/web/srv-d83i5guk1jcs73bslcfg

