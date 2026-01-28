# 백엔드 챌린지 v2 — 작업 순서 및 전체 개요

> 10년 경력 개발자 관점에서 의존성·리스크·검증 가능성을 고려한 작업 순서 제안

---

## 1. 작업 전략 원칙

| 원칙 | 설명 |
|------|------|
| **Foundation First** | DB 스키마, 헬스체크, 앱 골격을 먼저 잡고 기능을 올린다. |
| **의존성 순서** | 수집(Ingestion) → 분류 → 통계/분석 → 알림/재시도 순으로 구현한다. |
| **제약 사항 선이행** | Retry/락/페이지네이션은 처음부터 “직접 구현” 전제로 설계한다. |
| **검증 가능성** | 각 단계마다 `pytest`로 회귀 가능하도록 테스트를 함께 진행한다. |

---

## 2. 권장 작업 순서 (Phase 단위)

### Phase 0: 환경 및 골격 (사전 준비)

**목표:** 로컬/도커 실행, DB 연결, 기본 라우팅만 동작하는 상태

- [ ] `.env` 설정, `docker-compose up --build`로 앱·MongoDB·Mock API 기동 확인
- [ ] 프로젝트 구조 파악 (FastAPI/Flask 등 프레임워크, 서비스/레포 분리 여부)
- [ ] MongoDB 연결 풀 설정, **커넥션 누수 방지** (with/close, 라이프사이클) 설계
- [ ] **Task 5: 헬스 체크** `GET /health` 선구현  
  → DB·외부 API 상태 개별 확인, non-200 조건 명확히

**이유:** 이후 모든 Task가 “앱이 뜨고, DB/외부가 살아있는지” 전제하므로 최우선.

---

### Phase 1: 데이터 수집 기반 (멱등·페이지네이션·락)

**목표:** 한 tenant에 대해 “한 번의 수집 실행”이 안정적으로 동작

- [ ] **Task 8 (일부): Distributed Lock**  
  - MongoDB `findOneAndUpdate`로 tenant 단위 락 구현  
  - 60초 TTL/갱신, 409 Conflict 반환  
  - **Task 1보다 먼저** 해두어야 동시 수집 방지가 보장됨
- [ ] **Task 1: Ingestion**  
  - `POST /ingest/run?tenant_id=...`  
  - 외부 API **페이지네이션 직접 구현** (고수준 자동 페이지네이션 사용 금지)  
  - **멱등성:** `ticket_id`(또는 외부 ID) 기준 upsert로 중복 방지
- [ ] **Task 6: 감사 로그**  
  - `ingestion_logs` 컬렉션에 시작/종료/상태/처리 건수 기록  
  - **실패 시에도 로그 저장**되도록 try/finally 구조

**검증:** 동일 tenant로 여러 번 `POST /ingest/run` 호출 시 중복 없음, 로그에 실행 이력 존재.

---

### Phase 2: 분류 및 저장 구조

**목표:** 수집된 티켓을 룰 기반으로 분류하고, 통계용 스키마를 확정

- [ ] **Task 2: ClassifyService**  
  - Urgency (high/medium/low), Sentiment (negative/neutral/positive), Requires Action (true/false)  
  - refund, lawsuit, urgent, angry, broken, GDPR 등 **키워드 기반 룰** 구현  
  - 수집 파이프라인 내에서 “저장 전” 또는 “저장 후 배치”로 분류 호출 (설계 선택)
- [ ] MongoDB **인덱스 1차 설계**  
  - `tenant_id`, `status`, `urgency`, `sentiment`, `created_at` 등  
  - Phase 3 통계 API와 Task 12(변경 감지)를 염두에 둔 스키마

**검증:** 수집 후 문서에 `urgency`, `sentiment`, `requires_action` 값이 일관되게 들어감.

---

### Phase 3: 통계 API (DB 중심)

**목표:** 대량 데이터에서도 Python for-loop 없이 MongoDB에서만 집계

- [ ] **Task 3: GET /tenants/{tenant_id}/stats**  
  - `total_tickets`, `by_status`, `urgency_high_ratio`, `negative_sentiment_ratio`, `hourly_trend`  
  - **전부 MongoDB Aggregation Pipeline**으로 구현 (애플리케이션에서 집계 금지)  
  - (선택) `top_keywords`, `at_risk_customers`
- [ ] **디버그 Task A: 멀티 테넌트 격리**  
  - `/tickets` 및 stats에서 **항상 `tenant_id` 필터** 적용, 다른 tenant 데이터 미노출 검증
- [ ] **디버그 Task E: 느린 쿼리 최적화** (이후 데이터 많아지면)  
  - 10,000건+ 기준 5초 이상 구간 식별, `explain()`으로 인덱스 보완 → 목표 500ms 이내

**검증:** 티켓 수를 늘려도 stats 응답 시간이 선형으로 치솟지 않음.

---

### Phase 4: 알림·재시도·Circuit Breaker

**목표:** 고우선순위 티켓 알림이 불안정한 외부 API를 막지 않도록 처리

- [ ] **Task 4: 알림 및 재시도**  
  - 고우선순위 분류 시 `POST http://mock-external-api:9000/notify` 호출  
  - **외부 retry 라이브러리 금지** → `asyncio` + `sleep` 등으로 **직접 재시도** 구현  
  - 실패해도 수집/분류 흐름은 계속되도록 비동기/백그라운드 처리
- [ ] **Task 11: Circuit Breaker**  
  - CLOSED → OPEN (10회 중 5회 실패), OPEN → HALF_OPEN (30초 후), HALF_OPEN 전이 조건  
  - **외부 라이브러리 금지**, 직접 상태기 구현  
  - `GET /circuit/notify/status` 구현

**검증:** 5xx/지연 시 재시도 후 포기, OPEN 시 즉시 실패, 상태 API로 확인 가능.

---

### Phase 5: 수집 제어·진행률·취소

**목표:** 수집을 “작업 단위”로 관리하고, 진행률/취소를 제공

- [ ] **Task 9: 수집 작업 제어**  
  - 수집 시작 시 **job_id** 발급 및 응답에 포함  
  - `GET /ingest/progress/{job_id}` — status, progress, total_pages, processed_pages  
  - `DELETE /ingest/{job_id}` — graceful 취소, 이미 처리된 데이터 유지·취소 상태 기록  
- [ ] **Task 8 (나머지):** `GET /ingest/status?tenant_id=...` 구현

**검증:** 동시에 여러 수집 요청 시 409, 진행률 조회·취소 후 상태 일치.

---

### Phase 6: Rate Limit 및 리소스 안정성

**목표:** 외부 API 분당 60회 제한 준수, 여러 tenant 동시 수집 시에도 초과 없음

- [ ] **Task 10: Rate Limit**  
  - Token Bucket / Sliding Window 등 **직접 구현** (외부 rate limit 라이브러리는 사용 가능)  
  - **전역** 또는 tenant 공용 버킷으로 “전체 호출량” 제한  
  - 429 수신 시 `Retry-After` 만큼 대기 후 재시도
- [ ] **Task 7: 리소스 관리**  
  - DB 커넥션·HTTP 클라이언트 재사용/정리  
  - 반복 수집·통계 요청 시 커넥션/메모리 증가 없음 확인

**검증:** 동시 다수 tenant 수집 시 429 미발생(또는 재시도로 정상 완료).

---

### Phase 7: 데이터 변경 감지 및 동기화

**목표:** 외부 API 변경·삭제를 반영하고 이력 관리

- [ ] **Task 12: 변경 감지 및 동기화**  
  - 외부 티켓 `updated_at` 기준 **변경분만 업데이트**  
  - 삭제: **soft delete** (`deleted_at`), 일반 조회/집계에서 제외  
  - `ticket_history` 컬렉션에 필드별 변경 이력 기록

**검증:** 외부에서 수정/삭제 후 재수집 시 로컬 데이터와 이력이 일치.

---

### Phase 8: 디버그 태스크 정리

**목표:** 요구사항 및 디버그 항목 전부 충족

- [ ] **디버그 Task B: 분류 품질**  
  - 환불·법적 위협 등 위험 티켓이 urgency/sentiment/requires_action에 반영되도록 룰 보완
- [ ] **디버그 Task C: 메모리 누수**  
  - 수집 100회+ 반복 시 메모리 증가 원인 제거 (모듈 레벨 캐시, 미정리 컬렉션 등)
- [ ] **디버그 Task D: 레이스 컨디션**  
  - 동일 tenant 동시 수집 시 가끔 둘 다 실행되는 구간을 **atomic operation**으로 수정 (check-then-act 제거)

**검증:** `docker-compose exec app pytest` 전통과, 수동으로 동시성·반복 수집 테스트.

---

## 3. 작업 순서 요약 (한 눈에 보기)

```
Phase 0: 헬스체크, 환경, DB 연결
    ↓
Phase 1: 락 → 수집(멱등·페이지네이션) → 감사 로그
    ↓
Phase 2: 분류 로직, 스키마·인덱스
    ↓
Phase 3: 통계 API (Aggregation), 테넌트 격리
    ↓
Phase 4: 알림·재시도·Circuit Breaker
    ↓
Phase 5: job_id, 진행률, 취소, ingest/status
    ↓
Phase 6: Rate Limit, 리소스 관리
    ↓
Phase 7: 변경 감지, soft delete, ticket_history
    ↓
Phase 8: 디버그 B·C·D·E 정리
```

---

## 4. 필수 제약 체크리스트 (Pass/Fail)

- [ ] **Retry:** tenacity, backoff 등 미사용, asyncio/sleep으로 직접 구현
- [ ] **통계:** /stats 전부 MongoDB Aggregation, Python 대량 로드/for-loop 금지
- [ ] **페이지네이션:** 외부 API 호출 시 페이지 직접 제어, 자동 페이지네이션 클라이언트 미사용
- [ ] **분산 락:** redis-lock, pottery, sherlock 미사용, MongoDB atomic으로 직접 구현
- [ ] **Circuit Breaker:** pybreaker 등 미사용, 직접 구현

---

## 5. 리스크와 주의사항

| 리스크 | 대응 |
|--------|------|
| 락을 나중에 붙이면 동시 수집 버그가 이미 코드 곳곳에 스며듦 | **Task 8(락)을 Task 1보다 먼저** 구현 |
| 통계를 나중에 “DB로 옮기기”는 리팩터 비용이 큼 | 처음부터 Aggregation 전제로 스키마·인덱스 설계 |
| 메모리/레이스 컨디션은 재현이 어려움 | Phase 8에서 의도적으로 반복·동시 요청 시나리오 테스트 |
| Mock API 불안정성 | 재시도·Circuit Breaker·Rate Limit을 “실제처럼” 동작하도록 단위 테스트 보강 |

이 순서대로 진행하면 의존성을 깨지 않으면서, 필수 제약을 지키고 단계별로 검증 가능한 상태를 유지할 수 있다.
