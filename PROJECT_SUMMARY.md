# Backend Challenge V2 - 프로젝트 요약

## 프로젝트 개요

**멀티테넌트 SaaS 고객지원 티켓 분석 시스템** 백엔드 챌린지 프로젝트입니다.

외부 SaaS 제공자로부터 지원 티켓을 수집하고, 분류하며, 저장 및 분석하는 시스템으로, 면접/평가용으로 설계되었습니다.

### 평가 항목
- 프로덕션 수준의 백엔드 구현
- 시스템 안정성 및 복원력
- 데이터베이스 최적화 및 성능
- 비동기 프로그래밍 패턴
- 멀티테넌트 데이터 격리

---

## 기술 스택

| 분류 | 기술 |
|------|------|
| 언어 | Python 3.10 |
| 프레임워크 | FastAPI, Uvicorn |
| 데이터베이스 | MongoDB 6.0 |
| DB 드라이버 | Motor (async), PyMongo |
| HTTP 클라이언트 | httpx (async) |
| 컨테이너 | Docker, Docker Compose |
| 테스트 | pytest, pytest-asyncio |

---

## 프로젝트 구조

```
backend-challenge-v2/
├── src/                          # 메인 애플리케이션
│   ├── main.py                   # FastAPI 앱 초기화
│   ├── core/
│   │   ├── config.py             # 설정/환경변수
│   │   └── logging.py            # 로깅 설정
│   ├── db/
│   │   ├── mongo.py              # MongoDB 연결
│   │   ├── models.py             # Pydantic 모델
│   │   └── indexes.py            # MongoDB 인덱스
│   ├── api/
│   │   └── routes.py             # API 엔드포인트
│   └── services/
│       ├── ingest_service.py     # 티켓 수집 로직
│       ├── classify_service.py   # 티켓 분류
│       ├── analytics_service.py  # 분석/리포팅
│       └── notify_service.py     # 알림 전송
├── mock_external_api/            # Mock 외부 API 서버
│   ├── mock_server.py            # 가짜 티켓 제공 서버
│   └── data/seed_tickets.json    # 10,000개 테스트 티켓
├── tests/                        # 테스트 코드
├── docker-compose.yml            # 컨테이너 오케스트레이션
└── Dockerfile                    # 앱 컨테이너 정의
```

---

## 주요 기능 (태스크)

### Task 1: 안정적인 데이터 수집
- **엔드포인트:** `POST /ingest/run?tenant_id=...`
- 외부 API에서 페이지네이션된 티켓 가져오기
- 멱등성 보장 (재실행 시 중복 생성 방지)

### Task 2: 티켓 분류 로직
- 규칙 기반 분류 시스템
- **긴급도:** high/medium/low (키워드: "refund", "lawsuit", "urgent")
- **감정:** positive/neutral/negative (키워드: "angry", "broken")
- **조치 필요 여부:** boolean

### Task 3: 고급 분석 및 리포팅
- **엔드포인트:** `GET /tenants/{tenant_id}/stats`
- MongoDB 집계 파이프라인 사용 (Python 루프 X)
- **성능 요구사항:** 10,000개 이상 티켓에서 2초 이내 응답

### Task 4: 알림 및 재시도
- **서비스:** `NotifyService`
- 수동 재시도 구현 (tenacity/backoff 라이브러리 사용 금지)
- asyncio 기본 요소만 사용

### Task 5: 시스템 헬스 모니터링
- **엔드포인트:** `GET /health`
- MongoDB 및 외부 API 가용성 확인

### Task 6: 수집 감사 로깅
- **컬렉션:** `ingestion_logs`
- 타임스탬프, 최종 상태, 처리 메트릭 기록

### Task 7: 리소스 관리
- 안정적인 DB 연결 처리
- 연결 풀링 및 생명주기 관리

### Debug Task A: 멀티테넌트 격리
- `/tickets` 엔드포인트의 tenant_id 필터링 문제 수정

### Debug Task B: 분류 품질 개선
- 엣지 케이스 처리 개선

---

## 데이터 모델

```python
# 티켓 기본 모델
class TicketBase:
    external_id: str      # 외부 API ID
    tenant_id: str        # 테넌트 식별자
    source: str           # email, web, chat, api
    customer_id: str      # 고객 ID
    subject: str          # 제목
    message: str          # 메시지
    created_at: datetime  # 생성 시간
    status: str           # open, closed, pending

# DB 저장 모델 (분류 결과 포함)
class TicketInDB(TicketBase):
    id: str               # MongoDB _id
    urgency: str          # high, medium, low
    sentiment: str        # positive, neutral, negative
    requires_action: bool # 조치 필요 여부
```

---

## 실행 방법

```bash
# 1. 환경 설정 파일 복사
cp .env.example .env

# 2. 모든 서비스 빌드 및 시작
docker-compose up --build

# 3. 테스트 실행 (다른 터미널에서)
docker-compose exec app pytest
```

### 실행되는 서비스
| 서비스 | 포트 | 설명 |
|--------|------|------|
| app | 8000 | 메인 FastAPI 애플리케이션 |
| mongodb | 27017 | MongoDB 데이터베이스 |
| mock-external-api | 9000 | Mock SaaS 제공자 (10,000개 시드 티켓) |

---

## 외부 API

### Mock External API (포트 9000)

**1. 티켓 조회**
```
GET /external/support-tickets?page=1&page_size=50

Response:
{
  "tickets": [...],
  "next_page": 2  // 다음 페이지 없으면 null
}
```

**2. 알림 전송**
```
POST /notify

Body:
{
  "ticket_id": "...",
  "tenant_id": "...",
  "urgency": "high",
  "reason": "..."
}
```
> 의도적으로 1, 2번째 요청은 실패(500), 3번째에 성공 (재시도 로직 테스트용)

---

## 주요 제약사항

1. **외부 재시도 라이브러리 사용 금지** - asyncio 기본 요소만 사용
2. **DB 중심 분석** - 통계는 MongoDB 집계 파이프라인으로 계산
3. **수동 페이지네이션** - 고수준 클라이언트 헬퍼 사용 금지
4. **성능 예산** - 통계 엔드포인트 2초 이내 응답 필수

---

## 테스트 구성

| 파일 | 테스트 내용 |
|------|-------------|
| test_basic_endpoints.py | 헬스체크, 기본 엔드포인트 |
| test_dedup_and_indexes.py | 멱등성, 인덱스 검증 |
| test_analytics_aggregation.py | 분석 집계 파이프라인 |
| test_notification_retry.py | 알림 재시도 로직 |
| test_health_and_audit.py | 헬스체크, 감사 로그 |
| test_hidden_edge_cases.py | 테넌트 격리, 성능 제한 |
