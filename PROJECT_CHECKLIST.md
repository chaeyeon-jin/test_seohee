# 백엔드 챌린지 v2 — 전체 점검 체크리스트

> 챌린지 요구사항·제약·디버그 태스크 대비 구현 여부 점검 결과

---

## 1. 필수 제약 조건

| 제약 | 요구사항 | 구현 여부 | 비고 |
|------|----------|-----------|------|
| **Retry 라이브러리 금지** | tenacity, backoff 등 미사용, asyncio/sleep으로 직접 구현 | ✅ | `notify_service`: `_do_post` 내 `asyncio.sleep(backoff)` 재시도 |
| **DB 중심 분석** | /stats 전부 MongoDB Aggregation, Python for-loop 금지 | ✅ | `analytics_service`: `$facet`로 집계만 수행 |
| **페이지네이션 직접 구현** | 외부 API 호출 시 page 직접 제어 | ✅ | `ingest_service._fetch_page`: page=1부터 next_page 없을 때까지 루프 |
| **분산 락 라이브러리 금지** | redis-lock, pottery, sherlock 미사용, MongoDB atomic | ✅ | `lock_service`: `findOneAndUpdate` + upsert |
| **Circuit Breaker 라이브러리 금지** | pybreaker 미사용, 직접 구현 | ✅ | `circuit_breaker`: 직접 상태기 구현 |

---

## 2. Task별 구현 점검

### Task 1: 안정적인 데이터 수집 (Ingestion)

| 항목 | 구현 | 위치 |
|------|------|------|
| POST /ingest/run?tenant_id=... | ✅ | routes.py |
| 외부 API 모든 페이지 순회 | ✅ | ingest_service: page 루프, next_page 없을 때 break |
| 멱등성 (중복 데이터 없음) | ✅ | sync_service.sync_ticket + (tenant_id, external_id) unique 인덱스 |

### Task 2: 티켓 분류 로직

| 항목 | 구현 | 위치 |
|------|------|------|
| Urgency: high/medium/low | ✅ | classify_service |
| Sentiment: negative/neutral/positive | ✅ | classify_service |
| Requires Action: true/false | ✅ | classify_service |
| 키워드: refund, lawsuit, urgent, angry, broken, GDPR 등 | ✅ | HIGH_KEYWORDS, ACTION_KEYWORDS 등 |

### Task 3: 통계 및 분석 API

| 항목 | 구현 | 위치 |
|------|------|------|
| GET /tenants/{tenant_id}/stats | ✅ | routes.py |
| total_tickets | ✅ | analytics_service $facet summary |
| by_status | ✅ | $group by status |
| urgency_high_ratio | ✅ | $cond로 high 개수/전체 |
| negative_sentiment_ratio | ✅ | $cond로 negative 개수/전체 |
| hourly_trend (최근 24h) | ✅ | $match created_at >= last_24h, $group by $hour |
| 전부 Aggregation (for-loop 없음) | ✅ | pipeline만 사용 |
| (선택) top_keywords, at_risk_customers | ⚪ | 반환 필드만 None으로 둠 |

### Task 4: 알림 및 재시도 처리

| 항목 | 구현 | 위치 |
|------|------|------|
| 고우선순위 시 POST .../notify 호출 | ✅ | ingest_service: urgency=="high" 시 send_notification |
| 5xx/지연 시 재시도 (직접 구현) | ✅ | notify_service._do_post: MAX_RETRIES, asyncio.sleep(backoff) |
| 실패해도 수집 흐름 차단 안 함 | ✅ | send_notification에서 예외 catch 후 로그만 |

### Task 5: 시스템 헬스 체크

| 항목 | 구현 | 위치 |
|------|------|------|
| GET /health | ✅ | routes.py |
| DB 비정상 시 non-200 | ✅ | 503 + status degraded |
| 외부 API 비정상 시 non-200 | ✅ | 503 |
| 의존성 개별 확인·응답 포함 | ✅ | mongodb, external_api 필드 |

### Task 6: 수집 감사 로그

| 항목 | 구현 | 위치 |
|------|------|------|
| ingestion_logs 컬렉션 기록 | ✅ | ingest_service finally |
| 시작/종료 시간, 상태, 처리 건수 | ✅ | start_time, ended_at, status, tickets_processed 등 |
| 실패 시에도 로그 | ✅ | try/except/finally에서 항상 insert_one |

### Task 7: 리소스 관리 및 안정성

| 항목 | 구현 | 위치 |
|------|------|------|
| DB 커넥션 누수 방지 | ✅ | mongo.py: 단일 _client, lifespan에서 connect/close |
| 불필요한 클라이언트 생성 방지 | ✅ | get_db()는 동일 클라이언트에서 DB만 반환 |
| HTTP 클라이언트 정리 | ✅ | httpx.AsyncClient는 async with로 사용 |

### Task 8: 동시 수집 방지 (Distributed Lock)

| 항목 | 구현 | 위치 |
|------|------|------|
| 동일 tenant 동시 수집 방지 | ✅ | lock_service.acquire_lock, 실패 시 409 |
| 이미 수집 중이면 409 Conflict | ✅ | routes run_ingestion |
| 60초 갱신 없으면 자동 해제 | ✅ | lock_service: expires_at, LOCK_TTL_SECONDS=60 |
| GET /ingest/status?tenant_id=... | ✅ | routes + ingest_service.get_ingestion_status |
| MongoDB atomic (findOneAndUpdate 등) | ✅ | lock_service |

### Task 9: 수집 작업 제어

| 항목 | 구현 | 위치 |
|------|------|------|
| 수집 시작 시 job_id 발급·응답 포함 | ✅ | routes: job_id 반환 |
| GET /ingest/progress/{job_id} | ✅ | routes + get_job_status (progress, total_pages, processed_pages) |
| DELETE /ingest/{job_id} (취소) | ✅ | routes + cancel_job |
| Graceful 중단, 처리된 데이터 유지 | ✅ | 루프 내 job status 확인 후 break, 취소 상태 기록 |

### Task 10: Rate Limit 준수

| 항목 | 구현 | 위치 |
|------|------|------|
| 분당 60회 제한 준수 | ✅ | rate_limiter: Sliding Window, wait_and_acquire |
| 429 시 Retry-After 대기 후 재시도 | ✅ | ingest_service._fetch_page |
| 여러 tenant 수집 시에도 전체 제한 | ✅ | get_rate_limiter() 전역 단일 인스턴스 |

### Task 11: Circuit Breaker 패턴

| 항목 | 구현 | 위치 |
|------|------|------|
| 직접 구현 (라이브러리 없음) | ✅ | circuit_breaker.py |
| CLOSED → OPEN: 10회 중 5회 실패 | ✅ | CircuitBreakerConfig failure_threshold=5, window_size=10 |
| OPEN → HALF_OPEN: 30초 경과 | ✅ | state 프로퍼티, timeout_seconds=30 |
| HALF_OPEN → CLOSED: 1회 성공 | ✅ | _on_success |
| HALF_OPEN → OPEN: 1회 실패 | ✅ | _on_failure |
| OPEN 시 즉시 실패 | ✅ | CircuitBreakerOpenError |
| GET /circuit/notify/status | ✅ | GET /circuit/{name}/status, name=notify |

### Task 12: 데이터 변경 감지 및 동기화

| 항목 | 구현 | 위치 |
|------|------|------|
| updated_at 확인, 변경된 티켓만 업데이트 | ✅ | sync_service.sync_ticket |
| 삭제: soft delete (deleted_at) | ✅ | sync_service.mark_deleted |
| 삭제된 티켓 일반 조회 제외 | ✅ | /tickets, stats 등 query에 $or deleted_at |
| ticket_history에 변경 이력 | ✅ | record_history, compute_changes |
| 수집 시 삭제 감지·soft delete | ✅ | ingest_service: detect_deleted_tickets → mark_deleted |

---

## 3. 디버그 Task

| Task | 요구사항 | 구현 |
|------|----------|------|
| **A: 멀티 테넌트 격리** | /tickets에서 다른 tenant 데이터 미노출 | ✅ query에 tenant_id 필수, deleted_at 제외 |
| **B: 분류 품질** | 환불·법적 위협 등 위험 티켓 적절 처리 | ✅ HIGH/ACTION_KEYWORDS에 legal, sue, threat 등 추가 |
| **C: 메모리 누수** | 캐시/컬렉션 정리 | ✅ _ingestion_cache 미사용(빈 dict만 유지), 수집 시 누적 없음 |
| **D: 레이스 컨디션** | 동시 수집 시 1건만 실행 | ✅ 락 선획득 후 run_ingestion, check-then-act 제거 |
| **E: 느린 쿼리** | 10,000건 기준 500ms 이내, 인덱스 최적화 | ✅ (tenant_id, created_at) 등 복합 인덱스, allowDiskUse |

---

## 4. API 엔드포인트 목록

| Method | Path | 용도 |
|--------|------|------|
| GET | /health | Task 5 헬스 체크 |
| GET | /tickets | 티켓 목록 (tenant_id 필수, 디버그 A) |
| GET | /tickets/urgent | 긴급 티켓 목록 |
| GET | /tickets/{ticket_id} | 단일 티켓 |
| GET | /tickets/{ticket_id}/history | Task 12 이력 |
| GET | /tenants/{tenant_id}/stats | Task 3 통계 |
| POST | /ingest/run | Task 1, 8 수집 실행 |
| GET | /ingest/status | Task 8 수집 상태 |
| GET | /ingest/progress/{job_id} | Task 9 진행률 |
| DELETE | /ingest/{job_id} | Task 9 취소 |
| GET | /ingest/lock/{tenant_id} | 락 상태 |
| GET | /circuit/{name}/status | Task 11 Circuit 상태 (예: /circuit/notify/status) |
| POST | /circuit/{name}/reset | Circuit 초기화 (테스트용) |

---

## 5. 확인 시 주의사항

1. **테스트 실행**: 반드시 **도커 환경**에서 실행.  
   `docker-compose up --build` 후 `docker-compose exec app pytest`
2. **.env**: `.env.example`을 복사해 `.env` 생성 후 사용.
3. **main.py /health**: 제거됨. 헬스는 `routes.py`의 `/health`만 사용.
4. **락 60초 갱신**: 수집 루프에서 페이지 처리 후마다 `refresh_lock` 호출하여 장시간 수집 시에도 TTL 유지.

---

## 6. 요약

- **필수 제약**: Retry/락/통계/페이지네이션/Circuit Breaker 모두 조건 충족.
- **Task 1~12**: 구현 완료. (선택 항목 top_keywords, at_risk_customers는 null 반환.)
- **디버그 A~E**: 모두 대응 완료.
- **의존성**: requirements.txt에 tenacity, backoff, pybreaker, redis 등 없음.

전체적으로 챌린지 요구사항과 WORK_PLAN 기준 구현이 완료된 상태입니다.
