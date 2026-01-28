from fastapi import APIRouter, Depends, Query, HTTPException
from typing import List, Optional
from datetime import datetime
from src.db.models import TicketResponse, TenantStats
from src.db.mongo import get_db
from src.services.ingest_service import IngestService
from src.services.analytics_service import AnalyticsService
from src.services.lock_service import LockService
from src.services.circuit_breaker import get_circuit_breaker

router = APIRouter()


# ============================================================
# Ticket APIs
# ============================================================

@router.get("/tickets", response_model=List[TicketResponse])
async def list_tickets(
    tenant_id: str,
    status: Optional[str] = None,
    urgency: Optional[str] = None,
    source: Optional[str] = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100)
):
    """디버그 Task A: 항상 tenant_id 필터 + soft delete 제외"""
    db = await get_db()
    query: dict = {"tenant_id": tenant_id}
    # soft delete: deleted_at이 없거나 null인 문서만
    query["$or"] = [{"deleted_at": {"$exists": False}}, {"deleted_at": None}]

    if status:
        query["status"] = status
    if urgency:
        query["urgency"] = urgency
    if source:
        query["source"] = source

    cursor = db.tickets.find(query).skip((page - 1) * page_size).limit(page_size)
    docs = await cursor.to_list(length=page_size)
    return docs


@router.get("/tickets/urgent", response_model=List[TicketResponse])
async def list_urgent_tickets(tenant_id: str):
    """디버그 Task A: tenant_id + soft delete 제외"""
    db = await get_db()
    query = {
        "tenant_id": tenant_id,
        "urgency": "high",
        "$or": [{"deleted_at": {"$exists": False}}, {"deleted_at": None}],
    }
    cursor = db.tickets.find(query).limit(100)
    docs = await cursor.to_list(length=100)
    return docs


@router.get("/tickets/{ticket_id}", response_model=TicketResponse)
async def get_ticket(ticket_id: str, tenant_id: str):
    """디버그 Task A: tenant_id + soft delete 제외"""
    from bson import ObjectId
    db = await get_db()
    base = {
        "tenant_id": tenant_id,
        "$or": [{"deleted_at": {"$exists": False}}, {"deleted_at": None}],
    }
    # external_id로 조회 (일반적), _id로도 시도
    try:
        doc = await db.tickets.find_one({**base, "external_id": ticket_id})
        if doc:
            return doc
        doc = await db.tickets.find_one({**base, "_id": ObjectId(ticket_id)})
    except Exception:
        doc = None
    if not doc:
        raise HTTPException(status_code=404, detail="Ticket not found")
    return doc


# ============================================================
# Health Check API (Task 5)
# ============================================================

async def _check_mongodb() -> tuple[bool, str]:
    """MongoDB 연결 상태 확인. (ok, detail)"""
    try:
        db = await get_db()
        await db.command("ping")
        return True, "ok"
    except Exception as e:
        return False, str(e)


async def _check_external_api() -> tuple[bool, str]:
    """외부 Mock API 연결 상태 확인. (ok, detail)"""
    import httpx
    from src.core.config import settings
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            r = await client.get(f"{settings.EXTERNAL_API_URL.rstrip('/')}/external/support-tickets?page=1&page_size=1")
            if r.status_code == 200 or r.status_code == 429:
                return True, "ok"
            return False, f"status={r.status_code}"
    except Exception as e:
        return False, str(e)


@router.get("/health")
async def health_check():
    """
    시스템 헬스 체크 (Task 5)
    - MongoDB, 외부 API 상태를 개별 확인
    - 하나라도 비정상이면 non-200 반환
    """
    mongodb_ok, mongodb_detail = await _check_mongodb()
    external_ok, external_detail = await _check_external_api()

    mongodb_status = "ok" if mongodb_ok else "error"
    external_status = "ok" if external_ok else "error"
    healthy = mongodb_ok and external_ok

    body = {
        "status": "ok" if healthy else "degraded",
        "mongodb": {"status": mongodb_status, "detail": mongodb_detail},
        "external_api": {"status": external_status, "detail": external_detail},
    }

    if not healthy:
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=503, content=body)
    return body


# ============================================================
# Analytics API (Task 3)
# ============================================================

@router.get("/tenants/{tenant_id}/stats", response_model=TenantStats)
async def get_tenant_stats(
    tenant_id: str,
    from_date: Optional[datetime] = None,
    to_date: Optional[datetime] = None,
    analytics_service: AnalyticsService = Depends()
):
    """
    테넌트 통계 조회

    TODO: 구현하세요
    - MongoDB Aggregation Pipeline 사용
    - Python for-loop로 계산 금지
    - 10,000건 기준 500ms 이내 응답
    """
    return await analytics_service.get_tenant_stats(tenant_id, from_date, to_date)


# ============================================================
# Ingestion APIs (Task 1, 8, 9)
# ============================================================

@router.post("/ingest/run")
async def run_ingestion(
    tenant_id: str,
    ingest_service: IngestService = Depends(),
):
    """
    수집 실행 (Task 1, 8)
    - 분산 락으로 동시 수집 방지, 실패 시 409
    - job_id 발급 후 수집 완료까지 락 유지
    """
    from bson import ObjectId
    lock_service = LockService()
    resource_id = f"ingest:{tenant_id}"
    job_id = str(ObjectId())

    if not await lock_service.acquire_lock(resource_id, job_id):
        raise HTTPException(
            status_code=409,
            detail="Ingestion already running for this tenant",
        )

    try:
        result = await ingest_service.run_ingestion(tenant_id, job_id=job_id)
        return {
            "status": "ingestion_started",
            "job_id": job_id,
            "new_tickets": result.get("new_ingested", 0),
            "result": result,
        }
    finally:
        await lock_service.release_lock(resource_id, job_id)


@router.get("/ingest/status")
async def get_ingestion_status(
    tenant_id: str,
    ingest_service: IngestService = Depends()
):
    """
    수집 상태 조회 (Task 8)

    현재 tenant의 수집 작업 상태를 반환합니다.
    """
    status = await ingest_service.get_ingestion_status(tenant_id)
    if not status:
        return {"status": "idle", "tenant_id": tenant_id}
    return status


@router.get("/ingest/progress/{job_id}")
async def get_ingestion_progress(
    job_id: str,
    ingest_service: IngestService = Depends()
):
    """
    수집 진행률 조회 (Task 9)

    TODO: 구현하세요
    - job_id로 작업 조회
    - 진행률 정보 반환
    """
    status = await ingest_service.get_job_status(job_id)
    if not status:
        raise HTTPException(status_code=404, detail="Job not found")
    return status


@router.delete("/ingest/{job_id}")
async def cancel_ingestion(
    job_id: str,
    ingest_service: IngestService = Depends()
):
    """
    수집 작업 취소 (Task 9)

    TODO: 구현하세요
    - graceful하게 작업 중단
    - 이미 처리된 데이터는 유지
    """
    success = await ingest_service.cancel_job(job_id)
    if not success:
        raise HTTPException(status_code=404, detail="Job not found or already completed")
    return {"status": "cancelled", "job_id": job_id}


# ============================================================
# Lock Status API (Task 8)
# ============================================================

@router.get("/ingest/lock/{tenant_id}")
async def get_lock_status(tenant_id: str):
    """
    수집 락 상태 조회 (Task 8)
    """
    lock_service = LockService()
    status = await lock_service.get_lock_status(f"ingest:{tenant_id}")
    if not status:
        return {"locked": False, "tenant_id": tenant_id}
    return {"locked": not status["is_expired"], **status}


# ============================================================
# Circuit Breaker Status API (Task 11)
# ============================================================

@router.get("/circuit/{name}/status")
async def get_circuit_status(name: str):
    """
    Circuit Breaker 상태 조회 (Task 11)

    예: GET /circuit/notify/status
    """
    cb = get_circuit_breaker(name)
    return cb.get_status()


@router.post("/circuit/{name}/reset")
async def reset_circuit(name: str):
    """
    Circuit Breaker 상태 초기화 (디버깅/테스트용)
    """
    cb = get_circuit_breaker(name)
    cb.reset()
    return {"status": "reset", "name": name}


# ============================================================
# Ticket History API (Task 12)
# ============================================================

@router.get("/tickets/{ticket_id}/history")
async def get_ticket_history(
    ticket_id: str,
    tenant_id: str,
    limit: int = Query(50, ge=1, le=200)
):
    """
    티켓 변경 이력 조회 (Task 12)
    """
    from src.services.sync_service import SyncService
    sync_service = SyncService()
    history = await sync_service.get_ticket_history(ticket_id, tenant_id, limit)
    return {"ticket_id": ticket_id, "history": history}
